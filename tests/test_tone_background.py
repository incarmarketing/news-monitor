"""논조 판정: 배경성 수수료 언급·개선 지표·완전판매 키워드 겹침 (2026-12-16 정합성 점검)."""
import json
import unittest
from pathlib import Path

import analyzer
from tools.audit_classification_drift import current_classification

# 운영 규칙(monitor_context_rules) 가운데 이 판정에 관여하는 4개의 사본.
RULES = json.loads((Path(__file__).parent / "fixtures" / "tone_background_rules.json").read_text(encoding="utf-8"))


def classify(title, description, keyword="보험", keyword_category=None):
    raw = {"description": description}
    if keyword_category:
        raw["keyword_category"] = keyword_category
    row = {"id": 1, "article_hash": str(abs(hash(title))), "title": title, "source": "테스트",
           "keyword": keyword, "link": "https://example.invalid/a", "report_date": "2026-12-16",
           "pub_date": "2026-12-16T10:00:00+09:00", "raw": raw}
    result, _ = current_classification(row, {})
    return result


class ToneBackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        analyzer.configure_context_rules(RULES)

    @classmethod
    def tearDownClass(cls):
        analyzer.configure_context_rules([])

    def test_fee_reform_in_personnel_or_strategy_news_is_background(self):
        cases = [
            ("손보 교체·라이프 연임…KB금융, 엇갈린 보험사 인사",
             "내년 1월 보험 판매수수료 분급제 시행을 앞두고 손보에는 GA영업 전문가를 발탁해 영업 경쟁력 강화에 나섰다."),
            ("KDB생명, 내년 CSM·계약유지율 관리 강화…판매수수료 분급제 대비",
             "KDB생명은 보험설계사 판매수수료 분급제에 맞춰 영업지원 체계를 정비한다고 16일 밝혔다."),
            ("생명보험사 카드납 지수 3.2% 불과",
             "카드 수수료를 둘러싼 보험사와 카드사 간 입장 차이가 좁혀지지 않고 있다."),
            ("GA 영업 생산성, 신계약 많다고 효율 높은 건 아니다",
             "대형 GA 73개사의 설계사 1인당 신계약 실적과 수입수수료, 계약유지율이 서로 다른 양상을 보였다."),
        ]
        for title, description in cases:
            with self.subTest(title=title):
                self.assertEqual(classify(title, description)["tone"], "neutral")

    def test_fee_regulation_news_stays_caution(self):
        cases = [
            ("금융위, 내년부터 보험 판매수수료 한도 강화…공시 범위도 확대", "보험 판매수수료 지급한도가 강화된다."),
            ("쪼개고 깎고… 보험 수수료 분급제 앞두고 GA ‘부글부글’",
             "GA 대표 30여 명이 긴급 대책 회의를 열고 회원사별 수수료 감소 규모를 점검했다."),
        ]
        for title, description in cases:
            with self.subTest(title=title):
                self.assertEqual(classify(title, description)["tone"], "caution")

    def test_improving_complaint_or_mis_selling_figures_are_not_risk(self):
        result = classify("보험사 불완전판매 비율 개선…GA는 여전히 높아", "불완전판매 비율이 개선됐지만 GA 채널은 여전히 높았다.")
        self.assertEqual(result["tone"], "neutral")
        own = classify("인카금융서비스, 불완전판매 민원 감소…완전판매 문화 확산",
                       "인카금융서비스의 불완전판매 관련 민원이 전년보다 감소했다.", "인카금융", "own")
        self.assertNotIn(own["tone"], {"caution", "negative"})
        self.assertFalse(own["alert_eligible"])

    def test_rising_complaints_and_manipulated_loss_ratio_are_not_stripped(self):
        self.assertEqual(analyzer._tone_text("민원 급증에 불완전판매 증가", False), "민원 급증에 불완전판매 증가")
        self.assertIn("손해율 낮춰", analyzer._tone_text("미래 손해율 낮춰 실적 부풀린 보험사", False))
        self.assertNotIn("민원 10% 줄", analyzer._tone_text("민원 10% 줄어… 삼성생명", False))

    def test_own_sanction_still_alerts_when_improvement_is_mentioned(self):
        result = classify("인카금융서비스, 불완전판매 감소에도 과태료 부과",
                          "금융위원회는 인카금융서비스에 보험업법 위반으로 과태료를 부과했다. 불완전판매 비율은 감소했다.",
                          "인카금융", "own")
        self.assertEqual(result["tone"], "negative")

    def test_complete_sale_keyword_does_not_match_mis_selling(self):
        self.assertEqual(analyzer._positive_title_hits("불완전판매 적발"), 0)
        self.assertEqual(analyzer._positive_title_hits("완전판매 문화 확산"), 1)

    def test_background_detection(self):
        self.assertTrue(analyzer.fee_mention_is_background("삼성화재 영업 수장 영입", "판매수수료 분급제 시행을 앞두고 영입했다."))
        self.assertFalse(analyzer.fee_mention_is_background("보험 판매수수료 지급한도 도입", ""))
        self.assertFalse(analyzer.fee_mention_is_background("GA 인사", "당국이 판매수수료 한도를 낮추는 규제를 확정했다."))
        self.assertFalse(analyzer.fee_mention_is_background("삼성화재 인사", ""))


if __name__ == "__main__":
    unittest.main()
