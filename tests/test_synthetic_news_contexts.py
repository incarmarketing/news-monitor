"""All examples in this file are fictional, never sent or persisted."""
from collections import Counter, defaultdict
import unittest

import analyzer
import deterministic_risk
from tools import audit_synthetic_contexts as audit


class SyntheticNewsContextTests(unittest.TestCase):
    def test_fixture_pairs_are_unique_balanced_by_topic_and_not_split(self):
        cases = audit.load_cases()
        self.assertEqual(len(cases), 200)
        self.assertEqual(len({audit.article(c)["article_hash"] for c in cases}), len(cases))
        self.assertEqual(Counter(c["split"] for c in cases), {"development": 140, "reserve": 60})
        pairs = defaultdict(list)
        for c in cases:
            self.assertIn(c["category"], audit.CATEGORIES.values())
            self.assertIn(c["tone"], audit.TONES.values())
            if c["alert_eligible"]:
                self.assertEqual((c["category"], c["tone"], c["own_mentioned"]), ("own", "negative", True))
            pairs[c["id"][:-1]].append(c)
        self.assertEqual(len(pairs), 100)
        for pair in pairs.values():
            self.assertEqual([c["id"][-1] for c in pair], ["a", "b"])
            for key in ("family", "contrast", "split"):
                self.assertEqual(pair[0][key], pair[1][key])
            self.assertNotEqual(audit.format_label(pair[0]), audit.format_label(pair[1]))
        self.assertEqual(set(Counter(c["family"] for c in cases).values()), {20})

    def test_scorer_counts_both_directions_and_does_not_double_count_pairs(self):
        cases = audit.load_cases()[:4]
        metrics = audit.metrics([{"case": c, "errors": e, "routing": [], "pipeline": []}
                                 for c, e in zip(cases, [["tone", "alert_eligible"], ["alert_eligible"],
                                                         ["own_mentioned"], []])])
        self.assertEqual((metrics["alerts_missed"], metrics["alerts_spurious"]), (1, 1))
        self.assertEqual((metrics["correct"], metrics["correct_without_mention"]), (1, 2))
        self.assertEqual((metrics["pairs_correct"], metrics["pairs"]), (0, 2))

    def test_role_does_not_hide_an_independent_incident(self):
        for title in ("인카금융서비스, 보험사기 정황 경찰에 제보",
                      "인카금융서비스, 보험사기 사례 활용한 직원 교육",
                      "인카금융서비스 조사 착수…제재 미정",
                      "인카금융서비스 횡령 의혹, 경찰 무혐의 결정"):
            with self.subTest(title=title):
                self.assertFalse(deterministic_risk.classify({"title": title})["alert_eligible"])
                actual = "금감원이 인카금융서비스에 허위계약으로 과징금을 부과했다."
                for article in ({"title": title, "body": actual}, {"title": title + "…별도로 " + actual}):
                    self.assertTrue(deterministic_risk.classify(article)["alert_eligible"])

    def test_page_furniture_and_new_evidence_on_all_contexts(self):
        for case in audit.load_cases():
            with self.subTest(case=case["id"]):
                linked, event = audit.alert_challenges(case)
                self.assertEqual(deterministic_risk.classify(linked)["alert_eligible"], case["alert_eligible"])
                self.assertTrue(deterministic_risk.classify(event)["alert_eligible"])

    def test_source_notice_is_not_a_new_article_and_education_is_not_a_sanction(self):
        for footer in ("Copyright © 예시신문. 무단 전재 및 재배포 금지.", "관련 키워드: #교육 #인카금융서비스"):
            row = {"title": "보험료 납입 안내", "body": "납입일이 변경됐다.\n" + footer + "\n인카금융서비스 기관경고"}
            self.assertFalse(deterministic_risk.contains_own_source(row))
        lesson = {"title": "인카금융서비스, 임직원 제재 절차 설명회"}
        self.assertFalse(deterministic_risk.classify(lesson)["alert_eligible"])
        self.assertTrue(deterministic_risk.classify(
            {**lesson, "body": "인카금융서비스의 보험업법 위반이 적발돼 과징금이 부과됐다."})["alert_eligible"])

    def test_favourable_context_does_not_cover_an_unrelated_loss_or_sanction(self):
        for title, lead in [
            ("인카금융서비스, 산불 피해 주민에게 성금 전달", "인카금융서비스의 허위계약이 적발돼 기관경고를 받았다."),
            ("인카금융서비스, 처분이익 기록", "지분 매각과 별개로 인카금융서비스에 과태료가 부과됐다."),
        ]:
            result = analyzer.apply_context_safety_guardrails({"title": title, "description": lead})
            self.assertTrue(result["alert_eligible"])
            self.assertEqual(result["tone"], "negative")
        self.assertEqual(deterministic_risk.financial_performance_tone(
            {"title": "인카금융서비스, 매출 최고 실적…민원 감소에도 순이익 급감"}), "caution")

    def test_mixed_sentences_and_claims_are_not_official_exonerations(self):
        for title in ("인카금융서비스 불완전판매 적발…후속 제재 검토",
                      "인카금융서비스 횡령 혐의…회사 측은 무혐의 기대",
                      "경찰, 인카금융서비스 보험사기 수사 중…압수수색"):
            with self.subTest(title=title):
                self.assertTrue(deterministic_risk.classify({"title": title})["alert_eligible"])

    def test_former_employer_does_not_suppress_a_separate_event(self):
        bio = {"title": "지역 인사 인물 소개", "description": "전임자는 인카금융서비스에서 근무했다."}
        self.assertEqual(deterministic_risk.classify(bio)["decision"], "incidental_reference")
        evidence = "조사 결과 인카금융서비스에 기관경고가 내려졌다."
        for body in (evidence, "당시 다른 기업에서 근무했다. " + evidence):
            result = deterministic_risk.classify({**bio, "body": body})
            self.assertTrue(result["alert_eligible"])
            self.assertEqual(result["evidence"], evidence)

    def test_plain_text_and_html_news_links_exclude_only_the_list(self):
        real = "인카금융서비스가 부당 모집으로 기관경고 처분을 받았다."
        for separator in ("\n", "<br/>"):
            with self.subTest(separator=separator):
                value = separator.join(["손보사 상품이 출시됐다.", "[관련 기사]", "인카금융서비스 횡령 의혹"])
                article = {"title": "손보사 상품 출시", "body": value, "raw": {"content": value}}
                self.assertFalse(deterministic_risk.contains_own_source(article))
                article["body"] += separator + real
                self.assertTrue(deterministic_risk.classify(article)["alert_eligible"])
        self.assertTrue(deterministic_risk.classify(
            {"body": "관련 기사에서 새로운 사실이 확인됐다.\n" + real})["alert_eligible"])

    def test_assignment_requires_the_role_not_just_a_matching_word(self):
        for title, lead in [
            ("손보사, 설문 결과로 보험 상품 개편", "손해보험사가 자동차보험 가입자 설문 결과를 공개했다."),
            ("여행 설문 결과 89% 찬성", "손해보험사가 설문 결과에 맞춰 여행자보험 특약을 출시했다."),
        ]:
            with self.subTest(title=title):
                self.assertNotEqual(analyzer.insurance_headline_focus({"title": title, "description": lead}),
                                    ("other", "neutral"))
        for title in ("보험사, GA 전용 교육 확대 무산", "GA, 보험사 전용 상담 인력 확대"):
            self.assertNotEqual(analyzer.insurance_headline_focus({"title": title}), ("industry", "neutral"))

    def test_peer_results_do_not_invert_own_performance(self):
        for title, expected in [("인카금융서비스 순이익 뒷걸음…경쟁사 실적 역대 최대", "caution"),
                                ("인카금융서비스 분기 최고 실적…타사 순이익 감소", "positive"),
                                ("인카금융서비스 분기 최고 실적 목표", None)]:
            with self.subTest(title=title):
                self.assertEqual(deterministic_risk.financial_performance_tone({"title": title}), expected)
