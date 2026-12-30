import copy
import hashlib
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import article_aliases
import analyzer
import classification_normalizer
import news_collector
import publish_report
import supabase_store


FULL_TITLE = "인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리 [금융당국 GA 정책 점검 - ①]"
ORIGINAL = {"article_hash": "original", "source": "한국금융신문", "report_date": "2026-11-30", "pub_date": "2026-11-29T15:00:00+00:00", "title": "인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소...", "link": "https://www.fntimes.com/html/view.php?ud=2026112923185127708a55064dd1_18"}
PORTAL = {**ORIGINAL, "article_hash": "portal", "title": FULL_TITLE + " - 한국금융신문", "link": "https://news.google.com/rss/articles/portal?oc=5"}


HERALD_TITLE = "인카금융서비스, 성동구청에 성금 1000만원 기부…“이웃에게 새 희망되길”"
HERALD_DIRECT = {"article_hash": "direct", "title": HERALD_TITLE[:-2] + "...",
                 "link": "https://biz.heraldcorp.com/article/10968487?ref=naver", "source": "헤럴드경제",
                 "report_date": "2026-12-14", "pub_date": "2026-12-14T14:44:00+09:00"}
HERALD_RSS = [{**HERALD_DIRECT, "article_hash": name, "title": HERALD_TITLE + " - 헤럴드경제",
               "link": f"https://news.google.com/rss/articles/{name}?oc=5",
               "pub_date": "2026-12-14T01:46:25Z"} for name in ("desktop", "mobile")]


