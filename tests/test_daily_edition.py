from copy import deepcopy
from html.parser import HTMLParser
import unittest
from unittest.mock import patch

import ai_briefing
import publish_report
import report_window


def row(key, title, category, tone="neutral", **fields):
    return {"link": f"https://paper.example/{key}", "title": title, "source": "보험저널",
            "_category": category, "_tone": tone, "_score": 10, **fields}


class CoverLinks(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.stories = []
        self.report = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and "data-story" in attrs:
            item = (int(attrs["data-story"]), attrs["href"])
            self.report.append(item)
            if attrs.get("data-cover") == "true":
                self.stories.append(item)


class DailyEditionTests(unittest.TestCase):
    def test_full_title_is_display_only_and_bound_to_the_original_url_and_prefix(self):
        prefix = "인카금융서비스 큐브사업단, 나눔헬스케어와 반려동물 건강검진"
        article = row("source", prefix + "...", "own", "positive")
        full = prefix + " 업무협약 체결"
        article["_verified_display_headline"] = {"link": article["link"], "title": full}
        self.assertEqual(ai_briefing.edition_story_view(article)["title"], full)
        self.assertEqual(article["title"], prefix + "...")
        article["_verified_display_headline"]["link"] += "different"
        self.assertEqual(ai_briefing.edition_story_view(article)["title"], article["title"])

    def test_all_four_positions_prioritize_company_including_direct_negative(self):
        policy = row("policy", "금감원, 보험대리점 판매수수료 점검", "regulation", "caution", _score=1000)
        own = [row("growth", "인카금융서비스 신계약 확대", "own", "positive"),
               row("distribution", "인카금융서비스 채널 운영 개편", "own"),
               row("it", "인카금융서비스 IT센터 이전", "own")]
        risk = row("loss", "인카금융서비스 손실 은폐 의혹", "own", "negative", negative_target="own")
        picked, further = ai_briefing.edition_stories([policy, *own, risk], {"issues": [{"refs": [1]}]})
        self.assertEqual([r["link"] for r in picked], [risk["link"], *(r["link"] for r in own)])
        self.assertEqual(further, [policy])

    def test_credits_lists_and_off_topic_dont_get_company_or_empty_slots(self):
        agency = row("agency", "인카금융서비스 큐브사업단 업무협약", "own", "positive")
        list_only = row("list", "11월 GA 생보 실적 비교", "industry",
                        own_mentioned=True, _ai_context={"own_role": "secondary"})
        off_topic = [row("forest", "산림조합 내부통제위원회 개최", "regulation", "caution"),
                     row("tv", "JTBC 예능 2주년", "industry", description="자료제공: 인카금융서비스", own_mentioned=True)]
        picked, further = ai_briefing.edition_stories([*off_topic, list_only, agency], {})
        self.assertEqual(picked, [agency, list_only])
        self.assertEqual(further, [])
        self.assertEqual(ai_briefing.edition_stories(off_topic, {}), ([], []))
        self.assertFalse(ai_briefing.edition_own_negative({**agency, "_tone": "negative", "negative_target": "competitor"}))

    def test_same_series_remains_reachable_but_does_not_pad_the_cover(self):
        name = "[11월 GA 생보사 실적 M/S] "
        a = row("a", name + "KDB생명 인카금융 1위", "own")
        b = row("b", name + "동양생명 채널별 실적", "industry")
        c = row("c", "보험대리점 계약 유지율 공시", "regulation")
        picked, further = ai_briefing.edition_stories([b, c, a, dict(c)], {})
        self.assertEqual(picked, [a, c])
        self.assertEqual(further, [b])

    def test_original_lead_can_justify_the_tenth_report_story_but_a_footer_cannot(self):
        articles = [row(str(i), f"보험대리점 채널별 실적 공시 {i}", "industry") for i in range(9)]
        policy = row("settlement", "교통사고 합의금, 달라진 기준은", "regulation",
                     description="금감원은 자동차보험 약관과 보험료 산정 기준 개편을 설명했다.")
        unrelated = row("footer", "지역 행사 성료", "industry", description="사진 제공: 자동차보험 협회",
                        _summary="자동차보험 약관 개편", keyword="보험료")
        html = ai_briefing.build_html_report("", [unrelated, policy, *articles], {}, None)
        parsed = CoverLinks(html)
        self.assertEqual(len(parsed.report), 10)
        # Industry stories are grouped by field, so the policy story leads its 정책·감독 group.
        self.assertIn(policy["link"], [link for _, link in parsed.report])
        self.assertNotIn(unrelated["link"], html)
        self.assertEqual(parsed.stories, parsed.report[:5])

    def test_archive_identity_aliases_and_reviewed_order_are_in_the_actual_cover(self):
        own = row("original", "인카금융서비스, 신계약 확대 실적 발표", "own", pub_date="2026-12-11T10:25:00+09:00")
        alias = {**own, "link": "https://news.google.com/rss/articles/same", "pub_date": "2026-12-11T10:26:00+09:00"}
        external = row("reviewed", "보험대리점 소비자 피해 의혹 조사", "industry", pub_date=own["pub_date"])
        payload = {"date": "2026-12-11", "window": {"slot": "13", "label": "당일 08:00~13:00"},
                   "timestamp": "2026-12-11T13:54:02+09:00", "articles": [own, alias, external], "metrics": {}}
        index = {external["link"]: {**external, "category": "own", "tone": "negative", "own_mentioned": True,
                                    "negative_target": "own", "article_hash": "reviewed", "classification_evidence": "인카금융서비스 제재"}}
        original = deepcopy(payload)
        with patch.object(publish_report.archiver, "load_day", return_value=None):
            _, _, html = publish_report.render_archive_report(payload, index)
        self.assertEqual(CoverLinks(html).stories, [(1, external["link"]), (2, own["link"])])
        self.assertIn(report_window.edition_marker(payload), html)
        self.assertIn('data-edition="2026-12-11-13"', html)
        self.assertIn("일일 언론 브리핑 | INCAR NEWS</title>", html)
        self.assertIn('<i class="mark" aria-hidden="true"></i>', html)
        self.assertNotIn("RADAR", html)
        self.assertIn('class="chip neg on"', html)
        self.assertEqual(payload, original)

    def test_single_and_empty_editions_have_no_placeholder_rows(self):
        item = row("one", "인카금융서비스 지점 개설", "own")
        for articles in ([], [item]):
            with self.subTest(articles=articles):
                html = ai_briefing.build_html_report("", articles, {}, None)
                self.assertEqual(len(CoverLinks(html).stories), len(articles))
                self.assertNotIn(">함께 볼 기사<", html)
                self.assertNotIn('data-story="2"', html)

    def test_full_report_keeps_up_to_twelve_visible_while_cover_only_uses_the_prefix(self):
        for n in (0, 1, 3, 4, 8, 10, 11, 12, 15):
            with self.subTest(count=n):
                articles = [row(str(i), f"보험대리점 개편 제{i}차 공시", "regulation") for i in range(n)]
                html = ai_briefing.build_html_report("", articles, {}, None)
                parsed = CoverLinks(html)
                self.assertEqual(len(parsed.report), min(n, 12))
                self.assertEqual(parsed.stories, parsed.report[:5])
                self.assertNotIn("<details", html)
                self.assertEqual(html.count("data-kpi="), 3)  # 당사 기사가 없는 회차: 당사·업계·주의
                for heading in ("일일 언론 브리핑", "분야별 기사량", "확인 필요 기사"):
                    self.assertIn(heading, html)
                for retired in ("언론사 보도량", 'class="summary"', "조간", "오전판", "마감판"):
                    self.assertNotIn(retired, html)
