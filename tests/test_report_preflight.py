"""Regression tests for late publisher links in daily editions."""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import archiver
from article_quality import is_feed_post, is_non_article_result
from article_aliases import collapse_portal_article_aliases
import news_collector
import report_preflight as check


class PublisherCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(archiver, "ARCHIVE_DIR", Path(self.tmp.name)))
        self.enterContext(patch.dict(os.environ, {"VERIFY_DAILY_ORIGINALS": "0"}))
        end = datetime(2026, 12, 21, 13, tzinfo=archiver.KST)
        self.window = dict(start=end - timedelta(hours=5), end=end, slot="13")
        self.article = dict(title="보험대리점협회, 사람 살리는 금융 동참", source="핀포인트뉴스",
                            link="https://www.pinpointnews.co.kr/news/articleView.html?idxno=513795",
                            pub_date="2026-12-21T12:00:00+09:00")
        self.amp = {**self.article, "link": "http://m.pinpointnews.co.kr/news/articleViewAmp.html?idxno=513795&utm_source=google"}

    def test_ids_are_publisher_scoped(self):
        for a, b in [(self.article, self.amp),
                     ({"link": "https://newstong.co.kr/mobile/NewsView.aspx?seq=14836984&allSeq=1"},
                      {"link": "https://www.newstong.co.kr/mobile/NewsView.aspx?seq=14836984"}),
                     ({"link": "https://www.mt.co.kr/finance/2026/12/17/2026121716025911337"},
                      {"link": "https://www.mt.co.kr/finance/2026/12/18/2026121716025911337"})]:
            self.assertEqual(len(collapse_portal_article_aliases([a, b])), 1)
        for link in (self.amp["link"].replace("pinpointnews", "insjournal"), self.article["link"] + "1"):
            self.assertEqual(len(collapse_portal_article_aliases([self.article, {"link": link}])), 2)

    def test_already_published_but_not_this_run_or_unranked_observations(self):
        for slot in ("13", "18"):
            archiver.archive_path(self.window["end"].date(), slot).write_text(json.dumps({"articles": [self.article]}))
        old = archiver.archive_path(self.window["end"].date() - timedelta(days=13), "08")
        old.write_text(json.dumps({"articles": [], "collection_keys": list(archiver.collection_keys(self.article))}))
        self.assertEqual(check.check_daily_edition([self.amp], self.window), [self.amp])
        old.write_text(json.dumps({"articles": [self.article]}))
        self.assertEqual(check.check_daily_edition([self.amp], self.window), [])
        self.assertEqual(check.check_daily_edition([self.amp], {**self.window, "slot": "live"}), [self.amp])

    def test_original_date_beats_portal_and_modified_time(self):
        self.enterContext(patch.dict(os.environ, {"VERIFY_DAILY_ORIGINALS": "1"}))
        page = f"<h1>{self.article['title']}</h1>수정 2026.12.21 12:10 <span>승인</span> 2005.05.12 00:00"
        portal = {**self.article, "link": "https://news.google.com/rss/articles/abc"}
        with patch("tools.resolve_news_original.resolve_google_original", return_value=self.article["link"]), \
             patch("tools.sync_media_registry.fetch_document", return_value=(page, self.article["link"])):
            self.assertEqual(check.check_daily_edition([portal], self.window), [])
        old = {**portal, "source_published_at": "2005-05-12T00:00:00+09:00"}
        self.assertEqual(news_collector.apply_collection_window_filter([old], self.window), [])

    def test_original_link_rechecked_after_redirect(self):
        self.enterContext(patch.dict(os.environ, {"VERIFY_DAILY_ORIGINALS": "1"}))
        with patch("tools.sync_media_registry.fetch_document", return_value=("", "https://example.com/logo.png")):
            self.assertEqual(check.check_daily_edition([self.article], self.window), [])
        with patch("tools.sync_media_registry.fetch_document", side_effect=ValueError("media_asset")):
            self.assertEqual(check.check_daily_edition([self.article], self.window), [])
        with patch("tools.sync_media_registry.fetch_document", side_effect=TimeoutError):
            self.assertEqual(check.check_daily_edition([self.article], self.window), [self.article])

    def test_feed_destination_not_rss_channel_or_regular_article(self):
        feed = "https://www.kukinews.com/feed/kuk202612110157"
        google = "https://news.google.com/rss/articles/story"
        normal = "https://www.kukinews.com/article/view/kuk202611100178?from=/feed/"
        article = {**self.article, "source": "쿠키뉴스", "link": google, "source_url": feed}
        for url in (feed, feed.replace("/feed/", "/%66eed/"), "https://example.org/feeds/87?ref=rss"):
            self.assertTrue(is_non_article_result({**article, "link": url}))
            self.assertTrue(is_feed_post({**article, "raw": {"_original_url": url}}))
            self.assertTrue(is_feed_post({**article, "original_url": url}))
        for url in (google, normal, "https://example.org/news/feed-back", "https://example.org/articles/feed/1"):
            self.assertFalse(is_feed_post({**article, "link": url, "title": "쿠키뉴스, 피드형 뉴스 출시"}))
        post = {**article, "title": "보험업계의 절판 마케팅은 어제오늘 일이 아니죠. 보장이 줄어든다는 안내를 접하면 소비자들은 마음부터 조급해진다고 합니다. 꼭 필요한 보험인지 확인하려면 먼저 무엇을 생각할까요?"}
        self.assertTrue(is_feed_post(post))
        self.assertFalse(is_feed_post({**post, "_original_url": normal}))
        self.assertFalse(is_feed_post({**post, "source": "다른 매체", "source_url": ""}))
        self.assertEqual(news_collector.deduplicate([post, article]), [article])
        self.assertEqual(check.check_daily_edition([post, article], self.window), [article])

    def test_google_feed_rejected_even_if_site_denies_body(self):
        self.enterContext(patch.dict(os.environ, {"VERIFY_DAILY_ORIGINALS": "1"}))
        feed = "https://www.kukinews.com/feed/kuk202612110157"
        google = {**self.article, "link": "https://news.google.com/rss/articles/story", "source":"쿠키뉴스"}
        with patch("tools.resolve_news_original.resolve_google_original", return_value=feed), \
                patch("tools.sync_media_registry.fetch_document") as fetch:
            self.assertEqual(check.check_daily_edition([google], self.window), [])
            fetch.assert_not_called()
        with patch("tools.sync_media_registry.fetch_document", return_value=("", feed)):
            self.assertEqual(check.check_daily_edition([self.article], self.window), [])
        with patch("tools.sync_media_registry.fetch_document", side_effect=ValueError("publisher_feed")):
            self.assertEqual(check.check_daily_edition([self.article], self.window), [])

    def test_feed_excluded_from_monitoring_and_alert_paths_without_deleting_history(self):
        import dashboard_builder
        import negative_watch
        import supabase_store
        post = {**self.article, "status": "excluded_feed", "link": "https://news.google.com/rss/articles/post",
                "_category": "own", "_tone": "negative", "alert_eligible": True}
        self.assertFalse(negative_watch.should_persist_watch_article(post))
        with patch.object(negative_watch, "notification_already_sent_for_article") as sent:
            self.assertEqual(negative_watch.filter_unsent_negative_articles([post], set()), [])
            sent.assert_not_called()
        with patch.object(supabase_store, "resolve_stored_article_aliases") as lookup:
            supabase_store.save_news_article_rows([post])
            lookup.assert_not_called()
        self.assertEqual(dashboard_builder._dashboard_rows([post]), [])
        self.assertTrue(archiver.is_excluded_article(post))

    def test_old_post_with_a_recent_update_is_not_a_new_edition_story(self):
        self.enterContext(patch.dict(os.environ, {"VERIFY_DAILY_ORIGINALS": "1"}))
        article = {**self.article, "title": "해외부동산 펀드 손실, 불완전판매시 금융사 책임인정",
                   "link": "https://www.lawtalk.co.kr/posts/193581", "source": "로톡"}
        page = (f'<meta property="og:title" content="{article["title"]} | 로톡">'
                '<meta property="article:modified_time" content="2026-12-21T01:12:00Z">'
                '<meta property="article:published_time" content="2026-10-07T07:55:51.722Z">')
        with patch("tools.sync_media_registry.fetch_document", return_value=(page, article["link"])):
            self.assertEqual(check.check_daily_edition([article], self.window), [])

    def test_rewritten_google_headline_uses_proven_publisher_id_not_page_date(self):
        link = "https://www.insjournal.co.kr/news/articleView.html?idxno=34510"
        feed = {**self.article, "title": "교통안전 시민감시단 출범", "source": "보험저널",
                "link": "https://news.google.com/rss/articles/abc"}
        original = {**feed, "link": link, "title": "신호위반 신고 포상금 도입"}
        with patch("tools.sync_media_registry.fetch_document", return_value=("<h1>변경</h1>입력 2005.05.12 00:00", link)):
            copy = check.inspect_original(feed, link, float("inf"))
        self.assertNotIn("_original_pub_date", copy)
        self.assertEqual(collapse_portal_article_aliases([copy, original])[0]["link"], link)
        self.assertEqual(len(collapse_portal_article_aliases([copy, original])), 1)

    def test_archived_db_tone_survives_render_without_the_original_body(self):
        import publish_report
        a = {**self.article, "_category": "own", "_tone": "negative", "negative_target": "own"}
        p = {"date": "2026-12-21", "timestamp": self.window["end"].isoformat(),
             "classification_basis": "stored", "window": {"slot": "13"}, "articles": [a]}
        with patch("classification_normalizer.normalize_articles", side_effect=AssertionError("rescored")), \
                patch("publish_report.ai_briefing.build_html_report", return_value="") as render:
            publish_report.render_archive_report(p)
            self.assertTrue(render.call_args.kwargs["preserve_classification"])
            self.assertEqual(render.call_args.args[2]["own_negative"], 1)

    def test_unrelated_page_date_not_accepted_and_late_article_retained(self):
        self.enterContext(patch.dict(os.environ, {"VERIFY_DAILY_ORIGINALS": "1"}))
        with patch("tools.sync_media_registry.fetch_document", return_value=("<h1>오류</h1>입력 2005.05.12 00:00", self.article["link"])):
            self.assertEqual(check.check_daily_edition([self.article], self.window), [self.article])
        with patch("tools.sync_media_registry.fetch_document", return_value=(f"<h1>{self.article['title']}</h1>입력 2026.12.21 07:59", self.article["link"])):
            self.assertEqual(check.check_daily_edition([self.article], self.window)[0]["_late_publication"], "12.21 07:59")
