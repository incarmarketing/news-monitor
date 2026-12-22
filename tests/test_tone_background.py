"""논조 판정: 배경성 수수료 언급·개선 지표·완전판매 키워드 겹침 (2026-12-16 정합성 점검)."""
import json
import unittest
from pathlib import Path

import analyzer
from tools.audit_classification_drift import current_classification

# 운영 규칙(monitor_context_rules) 가운데 이 판정에 관여하는 4개의 사본.
RULES = json.loads((Path(__file__).parent / "fixtures" / "tone_background_rules.json").read_text(encoding="utf-8"))


def classify(title, description, keyword="보험", keyword_category=None, body=None):
    raw = {"description": description}
    if body:
        raw.update(body=body, content=body)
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

    def test_inspection_stages_and_sanction(self):
        """검사 착수·종료(제재 미정)는 주의, 제재가 공개되면 부정 경보."""
        pending = [
            ("금감원, 대형 GA 정기검사 착수…인카금융서비스 포함",
             "금융감독원이 대형 법인보험대리점을 대상으로 정기검사에 착수했다. 인카금융서비스도 대상에 포함됐으며 제재 여부는 정해지지 않았다."),
            ("금감원, 인카금융서비스 정기검사 착수", "금융감독원은 인카금융서비스에 대한 정기검사를 시작했다고 밝혔다."),
            ("인카금융서비스 현장검사 종료…제재 수위 미정",
             "금융감독원의 인카금융서비스 현장검사가 마무리됐다. 제재 여부와 수위는 추후 결정된다."),
        ]
        for title, description in pending:
            with self.subTest(title=title):
                result = classify(title, description, "인카금융", "own")
                self.assertEqual(result["tone"], "caution")
                self.assertFalse(result["alert_eligible"])
        sanctioned = classify("금감원, 인카금융서비스에 과태료 53억 부과",
                              "금융위원회는 인카금융서비스에 보험업법 위반으로 과태료 53억원을 부과했다.", "인카금융", "own")
        self.assertEqual(sanctioned["tone"], "negative")
        self.assertTrue(sanctioned["alert_eligible"])

    def test_own_stock_rise_is_positive_and_fall_is_caution(self):
        rise = classify("인카금융서비스 주가 8% 급등…자사주 소각 기대", "인카금융서비스 주가가 8% 넘게 올랐다.", "인카금융", "own")
        fall = classify("인카금융서비스 주가 7% 급락", "인카금융서비스 주가가 7% 하락 마감했다.", "인카금융", "own")
        self.assertEqual((rise["tone"], fall["tone"]), ("positive", "caution"))
        self.assertEqual(analyzer.own_stock_move_tone({"title": "[업앤다운]보험주 하락…현대해상↓·인카금융서비스↑"}), "positive")
        self.assertEqual(analyzer.own_stock_move_tone({"title": "[업앤다운]보험주 상승 우세…인카금융 3.57% 하락 전환"}), "caution")
        self.assertEqual(analyzer.own_stock_move_tone({"title": "[19일 보험주 마감시황] 인카 4.48% 급등·미래에셋생명 4.48% 급락"}), "positive")
        self.assertEqual(analyzer.own_stock_move_tone({"title": "인카금융서비스, 상반기 순이익 증가"}), "")

    def test_stock_rise_caused_by_activist_or_control_fight_is_caution(self):
        cases = [
            ("인카금융서비스 주가 12% 급등…행동주의 펀드 지분 매입 선언",
             "행동주의 펀드가 인카금융서비스 지분을 공개매수하겠다고 밝히면서 주가가 급등했다."),
            ("인카금융서비스 주가 급등…경영권 분쟁 가능성", "인카금융서비스 지분 매집이 이어지며 경영권 분쟁 가능성이 제기됐다."),
            ("인카금융서비스 주가 상한가…투자경고 종목 지정", "인카금융서비스가 이상 급등으로 투자경고 종목으로 지정됐다."),
        ]
        for title, description in cases:
            with self.subTest(title=title):
                self.assertEqual(classify(title, description, "인카금융", "own")["tone"], "caution")
        good = classify("인카금융서비스 주가 8% 급등…3분기 최대 실적",
                        "인카금융서비스가 3분기 사상 최대 실적을 내며 주가가 올랐다.", "인카금융", "own")
        self.assertEqual(good["tone"], "positive")

    def test_insider_share_sale_is_neutral_but_regulatory_disposition_alerts(self):
        sale = classify("[보험가] 인카금융 최동락 상무, 보유주식 전량 매도",
                        "인카금융서비스 최동락 상무가 보유하고 있던 자사 주식 1800주를 전량 장내매도했다.17일 금융감독원 "
                        "전자공시시스템에 따르면 최 상무는 공시상 변동일 기준 지난 7일 4주, 10일 1796주를 각각 처분했다."
                        "이에 따라 최 상무의 보유 주식은 1800주에서 0주로 줄었으며 지분율도 기존 0.004%에서 0%로 낮아졌다.",
                        "인카금융", "own")
        self.assertEqual((sale["tone"], sale["alert_eligible"]), ("neutral", False))
        block = classify("인카금융서비스 대표, 보유 지분 5만주 처분", "인카금융서비스 대표이사가 5만주를 처분했다.", "인카금융", "own")
        self.assertEqual((block["tone"], block["alert_eligible"]), ("neutral", False))
        for title, description in (("금감원, 인카금융서비스에 기관경고 처분", "금융감독원은 인카금융서비스에 기관경고 처분을 내렸다."),
                                   ("인카금융서비스, 영업정지 처분 받아", "인카금융서비스가 금융당국으로부터 영업정지 처분을 받았다.")):
            with self.subTest(title=title):
                result = classify(title, description, "인카금융", "own")
                self.assertEqual((result["tone"], result["alert_eligible"]), ("negative", True))

    def test_insider_share_sale_with_article_body_is_neutral(self):
        body = ("인카금융서비스 최동락 상무가 보유하고 있던 자사 주식 1800주를 전량 장내매도했다.\n17일 금융감독원 "
                "전자공시시스템에 따르면 최 상무는 공시상 변동일 기준 지난 7일 4주, 10일 1796주를 각각 처분했다.\n"
                "이에 따라 최 상무의 보유 주식은 1800주에서 0주로 줄었으며 지분율도 기존 0.004%에서 0%로 낮아졌다.")
        result = classify("[보험가] 인카금융 최동락 상무, 보유주식 전량 매도", body.replace("\n", " ")[:120] + "...",
                          "인카금융", "own", body=body)
        self.assertEqual((result["tone"], result["alert_eligible"]), ("neutral", False))

    def test_column_citing_company_figures_as_risk_example_is_company_caution(self):
        result = classify("[허정수칼럼] 보험회계 선진화의 이상과 엇나간 현실",
                          "상장 GA 인카금융서비스의 선급비용은 2025년 말 6875억원으로 그해 매출의 67%에 달했다. "
                          "2025년 한 해 매출이 23% 늘 때 선급비용은 44% 늘었고 2026년 6월 말에는 7815억원으로 반년 새 다시 940억원 늘었다.",
                          "인카금융", "own")
        self.assertEqual((result["category"], result["tone"], result["alert_eligible"]), ("own", "caution", False))
        ranking = classify("[11월 GA 생보사 실적 M/S] 라이나생명…지에이코리아 10.8% 선두 유지",
                           "인카금융서비스가 점유율 5.9%(약 1억 4,118만원)로 두 계단 하락해 5위로 밀린 반면, 에즈금융서비스는 5계단 급등했다.",
                           "인카금융", "own")
        self.assertNotEqual(ranking["tone"], "caution")


if __name__ == "__main__":
    unittest.main()
