from __future__ import annotations

import json
from pathlib import Path
import unittest
from copy import deepcopy
from unittest.mock import patch

import analyzer
import deterministic_risk
import supabase_store
import classification_normalizer
import news_collector
import negative_watch


TRUE_ALERT_CASES = [
    {
        "title": "고의사고로 보험금 편취…대형 GA 설계사 무더기 제재",
        "description": "금융감독원은 인카금융서비스 전직 설계사 3명의 등록을 취소하고 다른 3명의 업무를 정지했다.",
    },
    {
        "title": "[인카금융스캔들] 보험 꺾기 넘어 불법 사채놀이까지",
        "description": "인카금융서비스의 약탈 영업 민낯을 다룬 보도다.",
    },
    {
        "title": "외형 성장 뒤에 가려진 그늘, 과제 직면한 인카금융서비스",
        "description": "인카금융서비스의 내부통제와 영업 관리 과제가 부각됐다.",
    },
    {
        "title": "인카금융서비스 내부통제 부실 논란",
        "description": "인카금융서비스의 관리 부실로 소비자 피해가 발생했다는 지적이다.",
    },
    {
        "title": "인카금융서비스 전직 설계사 보험사기 적발",
        "description": "해당 설계사는 고의 교통사고로 보험금을 편취했다.",
    },
    {
        "title": "인카금융서비스 상대 손해배상 소송 제기",
        "description": "소비자들이 불완전판매 피해를 이유로 소송을 제기했다.",
    },
    {
        "title": "인카금융서비스 모집질서 위반 제재",
        "description": "금융당국은 허위 계약과 가공 계약을 확인해 과태료 처분을 내렸다.",
    },
    {
        "title": "인카금융서비스 고객정보 무단 유출",
        "description": "인카금융서비스 고객 DB 유출로 소비자 피해가 확인됐다.",
    },
]


FALSE_ALERT_CASES = [
    {
        "title": "동양생명 6월 GA 생보실적 M/S…영진에셋 1위",
        "description": "월간 GA 채널 실적표에 인카금융서비스의 점유율과 순위도 함께 실렸다.",
    },
    {
        "title": "푸본현대생명 6월 GA 생보실적 M/S…글로벌금융 1위",
        "description": "인카금융서비스는 시장점유율 11.4%를 기록했다.",
    },
    {
        "title": "메트라이프생명 6월 GA 생보실적 M/S…상위 3사 30.4%",
        "description": "인카금융서비스를 포함한 GA 판매실적을 비교한 통계 기사다.",
    },
    {
        "title": "IM라이프 6월 GA 생보실적 M/S…에이플러스 선두",
        "description": "인카금융서비스 순위가 비교표에 포함됐다.",
    },
    {
        "title": "KDB생명 6월 GA 생보실적 M/S…상위권 판도 요동",
        "description": "인카금융서비스 등 GA의 월간 판매실적을 다뤘다.",
    },
    {
        "title": "DB생명 6월 GA 생보실적 M/S…스카이블루에셋 36.4%",
        "description": "인카금융서비스 수치도 시장점유율 표에 표시됐다.",
    },
    {
        "title": "인카금융서비스, 7월 GA 브랜드평판 1위",
        "description": "인카금융서비스가 브랜드평판 1위를 차지했다.",
    },
    {
        "title": "독립 보험대리점 브랜드평판 1위 인카금융서비스, 2위 한화생명금융서비스",
        "description": "브랜드 빅데이터 분석 결과다.",
    },
    {
        "title": "특집-2026 우수인증설계사 인터뷰 [김숙희 인카금융서비스 지점장]",
        "description": "우수인증설계사의 영업 철학과 완전판매 노력을 소개한다.",
    },
    {
        "title": "인카금융서비스, 우수인증설계사 2262명 배출",
        "description": "GA업계 최다 규모로 영업조직 전문성을 입증했다.",
    },
    {
        "title": "상위권 GA, 상반기 마지막 달 호실적 마감",
        "description": "지에이코리아와 인카금융서비스가 양호한 실적으로 6월 매출 반등에 성공했다.",
    },
    {
        "title": "인카금융서비스, 금융보안원 회원사 가입",
        "description": "보안 역량과 사고 예방 체계를 강화하기 위한 가입이다.",
    },
    {
        "title": "인카금융서비스 주가 52주 최저가",
        "description": "주가가 전일보다 하락했으며 거래량이 늘었다.",
    },
    {
        "title": "금감원, GA 판매수수료 점검",
        "description": "인카금융서비스 등 대형 GA를 대상으로 1200%룰 안착 상황을 점검한다.",
    },
    {
        "title": "금감원, 한화생명·인카 등 GA 전격 점검",
        "description": "정착지원금 지급 관행과 판매수수료 제도 이행 여부를 조사한다.",
    },
    {
        "title": "금융교육 전문가 신임 대표 선임",
        "description": "신임 대표는 과거 인카금융서비스 본부장을 거쳐 교육업계에서 근무했다.",
    },
    {
        "title": "전세사기 피해자 지원 확대",
        "description": "인카금융서비스는 피해 지원을 위한 성금을 기부했다.",
    },
    {
        "title": "경쟁 GA 설계사 보험사기 제재",
        "description": "보험사기 비교표에는 한화생명금융서비스, 인카금융서비스, 지에이코리아가 포함됐다.",
    },
    {
        "title": "인카금융서비스 해킹 피해는 없었다",
        "description": "점검 결과 고객정보 유출과 소비자 피해가 없다고 회사가 밝혔다.",
    },
    {
        "title": "인카금융서비스 관련 제재 보도는 사실무근",
        "description": "회사는 위반 혐의가 없고 제재 대상도 아니라고 해명했다.",
    },
    {
        "title": "한화생명금융서비스 설계사 등록 취소",
        "description": "업계 비교자료에 인카금융서비스의 설계사 수도 함께 기재됐다.",
    },
    {
        "title": "보험사기 예방 공동 캠페인",
        "description": "인카금융서비스는 소비자 피해 방지와 예방 교육을 강화했다.",
    },
    {
        "title": "금감원, GA 내부통제 개선 간담회",
        "description": "인카금융서비스는 간담회에 참석해 대응 체계 강화 방안을 공유했다.",
    },
    {
        "title": "보험사기 적발 통계 발표",
        "description": "검색 키워드는 인카금융서비스지만 기사 원문에는 회사명이 없다.",
        "keyword": "인카금융서비스",
    },
]


