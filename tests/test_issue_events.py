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


if __name__ == "__main__":
    unittest.main()
