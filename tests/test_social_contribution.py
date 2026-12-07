from __future__ import annotations

from copy import deepcopy
import unittest

import analyzer
import classification_normalizer
import deterministic_risk
import supabase_store


CHARITY_ARTICLE = {
    "title": "GA, ‘연말을 이웃과 더 따뜻하게’",
    "link": "https://www.insweek.co.kr/news/articleView.html?idxno=73258",
    "source": "보험신보",
    "description": "GA업계가 연말에도 다양한 사회공헌활동을 통해 지역사회 소외계층을 살피고 있다.",
    "body": (
        "GA업계가 연말에도 다양한 사회공헌활동을 통해 지역사회 소외계층을 살피고 있다.\n"
        "인카금융서비스는 사내 봉사단 ‘인카나누미’를 통해 18년째 결식아동 식사 지원, "
        "장애인 자립 지원, 홀몸어르신 후원 등의 사회공헌활동을 이어오고 있다.\n"
        "인카금융서비스 관계자는 임직원과 회사가 매월 급여 일부를 기부한다고 말했다.\n"
        "에이플러스에셋은 취약계층 지원과 청소년 환경교육 후원 등을 전개하고 있다."
    ),
}


class SocialContributionTests(unittest.TestCase):
    def tearDown(self):
        analyzer.configure_context_rules([])

    def assert_own_positive(self, article):
        decision = deterministic_risk.classify(article)
        self.assertEqual(decision["own_role"], "primary")
        self.assertEqual(decision["suggested_tone"], "positive")
        self.assertIn("guardrail_own_social_contribution", decision["matched_rule_keys"])
        self.assertFalse(decision["alert_eligible"])
        self.assertIn("인카금융서비스", decision["evidence"])
        self.assertEqual(analyzer.categorize(article), "own")
        self.assertEqual(analyzer.analyze_tone(article), "positive")

    def test_company_activity_in_a_later_body_paragraph_is_primary_positive(self):
        self.assert_own_positive(deepcopy(CHARITY_ARTICLE))

    def test_activity_does_not_have_to_appear_within_the_first_500_characters(self):
        article = deepcopy(CHARITY_ARTICLE)
        article["body"] = "보험대리점업계는 지역사회 지원을 이어간다. " * 45 + article["body"]
        self.assert_own_positive(article)

    def test_raw_source_body_works_without_generated_summaries_or_search_terms(self):
        article = {"title": CHARITY_ARTICLE["title"], "raw": {"body": CHARITY_ARTICLE["body"]}}
        self.assert_own_positive(article)

    def test_an_explicit_company_donation_also_qualifies_without_a_beneficiary_keyword(self):
        self.assert_own_positive({"title": "보험업계 연말 활동", "body": "인카금융서비스는 1000만원을 기부했다."})

    def test_body_only_own_activity_overrides_stale_other_neutral_context(self):
        article = deepcopy(CHARITY_ARTICLE)
        article.update(_category="other", _tone="neutral", _ai_context={
            "category": "other", "tone": "neutral", "own_mentioned": True,
            "own_role": "secondary", "provider": "news_articles_cache",
        })
        context = analyzer.apply_context_safety_guardrails(article, article["_ai_context"])
        self.assertEqual((context["category"], context["tone"], context["own_role"]), ("own", "positive", "primary"))
        self.assertEqual(context["provider"], "rules:source-social-contribution-v1")
        self.assertFalse(context["alert_eligible"])

    def test_old_archive_cannot_restore_other_neutral_at_storage_boundary(self):
        article = deepcopy(CHARITY_ARTICLE)
        article.update(_category="other", _tone="neutral", _ai_context={
            "category": "other", "tone": "neutral", "own_mentioned": True,
            "provider": "news_articles_cache",
        })
        stored = supabase_store.normalize_article(article, {"date": "2026-12-07", "window": {"slot": "13"}})
        for row in (stored, stored["raw"]["_ai_context"]):
            self.assertEqual((row["category"], row["tone"], row["own_role"]), ("own", "positive", "primary"))
            self.assertFalse(row["alert_eligible"])
        self.assertEqual(stored["raw"]["body"], CHARITY_ARTICLE["body"])
        self.assertEqual(stored["article_hash"], supabase_store.article_hash(CHARITY_ARTICLE))

    def test_static_report_normalization_repairs_the_same_stale_archive(self):
        article = dict(deepcopy(CHARITY_ARTICLE), _category="other", category="other", _tone="neutral", tone="neutral")
        row = classification_normalizer.normalize_article(article)
        self.assertEqual((row["category"], row["tone"], row["own_role"]), ("own", "positive", "primary"))
        self.assertEqual(row["classification_provider"], "rules:source-social-contribution-v1")

    def test_credit_only_company_and_another_company_donation_are_not_own_activity(self):
        article = {
            "title": "에이플러스에셋, 연말 나눔 실천",
            "body": "에이플러스에셋은 봉사단을 통해 취약계층에 후원금을 기부했다.\n사진=인카금융서비스",
        }
        self.assertFalse(deterministic_risk.social_contribution_evidence(article))
        decision = deterministic_risk.classify(article)
        self.assertFalse(decision["own_mentioned"])
        self.assertNotEqual(analyzer.categorize(article), "own")
        self.assertNotEqual(analyzer.analyze_tone(article), "positive")

    def test_company_in_a_donor_list_is_not_a_substantive_activity_paragraph(self):
        article = {"title": "보험업계의 연말 기부", "body": "참여 기업은 인카금융서비스, 에이플러스에셋, 지에이코리아 등이다. 취약계층 후원금을 기부했다."}
        self.assertFalse(deterministic_risk.social_contribution_evidence(article))
        self.assertEqual(deterministic_risk.classify(article)["own_role"], "secondary")

    def test_company_as_a_recipient_is_not_the_donor(self):
        article = {"title": "취약계층 후원 소식", "body": "복지단체는 인카금융서비스에 취약계층 후원금을 전달했다."}
        self.assertFalse(deterministic_risk.social_contribution_evidence(article))

    def test_another_company_action_in_the_same_sentence_is_not_assigned_to_own(self):
        article = {"title": "보험대리점들의 활동", "body": "인카금융서비스는 영업 계획을 발표했고, 에이플러스에셋은 봉사단을 통해 취약계층에 후원금을 기부했다."}
        self.assertFalse(deterministic_risk.social_contribution_evidence(article))
        self.assertNotEqual(deterministic_risk.classify(article)["suggested_tone"], "positive")

    def test_keywords_and_generated_summaries_cannot_invent_charitable_activity(self):
        article = {"title": "보험대리점 현황", "body": "보험대리점의 운영 현황을 소개했다.",
                   "keyword": "인카금융서비스", "summary": CHARITY_ARTICLE["body"], "_summary": CHARITY_ARTICLE["body"]}
        self.assertFalse(deterministic_risk.social_contribution_evidence(article))
        self.assertEqual(deterministic_risk.classify(article)["own_role"], "absent")

    def test_direct_company_risk_still_wins_over_charitable_activity(self):
        article = deepcopy(CHARITY_ARTICLE)
        article["body"] += "\n금융당국은 인카금융서비스의 모집질서 위반에 과태료 처분을 확정했다."
        decision = deterministic_risk.classify(article)
        self.assertTrue(decision["alert_eligible"])
        self.assertEqual(decision["suggested_tone"], "negative")
        context = analyzer.apply_context_safety_guardrails(article, {"category": "other", "tone": "neutral"})
        self.assertEqual((context["category"], context["tone"]), ("own", "negative"))

    def test_a_company_review_signal_is_not_overwritten_as_positive(self):
        article = deepcopy(CHARITY_ARTICLE)
        article["body"] += "\n인카금융서비스의 회계처리에는 의혹이 남았다는 지적이다."
        decision = deterministic_risk.classify(article)
        self.assertNotIn("guardrail_own_social_contribution", decision["matched_rule_keys"])
        self.assertNotEqual(decision["suggested_tone"], "positive")

    def test_explicit_operator_feedback_is_preserved(self):
        article = dict(deepcopy(CHARITY_ARTICLE), _feedback_applied=True, _category="industry", _tone="neutral")
        context = analyzer.apply_classification_contract(article, {"category": "industry", "tone": "neutral", "own_mentioned": True})
        self.assertEqual((context["category"], context["tone"]), ("industry", "neutral"))


if __name__ == "__main__":
    unittest.main()