class DeterministicRiskPrecisionTests(unittest.TestCase):
    def test_sales_quality_improvement_is_not_consumer_harm(self):
        for statistic in ("불완전판매비율이 0% 수준으로 나타나 최저권에 이름을 올렸다",
                          "불완전판매비율이 0.00%를 기록했다", "불완전판매비율이 0.01%로 낮아졌다",
                          "불완전판매율이 전년보다 감소했다"):
            with self.subTest(statistic=statistic):
                decision = deterministic_risk.classify({"title":"GA 판매품질 개선",
                    "body":"인카금융서비스가 공시상 " + statistic + "."})
                self.assertFalse(decision["alert_eligible"])
                self.assertEqual(decision["suggested_tone"], "neutral")
                context = analyzer.apply_context_safety_guardrails({"title":"GA 판매품질 개선",
                    "body":"인카금융서비스가 공시상 " + statistic + "."})
                self.assertEqual(context["tone"], "neutral")

    def test_improving_statistic_does_not_hide_independent_incident(self):
        for body in ("인카금융서비스의 불완전판매비율은 0%지만 보험사기 제재로 과태료를 받았다.",
                     "인카금융서비스의 불완전판매비율은 0%로 낮아졌다. 인카금융서비스 설계사가 보험사기로 기소됐다.",
                     "인카금융서비스의 불완전판매비율이 급증해 소비자 피해가 발생했다."):
            with self.subTest(body=body):
                self.assertTrue(deterministic_risk.classify({"title":"GA 동향","body":body})["alert_eligible"])

    def tearDown(self) -> None:
        deterministic_risk.configure_rules([])
        analyzer.configure_context_rules([])

    def test_gold_set_alert_precision_is_at_least_99_percent(self) -> None:
        labelled = [(article, True) for article in TRUE_ALERT_CASES]
        labelled.extend((article, False) for article in FALSE_ALERT_CASES)
        true_positive = 0
        false_positive = 0
        false_negative = 0
        for article, expected in labelled:
            predicted = deterministic_risk.classify(article)["alert_eligible"]
            if predicted and expected:
                true_positive += 1
            elif predicted and not expected:
                false_positive += 1
            elif not predicted and expected:
                false_negative += 1

        precision = true_positive / max(1, true_positive + false_positive)
        recall = true_positive / max(1, true_positive + false_negative)
        self.assertGreaterEqual(precision, 0.99)
        self.assertGreaterEqual(recall, 0.90)

    def test_generated_summary_cannot_create_an_alert(self) -> None:
        article = {
            "title": "GA 시장 동향",
            "description": "보험대리점 시장의 월간 통계를 분석했다.",
            "keyword": "인카금융서비스",
            "_summary": "인카금융서비스가 사기와 제재를 받았다.",
            "summary": "인카금융서비스 내부통제 부실",
        }
        result = deterministic_risk.classify(article)
        self.assertFalse(result["own_mentioned"])
        self.assertFalse(result["alert_eligible"])

    def test_ambiguous_probe_is_review_not_alert(self) -> None:
        article = {
            "title": "금감원, 인카금융서비스 판매수수료 점검",
            "description": "금감원은 제도 안착 여부를 확인하기 위한 정기 점검이라고 밝혔다.",
        }
        result = deterministic_risk.classify(article)
        self.assertFalse(result["alert_eligible"])
        self.assertTrue(result["review_required"])
        self.assertEqual(result["suggested_tone"], "caution")

    def test_analyzer_alert_contract_uses_deterministic_source_evidence(self) -> None:
        article = dict(TRUE_ALERT_CASES[0])
        article["_category"] = "other"
        article["_tone"] = "neutral"
        context = analyzer.apply_context_safety_guardrails(article)
        self.assertEqual(context["provider"], "rules:deterministic-risk-v1")
        self.assertEqual(context["tone"], "negative")
        self.assertTrue(context["alert_eligible"])

    def test_db_guardrail_can_suppress_an_alert_candidate(self) -> None:
        deterministic_risk.configure_rules(
            [
                {
                    "rule_key": "suppress_sample",
                    "rule_type": "guardrail",
                    "decision": "suppress_negative_alert",
                    "trigger_terms": ["정정 보도"],
                    "required_terms": ["인카금융서비스"],
                    "exclude_terms": [],
                    "priority": 1,
                }
            ]
        )
        article = {
            "title": "인카금융서비스 사기 의혹 정정 보도",
            "description": "기존 의혹은 사실무근으로 확인됐다.",
        }
        result = deterministic_risk.classify(article)
        self.assertFalse(result["alert_eligible"])
        self.assertIn("suppress_sample", result["matched_rule_keys"])

    def test_db_alert_rule_is_not_misread_as_a_suppression(self) -> None:
        deterministic_risk.configure_rules(
            [
                {
                    "rule_key": "alert_sample",
                    "rule_type": "guardrail",
                    "decision": "alert_direct_own_risk",
                    "rule_group": "risk_event:governance",
                    "trigger_terms": ["영업관리 공백"],
                    "required_terms": ["인카금융서비스"],
                    "exclude_terms": [],
                    "priority": 1,
                }
            ]
        )
        article = {
            "title": "인카금융서비스 영업관리 공백 논란",
            "description": "인카금융서비스의 영업관리 공백으로 소비자 피해 우려가 제기됐다.",
        }
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertIn("alert_sample", result["matched_rule_keys"])

    def test_direct_risk_sentence_wins_over_positive_keyword(self) -> None:
        article = {
            "title": "브랜드평판 1위 인카금융서비스 내부통제 부실 논란",
            "description": "인카금융서비스의 내부통제 부실로 소비자 피해가 확인됐다.",
        }
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertEqual(result["suggested_tone"], "negative")

    def test_korean_case_particles_do_not_hide_a_sanction(self) -> None:
        article = {
            "title": "대형 GA 전직 설계사 무더기 제재",
            "description": (
                "금융감독원은 인카금융서비스 전직 설계사 3명의 등록을 취소하고 "
                "다른 3명의 업무를 정지했다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertEqual(result["risk_event_type"], "sanction")

    def test_company_at_start_of_source_lead_is_primary_without_title_mention(self) -> None:
        article = {
            "title": "GA 업계 상반기 실적 평가",
            "description": "인카금융서비스는 상반기 매출과 설계사 수가 함께 증가했다고 밝혔다.",
        }
        result = deterministic_risk.classify(article)
        self.assertEqual(result["own_role"], "primary")
        self.assertFalse(result["alert_eligible"])

    def test_peer_list_mention_in_source_lead_stays_secondary(self) -> None:
        article = {
            "title": "상위 GA 설계사 수 비교",
            "description": (
                "한화생명금융서비스가 1위를 기록했고 인카금융서비스와 "
                "지에이코리아가 뒤를 이었다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertEqual(result["own_role"], "secondary")
        self.assertFalse(result["alert_eligible"])

    def test_company_is_primary_when_it_is_a_coordinated_subject(self) -> None:
        article = {
            "title": "상위권 GA, 상반기 마지막 달 호실적 마감",
            "description": "지에이코리아와 글로벌금융판매도 빅3에 어울리는 실적을 거뒀다.",
            "body": (
                "지에이코리아와 인카금융서비스가 양호한 실적으로 상반기 마지막 달을 "
                "마감했다. 양사는 6월 매출이 급증하며 존재감을 회복했다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertEqual(result["own_role"], "primary")
        self.assertFalse(result["alert_eligible"])

    def test_direct_recruiting_criticism_is_a_reputational_alert(self) -> None:
        article = {
            "title": "정착지원금 경쟁 막차 리크루팅 논란",
            "description": (
                "인카금융서비스의 정착지원금은 지난해 1분기 35억원에서 "
                "올해 1분기 65억원으로 급증해 과열 영입 논란이 제기됐다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertEqual(result["risk_event_type"], "reputational")

    def test_peer_comparison_does_not_hide_direct_company_sanctions_in_body(self) -> None:
        article = {
            "title": "고의사고로 보험금 편취…대형 GA 설계사 무더기 제재",
            "description": "대형 GA 소속 설계사들의 보험사기 행위가 적발됐다.",
            "body": (
                "금융감독원은 인카금융서비스, 글로벌금융판매, 메가 등 전직 설계사에게 "
                "제재 조치를 통보했다. 특히 인카금융서비스 전직 설계사 3명의 등록을 "
                "취소하고 다른 3명의 업무를 180일간 정지했다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertEqual(result["risk_event_type"], "sanction")

    def test_comparative_sales_commission_inspection_stays_review_only(self) -> None:
        article = {
            "title": "금감원, 대형 GA 판매수수료 제도 안착 점검",
            "description": (
                "인카금융서비스 등 대형 GA의 1200%룰 이행 여부와 "
                "정착지원금 지급 관행을 점검한다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertFalse(result["alert_eligible"])
        self.assertTrue(result["review_required"])
        self.assertEqual(result["suggested_tone"], "caution")

    def test_historical_one_off_sanction_cost_in_record_earnings_is_not_an_alert(self) -> None:
        article = {
            "title": (
                "규제 재편 속 인카금융서비스, 상반기 매출 6400억 '역대 최대'"
                "…설계사 2.47만명"
            ),
            "description": "인카금융서비스가 상반기 역대 최대 매출을 기록했다.",
            "body": (
                "회사 측은 2024년 금융감독원 정기검사 결과에 따른 과태료 납부와 "
                "'KLPGA 인카금융 더헤븐 마스터즈' 대회 운영비 등 약 60억원의 "
                "일회성 비용이 2분기 실적에 반영됐다고 설명했다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertFalse(result["alert_eligible"])
        self.assertFalse(result["review_required"])
        self.assertEqual(result["decision"], "positive_or_routine_guardrail")
        self.assertIn(
            "guardrail_historical_one_off_performance_disclosure",
            result["matched_rule_keys"],
        )

    def test_new_sanction_in_performance_article_still_alerts(self) -> None:
        article = {
            "title": "인카금융서비스, 상반기 매출 증가",
            "description": (
                "금융감독원은 인카금융서비스에 모집질서 위반 과태료를 새로 부과했다고 "
                "통보했다."
            ),
        }
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertEqual(result["risk_event_type"], "sanction")

    def test_record_earnings_and_lowered_misconduct_rate_are_positive_not_negative(self) -> None:
        article = {
            "title": "인카금융서비스, 3분기 만에 작년 실적 97%… 누적 매출 9878억",
            "description": "인카금융서비스의 3분기 매출과 영업이익은 역대 최대 실적을 기록했다.",
            "body": "인카금융서비스는 내부통제관리부문을 중심으로 불완전판매율을 0.003%까지 낮추며 판매 품질을 개선했다.",
        }
        result = deterministic_risk.classify(article)
        self.assertFalse(result["alert_eligible"])
        self.assertEqual(result["suggested_tone"], "positive")
        self.assertIn("guardrail_sales_quality_improvement", result["matched_rule_keys"])

    def test_profit_decline_is_caution_but_actual_confirmed_sanction_still_negative(self) -> None:
        article = {"title": "인카금융서비스, 누적 매출 9878억 최대…분기 순익은 1%↓"}
        result = deterministic_risk.classify(article)
        self.assertFalse(result["alert_eligible"])
        self.assertEqual(result["suggested_tone"], "caution")
        article["body"] = "금융위원회는 인카금융서비스의 부당승환계약에 과태료를 부과하고 지난달 기관경고를 확정했다."
        result = deterministic_risk.classify(article)
        self.assertTrue(result["alert_eligible"])
        self.assertEqual(result["suggested_tone"], "negative")

    def test_falsified_low_misconduct_rate_is_not_a_quality_improvement(self) -> None:
        result = deterministic_risk.classify({
            "title": "인카금융서비스 판매 관리 점검",
            "body": "인카금융서비스는 허위 서류로 불완전판매율을 0.003%까지 낮춰 보고한 위반 사실이 적발됐다.",
        })
        self.assertTrue(result["alert_eligible"])

    def test_earnings_direction_belongs_to_named_subject_not_a_peer_or_product_rank(self) -> None:
        for title in (
            "한금서, 순익 급감에도 GA 1위 수성…인카금융 맹추격",
            "주요 GA 8월 실적, 전월比 1.9%↓…인카금융서비스 설계사 증가폭 최대",
            "인카금융서비스 7월 생보사 실적 M/S…푸본현대생명 5계단 뛰어 1위",
        ):
            with self.subTest(title=title):
                self.assertIsNone(deterministic_risk.financial_performance_tone({"title": title}))
        self.assertEqual(deterministic_risk.financial_performance_tone({
            "title": "[더벨][보험경영분석] 인카금융, 매출 고성장 속 이익률 후퇴"
        }), "caution")


class SourceAttributionReplayTests(unittest.TestCase):
    def test_operating_news_does_not_inherit_tone_from_policy_or_promotion(self):
        title = "인카금융서비스, 부회장 승진 및 조직개편…현장경영 강화"
        for preview in ("", "분급제에 대응하고 성장 역량을 확보한다고 밝혔다."):
            item = {"title": title, "description": preview}
            ctx = analyzer.apply_context_safety_guardrails(item)
            self.assertEqual((ctx["category"],ctx["tone"]), ("own","neutral"))
            item["body"] = "금감원이 인카금융서비스에 과태료를 부과했다."
            self.assertTrue(analyzer.apply_context_safety_guardrails(item)["alert_eligible"])

    def test_quotes_only_attribute_a_direct_move_to_own_stock(self):
        for move, tone in [("현대해상↓·인카금융서비스↑","positive"),
                           ("타사 4% 급등…인카 2.8% 하락","caution"),
                           ("인카 2.8% 급등·다른 종목 5% 급락","positive")]:
            row = {"title":"[보험주 마감시황] "+move}
            ctx = analyzer.apply_context_safety_guardrails(row)
            self.assertEqual((ctx["tone"],ctx["category"],ctx["own_mentioned"]), (tone,"own",True))
        self.assertIsNone(analyzer.routine_company_signal({"title":"[보험주 마감시황] 인카 보합·타사 1위 급등"}))

    def test_staff_charity_requires_explicit_affiliation(self):
        item = {"title": "복지관, 인카나누미 후원금 전달 받아", "keyword":"인카금융서비스"}
        self.assertFalse(deterministic_risk.social_contribution_evidence(item))
        item["description"] = "인카나누미는 인카금융서비스(주)의 사내 봉사단체다."
        ctx = analyzer.apply_context_safety_guardrails(item)
        self.assertEqual((ctx["category"],ctx["tone"]), ("own","positive"))

    def test_report_period_comparison_requires_the_entire_prior_year(self):
        prefix = "인카금융서비스, 3분기 누적 매출 100억원…"
        self.assertEqual(deterministic_risk.financial_performance_tone({"title":prefix+"전년 연간 실적의 96%"}), "positive")
        self.assertIsNone(deterministic_risk.financial_performance_tone({"title":prefix+"전년 동기의 96%"}))

    def test_public_criticism_needs_a_company_actor(self):
        for title in ("인카금융서비스, 법위반 보험모집 일삼아…소비자 부담",
                      "국감 뭇매 맞은 인카금융서비스…친인척 회사 무담보 차입"):
            item = {"title": title}
            self.assertTrue(deterministic_risk.classify(item)["alert_eligible"])
            self.assertTrue(classification_normalizer.normalize_article(item)["alert_eligible"])
            self.assertTrue(negative_watch.direct_negative_articles([item]))
        for title in ("인카금융서비스, 불법 보험모집 예방 교육",
                      "인카금융서비스, 법위반 보험모집 일삼았다는 주장 반박",
                      "국감 질타 받은 다른 회사, 인카금융서비스와 비교"):
            self.assertFalse(deterministic_risk.classify({"title": title})["alert_eligible"])

    def test_byline_ends_a_deck_but_does_not_hide_new_body_evidence(self):
        item = {"title":"인카금융서비스, 분기 매출 증가…순익 1%↓",
                "description":"영업익 증가, 과태료 확정 [사진=인카금융서비스] [경제신문=김인 기자] 인카금융서비스가 매출을 발표했다."}
        self.assertFalse(deterministic_risk.classify(item)["alert_eligible"])
        item["body"] = "금감원은 인카금융서비스에 과태료를 별도로 부과했다."
        self.assertTrue(deterministic_risk.classify(item)["alert_eligible"])

    def test_owner_financing_is_not_shareholder_return_or_a_company_loss(self):
        row = {"title": "지분 전량 담보 잡힌 인카금융, 자사주 매입 후 개선 검증대"}
        ctx = analyzer.apply_context_safety_guardrails(row)
        self.assertEqual((ctx["tone"], ctx["alert_eligible"]), ("caution", False))
        self.assertTrue(ctx["classification_decision_path"]["review_required"])

    def test_market_share_table_subject_depends_on_breakdown_direction(self):
        for title, expected in [
            ("[8월 GA 생보사 실적 M/S] 굿리치…KDB생명 1위", "competitor"),
            ("[9월 GA 손보사 실적 M/S] 인카…삼성화재 1위", "own"),
            ("[8월 생보사 GA M/S] KDB생명…굿리치 1위", "industry"),
        ]:
            with self.subTest(title=title):
                row = dict(title=title, keyword="인카금융서비스")
                ctx = analyzer.apply_context_safety_guardrails(row)
                self.assertEqual((ctx["category"], ctx["tone"]), (expected, "neutral"))
                self.assertFalse(ctx["alert_eligible"])

    def test_channel_leader_has_the_same_role_in_rss_and_full_articles(self):
        prefix = "[9월 손보사 GA M/S] "
        for ranking, category in [
            ("굿리치…삼성화재 18% 1위", "competitor"),
            ("한화생명금융서비스…KB손보 20% 선두", "competitor"),
            ("현대해상…지에이코리아 1위 복귀", "competitor"),
            ("삼성화재…선두 수성, 굿리치", "competitor"),
            ("삼성화재…굿리치 1위, 상위 3사 점유율 40%", "industry"),
            ("현대해상…굿리치 11위 복귀", "industry"),
            ("현대해상…굿리치 1위 탈환 실패", "industry"),
            ("현대해상…굿리치 2위, 다른 기업 선두 탈환", "industry"),
            ("현대해상…상위 3사 중 첫 선두 탈환", "industry"),
            ("현대해상…인카금융서비스 1위 복귀", "own"),
        ]:
            title = prefix + ranking
            for description in (title + " - 보험전문지", "전월 대비 신계약 실적을 비교했다."):
                with self.subTest(ranking=ranking, description=description):
                    ctx = analyzer.apply_context_safety_guardrails(dict(title=title, description=description))
                    self.assertEqual(ctx["category"], category)
                    self.assertFalse(ctx["alert_eligible"])

    def test_rank_changes_belong_to_the_named_ga(self):
        prefix = "[10월 생보사 GA M/S] 푸본현대생명…"
        for headline, category, tone in [
            ("서울법인금융센터 5계단 상승 1위, 인카금융서비스 7위로 급락", "own", "caution"),
            ("타사 7위로 급락, 인카금융서비스 12.2% 선두 유지", "own", "positive"),
            ("인카금융서비스 11위, 타사 1위", "own", "neutral"),
            ("인카금융서비스…메트라이프생명 2위로, 라이나생명 7계단 상승", "own", "neutral"),
            ("인카 6.9% 2위, 에즈 7% 선두 탈환", "industry", "neutral"),
            ("인카 14.6% 2개월 연속 1위, 글로벌 2위", "own", "positive"),
            ("인카·프라임 20계단 안팎 수직상승", "own", "positive"),
            ("사랑모아·인카. 나란히 '10.7%' 1위ㆍ타사 2위", "own", "positive"),
            ("사랑모아·인카 10.7% 공동 1위", "own", "positive"),
            ("사랑모아·인카. 타사 10.7% 1위", "industry", "neutral"),
            ("인카 2위, 타사 하락", "industry", "neutral"),
        ]:
            with self.subTest(headline=headline):
                article = {"title": prefix + headline}
                ctx = analyzer.apply_context_safety_guardrails(dict(article))
                self.assertEqual((ctx["category"], ctx["tone"], ctx["alert_eligible"]), (category, tone, False))
                self.assertTrue(ctx["own_mentioned"])
                output = classification_normalizer.normalize_article(dict(article, tone="positive"))
                self.assertEqual((output["tone"], output["alert_eligible"]), (tone, False))
        for credit in ("[자료=인카]", "[사진=인카금융서비스]"):
            article = {"title": prefix + "타사 1위 " + credit, "keyword": "인카금융서비스"}
            ctx = analyzer.apply_context_safety_guardrails(article)
            self.assertFalse(ctx["own_mentioned"])
            self.assertNotEqual(ctx["category"], "own")

    def test_comparison_is_reviewed_and_independent_sanction_still_alerts(self):
        headline = "다른 대형 GA 등록취소, 비례원칙 쟁점"
        background = "인카금융서비스 사안이 기관경고와 과태료로 마무리된 것과 비교하면 해당 GA에는 다른 처분이다."
        fresh = "금감원은 인카금융서비스에 별도로 과징금을 부과했다."
        article = {"title": headline, "body": background}
        ctx = analyzer.apply_context_safety_guardrails(dict(article))
        self.assertEqual((ctx["category"], ctx["tone"], ctx["alert_eligible"]), ("regulation", "caution", False))
        self.assertTrue(ctx["classification_decision_path"]["review_required"])
        self.assertTrue(ctx["own_mentioned"])
        stale = dict(article, category="own", tone="negative", alert_eligible=True, classification_evidence=background)
        self.assertFalse(classification_normalizer.normalize_article(stale)["alert_eligible"])
        self.assertFalse(negative_watch.direct_negative_articles([deepcopy(stale)]))
        for body in (background + " " + fresh, fresh + " " + background, background[:-1] + " 그러나 " + fresh):
            with self.subTest(body=body):
                new = analyzer.apply_context_safety_guardrails(dict(article, body=body))
                self.assertTrue(new["alert_eligible"])
                self.assertIn("과징금", new["evidence"])

    def test_date_alone_does_not_suppress_discovery(self):
        article = {"title": "검사 결과 공개", "body": "인카금융서비스에는 지난달 과징금 5억원이 부과됐다."}
        self.assertTrue(deterministic_risk.classify(article)["alert_eligible"])

    def test_earnings_release_is_not_the_sport_named_in_an_expense_note(self):
        row = {"title": "규제 재편 속 인카금융서비스, 상반기 매출 6400억 역대 최대",
               "description": "인카금융서비스가 상반기 매출 역대 최대를 기록했다.",
               "body": "인카금융서비스는 더헤븐 마스터즈 대회 운영비를 일회성 비용으로 반영했다."}
        for ctx in (analyzer.apply_context_safety_guardrails(dict(row)),
                    classification_normalizer.normalize_article(dict(row, category="sponsorship", tone="neutral"))):
            self.assertEqual((ctx["category"], ctx["tone"], ctx["alert_eligible"]), ("own", "positive", False))
        tournament = dict(row, title="인카금융서비스 더헤븐 마스터즈, 우승 확정")
        self.assertTrue(analyzer.is_own_sponsored_sports_article(tournament))

    def test_commission_hearing_requires_actor_terms_and_actual_criticism(self):
        title = "청년 설계사 수수료 국감 쟁점"
        clause = "인카금융서비스는 설계사에게 지급한 수수료의 120%를 환수하는 조항으로 국정감사에서 질타를 받았다."
        good = deterministic_risk.classify({"title": title, "description": clause})
        self.assertTrue(good["alert_eligible"])
        self.assertIn("risk_own_criticized_commission_recovery", good["matched_rule_keys"])
        for text in [clause.replace("120%", "100%"), clause.replace("질타를 받았다", "논의됐다"),
                     clause.replace("조항으로", "조항을 폐지했으며"),
                     clause.replace("설계사에게", "타사가 설계사에게"),
                     clause.replace("질타를 받았다", "질타를 받지 않았다")]:
            with self.subTest(text=text):
                self.assertFalse(deterministic_risk.classify({"title": title, "description": text})["alert_eligible"])

    def test_body_limit_prioritizes_original_preview_without_reordering_results(self):
        general = {"title": "GA 업계 금감원 검사", "keyword": "인카금융서비스", "link": "https://example.org/1"}
        own = {"title": "설계사 환수 국감 도마", "description": "인카금융서비스는 120% 환수 조항을 운용한다.",
               "link": "https://example.org/2"}
        items = [general, own]
        with patch.dict("os.environ", {"ARTICLE_BODY_ENRICH_LIMIT": "1"}), \
                patch.object(news_collector, "fetch_article_html", return_value=("", "")) as fetch:
            news_collector.enrich_sensitive_article_bodies(items)
            fetch.assert_called_once_with(own["link"], timeout=6)
            self.assertIs(items[0], general)
            fetch.reset_mock()
            joined = {"title": "[국감] GA인카 '120% 수수료 환수' 도마", "link": "https://example.org/3"}
            news_collector.enrich_sensitive_article_bodies([general, joined])
            fetch.assert_called_once_with(joined["link"], timeout=6)
            self.assertFalse(deterministic_risk.classify(joined)["alert_eligible"])
            self.assertEqual(news_collector._body_review_priority({"title": "국감 GA인카드 제재"}), 2)
            fetch.reset_mock()
            general["_body_revalidation_required"] = True
            news_collector.enrich_sensitive_article_bodies(items)
            fetch.assert_called_once_with(general["link"], timeout=6)

    def test_shareholder_return_requires_own_approved_action(self):
        for tail, confirmed in [
            ("70억 자사주 매입 후 80% 소각... 주주환원 강화", True),
            ("56억 규모 자기주식 소각 결정", True),
            ("자사주 매입 검토…주주환원 요구", False),
            ("자기주식 소각 결정 철회", False),
            ("자사주 소각분 변경상장", False),
            ("에이플러스에셋의 자사주 소각 결정 논평", False),
            ("자사주 매입…임직원 보상", False),
        ]:
            with self.subTest(tail=tail):
                article = {"title": "인카금융서비스, " + tail}
                self.assertEqual(analyzer.is_confirmed_shareholder_return(article), confirmed)
                if confirmed:
                    out = analyzer.apply_context_safety_guardrails(dict(article))
                    self.assertEqual((out["tone"], out["alert_eligible"]), ("positive", False))
                    self.assertEqual(classification_normalizer.normalize_article(article)["tone"], "positive")
                    out = analyzer.apply_context_safety_guardrails(
                        dict(article, body="금감원은 인카금융서비스에 과징금을 부과했다."))
                    self.assertEqual((out["tone"], out["alert_eligible"]), ("negative", True))

    def test_monthly_table_never_erases_real_alert_or_manual_correction(self):
        article = {"title": "[10월 생보사 GA M/S] 신한라이프…인카금융서비스 1위",
                   "body": "금감원은 인카금융서비스에 신규 과징금을 부과했다."}
        auto = classification_normalizer.normalize_article(article)
        self.assertEqual((auto["category"], auto["tone"], auto["alert_eligible"]), ("own", "negative", True))
        manual = dict(article, raw={"_feedback_applied": True}, tone="caution", alert_eligible=False)
        self.assertEqual(classification_normalizer.normalize_article(manual), manual)


class FinancialRiskPolicyTests(unittest.TestCase):
    cases = json.loads((Path(__file__).parent / "fixtures" / "financial_risk_cases.json").read_text(encoding="utf-8"))

    def tearDown(self):
        analyzer.configure_context_rules([])

    def test_source_bound_financial_losses_and_counterexamples(self):
        for case in self.cases:
            with self.subTest(case=case["name"]):
                article = deepcopy(case["article"])
                decision = deterministic_risk.classify(article)
                self.assertEqual(decision["alert_eligible"], case["alert"])
                if case.get("financial"):
                    self.assertIn("risk_alert_own_financial_loss", decision["matched_rule_keys"])
                if case["alert"]:
                    self.assertEqual(decision["suggested_tone"], "negative")
                    self.assertTrue(decision["evidence"])
                    self.assertFalse(analyzer.is_own_sponsored_sports_article(article))
                if "sports" in case:
                    self.assertEqual(analyzer.is_own_sponsored_sports_article(article), case["sports"])
                    if case["sports"]:
                        self.assertEqual(analyzer.categorize(article), "sponsorship")

    def test_stale_sponsorship_cache_cannot_suppress_direct_loss(self):
        article = deepcopy(self.cases[0]["article"])
        context = analyzer.apply_context_safety_guardrails(article, {
            "category": "sponsorship", "tone": "neutral", "provider": "news_articles_cache",
        })
        self.assertEqual((context["category"], context["tone"]), ("own", "negative"))
        self.assertTrue(context["alert_eligible"])

    def test_storage_and_static_normalization_keep_the_same_source_decision(self):
        article = deepcopy(self.cases[0]["article"])
        article.update(_category="sponsorship", _tone="neutral", _ai_context={"category": "sponsorship", "tone": "neutral"})
        for stored in (
            supabase_store.normalize_article(deepcopy(article), {"date": "2026-12-08", "window": {"slot": "08"}}),
            classification_normalizer.normalize_article(deepcopy(article)),
        ):
            self.assertEqual((stored["category"], stored["tone"]), ("own", "negative"))
            self.assertTrue(stored["alert_eligible"])
        selected = negative_watch.direct_negative_articles([deepcopy(article)])
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["_tone"], "negative")

    def test_financial_portal_snippet_is_eligible_for_body_and_full_title_enrichment(self):
        article = deepcopy(self.cases[1]["article"])
        self.assertTrue(news_collector.should_enrich_article_body(article))

    def test_financial_assets_get_body_review_without_a_known_loss_keyword(self):
        article = {"title": "인카금융서비스 볼링 채널 투자 검토", "description": "인카금융서비스는 공모자금의 사용 계획을 설명했다."}
        self.assertTrue(news_collector.should_enrich_article_body(article))
        self.assertFalse(deterministic_risk.classify(article)["alert_eligible"])
        self.assertFalse(analyzer.is_own_sponsored_sports_article(article))

    def test_sponsorship_primary_story_keeps_its_track_with_financial_background(self):
        article = {"title": "인카금융서비스, 슈퍼볼링 대회 후원", "description": "인카금융서비스는 볼링 대회를 후원한다.",
                   "body": "인카금융서비스는 볼링 대회를 개최했다. 인카금융서비스는 과거 상장 공모자금을 확보했다."}
        self.assertTrue(analyzer.is_own_sponsored_sports_article(article))
        self.assertEqual(analyzer.categorize(article), "sponsorship")
        self.assertFalse(deterministic_risk.classify(article)["alert_eligible"])


class CompanyCreditReferenceTests(unittest.TestCase):
    cases = json.loads((Path(__file__).parent / "fixtures" / "company_credit_references.json").read_text(encoding="utf-8"))

    def test_only_editorial_mentions_count_as_own(self):
        for case in self.cases:
            with self.subTest(case=case["name"]):
                article = case["article"]
                self.assertEqual(analyzer.is_own_article(article), case["own"])
                self.assertEqual(deterministic_risk.contains_own_source(article), case["own"])
                decision = deterministic_risk.classify(article)
                if case.get("alert"):
                    self.assertTrue(decision["alert_eligible"])
                if not case["own"]:
                    self.assertFalse(decision["alert_eligible"])
                    self.assertEqual(decision["own_role"], "absent")

    def test_truncated_credit_does_not_hide_a_separate_event(self):
        for end in ("", "...", "…"):
            row = {"title": "운전자보험 비교", "body": "※자료협조: 인카금융서비스상품전략연구" + end}
            self.assertFalse(analyzer.apply_context_safety_guardrails(dict(row))["own_mentioned"])
            row["description"] = "인카금융서비스는 보험모집 위반으로 과태료 처분을 받았다."
            self.assertTrue(analyzer.apply_context_safety_guardrails(dict(row))["alert_eligible"])

    def test_past_criticism_and_corrective_plan_do_not_mask_fresh_events(self):
        row = {"title": "대형 GA 감독 현황",
               "description": "의원은 인카금융서비스 지급액 대비 최대 120% 환수 규정과 본사 관리책임을 지적한 바 있다."}
        self.assertTrue(analyzer.apply_context_safety_guardrails(dict(row))["alert_eligible"])
        row["body"] = "인카금융은 환수액을 지급액 이내로 제한하는 개선 계획을 제출했다."
        ctx = analyzer.apply_context_safety_guardrails(dict(row))
        self.assertFalse(ctx["alert_eligible"])
        self.assertEqual(ctx["tone"], "caution")
        row["body"] += " 금감원은 오늘 인카금융서비스에 과징금을 부과했다."
        self.assertTrue(analyzer.apply_context_safety_guardrails(dict(row))["alert_eligible"])

    def test_brief_ga_alias_requires_company_context(self):
        row = {"title": "독립 보험대리점 브랜드평판 분석…인카·에이플러스·프라임"}
        ctx = analyzer.apply_context_safety_guardrails(row)
        self.assertTrue(ctx["own_mentioned"])
        self.assertEqual((ctx["category"], ctx["tone"]), ("own", "neutral"))
        unrelated = {"title": "인카 디지털, 암호화폐 해킹 조사 보고서"}
        self.assertEqual(analyzer.classify_own_role(unrelated), "absent")

    def test_credit_only_overrides_stale_company_flags_at_persistence_boundary(self):
        article = dict(self.cases[0]["article"])
        result = analyzer.apply_classification_contract(article, {
            "category": "own", "tone": "negative", "own_mentioned": True,
            "negative_target": "own", "evidence": "cached stale evidence",
        })
        self.assertFalse(result["own_mentioned"])
        self.assertEqual(result["provider"], "rules:source-credit-v1")
        self.assertEqual(result["classification_decision_path"]["own_reference_type"], "credit_only")
        self.assertNotEqual(result["category"], "own")
        self.assertFalse(result["alert_eligible"])
        stored = supabase_store.normalized_article_context(article)
        self.assertFalse(stored["own_mentioned"])
        self.assertEqual(stored["own_role"], "absent")

    def test_raw_body_and_cache_flags_cannot_reintroduce_a_credit(self):
        article = {"title": "보험 보장 비교", "raw": {"content": self.cases[0]["article"]["body"]},
                   "_ai_context": {"own_mentioned": True, "category": "own"}}
        self.assertFalse(analyzer.is_own_article(article))
        self.assertFalse(supabase_store.normalized_article_context(article)["own_mentioned"])
        stored = supabase_store.normalize_article(article, {"date": "2026-12-07", "window": {"slot": "13"}})
        self.assertEqual(stored["classification_provider"], "rules:source-credit-v1")
        self.assertFalse(stored["raw"]["_ai_context"]["own_mentioned"])

    def test_real_charitable_activity_updates_primary_category_and_tone(self):
        article = dict(self.cases[5]["article"], category="other", tone="neutral")
        stored = supabase_store.normalized_article_context(article)
        self.assertTrue(stored["own_mentioned"])
        self.assertEqual(stored["own_role"], "primary")
        self.assertEqual(article["category"], "own")
        self.assertEqual(article["tone"], "positive")

    def test_old_archive_company_category_cannot_restore_a_credit_as_company_news(self):
        article = dict(self.cases[0]["article"], _category="own", _tone="negative",
                       _ai_context={"category": "own", "tone": "negative", "own_mentioned": True})
        stored = supabase_store.normalize_article(article, {"date": "2026-12-07", "window": {"slot": "13"}})
        self.assertEqual(stored["category"], "industry")
        self.assertEqual(stored["tone"], "neutral")
        self.assertFalse(stored["own_mentioned"])
        self.assertEqual(stored["raw"]["_ai_context"]["category"], "industry")
        self.assertIn("자료협조", stored["raw"]["body"])


if __name__ == "__main__":
    unittest.main()