class ArticleAliasTests(unittest.TestCase):
    def test_delayed_original_and_two_google_editions_keep_full_title_and_both_ids(self):
        collapse = article_aliases.collapse_portal_article_aliases
        for direct in (HERALD_DIRECT, {**HERALD_DIRECT, "title": HERALD_TITLE}):
            for articles in ([direct, *HERALD_RSS], [*HERALD_RSS, direct], [*collapse(HERALD_RSS), direct]):
                [one] = collapse(articles)
                self.assertEqual(one["title"], HERALD_TITLE)
                self.assertEqual(one["link"], direct["link"])
                self.assertEqual({a["articleHash"] for a in one["articleAliases"]}, {"desktop", "mobile"})
                self.assertEqual(collapse([one, *HERALD_RSS]), [one])

    def test_portal_twins_still_collapse_with_other_news_from_that_publisher(self):
        other = {**HERALD_DIRECT, "title": "금융시장과 보험업계에 대한 새로운 전망"}
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([*HERALD_RSS, other])), 2)
        with patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store, "_watch_rows", return_value=[other, HERALD_RSS[1]]):
            [row] = supabase_store.resolve_stored_article_aliases([HERALD_RSS[0]])
        self.assertEqual(row["link"], HERALD_RSS[1]["link"])
        self.assertEqual(row["articleAliases"][0]["articleHash"], "desktop")

    def test_delayed_match_rejects_other_editions_or_ambiguous_extensions(self):
        collapse = article_aliases.collapse_portal_article_aliases
        rss = HERALD_RSS[0]
        for change in ({"title": HERALD_TITLE.replace("1000", "1100")},
                       {"title": HERALD_TITLE + " 후속 취재"}, {"source": "보험매일"},
                       {"pub_date": "2026-12-14T06:46:25Z"}, {"pub_date": "2026-12-13T01:46:25Z"}):
            self.assertEqual(len(collapse([HERALD_DIRECT, {**rss, **change}])), 2, change)
        for extra in ({**HERALD_DIRECT, "link": "https://biz.heraldcorp.com/article/10968488"},
                      {**HERALD_RSS[1], "title": HERALD_TITLE[:-2] + "다”"}):
            self.assertEqual(len(collapse([rss, HERALD_DIRECT, extra])), 3)

    def test_late_publisher_reconciles_rss_from_previous_watch_in_both_orders(self):
        for existing, incoming in ((HERALD_RSS, [HERALD_DIRECT]), ([HERALD_DIRECT], HERALD_RSS)):
            with patch.object(supabase_store, "is_enabled", return_value=True), \
                    patch.object(supabase_store, "_watch_rows", return_value=existing) as fetch:
                [row] = supabase_store.resolve_stored_article_aliases(incoming)
            self.assertEqual((row["link"], row["title"]), (HERALD_DIRECT["link"], HERALD_TITLE))
            self.assertEqual({a["articleHash"] for a in row["articleAliases"]}, {"desktop", "mobile"})
            query = fetch.call_args_list[0].args[0]
            if existing is HERALD_RSS:
                self.assertIn("pub_date.gte.2026-12-13T23:44", query)
            else:
                self.assertIn("pub_date.lt.2026-12-14T07:47", query)

    def test_refetch_cannot_revert_corrected_original_to_search_time_and_short_title(self):
        stamp = "2026-12-14T01:46:25Z"
        stored = {**HERALD_DIRECT, "title": HERALD_TITLE, "pub_date": stamp,
                  "source_published_at": stamp, "stored_aliases": [{"articleHash": "desktop", "link": HERALD_RSS[0]["link"]}]}
        with patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store, "_watch_rows", return_value=[stored]):
            [row] = supabase_store.resolve_stored_article_aliases([HERALD_DIRECT])
        self.assertEqual(row["pub_date"], stamp)
        self.assertEqual(row["title"], HERALD_TITLE)
        self.assertEqual(row["articleAliases"], stored["stored_aliases"])

    def test_portal_first_and_late_publisher_attach_all_links_without_losing_manual_feedback(self):
        second = {**PORTAL, "link": PORTAL["link"] + "2", "article_hash": "portal2"}
        response = SimpleNamespace(json=lambda: [PORTAL, second])
        with patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store, "request", return_value=response):
            [direct] = supabase_store.resolve_stored_article_aliases([ORIGINAL])
        self.assertEqual(direct["link"], ORIGINAL["link"])
        self.assertEqual({a["link"] for a in direct["articleAliases"]}, {PORTAL["link"], second["link"]})
        correction = supabase_store.feedback_index_key("hash", "portal2")
        self.assertTrue(supabase_store.apply_classification_feedback(direct, {correction: {"tone": "neutral"}}))
        self.assertFalse(direct["alert_eligible"])

    def test_registry_outweighs_timestamp_and_edited_headline_but_not_conflicting_publishers(self):
        old = {**PORTAL, "title": "수정 전 제목", "pub_date": "2026-11-26T01:00:00Z"}
        canonical = {**ORIGINAL, "article_hash": "a" * 64, "stored_aliases": [{"link": old["link"]}]}
        self.assertEqual(article_aliases.collapse_portal_article_aliases([old, canonical])[0]["title"], ORIGINAL["title"])
        other = {**canonical, "link": canonical["link"] + "2"}
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([old, canonical, other])), 3)
        with patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store, "request", side_effect=[
                    SimpleNamespace(json=lambda: []), SimpleNamespace(json=lambda: [{"parent":"a" * 64}]),
                    SimpleNamespace(json=lambda: [canonical])]):
            [resolved] = supabase_store.resolve_stored_article_aliases([old])
        self.assertEqual(resolved["link"], ORIGINAL["link"])
        self.assertEqual(resolved["title"], ORIGINAL["title"])

    def test_short_title_and_quote_cutoff_need_close_time_and_unique_original(self):
        collapse = article_aliases.collapse_portal_article_aliases
        title = "[인사] 인카금융서비스"
        direct = {**ORIGINAL, "title": title}
        rss = {**PORTAL, "title": title + " - 한국금융신문", "pub_date":"2026-11-29T15:00:01Z"}
        self.assertEqual(len(collapse([rss, direct])), 1)
        self.assertEqual(len(collapse([rss, {**direct, "pub_date": "2026-11-29T15:00:11Z"}])), 2)
        cut = "삼성생명 급락 딛고 반등, 인카금융서비스 3.66%"
        direct = {**ORIGINAL, "title": cut}
        rss = {**PORTAL, "title": cut + " '하락'"}
        self.assertEqual(len(collapse([rss, direct])), 1)
        self.assertEqual(len(collapse([rss, direct, {**rss, "title":cut+" '반등'", "link":rss["link"]+"2"}])), 3)
        self.assertEqual(len(collapse([rss, {**direct,"title":cut.replace("3.66", "3.67")}])), 2)

    def test_fins_watch_and_daily_use_one_identity_and_keep_old_link(self):
        daily = {"source": "보험매일", "title": "피델리티는 현대해상, 머스트는 인카금융…보험株 주목하는 기관들",
                 "link": "https://www.fins.co.kr/news/articleView.html?idxno=110948",
                 "pub_date": "2026-12-14T00:29:22Z", "report_slot": "13"}
        watch = {**daily, "link": daily["link"].replace("https:", "http:"),
                 "pub_date": "2026-12-14T00:30:00Z", "report_slot": "watch"}
        old_hash = hashlib.sha256(watch["link"].encode()).hexdigest()
        expected = hashlib.sha256(daily["link"].encode()).hexdigest()
        self.assertEqual(supabase_store.article_hash(watch), expected)
        self.assertEqual(supabase_store.article_hash(daily), expected)
        self.assertEqual(supabase_store.normalize_feedback_link(watch["link"]), daily["link"])
        self.assertEqual(news_collector.normalize_url_for_tracking(watch["link"]), daily["link"])
        portal = {**daily, "link": "https://news.google.com/rss/articles/fins", "article_hash": "portal"}
        stored = [{**daily, "article_hash": expected}, {**watch, "article_hash": old_hash}]
        with patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store, "request", return_value=SimpleNamespace(json=lambda: stored)):
            [resolved] = supabase_store.resolve_stored_article_aliases([portal])
            self.assertEqual(resolved["article_hash"], expected)
            self.assertEqual({alias["articleHash"] for alias in resolved["articleAliases"]}, {old_hash, "portal"})
        for articles in ([watch, daily], [daily, watch], [watch]):
            [item] = news_collector.deduplicate(articles)
            self.assertEqual(item["link"], daily["link"])
            self.assertIn({"link": watch["link"], "articleHash": old_hash}, item["articleAliases"])
        with patch.object(supabase_store, "is_enabled", return_value=True), \
                patch.object(supabase_store, "_save_news_article_batch") as save:
            supabase_store.save_news_article_rows([{**watch, "article_hash": old_hash}])
            supabase_store.save_news_article_rows([{**daily, "article_hash": expected}])
            self.assertEqual([c.args[0][0]["article_hash"] for c in save.call_args_list], [expected, expected])
            self.assertEqual(save.call_args_list[0].args[0][0]["raw"]["articleAliases"][0]["articleHash"], old_hash)

    def test_protocol_duplicates_do_not_hide_risks_or_merge_different_ids(self):
        collapse = article_aliases.collapse_portal_article_aliases
        link = "http://www.insjournal.co.kr/news/articleView.html?idxno=123"
        row = {"link": link, "title": "인카금융서비스 관련 소식", "_tone": "negative"}
        secure = {**row, "link": link.replace("http:", "https:"), "_tone": "neutral"}
        self.assertEqual(collapse([secure, row])[0]["_tone"], "negative")
        self.assertEqual(collapse([row, {**secure, "_feedback_applied": True}])[0]["_tone"], "neutral")
        self.assertEqual(article_aliases.canonical_article_link(link), link)
        for other in (link + "4", link.replace("insjournal", "fins"), link + "&section=2",
                      link.replace("articleView", "articleList")):
            self.assertEqual(len(collapse([secure, {**row, "link": other}])), 2)

    def test_two_address_forms_of_one_publisher_story_are_one_article(self):
        collapse = article_aliases.collapse_portal_article_aliases
        read = {"title": "[더밸류 브리핑] 오늘의 금융계 소식...인카금융서비스·팀네이버", "source": "더밸류뉴스",
                "link": "http://www.thevaluenews.co.kr/news/view.php?idx=204690", "pub_date": "2026-12-22T07:21:15Z",
                "report_date": "2026-12-22", "category": "own", "tone": "positive",
                "classification_evidence": "인카금융서비스가 성동구청에 성금 1000만원을 전달했다."}
        bare = {**read, "title": "[더밸류 브리핑] 오늘의 금융계 소식...인카금융서비스· 팀네이버 - 더밸류뉴스",
                "link": "https://www.thevaluenews.co.kr/news/204690", "tone": "neutral", "classification_evidence": ""}
        for rows in ([read, bare], [bare, read]):
            [one] = collapse(rows)
            self.assertEqual((one["tone"], one["link"]), ("positive", read["link"]))
        for other in ("https://www.thevaluenews.co.kr/news/204691", "https://www.thevaluenews.co.kr/news/",
                      "http://www.thevaluenews.co.kr/news/view.php?idx=204690&page=2"):
            self.assertEqual(len(collapse([read, {**bare, "link": other}])), 2, other)
        nocut = "https://www.nocutnews.co.kr/news/6586657?utm_source=naver&utm_campaign="
        self.assertEqual(len(collapse([{**read, "link": nocut + "1"}, {**read, "link": nocut + "2"}])), 1)

        stored = {**read, "article_hash": "a" * 64,
                  "classification_ruleset_version": analyzer.classification_ruleset_version()}
        def resolve(row, parent=stored):
            with patch.object(supabase_store, "is_enabled", return_value=True), \
                    patch.object(supabase_store, "request", return_value=SimpleNamespace(json=lambda: [parent])):
                [result] = supabase_store.resolve_stored_article_aliases([row])
            return result
        later = resolve(bare)
        self.assertEqual((later["article_hash"], later["tone"], later["title"]), ("a" * 64, "positive", read["title"]))
        # A copy that was read may correct a headline-only record, and a negative is never lost.
        self.assertEqual(resolve(read, {**stored, **bare})["tone"], "positive")
        self.assertEqual(resolve({**bare, "tone": "negative"})["tone"], "negative")

    def test_monthly_share_requires_exact_unique_edition_and_percentage(self):
        title = "[11월 GA 생보사 실적 M/S] 교보생명…인카금융서비스 11.2% 독주 체제 굳혔다"
        original = {**ORIGINAL, "title": title, "pub_date": "2026-12-09T23:15:00Z"}
        copy_row = {**PORTAL, "title": title, "pub_date": "2026-12-10T01:23:29Z"}
        collapse = article_aliases.collapse_portal_article_aliases
        result = collapse([copy_row, original])
        self.assertEqual([item["link"] for item in result], [original["link"]])
        self.assertEqual(result[0]["articleAliases"][0]["link"], copy_row["link"])
        self.assertEqual(len(collapse([original, copy_row, {**original, "link": original["link"] + "2"}])), 3)
        for edit in ({"title": title.replace("11.2%", "11.3%")}, {"title": title.replace("11월", "10월")},
                     {"pub_date": "2026-12-10T02:15:00Z"}):
            self.assertEqual(len(collapse([original, {**copy_row, **edit}])), 2)

    def test_cached_full_headline_requires_same_url_and_exact_truncated_prefix(self):
        full = {**ORIGINAL, "title": FULL_TITLE}
        self.assertEqual(article_aliases.cached_full_headline(ORIGINAL, full), FULL_TITLE)
        for candidate in ({**full, "link": PORTAL["link"]}, {**full, "title": "다른 기사의 제목입니다"}, ORIGINAL):
            self.assertEqual(article_aliases.cached_full_headline(ORIGINAL, candidate), "")
        self.assertEqual(article_aliases.cached_full_headline(full, ORIGINAL), "")
        row = {**full, "category": "own", "tone": "negative"}
        article = dict(ORIGINAL)
        supabase_store.apply_article_analysis_cache(article, {supabase_store.article_hash(article): row})
        self.assertEqual(article["title"], FULL_TITLE)

    def test_full_metadata_headline_can_include_its_own_publisher_prefix(self):
        document = f'<meta property="og:title" content="[한국금융신문] {FULL_TITLE}"><h1>{FULL_TITLE}</h1>'
        self.assertEqual(article_aliases.verified_full_headline(ORIGINAL, document, ORIGINAL["link"]), FULL_TITLE)
        self.assertEqual(article_aliases.verified_full_headline(ORIGINAL, document.replace("[한국금융신문]", "[다른신문]"), ORIGINAL["link"]), "")

    def test_archived_portal_copies_use_reviewed_db_identity_and_tone(self):
        canonical = {**ORIGINAL, "title": FULL_TITLE, "category": "own", "tone": "negative", "own_mentioned": True,
                     "negative_target": "own", "classification_evidence": "원문에 제재 사실 확인", "articleAliases": [{"articleHash": "portal", "link": PORTAL["link"]}],
                     "classification_ruleset_version": analyzer.classification_ruleset_version()}
        index = publish_report.canonical_article_index([canonical])
        articles = publish_report.apply_canonical_articles([{**PORTAL, "_tone": "neutral", "_ai_context": {"tone": "neutral"}}, ORIGINAL], index)
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["link"], ORIGINAL["link"])
        self.assertEqual(articles[0]["_tone"], "negative")
        self.assertEqual(articles[0]["_ai_context"]["tone"], "negative")
        self.assertEqual(classification_normalizer.normalize_article(articles[0])["tone"], "negative")
        self.assertEqual(len(publish_report.apply_canonical_articles([ORIGINAL, PORTAL], {})), 2)

    def test_a_thin_earnings_projection_does_not_erase_a_verified_sanction(self):
        row = {"title": "인카금융서비스, 누적 매출 최대…분기 순익은 1%↓", "category": "own", "tone": "negative", "classification_evidence": "원문에 기관경고 확정 사실 확인"}
        self.assertEqual(classification_normalizer.normalize_article(row)["tone"], "negative")

    def test_consistency_overrides_paginate_without_loading_full_raw_article_bodies(self):
        page = [ORIGINAL] * 500
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", side_effect=[SimpleNamespace(json=lambda: page), SimpleNamespace(json=lambda: [])]) as request:
            self.assertEqual(len(supabase_store.load_article_consistency_overrides()), 500)
        self.assertEqual(request.call_count, 2)
        self.assertIn("&offset=500", request.call_args.args[1])
        self.assertNotIn(",raw,", request.call_args.args[1])
        self.assertIn("&raw->>_duplicate_of=is.null", request.call_args.args[1])

    def test_delayed_exact_headline_requires_unique_publisher_original(self):
        title = "인카금융서비스, 3분기 누적 매출 9878억원…역대 최대 실적"
        original = {**ORIGINAL, "title": title}
        portal = {**PORTAL, "title": title, "pub_date": "2026-11-29T15:18:39Z"}
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([portal, original])), 1)
        for extra in ({**original, "link": original["link"] + "2"},):
            self.assertEqual(len(article_aliases.collapse_portal_article_aliases([portal, original, extra])), 3)
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([original, {**portal, "source": "보험매일"}])), 2)
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=SimpleNamespace(json=lambda: [original])) as request:
            self.assertEqual(supabase_store.resolve_stored_article_aliases([portal])[0]["link"], original["link"])
        self.assertIn("pub_date.gte.2026-11-29T12:18:00", request.call_args.args[1])
        self.assertIn("&raw->>_duplicate_of=is.null", request.call_args.args[1])

    def test_full_publisher_headline_needs_two_matching_metadata_signals(self):
        title = FULL_TITLE
        document = f'<meta property="og:title" content="{title}"><h1>{title}</h1>'
        self.assertEqual(article_aliases.verified_full_headline(ORIGINAL, document, ORIGINAL["link"]), title)
        self.assertEqual(article_aliases.verified_full_headline(ORIGINAL, document.split("<h1>")[0], ORIGINAL["link"]), "")
        self.assertEqual(article_aliases.verified_full_headline(ORIGINAL, document, PORTAL["link"]), "")
        self.assertEqual(article_aliases.verified_full_headline(ORIGINAL, document, "https://www.insjournal.co.kr/article"), "")

    def test_incomplete_lookup_never_guesses_a_canonical_article(self):
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=SimpleNamespace(json=lambda: [ORIGINAL] * 400)):
            self.assertEqual(supabase_store.resolve_stored_article_aliases([PORTAL]), [PORTAL])

    def test_commission_story_rounding_across_a_minute_boundary(self):
        original = {**ORIGINAL, "source": "뉴스투데이", "report_date": "2026-11-25", "title": "[GA 수수료 대전환②] 상장 GA 실적 최대치…내년 하반기 이연 수당 부담...", "pub_date": "2026-11-24T21:42:00Z", "link": "https://www.news2day.co.kr/article/20261124500202"}
        full = "[GA 수수료 대전환②] 상장 GA 실적 최대치…내년 하반기 이연 수당 부담 본격화"
        portal = {**PORTAL, "source": "뉴스투데이", "report_date": "2026-11-25", "title": full + " - 뉴스투데이", "pub_date": "2026-11-24T21:41:41Z"}
        rows = article_aliases.collapse_portal_article_aliases([original, portal])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["link"], original["link"])
        self.assertEqual(rows[0]["title"], full)
        self.assertEqual(len(news_collector.deduplicate([original, portal])), 1)
        for stamp in ("2026-11-24T21:41:00Z", "2026-11-24T21:43:00Z"):
            self.assertEqual(len(article_aliases.collapse_portal_article_aliases([original, {**portal, "pub_date": stamp}])), 2)
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([original, {**portal, "title": portal["title"].replace("②", "①")}])), 2)
        response = SimpleNamespace(json=lambda: [original])
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=response) as request:
            saved = supabase_store.resolve_stored_article_aliases([portal])
        self.assertEqual(saved[0]["link"], original["link"])
        self.assertEqual(saved[0]["article_hash"], original["article_hash"])
        self.assertIn("pub_date.gte.2026-11-24T18:41:00", request.call_args.args[1])
        self.assertIn("pub_date.lt.2026-11-25T00:42:00", request.call_args.args[1])

    def test_actual_29_character_case_prefers_original_and_full_headline(self):
        before = copy.deepcopy([PORTAL, ORIGINAL])
        rows = article_aliases.collapse_portal_article_aliases(before)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], FULL_TITLE)
        self.assertEqual(rows[0]["link"], ORIGINAL["link"])
        self.assertEqual(rows[0]["articleAliases"], [{"articleHash": "portal", "link": PORTAL["link"]}])
        self.assertEqual(before, [PORTAL, ORIGINAL])
        self.assertEqual(article_aliases.collapse_portal_article_aliases(rows), rows)

    def test_batch_merge_preserves_older_portal_link_aliases(self):
        legacy = {"articleHash": "legacy-portal", "link": PORTAL["link"] + "-legacy"}
        rows = article_aliases.collapse_portal_article_aliases([{**ORIGINAL, "raw": {"articleAliases": [legacy]}}, {**PORTAL, "raw": {"_article_aliases": [legacy]}}])
        self.assertEqual(rows[0]["articleAliases"], [legacy, {"articleHash": "portal", "link": PORTAL["link"]}])

    def test_publisher_minute_and_date_are_required_for_truncated_matches(self):
        for change in [{"source": "보험매일"}, {"pub_date": "2026-11-29T15:01:00Z"}, {"pub_date": "2026-11-28T15:00:00Z"}, {"pub_date": "2026-11-30 00:00:00"}, {"pub_date": ""}]:
            with self.subTest(change=change):
                self.assertEqual(len(article_aliases.collapse_portal_article_aliases([ORIGINAL, {**PORTAL, **change}])), 2)

    def test_ambiguous_followups_and_different_publisher_article_ids_stay_separate(self):
        for extra in [{**PORTAL, "link": PORTAL["link"] + "2", "title": FULL_TITLE + " 후속 조치"}, {**ORIGINAL, "link": ORIGINAL["link"] + "2"}]:
            self.assertEqual(len(article_aliases.collapse_portal_article_aliases([ORIGINAL, PORTAL, extra])), 3)

    def test_short_truncated_prefix_is_not_sufficient(self):
        short = "가" * 23
        rows = [{**ORIGINAL, "title": short + "..."}, {**PORTAL, "title": short + " 새로운 기사 전체 제목"}]
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases(rows)), 2)

    def test_full_identical_titles_at_known_different_times_remain_distinct(self):
        rows = [{**ORIGINAL, "title": FULL_TITLE}, {**PORTAL, "pub_date": "2026-11-29T16:00:00Z"}]
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases(rows)), 2)

    def test_collector_uses_alias_identity_before_legacy_title_deduplication(self):
        rows = news_collector.deduplicate([PORTAL, ORIGINAL])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["link"], ORIGINAL["link"])

    def test_collector_preserves_series_and_distinct_publisher_originals(self):
        followup = {**PORTAL, "title": PORTAL["title"].replace("①", "②"), "link": PORTAL["link"] + "2"}
        self.assertEqual(len(news_collector.deduplicate([ORIGINAL, PORTAL, followup])), 3)
        another = {**ORIGINAL, "link": ORIGINAL["link"] + "2"}
        self.assertEqual(len(news_collector.deduplicate([ORIGINAL, another])), 2)

    def test_regenerated_portal_urls_with_identical_full_headlines_collapse(self):
        self.assertEqual(len(news_collector.deduplicate([PORTAL, {**PORTAL, "link": PORTAL["link"] + "2"}])), 1)
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([PORTAL, {**PORTAL, "link": PORTAL["link"] + "2"}])), 1)
        self.assertEqual(len(article_aliases.collapse_portal_article_aliases([PORTAL, {**PORTAL, "pub_date": "2026-11-29T15:01:00Z", "link": PORTAL["link"] + "2"}])), 2)

    def test_image_cannot_replace_a_valid_portal_article(self):
        image = {**ORIGINAL, "link": "https://www.fntimes.com/photo.jpg"}
        rows = news_collector.deduplicate([PORTAL, image])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["link"], PORTAL["link"])

    def test_later_portal_collection_reuses_stored_publisher_identity(self):
        response = SimpleNamespace(json=lambda: [ORIGINAL])
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=response) as request:
            rows = supabase_store.resolve_stored_article_aliases([PORTAL])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["article_hash"], ORIGINAL["article_hash"])
        self.assertEqual(rows[0]["link"], ORIGINAL["link"])
        self.assertEqual(rows[0]["title"], FULL_TITLE)
        self.assertEqual(rows[0]["articleAliases"][0]["link"], PORTAL["link"])
        self.assertEqual(request.call_count, 1)
        self.assertIn("&limit=400", request.call_args.args[1])
        self.assertIn("pub_date.gte.", request.call_args.args[1])
        self.assertIn("&report_date=gte.2026-11-29", request.call_args.args[1])

    def test_alias_lookup_failure_preserves_articles_and_classification(self):
        original = {**PORTAL, "category": "own", "tone": "negative", "classification_ruleset_version": "verified-rules"}
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", side_effect=RuntimeError("offline")):
            self.assertEqual(supabase_store.resolve_stored_article_aliases([original]), [original])

    def test_later_portal_variants_preserve_stored_aliases_and_first_discovery(self):
        legacy = {"articleHash": "legacy-portal", "link": PORTAL["link"] + "-legacy"}
        stored = {**ORIGINAL, "stored_aliases": [legacy], "discovered_at": "2026-11-29T15:00:57Z"}
        incoming = {**PORTAL, "discovered_at": "2026-11-30T00:30:00Z"}
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=SimpleNamespace(json=lambda: [stored])) as request:
            rows = supabase_store.resolve_stored_article_aliases([incoming])
        self.assertEqual(rows[0]["articleAliases"], [legacy, {"articleHash": "portal", "link": PORTAL["link"]}])
        self.assertEqual(rows[0]["discovered_at"], stored["discovered_at"])
        self.assertIn("stored_aliases:raw->articleAliases", request.call_args.args[1])

    def test_save_path_reuses_canonical_hash_without_deleting_historical_records(self):
        row = {**PORTAL, "category": "own", "tone": "negative", "raw": {"proof": "retained"}}
        response = SimpleNamespace(json=lambda: [ORIGINAL])
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=response) as request:
            supabase_store.save_news_article_rows([row])
        self.assertEqual([call.args[0] for call in request.call_args_list], ["GET", "POST"])
        saved = json.loads(request.call_args.kwargs["data"])[0]
        self.assertEqual(saved["article_hash"], "original")
        self.assertEqual(saved["raw"]["proof"], "retained")
        self.assertEqual(saved["tone"], "negative")
        self.assertEqual(saved["raw"]["_canonical_article_hash"], "original")
        self.assertNotIn("articleAliases", saved)
        self.assertNotIn("_portal_link", saved)

    def test_short_rss_copy_cannot_replace_current_original_classification(self):
        original = {**ORIGINAL, "category": "own", "tone": "positive", "alert_eligible": False,
                    "classification_ruleset_version": analyzer.classification_ruleset_version(),
                    "stored_context": {"category": "own", "tone": "positive", "alert_eligible": False}}
        incoming = {**PORTAL, "category": "own", "tone": "caution", "raw": {}}
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=SimpleNamespace(json=lambda: [original])):
            result = supabase_store.resolve_stored_article_aliases([incoming])[0]
        self.assertEqual(result["tone"], "positive")
        self.assertFalse(result["alert_eligible"])
        self.assertEqual(result["raw"]["_ai_context"]["tone"], "positive")

    def test_scheduled_report_reader_counts_portal_copy_only_once(self):
        response = SimpleNamespace(json=lambda: [PORTAL, ORIGINAL])
        with patch.object(supabase_store, "is_enabled", return_value=True), patch.object(supabase_store, "request", return_value=response):
            rows = supabase_store.load_articles_for_report_slot("2026-11-30", "08")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["link"], ORIGINAL["link"])

    def test_static_report_regeneration_uses_one_original_article(self):
        payload = {"date": "2026-11-30", "timestamp": "2026-11-30T08:06:00+09:00",
                   "window": {"slot": "08"}, "articles": [PORTAL, ORIGINAL], "metrics": {}}
        with patch.object(publish_report.archiver, "load_day", return_value=None), patch.object(publish_report.ai_briefing, "build_html_report", return_value="verified-html") as render:
            _, stable_name, html = publish_report.render_archive_report(payload)
        self.assertEqual(stable_name, "daily/2026-11-30-08.html")
        self.assertEqual(html, "verified-html")
        self.assertEqual(len(render.call_args.args[1]), 1)
        self.assertEqual(render.call_args.args[1][0]["link"], ORIGINAL["link"])


