"""Same-event judgement and report grouping. Fixture pairs are shared with the frontend model."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import ai_briefing
import issue_events

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/issue_event_pairs.json").read_text(encoding="utf-8"))


def article(title: str, date: str | None = None, **extra) -> dict:
    return {"title": title, "date": date or FIXTURE["default_date"], "source": "보험저널", **extra}


def same(a: dict, b: dict) -> bool:
    return issue_events.same_event(issue_events.evidence(a), issue_events.evidence(b))


class SameEventTests(unittest.TestCase):
    def test_shared_fixture_pairs_match_the_frontend_model(self):
        for a, b in FIXTURE["together"]:
            with self.subTest(together=a):
                self.assertTrue(same(article(a), article(b)))
                self.assertTrue(same(article(b), article(a)))
        for a, b in FIXTURE["distinct"]:
            with self.subTest(distinct=a):
                self.assertFalse(same(article(a), article(b)))
                self.assertFalse(same(article(b), article(a)))
        for (a, da), (b, db) in FIXTURE["distinct_dated"]:
            self.assertFalse(same(article(a, da), article(b, db)))

    def test_summaries_cannot_supply_missing_headline_evidence(self):
        reputation = article("독립 보험대리점 브랜드평판 11월…1위 인카금융서비스")
        sanction = article("인카금융서비스 발 GA 제재 전운…정상영업 설계사 피해 최소화 한목소리",
                           summary=reputation["title"], description=reputation["title"], keyword="브랜드평판")
        self.assertFalse(same(sanction, reputation))

    def test_groups_keep_the_first_member_as_representative(self):
        titles = ["인카금융서비스, 7년째 성동구 취약계층 지원…성금 1000만원 전달",
                  "보험 판매수수료 분급제 임박… GA업계는 반발",
                  "인카금융서비스, ‘희망온돌 따뜻한 겨울나기’ 성금 1000만원 전달",
                  "인카금융서비스, 7년째 성동구와 따뜻한 겨울 동행"]
        groups = issue_events.group_same_events([article(title) for title in titles])
        self.assertEqual([[row["title"] for row in group] for group in groups],
                         [[titles[0], titles[2], titles[3]], [titles[1]]])


class EditionGroupingTests(unittest.TestCase):
    """The 2026-12-14 18:00 edition listed one donation release from six outlets as six priority stories."""

    def rows(self):
        own = ["인카금융서비스, 7년째 성동구 취약계층 지원…성금 1000만원 전달",
               "인카금융서비스, ‘희망온돌 따뜻한 겨울나기’ 성금 1000만원 전달",
               "인카금융서비스, 7년째 성동구와 따뜻한 겨울 동행",
               "인카금융서비스, 7년째 지역사회 상생…임직원과 회사가 함께 만드는 나눔",
               "인카금융서비스, 성동구에 1000만원 기탁…취약계층 겨울나기 지원",
               "인카금융, 18년째 나눔 행보···이번 겨울엔 성금 1000만원"]
        others = ["보험설계사 5만6000명 국회 청원…수수료 분급제에 생계 불안 호소",
                  "수수료 줄고 보험료 인상 압박까지…내년 GA업계 '삼중고'",
                  "KDB생명, 내년 설계사 수수료 분급제 앞두고 영업체계 개편"]
        rows = []
        for index, title in enumerate(own):
            rows.append(article(title, source=f"언론{index}", link=f"https://own{index}.example.test/a",
                                _category="own", _tone="positive", category="own", tone="positive",
                                _score=30 - index, _cluster_size=6 if index == 0 else 1))
        for index, title in enumerate(others):
            rows.append(article(title, source=f"업계{index}", link=f"https://ind{index}.example.test/a",
                                _category="regulation", _tone="caution", category="regulation", tone="caution",
                                _score=10 - index))
        return rows

    def test_one_release_takes_one_slot_and_lists_the_other_outlets(self):
        featured, further = ai_briefing.edition_stories(self.rows(), {})
        stories = featured + further
        own = [story for story in stories if ai_briefing.edition_own(story)]
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0]["title"], "인카금융서비스, 7년째 성동구 취약계층 지원…성금 1000만원 전달")
        self.assertEqual(len(own[0]["_same_story"]), 5)
        view = ai_briefing.edition_story_view(own[0])
        # The count matches what is listed: the representative and its five other outlets.
        self.assertEqual(view["related"], 6)
        self.assertEqual(len(view["same_story"]), 5)
        self.assertEqual(len(featured), 4)
        self.assertEqual(len({story["link"] for story in featured}), 4)

    def test_grouping_does_not_change_the_input_rows(self):
        rows = self.rows()
        ai_briefing.edition_stories(rows, {})
        self.assertFalse(any("_same_story" in row for row in rows))

    def test_report_lists_other_outlets_under_the_representative_only_in_the_report(self):
        template = (ROOT / "templates/email.html").read_text(encoding="utf-8")
        self.assertIn('<div class="bundle report-only"', template)
        self.assertIn('<ul class="same-story"', template)
        # The Telegram card selects rows with data-story; nested outlets must never become a card row.
        nested = template.split('<div class="bundle report-only"', 1)[1].split("</div>", 1)[0]
        self.assertNotIn("data-story", nested)
        self.assertIsNone(re.search(r"data-cover", nested))


class ReportReleaseGroupTests(unittest.TestCase):
    """2026-12-23 18시: 같은 사내강사 보도자료 8건이 당사 보도를 채웠다."""

    LEAD = "제5기 사내강사 공개 선발에 나섰다. 25명 안팎을 선발할 이번 모집에는 현직 설계사와 관리자 등 정원의 4배가 넘는 지원자가 몰렸다."

    def row(self, number, title, lead="", tone="positive", category="own"):
        return {"title": title, "source": f"매체{number}", "link": f"https://e{number}.invalid/a", "description": lead,
                "pub_date": "2026-12-23T09:00:00+09:00", "category": category, "tone": tone,
                "_category": category, "_tone": tone}

    def groups(self, *rows):
        return [[item["source"] for item in group] for group in ai_briefing.group_report_stories(list(rows))]

    def test_rewritten_headlines_of_one_company_release_are_one_story(self):
        titles = ["인카금융서비스, 수수료 개편 앞두고 설계사 교육 강화…사내강사 공개 모집",
                  "인카금융서비스, 제5기 사내강사 공개 선발… 설계사 전문성 강화",
                  "인카금융서비스, 내부 인재로 GA 경쟁력 높인다…사내강사 육성",
                  "[카드] 인카금융서비스,내부 육성 강화로 영업환경 변화 대응",
                  "[기업경쟁력]인카금융서비스, 영업 경쟁력 ‘강화’…현장 노하우 표준화"]
        self.assertEqual(len(self.groups(*(self.row(i, title, self.LEAD) for i, title in enumerate(titles)))), 1)

    def test_a_company_risk_story_is_never_folded(self):
        good = self.row(1, "인카금융서비스, 제5기 사내강사 공개 선발", self.LEAD)
        for title, tone in (("인카금융서비스, 사내강사 수수료 환수 논란", "caution"),
                            ("인카금융서비스, 사내강사 선발 과정 의혹", "positive"),
                            ("인카금융서비스, 사내강사 제도 운영 현황", "negative")):
            self.assertEqual(len(self.groups(good, self.row(2, title, self.LEAD, tone))), 2, title)

    def test_different_company_news_and_series_stay_apart(self):
        self.assertEqual(len(self.groups(
            self.row(1, "인카금융서비스, 제5기 사내강사 공개 선발", self.LEAD),
            self.row(2, "인카금융서비스, 마이데이터 자산관리 서비스 확대", "아이지넷과 데이터 기반 자산관리 서비스를 함께 만든다."),
            self.row(3, "[11월 GA 생보사 실적 M/S] 교보생명…인카금융서비스 11.2% 선두", self.LEAD),
            self.row(4, "[11월 GA 생보사 실적 M/S] 신한라이프…인카금융서비스 11.2% 선두", self.LEAD))), 4)

    def test_an_industry_release_is_joined_by_its_exact_rate_and_subject(self):
        rows = [self.row(1, "2027년 실손의료보험 평균 9.2% 인상…2~4세대 9%대", category="industry", tone="caution"),
                self.row(2, "보험업계, 내년 실손보험료 9.2% 인상..가입자별 인상률 달라", category="industry", tone="caution"),
                self.row(3, "자동차보험 손해율 9.2% 상승", category="industry", tone="caution"),
                self.row(4, "실손보험료 7.8% 인상", category="industry", tone="caution")]
        self.assertEqual(self.groups(*rows), [["매체1", "매체2"], ["매체3"], ["매체4"]])

if __name__ == "__main__":
    unittest.main()
