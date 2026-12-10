"""Offline checks only. The examples are fictional; no ingestion or delivery."""
from collections import Counter
import unittest

import analyzer
import deterministic_risk as risk
from tools import audit_synthetic_contexts as audit
from tools import first_pass_news as first


class FirstPassNewsTests(unittest.TestCase):
    def test_fixed_unseen_waves_have_no_repeated_article_or_label_split(self):
        seen = {audit.article(c)["article_hash"] for c in audit.load_cases()}
        ids = set()
        for name, cases in first.waves().items():
            self.assertEqual(len(cases), 100)
            self.assertEqual(sorted(Counter(c["family"] for c in cases).values()), [10] * 10)
            for a, b in zip(cases[::2], cases[1::2]):
                self.assertEqual((a["id"][-1], b["id"][-1]), ("a", "b"))
                self.assertEqual(a["id"][:-1], b["id"][:-1])
                self.assertEqual((a["contrast"], a["family"]), (b["contrast"], b["family"]))
                self.assertNotEqual(audit.format_label(a), audit.format_label(b))
            for case in cases:
                self.assertEqual(case["split"], name)
                self.assertNotIn(case["id"], ids)
                ids.add(case["id"])
                digest = audit.article(case)["article_hash"]
                self.assertNotIn(digest, seen)
                seen.add(digest)
                if case["alert_eligible"]:
                    self.assertEqual((case["category"], case["tone"], case["own_mentioned"]),
                                     ("own", "negative", True))

    def test_perfect_score_cannot_mask_alert_or_pipeline_errors(self):
        score = dict(articles=100, correct=100, alerts_missed=0, alerts_spurious=0,
                     routing_differences=0, pipeline_differences=0)
        self.assertTrue(first.qualifies(score))
        self.assertFalse(first.qualifies(dict(score, correct=99)))
        self.assertFalse(first.qualifies(dict(score, articles=200, correct=199), 200))
        self.assertTrue(first.qualifies(dict(score, articles=200, correct=200), 200))
        self.assertFalse(first.qualifies(dict(score, articles=99)))
        for key in ("alerts_missed", "alerts_spurious", "routing_differences", "pipeline_differences"):
            self.assertFalse(first.qualifies({**score, key: 1}))

    def test_every_context_preserves_body_and_footer_boundary(self):
        for cases in first.waves().values():
            for case in cases:
                with self.subTest(case=case["id"]):
                    linked, event = audit.alert_challenges(case, event_first=True)
                    self.assertEqual(risk.classify(linked)["alert_eligible"], case["alert_eligible"])
                    self.assertTrue(risk.classify(event)["alert_eligible"])

    def test_resolved_cost_or_closed_case_does_not_hide_new_sanction(self):
        for title in ("인카금융서비스, 전년도 과징금 비용 해소로 최대 실적",
                      "인카금융서비스 영업부, 과징금 없이 검사 마무리",
                      "인카금융서비스, 수사기관에 보험사기 외부인 신고",
                      "인카금융서비스, 업계 부당승환 사례로 신규 직원 연수"):
            with self.subTest(title=title):
                self.assertFalse(risk.classify({"title": title})["alert_eligible"])
                self.assertTrue(risk.classify({"title": title + "…별도 안건은 과태료 부과"})["alert_eligible"])
                self.assertTrue(risk.classify({
                    "title": title, "description": "금감원은 인카금융서비스에 새로 과징금을 부과했다."
                })["alert_eligible"])

    def test_actor_and_evidence_before_alarm(self):
        for phrase, expected in [
            ("인카금융서비스, 고객과의 불완전판매 소송에서 패소", True),
            ("인카금융서비스, 불완전판매 소송 패소 가능성 낮아", False),
            ("인카금융서비스, 공모자금 관계사 대출에 유용했다는 의혹", True),
            ("인카금융서비스, 공모자금 전용 계좌 발급", False),
            ("인카금융서비스, 점검표 전산화 중 불법 계약 적발", True),
            ("인카금융서비스가 경찰에 보험사기 의심 정황을 제보했다", False),
            ("인카금융서비스를 경찰에 보험사기 혐의로 신고", True),
        ]:
            with self.subTest(phrase=phrase):
                self.assertEqual(risk.classify({"title": phrase})["alert_eligible"], expected)

    def test_rank_and_operating_subject(self):
        for title, expected in [
            ("보험사, GA 담당 임원 취임", ("industry", "neutral")),
            ("법인보험대리점, 보험사 담당 임원 취임", ("competitor", "neutral")),
            ("대형 GA, 수수료 지급 절차 조정", ("competitor", "neutral")),
            ("손보사, 고객 정보 수십 건 누출", ("industry", "caution")),
        ]:
            with self.subTest(title=title):
                self.assertEqual(analyzer.insurance_headline_focus({"title": title}), expected)