class RepostLabelTests(unittest.TestCase):
    HISTORY = [
        {"title": "인카금융서비스, 설계사 교육체계 정비…사내강사 25명 선발", "source": "뉴시스", "link": "https://www.newsis.com/view/1", "pub_date": "2026-12-23T01:04:24+00:00"},
        {"title": "국감 뭇매 맞은 인카금융서비스…심두섭 신임 대표 친인척 회사, 자본금 1000만원인데", "source": "뉴스필드",
         "link": "https://newsfield.net/1", "pub_date": "2026-12-02T04:22:00+00:00"},
    ]

    def label(self, title, source, stamp, category="own", load=None):
        row = {"title": title, "source": source, "pub_date": stamp, "_category": category}
        article_aliases.mark_reposts([row], now=datetime(2026, 12, 29, 9, tzinfo=timezone.utc),
                                     load=load or (lambda since: self.HISTORY))
        found = row.get("_repost_of")
        return found and [(item["source"], item["date"], item["link"]) for item in found]

    def test_another_outlet_days_later_is_labeled_with_the_first_story(self):
        title = self.HISTORY[0]["title"]
        self.assertEqual(self.label(title + " - 뉴스통", "뉴스통", "2026-12-29T00:08:12+00:00"), [("뉴시스", "12.23", "https://www.newsis.com/view/1")])
        self.assertEqual(self.label("국감 뭇매 맞은 인카금융서비스…심두섭 신임 대표 친인척 - 브런치", "브런치",
                                    "2026-12-26T20:06:00+00:00"), [("뉴스필드", "12.02", "https://newsfield.net/1")])

    def test_same_day_same_outlet_new_or_industry_story_has_no_label(self):
        title = self.HISTORY[0]["title"]
        self.assertIsNone(self.label(title, "데일리안", "2026-12-23T08:00:00+00:00"))
        self.assertIsNone(self.label(title, "뉴시스", "2026-12-29T00:00:00+00:00"))
        self.assertIsNone(self.label("인카금융서비스, 인제지점 이웃돕기 성금 기탁", "강원도민일보", "2026-12-29T07:48:39+00:00"))
        self.assertIsNone(self.label(title, "뉴스통", "2026-12-29T00:08:12+00:00", category="industry"))

    def test_unavailable_history_keeps_the_story_without_a_label(self):
        def broken(since):
            raise TimeoutError
        self.assertIsNone(self.label(self.HISTORY[0]["title"], "뉴스통", "2026-12-29T00:08:12+00:00", load=broken))
