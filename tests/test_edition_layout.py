"""Report rows: tone badges, labels, summary, topic folding and restored headlines."""

import os
import unittest

os.environ.setdefault("REPORT_RESTORE_HEADLINES", "false")

import ai_briefing  # noqa: E402


def article(title, category="regulation", tone="caution", link=None, **extra):
    return {"title": title, "link": link or f"https://www.example.co.kr/{abs(hash(title))}", "source": "보험매일",
            "_category": category, "category": category, "_tone": tone, "tone": tone,
            "pub_date": "Tue, 15 Dec 2026 03:00:00 GMT", **extra}


class EditionLayoutTests(unittest.TestCase):
    def test_caution_badge_needs_risk_in_a_non_company_headline(self):
        routine = article("KDB생명, 신계약 수익성 높인다…'채널·상품' 포트폴리오 손질")
        fraud = article("금감원, 보험사기 특별신고 155건 접수…포상금도 16억 쏜다")
        self.assertEqual(ai_briefing.edition_story_view(routine)["tone"], "")
        self.assertEqual(ai_briefing.edition_story_view(fraud)["tone"], "주의")

    def test_company_story_keeps_its_tone_and_labels_follow_the_counters(self):
        own = article("인카금융서비스, 설계사 교육 확대", category="own", tone="positive")
        self.assertEqual(ai_briefing.edition_story_view(own)["tone"], "긍정")
        self.assertEqual(ai_briefing.edition_story_view(article("보험 제도 개편", tone="neutral"))["category"], "정책")
        self.assertEqual(ai_briefing.edition_story_view(article("GA 소식", category="competitor"))["category"], "GA")

    def test_two_fraud_cases_fold_into_one_topic_but_a_company_story_never_does(self):
        rows = [article("금감원, 보험사기 특별신고 155건 접수"), article("치과 직원이 고발한 20억 보험사기"),
                article("인카금융서비스 보험사기 연루 설계사 해촉", category="own")]
        kept = ai_briefing._attach_same_topics(rows)
        self.assertEqual([row["title"] for row in kept], [rows[0]["title"], rows[2]["title"]])
        self.assertEqual([row["title"] for row in kept[0]["_same_topic"]], [rows[1]["title"]])

    def test_layout_orders_company_then_check_then_grouped_industry_and_counts_tones(self):
        stories = [ai_briefing.edition_story_view(row) for row in (
            article("GA 소식", category="competitor", tone="neutral"),
            article("금감원, 보험사기 특별신고 155건 접수"),
            article("보험 제도 개편", tone="neutral"),
            article("인카금융서비스, 설계사 교육 확대", category="own", tone="positive"))]
        metrics = {"by_category": {"own": 3, "regulation": 5, "industry": 4, "competitor": 2},
                   "own_by_tone": {"positive": 2, "neutral": 0, "caution": 1}, "own_negative": 0, "total_after_cluster": 14}
        layout = ai_briefing.edition_layout(stories, metrics, {"slot": "13", "edition_date": "2026-12-15",
                                                               "label": "당일 08:00~13:00"})
        self.assertEqual([story["title"] for story in layout["own"] + layout["check"] + layout["reference"] + layout["rest"]],
                         ["인카금융서비스, 설계사 교육 확대", "금감원, 보험사기 특별신고 155건 접수", "GA 소식", "보험 제도 개편"])
        self.assertEqual([story["no"] for story in layout["own"] + layout["check"] + layout["reference"] + layout["rest"]], [1, 2, 3, 4])
        # 확인 필요가 5건이 안 돼 중립 기사를 참고 기사로 함께 실으므로 네 건 모두 카드에 오른다.
        self.assertEqual([len(layout[key]) for key in ("own", "check", "reference", "rest")], [1, 1, 2, 0])
        self.assertEqual(layout["cover_count"], 4)
        self.assertEqual(dict((key, count) for key, _, count in layout["chips"]),
                         {"own": 3, "pos": 2, "neu": 0, "neg": 0, "chk": 2})
        self.assertEqual(layout["title"], "12월 15일 13시 브리핑")
        self.assertEqual(layout["sent"], "2026.12.15(화) 13:00")
        self.assertEqual(layout["window_short"], "08:00~13:00")
        self.assertEqual(layout["industry"], [("정책·감독", 0), ("보험업계", 0), ("GA업계", 0)])

    def test_archive_rebuild_never_fetches_publisher_pages(self):
        from datetime import datetime, timedelta
        from unittest.mock import patch
        row = article("[Q4 전망] 'CSM 10조 진입, 투자 울던' 현대해상…이석현·정경선 투...")
        os.environ["REPORT_RESTORE_HEADLINES"] = "true"
        try:
            with patch.object(ai_briefing, "restore_truncated_headlines", side_effect=lambda rows: rows) as restore:
                ai_briefing.build_html_report("", [row], {}, None, generated_at=datetime.now(ai_briefing.KST) - timedelta(days=3))
                self.assertFalse(restore.called)
                ai_briefing.build_html_report("", [row], {}, None, generated_at=datetime.now(ai_briefing.KST))
                self.assertTrue(restore.called)
        finally:
            os.environ["REPORT_RESTORE_HEADLINES"] = "false"

    def test_quiet_edition_lists_leading_neutral_stories_as_reference_not_as_needs_check(self):
        stories = [ai_briefing.edition_story_view(article(f"보험 제도 개편 {i}", tone="neutral")) for i in range(6)]
        layout = ai_briefing.edition_layout(stories, {}, {"slot": "08", "edition_date": "2026-12-15"})
        self.assertFalse(layout["rest_on_card"])
        self.assertEqual(layout["check"], [])
        self.assertEqual([story["title"] for story in layout["reference"]], [f"보험 제도 개편 {i}" for i in range(5)])
        self.assertEqual({story["tone"] for story in layout["reference"]}, {"중립"})
        self.assertEqual(layout["cover_count"], 5)
        self.assertEqual([story["cover"] for story in layout["rest"]], [False])

    def test_an_edition_without_company_news_says_so_and_counts_the_listed_stories(self):
        # 2026-12-26 13시: 당사 0건이라 긍정·중립·부정이 모두 0으로 나와 보고서가 덜 만들어진 것처럼 보였다.
        rows = [article("금감원, 보험사기 특별신고 155건 접수"), article("보험 제도 개편", tone="neutral"),
                article("GA 소식", category="competitor", tone="neutral")]
        html = ai_briefing.build_html_report("", rows, {}, None)
        self.assertIn("이 시간대에 나온 당사 보도가 없습니다.", html)
        self.assertIn("참고 기사<span>2건", html)
        self.assertIn("확인 필요 기사<span>1건", html)
        layout = ai_briefing.edition_layout([ai_briefing.edition_story_view(row) for row in rows], {}, {"slot": "13"})
        self.assertEqual(layout["chips"], [("own", "당사", 0), ("ind", "업계", 3), ("chk", "주의", 1)])
        own = article("인카금융서비스, 설계사 교육 확대", category="own", tone="positive")
        self.assertNotIn("당사 보도가 없습니다", ai_briefing.build_html_report("", [own, *rows], {}, None))

    def test_reposted_story_opens_the_earlier_one_without_counting_it(self):
        own = {**article("인카금융서비스, 설계사 교육체계 정비", category="own", tone="positive"),
               "_repost_of": [{"title": "먼저 나온 제목", "link": "https://www.newsis.com/view/1", "source": "뉴시스", "date": "12.23"}]}
        html = ai_briefing.build_html_report("", [own], {}, None)
        self.assertIn('<span class="repost">재게시</span>', html)
        self.assertIn('href="https://www.newsis.com/view/1"', html)
        self.assertIn("12.23 뉴시스", html)
        self.assertIn("당사 보도<span>1건", html)
        self.assertIn("관련 1건", html)

    def test_cut_headline_is_restored_only_from_the_publisher_page(self):
        row = article("[Q4 전망] 'CSM 10조 진입, 투자 울던' 현대해상…이석현·정경선 투...", link="https://www.fins.co.kr/news/articleView.html?idxno=1",
                      source="보험매일")
        full = "[Q4 전망] 'CSM 10조 진입, 투자 울던' 현대해상…이석현·정경선 투톱 체제 시험대"
        page = f'<html><head><title>{full}</title><meta property="og:title" content="{full}"></head></html>'
        os.environ["REPORT_RESTORE_HEADLINES"] = "true"
        try:
            restored = ai_briefing.restore_truncated_headlines([row], fetch=lambda url: (page, url))
            failed = ai_briefing.restore_truncated_headlines([row], fetch=lambda url: (_ for _ in ()).throw(OSError()))
        finally:
            os.environ["REPORT_RESTORE_HEADLINES"] = "false"
        self.assertEqual(restored[0]["title"], full)
        self.assertEqual(failed[0]["title"], row["title"])


class CheckMinimumTests(unittest.TestCase):
    def test_check_list_fills_to_five_with_other_caution_stories_and_card_shows_them(self):
        def story(title, tone="", caution="", own=False, category="정책"):
            return {"title": title, "tone": tone, "caution_tone": caution, "own": own, "category": category,
                    "link": "https://example.invalid/" + title, "source": "테스트"}
        stories = [story("당사 기사", "중립", own=True, category="당사"),
                   story("제재 기사", "주의", "주의"),
                   story("수수료 한도 강화", "", "주의"), story("감독 규정 개정", "", "주의"),
                   story("일반 기사 1"), story("시장 분석", "", "주의"), story("일반 기사 2"),
                   story("배당 규제", "", "주의"), story("결산 기사", "", "주의")]
        layout = ai_briefing.edition_layout(stories, {}, {"slot": "13", "edition_date": "2026-12-18"})
        self.assertEqual([s["title"] for s in layout["check"]],
                         ["제재 기사", "수수료 한도 강화", "감독 규정 개정", "시장 분석", "배당 규제"])
        self.assertTrue(all(s["tone"] == "주의" for s in layout["check"]))
        self.assertEqual(layout["cover_count"], 6)
        self.assertIn("결산 기사", [s["title"] for s in layout["rest"]])

    def test_check_list_uses_neutral_stories_when_caution_runs_out(self):
        def story(title, tone="", caution=""):
            return {"title": title, "tone": tone, "caution_tone": caution, "own": False, "category": "보험",
                    "link": "https://example.invalid/" + title, "source": "테스트"}
        stories = [story("제재 기사", "주의", "주의"), story("일반 1"), story("주의 기사", "", "주의"), story("일반 2"),
                   story("일반 3"), story("일반 4")]
        layout = ai_briefing.edition_layout(stories, {}, {"slot": "13", "edition_date": "2026-12-18"})
        self.assertEqual([(s["title"], s["tone"]) for s in layout["check"]], [("제재 기사", "주의"), ("주의 기사", "주의")])
        self.assertEqual([(s["title"], s["tone"]) for s in layout["reference"]],
                         [("일반 1", "중립"), ("일반 2", "중립"), ("일반 3", "중립")])
        self.assertEqual(layout["cover_count"], 5)
        self.assertEqual([s["title"] for s in layout["rest"]], ["일반 4"])

    def test_good_supervisory_evaluation_is_not_caution(self):
        import analyzer
        self.assertFalse(analyzer.should_mark_caution({"title": "DB생명, 금감원 소비자보호 평가 2회 연속 '양호'", "description": ""},
                                                      "regulation", 0, 3))
        self.assertTrue(analyzer.should_mark_caution({"title": "금감원 소비자보호 실태평가 결과 미흡 3곳", "description": ""},
                                                     "regulation", 0, 3))


if __name__ == "__main__":
    unittest.main()
