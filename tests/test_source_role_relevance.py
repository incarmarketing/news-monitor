import unittest

import analyzer
import classification_normalizer
import insurance_scope


class SourceRoleRelevanceTests(unittest.TestCase):
    def assert_scope(self, title, lead, category, tone):
        ctx = analyzer.apply_context_safety_guardrails(dict(title=title, description=lead))
        self.assertEqual((ctx["category"], ctx["tone"]), (category, tone), title)
        self.assertFalse(ctx["alert_eligible"])

    def test_actions_outweigh_coincidental_terms(self):
        for title, lead, category, tone in (
            ("시청, 공공 공사손해보험 의무가입 확대", "", "regulation", "caution"),
            ("보험사 위험관리 정보 금융당국 공시체계 개편", "", "regulation", "caution"),
            ("금감원, GA 위탁 관리 강화 주문", "", "regulation", "caution"),
            ("보험사 가용자본 3조 감소, 건전성 악화", "", "industry", "caution"),
            ("손보사 킥스 2분기째 하락", "", "industry", "caution"),
            ("교보생명 후순위채 수요예측 미달", "", "industry", "caution"),
            ("한화손보 보험사기 예방 공로로 금감원장상 수상", "", "industry", "neutral"),
            ("표준해약공제액과 계약체결비용 비교", "", "regulation", "neutral"),
            ("계약체결비용 표준해약공제액 이내로 한도 축소", "", "regulation", "caution"),
            ("GA 계약체결비용 표준해약공제액 상한 파장", "", "regulation", "caution"),
            ("태풍에 차량 수백 대 침수", "손해보험사 10곳에 피해 접수 356대", "industry", "caution"),
            ("은행 뉴스브리핑, 은행권 현황", "한화손해보험이 농가 전용 화재보험을 출시했다.", "industry", "neutral"),
            ("유통업계 납품대금 정산 기한", "지급보증보험: 계약상의 지급을 보장하는 보험", "other", "neutral"),
        ):
            with self.subTest(title=title):
                self.assert_scope(title, lead, category, tone)

    def test_fraud_prevention_awards_are_not_regulatory_actions(self):
        lead = "보험사기 적발 금액과 건수 등 평가에서 손해보험 부문 최우수 기관으로 선정됐다."
        for title in (
            "메리츠화재, 보험사기 방지·적발 역량…금감원장상 회사·직원 동시 수...",
            "메리츠화재, 보험사기 방지·적발 역량…금감원장상 회사·직원 동시 수상",
            "메리츠화재, 1127억원대 백내장 보험사기 적발…금감원장상 2관왕",
            "메리츠화재, 금감원장상 수상…보험사기 대응 공로",
            "신한라이프, 조직적 보험사기 다수 적발로 금융감독원장상 수상",
            "신한라이프 '금감원장상', AI·빅데이터 활용 보험사기 잡아",
        ):
            with self.subTest(title=title):
                self.assert_scope(title, lead, "industry", "neutral")
                row = classification_normalizer.normalize_article({
                    "title": title, "description": lead, "_tone": "caution", "_category": "regulation",
                })
                self.assertEqual((row["_category"], row["_tone"]), ("industry", "neutral"))
                self.assertIn("포상", row["classification_reason"])
                self.assertFalse(row["own_mentioned"])

    def test_fraud_award_must_not_hide_real_incidents(self):
        for title in (
            "메리츠화재, 보험사기 방지 금감원장상 수상 뒤 제재",
            "신한라이프 직원 보험사기 적발로 금감원장상 취소",
            "메리츠화재, 보험사기 방지 금감원장상 수상자 연루 의혹",
            "금감원, 메리츠화재 직원 보험사기 적발 후 수사 의뢰",
            "금감원, 신한라이프 보험사기 대응 실태 점검",
            "메리츠화재 보험사기 대응 논란, 금감원장 상대 소송",
        ):
            with self.subTest(title=title):
                self.assert_scope(title, "이전 수상 기사에서 금감원장상 수상 이력이 소개됐다.",
                                  "regulation", "caution")

    def test_unverified_or_replaced_body_cannot_supply_court_finding(self):
        from article_body import replace_source_fields
        title = "보험료 환급, 해지권 소멸 기준은?"
        url = "https://example.com/story"
        row = replace_source_fields({"link": url}, title=title, description=title,
                                    body="대법원 판결로 해지권 소멸이 확인됐다.", method="explicit_body", source_url=url)
        raw = dict(row["raw"], link=url)
        article = dict(title=title, link=url, body=row["body"], raw=raw, description=title)
        self.assertEqual(analyzer.insurance_headline_focus(article), ("regulation", "caution"))
        for change in (dict(link=url + "/different"), dict(body="대법원 판결: 변경된 본문"),
                       dict(raw={**raw, "_body_scope": {}})):
            self.assertNotEqual(analyzer.insurance_headline_focus({**article, **change}), ("regulation", "caution"))

    def test_channel_caption_does_not_override_named_subject(self):
        self.assertFalse(analyzer._digest_insurance_product(
            "[은행 단신] B은행 자산 보고서 발간",
            "우리손해보험은 농가 화재보험을 마련했고, 우리캐피탈은 원금 상환을 유예했다. □ B은행 현황"))
        for subject, expected in (("삼성생명", "industry"), ("KB라이프", "industry"),
                                  ("삼성생명금융서비스", "competitor"), ("가온에셋", "competitor")):
            title = f"[1월 GA 생보사 실적 M/S] {subject}…상위 세 곳 비중 확대"
            self.assert_scope(title, "", expected, "neutral")
        self.assert_scope("[2월 GA 생보사 실적 M/S] 교보생명…인카금융서비스 15.3% 독주", "", "own", "positive")

    def test_reversals_and_real_accidents_are_not_guidance(self):
        for title in ("공공 공사손해보험 의무가입 확대 철회", "공사손해보험 가입 의무 없어",
                      "보험사 공사손해보험 특약 보장 확대", "금융당국 보험사 공시체계 개편설 부인"):
            self.assertIsNone(insurance_scope.insurance_measure(title, "", carrier=False, ga=False))
        for title in ("보험사기 방지 포상 취소, 사기 혐의 기소", "삼성화재 보험사기 예방 수상 뒤 제재"):
            self.assertIsNone(insurance_scope.insurance_measure(title, "", carrier=True, ga=False))
        self.assertNotEqual(analyzer._insurer_financial_tone("보험사 지급여력비율 하락 뒤 회복"), "caution")

    def test_sales_inspections_are_not_workshops_or_volume_checks(self):
        for title, lead, category, tone in (
            ("당국, 단기납 종신보험 판매 현장점검", "", "regulation", "caution"),
            ("금감원, 저축성보험 판매 실태 검사 착수", "", "regulation", "caution"),
            ("금융당국, 보험대리점의 연금보험 판매 관행 집중 점검", "", "regulation", "caution"),
            ("금융당국, 종신보험 판매 점검 계획 없어", "확정한 적 없다고 설명했다.", "regulation", "neutral"),
            ("금감원 주간 일정…대출중개법인 간담회", "보험 관련 발표는 없다.", "other", "neutral"),
            ("금감원, 연금보험 판매 시스템 점검", "전산 장애 예방을 위한 시스템 유지보수다.", "regulation", "neutral"),
            ("금감원, 종신보험 판매량 점검", "생보사별 판매 통계를 공개했다.", "regulation", "neutral"),
            ("종신보험 판매 점검표 배포", "보험사 영업 교육 과정에서 활용한다.", "industry", "neutral"),
        ):
            with self.subTest(title=title):
                ctx = analyzer.apply_context_safety_guardrails(dict(title=title, description=lead))
                self.assertEqual((ctx["category"], ctx["tone"]), (category, tone))
                self.assertFalse(ctx["alert_eligible"])
        article = dict(title="금감원 주간 일정", description="09:00 대출중개법인 워크숍, 14:00 보험사 과징금 의결")
        self.assertNotIn("일정표", analyzer.source_role_noise_reason(article))

    def test_regulator_ad_finding_requires_an_actual_insurance_event(self):
        for title in ("금융당국, 연금보험 허위 광고 10건 적발", "금감원, 생보사 부당광고 적발", "금감원, 보험사 부당광고 적발…추가 피해 없어"):
            with self.subTest(title=title):
                row = dict(title=title, description="")
                self.assertEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))
                self.assertFalse(analyzer.apply_context_safety_guardrails(row)["alert_eligible"])
        for title, lead in (
            ("금감원, 생보사 허위 광고 적발 사실 없어", ""),
            ("금감원, 저축성보험 허위 광고 적발 훈련", ""),
            ("금감원, 종신보험 과장 광고 적발", "금감원은 적발한 적이 없다고 밝혔다."),
            ("금감원, 신용카드 부당광고 적발", ""),
            ("생보사 부당광고 적발 방안 논의", "금감원이 연수를 준비한다."),
        ):
            self.assertFalse(insurance_scope.confirmed_insurance_ad_finding(title, lead))

    def test_agency_abbreviation_is_not_an_insurance_product_or_publisher(self):
        rule = dict(trigger_terms=["선관위", "신보"], required_terms=["신보"])
        for text in ("단기납 종신보험 7년납 해약환급률 비교", "생보 채널 소식 - 보험신보", "통신보안 점검", "신보험 상품 소개"):
            with self.subTest(text=text):
                self.assertFalse(analyzer.is_admin_agency_noise_text(text))
                self.assertFalse(analyzer.context_rule_matches(text, rule))
        for text in ("신보, 중소기업 자금 지원", "신보는 기업 보증을 확대한다", "지역신보의 특례 보증", "경기신보와 지원 협약"):
            with self.subTest(text=text):
                self.assertTrue(analyzer.is_admin_agency_noise_text(text))
                self.assertTrue(analyzer.context_rule_matches(text, rule))
        self.assertTrue(analyzer.context_rule_matches("신보와 종신보험", rule))
        self.assertTrue(analyzer.context_rule_matches("종신보험 비교", dict(trigger_terms=["비교"], exclude_terms=["신보"])))
        self.assertFalse(analyzer.context_rule_matches("신보의 보증 비교", dict(trigger_terms=["비교"], exclude_terms=["신보"])))
        self.assertFalse(analyzer.context_rule_matches("선관위와 종신보험", dict(rule, trigger_mode="all")))

    def test_product_rate_comparisons_do_not_override_sales_or_regulatory_events(self):
        for title, category, tone in (
            ("단기납 종신보험 5년납 환급률, 10년 시점 A사 121%·B사 119%", "industry", "neutral"),
            ("1월 저축성보험 10년 유지 시 해약환급률 104.8%", "industry", "neutral"),
            ("연금보험 7년납, 생보사별 환급률 비교", "industry", "neutral"),
            ("단기납 종신 5년납 해지 환급률 비교…한빛생명 119.1%, 새봄생명 118.2%", "industry", "neutral"),
            ("종신보험 환급률 인하…10년 시점 110%로", "industry", "caution"),
            ("금감원, 종신보험 10년 환급률 125% 과장 광고 적발", "regulation", "caution"),
            ("정기예금 5년 유지 시 중도해지 환급률 90%", "other", "neutral"),
            ("휴대전화 약정 3년 뒤 환급률 120% 비교", "other", "neutral"),
        ):
            with self.subTest(title=title):
                article = dict(title=title, description="※유튜브 채널", keyword="보험대리점")
                ctx = analyzer.apply_context_safety_guardrails(article)
                self.assertEqual((ctx["category"], ctx["tone"]), (category, tone))
                self.assertFalse(ctx["alert_eligible"])

    def test_confirmed_policy_boundaries(self):
        cases = (
            ("금융당국 이번주 일정",
             "수요일 대출중개법인 워크숍, 목요일 국회 정무위원회 출석.", "other", "neutral"),
            ("가입한 특약만 쏙…보험약관 얇아진다",
             "가입자가 읽기 편하도록 가입한 특약만 안내하는 맞춤형 약관을 배포한다.", "regulation", "neutral"),
            ("보험약관 얇아진다…가입한 특약만 전달",
             "금감원은 내년 3월까지 보험사가 중요 조문을 굵은 글씨로 표시하도록 의무화했다.", "regulation", "caution"),
            ("금융위, 보험 보장한도 규제 대상 확대",
             "금융위원회가 보험사의 보장한도 규제를 비경증 질환까지 확대한다.", "regulation", "caution"),
            ("한화생명 고객정보 유출 확인",
             "계약자 500명의 개인정보 유출이 실제 확인됐다.", "industry", "caution"),
            ("한화생명, 개인정보 유출 대응 모의훈련",
             "실제 정보 유출은 발생하지 않았다.", "industry", "neutral"),
            ("농협금융, 치매 돌봄 서비스 확대",
             "농협생명과 농협손해보험이 사업에 참여해 전국 지점에서 상담 창구를 운영한다.", "industry", "neutral"),
            ("금융노조, 임원 선거 규칙 위반으로 투표 무효",
             "손해보험사 노조 지부가 상급단체 선거에서 특정 후보에 대한 지지를 호소했다.", "other", "neutral"),
            ("보험주 마감시황, 손보주 강세",
             "삼성화재가 4.1% 상승했다. 인카금융서비스는 0.4% 내렸고 DB손해보험은 0.9% 올랐다.", "industry", "neutral"),
            ("[11월 GA 생보사 실적 M/S] 하나에셋, 한빛생명 점유율 35%",
             "하나에셋의 생보사별 판매실적을 분석했다.", "competitor", "neutral"),
            ("11월 대형 GA 30곳의 합산 신계약 실적 발표",
             "상위 GA 30개사가 판매한 보험사별 신계약을 합산했다.", "industry", "neutral"),
            ("대형 보험대리점 12개사 3분기 합산 매출 5조원",
             "기업별 판매실적을 합산한 결과다.", "industry", "neutral"),
            ("보험사 노조 지부, 상급단체 임원 선거 투표 무효",
             "후보 지지 문자 발송이 선거 규정을 위반했다.", "other", "neutral"),
            ("보험약관 얇아진다…가입한 특약만 전달",
             "금감원은 3월까지 중요 조문 표시를 권고했다. 보험사의 이행 의무는 없다.", "regulation", "neutral"),
            ("가입한 특약만 담는 보험약관",
             "내년 1분기부터 판매하는 신상품의 중요 조문 설명회를 연다.", "regulation", "neutral"),
        )
        for title, lead, category, tone in cases:
            with self.subTest(title=title, lead=lead):
                ctx = analyzer.apply_context_safety_guardrails(dict(title=title, description=lead))
                self.assertEqual((ctx["category"], ctx["tone"]), (category, tone))
                self.assertFalse(ctx["alert_eligible"])

    def test_election_does_not_hide_operational_disruption(self):
        for disruption in ("계약 업무가 중단됐다.", "보험금 지급에 차질이 생겼다.", "보험사의 선거 개입을 조사 중이다."):
            row = dict(title="금융노조, 임원 선거 투표 무효", description="손해보험사 노조 지부도 참여했다. " + disruption)
            self.assertNotIn("선거 참여자", analyzer.source_role_noise_reason(row))

    def test_ga_table_uses_the_population_not_the_number_of_carriers(self):
        for title, category, tone in (
            ("[10월 GA 생보사 실적 M/S] 한빛에셋…상위 3개사 합산 점유율 60%", "competitor", "neutral"),
            ("[10월 GA 생보사 실적 M/S] 대형 GA 20개사 합산 판매실적, 한빛생명 1위", "industry", "neutral"),
            ("[10월 GA 생보사 실적 M/S] GA 20개사 합산 판매실적 급감", "industry", "caution"),
            ("주요 GA 10월 평균 실적, 전월보다 15% 급감", "industry", "caution"),
            ("[상반기 공시] 대형 GA 12개사 평균 매출 32% 늘어", "industry", "neutral"),
            ("[10월 GA 생보사 실적 M/S] 인카금융서비스, 2위로 하락", "own", "caution"),
        ):
            with self.subTest(title=title):
                ctx = analyzer.apply_context_safety_guardrails(dict(title=title))
                self.assertEqual((ctx["category"], ctx["tone"]), (category, tone))
                self.assertFalse(ctx["alert_eligible"])
        for title in ("GA 1개사 평균 매출", "금감원, GA 20개사 합산 실적 허위 공시 제재"):
            self.assertFalse(insurance_scope.aggregate_ga_performance(title))

    def test_market_quote_list_does_not_hide_a_separate_action(self):
        row = dict(title="[보험주 종가] 보험주 6종목 하락",
                   description="종가 기준 삼성화재는 2.1%, 인카금융서비스는 0.3% 내렸다.")
        context = analyzer.apply_context_safety_guardrails(dict(row))
        self.assertEqual((context["category"], context["tone"]), ("industry", "neutral"))
        self.assertFalse(context["own_mentioned"])
        for body in ("금감원이 인카금융서비스에 허위계약으로 과징금을 부과했다.",
                     "인카금융서비스는 허위계약으로 과징금 처분을 받았다."):
            context = analyzer.apply_context_safety_guardrails(dict(row, body=body))
            self.assertTrue(context["own_mentioned"])
            self.assertTrue(context["alert_eligible"])
        self.assertTrue(analyzer.is_own_article(dict(row, title="보험주 종가, 인카금융서비스 하락률 1위")))

    def test_logistics_accident_and_transport_premium_are_distinct(self):
        row = dict(title="물류창고 화재로 배송 지연", description="보험사 관계자가 현장에 도착했다.")
        context = analyzer.apply_context_safety_guardrails(dict(row))
        self.assertEqual((context["category"], context["tone"]), ("other", "neutral"))
        self.assertTrue(analyzer.is_external_insurance_noise_article(
            dict(row, title="해운 물류비 급증, 선박 보험료 부담 가중")))
        self.assertFalse(analyzer.is_external_insurance_noise_article(
            dict(row, title="물류창고 화재, 보험금 지급 지연 논란")))

    def test_player_profile_is_not_a_new_sponsorship(self):
        row = dict(title="다승왕 인터뷰, 다음 시즌 목표는",
                   description="그는 지난 여름 인카금융 더헤븐 마스터즈에서 첫 우승을 차지했다.")
        context = analyzer.apply_context_safety_guardrails(dict(row))
        self.assertEqual((context["category"], context["own_mentioned"]), ("other", False))
        self.assertFalse(classification_normalizer.normalize_article(dict(row))["own_mentioned"])
        for title in ("인카금융 더헤븐 마스터즈 현장 인터뷰", "다음 시즌 대회 후원 계약 체결"):
            self.assertTrue(analyzer.is_own_sponsored_sports_article(dict(row, title=title)))
        self.assertTrue(analyzer.is_own_article(dict(
            row, body="인카금융서비스가 지역 복지관에 후원금을 전달했다.")))

    def test_regulator_warning_mentions_a_concrete_fraud_method(self):
        def focus(title):
            return analyzer.insurance_headline_focus(
                dict(title=title, source="금융감독원", regulator_department="소비자보호"))
        self.assertEqual(focus("고의 충돌로 표적 사고 유발, 자동차보험사기 예방 수칙"), ("regulation", "caution"))
        self.assertEqual(focus("가상 고의 충돌 훈련, 자동차보험사기 예방 수칙"), ("regulation", "neutral"))
        self.assertEqual(focus("자동차보험사기 예방 교육"), ("regulation", "neutral"))

    def test_insurer_funding_requires_an_amount_and_commitment(self):
        title = "금융그룹 증안펀드 규모 논의"
        lead = "기존 약정액은 한빛은행 300억원, 한빛생명·한빛손해보험 200억원이다."
        self.assertTrue(insurance_scope.insurer_funding_commitment(title, lead))
        self.assertFalse(insurance_scope.insurer_funding_commitment(title, lead + " 실제 출자는 철회됐다."))
        self.assertFalse(insurance_scope.insurer_funding_commitment(
            title, "한빛생명은 회의에 참석했다. 한빛은행의 출자액은 300억원이다."))
        self.assertFalse(insurance_scope.insurer_funding_commitment(
            title, "참석자: 한빛생명 2명, 한빛은행 3명. 약정액은 1조원이다."))

    def test_industry_comparisons_and_editorials_are_not_new_rules(self):
        compare = dict(title="생보와 손보 신계약 수수료 비교, 판매량과 수익 순위 엇갈려")
        self.assertEqual(analyzer.insurance_headline_focus(compare), ("industry", "neutral"))
        column = dict(title="[칼럼] 보험업계의 상생 방안", description="판매수수료 과열과 경쟁 부담을 줄여야 한다.")
        self.assertEqual(analyzer.insurance_headline_focus(column), ("industry", "caution"))
        for row in (compare, column):
            self.assertNotEqual(analyzer.insurance_headline_focus(
                dict(row, title="금감원, 수수료 상한 개정 " + row["title"])), ("industry", "neutral"))

    def test_selection_rumour_needs_evidence_of_operational_delay(self):
        title = "차기 생명보험협회장 인선 안갯속"
        for lead, tone in [
            ("보험사에서는 후임 후보 교체설이 이어지고 있다.", "neutral"),
            ("현 회장 임기 만료에도 후임 인선이 지연되고 있다.", "caution"),
        ]:
            with self.subTest(lead=lead):
                row = dict(title=title, description=lead)
                self.assertEqual(analyzer.insurance_headline_focus(row), ("industry", tone))

    def test_company_as_workplace_is_not_an_insurance_event(self):
        for lead in ("생명보험지부에서 선거 규정 위반으로 투표가 무효가 됐다.",
                     "생명보험지부의 선거운동이 규정을 위반해 투표가 무효 처리됐다."):
            row = dict(title="노총 선관위, 임원 선거 지부 투표 무효", description=lead)
            self.assertIn("선거 참여자", analyzer.source_role_noise_reason(row))
            row["description"] += " 이와 관련해 보험사의 선거 개입도 조사 중이다."
            self.assertNotIn("선거 참여자", analyzer.source_role_noise_reason(row))
        trial = dict(title="보험사 CEO 살해범 재판", description="피고인이 재판부에 탄원서를 냈다.")
        self.assertIn("직장", analyzer.source_role_noise_reason(trial))
        trial["description"] += " 보험금 지급 거절 분쟁이 쟁점이다."
        self.assertNotIn("직장", analyzer.source_role_noise_reason(trial))

    def test_oversight_requires_an_applicable_instruction(self):
        title = "금감원, 투자상품 판매 기준 강화"
        lead = "금융회사에 판매 전 손실 위험 설명과 내부통제를 요구한다."
        self.assertTrue(insurance_scope.cross_sector_policy(title, lead))
        for other, body in [(title, lead + " 보험업권은 제외된다."),
                            (title + " 철회", lead), (title, "은행만 적용된다."),
                            ("금감원, 투자상품 판매 실적 발표", lead)]:
            with self.subTest(title=other, lead=body):
                self.assertFalse(insurance_scope.cross_sector_policy(other, body))
        for suffix, role in [("부가 서비스 위반", True), ("휴대폰 보험 불완전판매", False)]:
            row = dict(title="통신사 대리점 " + suffix, description="가입 과정에서 계약 위반을 조사한다.")
            self.assertEqual("통신 상품" in analyzer.source_role_noise_reason(row), role)

    def test_product_guidance_and_actual_harm_are_distinct(self):
        focus = analyzer.insurance_headline_focus
        for title, lead in [
            ("보험약관 얇아진다, 가입한 특약만 담는다", "생명보험 약관을 간소화한다."),
            ("실손24 미청구 보험금 찾기", "금감원은 청구 조회 절차를 안내했다."),
            ("저축성보험 만기 때 연금 전환 가능", "내년 1월부터 시행된다."),
        ]:
            with self.subTest(title=title):
                self.assertEqual(focus(dict(title=title, description=lead)), ("regulation", "neutral"))
                self.assertNotEqual(focus(dict(title=title + " 피해 논란", description=lead)),
                                    ("regulation", "neutral"))
        agreed = "생보사, 즉시연금 분쟁 종결과 자율보상"
        self.assertEqual(focus(dict(title=agreed)), ("industry", "caution"))
        self.assertNotEqual(focus(dict(title="금감원 제재, " + agreed)), ("industry", "caution"))

    def test_publisher_suffix_does_not_supply_sector_evidence(self):
        for separator in (" - ", "&nbsp;&nbsp;", "\xa0\xa0"):
            row = dict(title="자본시장 위원회 출범 - 보험저널", source="보험저널",
                       description="자본시장 위원회 출범" + separator + "보험저널")
            with self.subTest(separator=separator):
                self.assertNotIn("보험", analyzer.article_summary_text(row))
                self.assertEqual(analyzer.categorize(row), "other")
                self.assertTrue(row["description"].endswith("보험저널"))
                row["title"] = "평생 연금으로 노후 설계 - 보험저널"
                self.assertEqual(analyzer.categorize(row), "industry")
        self.assertIn("보험저널", analyzer.article_summary_text(
            dict(title="매체 동향", description="오늘 만난 보험저널", source="보험저널")))

    def test_governance_is_not_a_volleyball_match(self):
        row = dict(title="금융위, 금융회사 지배구조 개선안 공개",
                   description="전 금융회사에 독립이사 제도를 도입한다.")
        self.assertEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))
        self.assertFalse(analyzer.GENERAL_SPORTS_NOISE_RE.search(row["title"]))
        for title in ("남자 배구, KB손해보험 상대 경기", "V-리그 KB손해보험 복귀전"):
            self.assertTrue(analyzer.source_role_noise_reason(dict(title=title)))

    def test_financial_results_and_offsetting_recovery(self):
        for title in ("생보사, 신계약 12% 뚝", "한화생명, 투자 손실로 적자 전환",
                      "손보사 가용자본 2조 감소", "보험사 인수 불발"):
            with self.subTest(title=title):
                self.assertEqual(analyzer.insurance_headline_focus(dict(title=title)), ("industry", "caution"))
        for title in ("보험사 적자 규모 축소", "한화생명, 투자손실에도 순익 성장",
                      "한화생명, 흑자 전환으로 적자 탈출"):
            with self.subTest(title=title):
                self.assertNotEqual(analyzer.insurance_headline_focus(dict(title=title)), ("industry", "caution"))

    def test_insurer_operating_a_channel_is_not_an_agency(self):
        for title, lead, category in [
            ("iM라이프, GA영업 조직 책임자 위촉", "", "industry"),
            ("KB라이프, GA 내부통제 지원 세미나 주최", "", "industry"),
            ("신입 보험설계사 육성 확대", "법인보험대리점(GA)이 신입 사원을 뽑는다.", "competitor"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(analyzer.insurance_headline_focus(dict(title=title, description=lead)),
                                 (category, "neutral"))
        self.assertNotEqual(analyzer.insurance_headline_focus(dict(
            title="한화생명, 전속 설계사 육성", description="법인보험대리점(GA)과 경쟁한다.")),
            ("competitor", "neutral"))

    def test_incidental_occupation_or_venue_vs_actual_participation(self):
        row = dict(title="프리랜서 업무 현황", description="조사 직종은 배달, 운전, 보험설계사, 작가, 간병인이다.")
        self.assertTrue(analyzer.source_role_noise_reason(row))
        row["description"] += " 경찰은 보험설계사가 알선에 가담한 혐의로 송치했다."
        self.assertFalse(analyzer.source_role_noise_reason(row))
        venue = dict(title="제주시, 손해보험에서 지역 홍보 캠페인 개최")
        self.assertTrue(analyzer.source_role_noise_reason(venue))
        venue["description"] = "손해보험사가 주최하고 기부금을 전달했다."
        self.assertFalse(analyzer.source_role_noise_reason(venue))

    def test_price_direction_must_belong_to_the_ranked_company(self):
        title = "[보험주 마감시황] 보험 7종목 하락"
        lead = "인카금융서비스가 전 거래일 1만560원에서 430원(4.07%) 내린 1만130원에 마감해 하락 폭이 가장 컸다."
        self.assertEqual(analyzer.routine_company_signal(dict(title=title, description=lead))[0], "caution")
        for change in ("마감했다. 다른 종목의 하락", "마감해 상승"):
            self.assertIsNone(analyzer.routine_company_signal(
                dict(title=title, description=lead.replace("마감해 하락", change))))

    def test_prevention_does_not_mask_established_fraud_or_own_enforcement(self):
        self.assertEqual(analyzer.insurance_headline_focus(dict(
            title="보험업 종사자 보험사기 막는다, 결격 기준 강화", description="정부가 모집 자격을 제한한다.")),
            ("regulation", "caution"))
        self.assertEqual(analyzer.insurance_headline_focus(dict(
            title="손보사, AI 보험사기 탐지 기술로 방어")), ("industry", "neutral"))
        self.assertEqual(analyzer.insurance_headline_focus(dict(
            title="보험계약 대가로 뒷돈 받은 일당 검거")), ("industry", "caution"))
        context = analyzer.apply_context_safety_guardrails(dict(
            title="인카금융서비스, 허위계약으로 과징금 처분", description="보험설계사와 금융 교육을 진행했다."))
        self.assertTrue(context["alert_eligible"])

    def test_insurer_as_source_in_other_sectors(self):
        for title, lead in [
            ("건설사, 기관투자자 대상 반환 청구", "은행, 생명보험사, 증권사 등 기관투자자들이 소송 상대다."),
            ("대화형 AI 기술 벤처 투자 확대", "검증 수요가 보험업계를 넘어 공공 분야로 번지고 있다."),
            ("그룹, 벤처 육성 대상 선발", "손해보험사와 문서 분석 과제를 맡고 은행과 별도 협업을 한다."),
            ("이륜차 통행 허용, 주민 10명 중 6명 찬성", "손해보험사 조사에 따르면 주민 절반 이상이 찬성했다."),
            ("물에 잠긴 새 자동차, 성능은?", "보험사 직원도 놀라고 정비사도 고개를 저을 법하다."),
        ]:
            with self.subTest(title=title):
                article = dict(title=title, description=lead, keyword="보험대리점")
                self.assertEqual(analyzer.insurance_headline_focus(article), ("other", "neutral"))
                for change in (dict(body="장기보험 상품에 실제 적용됐다."),
                               dict(description=lead + " 신규 보험료와 갱신 보험금을 공개했다.")):
                    self.assertNotEqual(analyzer.insurance_headline_focus({**article, **change}), ("other", "neutral"))

    def test_non_sector_example_cannot_cover_a_real_insurance_action(self):
        for title, lead in [
            ("스타트업 선발, 그룹사 지원", "은행과 협업한다. 손해보험사는 사고 접수 시스템을 도입했다."),
            ("기업, 기관투자자 상대 소송", "보험사와 증권사 등 기관투자자의 보험금 지급 거부가 쟁점이다."),
            ("킥보드 통행 확대에 63% 찬성", "보험사 조사에서 단체보험 특약 출시를 결정했다."),
        ]:
            with self.subTest(title=title):
                self.assertFalse(insurance_scope.secondary_reference(title, lead, ""))

    def test_regulator_as_statistics_source_or_actor(self):
        for title, lead, category, tone in [
            ("잠자는 돈 얼마나 되나", "금감원이 내놓은 통계로, 만기보험금 30억과 휴면보험금 10억원이다.",
             "industry", "neutral"),
            ("계약자가 찾지 않은 미환급 보험료", "금융위는 다음 달부터 반환 통지 대상을 확대한다.",
             "regulation", "caution"),
            ("금융권 인공지능 제도 정비 논의", "금융당국이 망분리 규제 개선을 위한 실증을 진행한다.",
             "regulation", "caution"),
            ("손보업계, 소비자보호 협력 약속", "현장의 부당승환을 예방하기 위해 함께 나섰다.",
             "industry", "neutral"),
            ("보험대리점협회, 비상대책위 신설", "회원사가 수수료 규제 변화에 대응할 수 있도록 돕는다.",
             "competitor", "caution"),
        ]:
            with self.subTest(title=title):
                article = dict(title=title, description=lead)
                self.assertEqual(analyzer.insurance_headline_focus(article), (category, tone))
                self.assertNotEqual(insurance_scope.headline_reason(title, lead, "", category, tone),
                                    insurance_scope.headline_reason("", "", "", category, tone))

    def test_proposals_and_unrelated_sentences_are_not_new_requirements(self):
        for title, lead in [
            ("금융사 AI 제도 개선 요구", "기업이 금융당국에 망분리 규제 개선을 건의했다."),
            ("계약자가 찾지 않은 미환급 보험료", "금감원이 통계를 발표했다. 회사는 자체 환급 안내 강화를 검토했다."),
            ("계약자가 찾지 않은 미환급 보험료", "금감원은 반환 절차 강화 계획이 없다고 밝혔다."),
            ("미수령 보험금 조회", "단체가 금융위원회에 지급 통지 강화를 건의했다."),
            ("금융권 AI 제도 정비", "금융당국은 망분리 규제 개선 실증을 추진하지 않는다고 밝혔다."),
        ]:
            with self.subTest(lead=lead):
                self.assertNotEqual(analyzer.insurance_headline_focus(dict(title=title, description=lead)),
                                    ("regulation", "caution"))

    def test_digest_requires_several_names_not_a_specific_incident(self):
        self.assertEqual(analyzer.insurance_headline_focus({
            "title": "[보험업계 소식] KB손해보험·삼성생명·굿리치 (12.15)"
        }), ("industry", "neutral"))
        for title in ("[보험업계 소식] 한화생명금융서비스", "[보험업계 소식] 삼성생명·굿리치 고객정보 유출"):
            self.assertFalse(analyzer._sector_digest(title, ""))
        self.assertFalse(analyzer._sector_digest("[보험업계 동향] 삼성생명·굿리치", "금감원이 현장 검사에 착수했다."))

    def test_roundup_with_previous_closing_price_and_direct_risk(self):
        article = dict(title="[업앤다운] 보험주 하락 우세…생보사도 하락",
                       description="인카금융서비스는 전 거래일 2만300원에서 50원 내린 2만250원에 마감했다.")
        result = analyzer.apply_context_safety_guardrails(dict(article))
        self.assertEqual((result["category"], result["tone"]), ("industry", "neutral"))
        self.assertFalse(result["own_mentioned"])
        self.assertEqual(result["classification_decision_path"]["own_reference_type"], "market_listing")
        self.assertIn("인카금융서비스", analyzer.original_article_text(article))
        article["description"] += " 한편 인카금융서비스에 고객정보 유출 과징금이 부과됐다."
        self.assertTrue(analyzer.apply_context_safety_guardrails(article)["alert_eligible"])

    def test_roundup_only_promotes_the_named_subject_or_confirmed_leader(self):
        for sign in ("상승", "하락"):
            article = dict(title="[업앤다운] 보험주 주요 종목 마감",
                           description=f"한빛생명 2.4%, 인카금융서비스는 350원(3.39%) {sign}한 1만670원.")
            ctx = analyzer.apply_context_safety_guardrails(dict(article))
            self.assertEqual((ctx["category"], ctx["tone"], ctx["own_mentioned"]), ("industry", "neutral", False))
            rank = f"인카금융서비스가 {sign}률 1위"
            for prefix in ("전날 ", "관련 기사\n", "많이 본 기사 "):
                self.assertIsNone(analyzer.routine_company_signal(dict(article, body=prefix + rank)))
            leader = dict(article, body="다른 종목의 거래량이다. " * 60 + rank)
            ctx = analyzer.apply_context_safety_guardrails(leader)
            self.assertEqual((ctx["category"], ctx["tone"], ctx["own_mentioned"]),
                             ("own", "positive" if sign == "상승" else "caution", True))
        flat = analyzer.apply_context_safety_guardrails({"title": "[보험주 마감시황] 인카 보합·타사 1위 급등"})
        self.assertEqual((flat["category"], flat["tone"]), ("own", "neutral"))

    def test_digest_fraud_requires_a_real_case_in_the_source(self):
        case = "경찰은 보험설계사 3명을 보험사기 혐의로 검찰에 넘겼다."
        article = dict(title="[사건사고] 주말 주요 소식", description=case)
        self.assertEqual(analyzer.insurance_headline_focus(article), ("industry", "caution"))
        for lead in ("다른 소식. 관련 기사 " + case, "경찰이 보험사기 예방에 나섰다."):
            self.assertNotEqual(analyzer.insurance_headline_focus(dict(article, description=lead)), ("industry", "caution"))

    def test_binding_policy_clause_deadlines_are_not_just_page_counts(self):
        heading = "보험약관 1200쪽에서 200쪽으로 줄인다"
        lead = "내년 1분기부터 개발하는 신상품은 중요 조문을 굵은 글씨로 표시해야 한다."
        self.assertEqual(analyzer.insurance_headline_focus(dict(title=heading, description=lead)), ("regulation", "caution"))
        rollout = "내년 2분기부터 개정되는 상품은 조문 제목에서 주요 위험을 구별"
        for suffix in ("", "…", "...", "하도록 표시해야 한다."):
            row = dict(title=heading, description=rollout + suffix)
            self.assertEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))
        self.assertEqual(analyzer.insurance_headline_focus(dict(title=heading, description="자율 도입 검토 중. " + lead)),
                         ("regulation", "neutral"))

    def test_consumer_commentary_not_a_new_supervisory_action(self):
        for title, lead, press in [
            ("[기자수첩] 사업비 줄인 보험사, 계약자 혜택은 어디에", "", "경제지"),
            ("[칼럼] 수수료 인하, 소비자는 체감할까", "모집수수료가 줄어든 뒤 보험료를 살폈다.", "경제지"),
            ("[사설] 수수료 절감 효과는 소비자에게 돌아갔나", "", "보험 전문지"),
        ]:
            with self.subTest(title=title):
                for keyword in ("금감원 제재", "인카금융서비스", "GA"):
                    row = dict(title=title, description=lead, source=press, keyword=keyword)
                    ctx = analyzer.apply_context_safety_guardrails(row)
                    self.assertEqual((ctx["category"], ctx["tone"], ctx["alert_eligible"]),
                                     ("industry", "caution", False))

    def test_commentary_does_not_override_an_order_or_assume_a_sector(self):
        for title, press in [
            ("[칼럼] 보험 수수료 인하 의결, 소비자에게 혜택이 될까", "보험 전문지"),
            ("[기자의 눈] 소비자 수수료 공시 의무화, 인하 효과는", "보험 전문지"),
            ("보험사 사업비 절감으로 계약자 혜택 확대", "보험 전문지"),
            ("[사설] 송금 수수료 인하 소비자 혜택은 어디에", "보험 전문지"),
            ("[칼럼] 수수료 절감, 소비자 혜택은 어디에", "일반신문"),
            ("사설 주차장 수수료 인하, 고객 혜택은 어디로", "보험 전문지"),
        ]:
            with self.subTest(title=title):
                self.assertFalse(insurance_scope.consumer_fee_commentary(title, "", press))
        self.assertFalse(insurance_scope.consumer_fee_commentary(
            "[칼럼] 수수료 인하, 보험료는 얼마나 낮아질까", "금감원이 영업정지를 통보했다.", "경제지"))

    def test_payments_digest_is_not_a_sales_commission_report(self):
        title = "간편결제 수수료율 하락, 가맹점 부담 줄었나"
        for lead in ("선불 결제 사업자들의 가맹점 수수료를 비교했다.",
                     "한편 내년부터 보험 판매수수료 한도가 적용된다."):
            with self.subTest(lead=lead):
                row = dict(title=title, description=lead, keyword="보험 판매수수료")
                ctx = analyzer.apply_context_safety_guardrails(row)
                self.assertEqual((ctx["category"], ctx["tone"]), ("other", "neutral"))
        for lead in ("이체 수수료가 보험계약자의 보험료 부담으로 이어졌다.",
                     "한편 보험 판매수수료 위반으로 실제 과징금이 부과됐다.",
                     "선불 결제를 통한 인카금융서비스의 신규 사업이다."):
            with self.subTest(lead=lead):
                self.assertNotEqual(analyzer.insurance_headline_focus(dict(title=title, description=lead)),
                                    ("other", "neutral"))
        protected = dict(title="보험료 카드 결제 수수료 조정", description="가맹점과 카드사가 협상한다.")
        self.assertNotEqual(analyzer.insurance_headline_focus(protected), ("other", "neutral"))

    def test_security_training_needs_explicit_no_incident_evidence(self):
        for title, lead, tone in [
            ("보험사 해킹 모의훈련 실시", "실제 개인정보 유출은 없었다.", "neutral"),
            ("대형 보험사도 뚫렸다는 보도는 오보", "정보 유출 정황이 없었다.", "neutral"),
            ("대형 보험사도 뚫렸다, 시스템 개선 필요", "추가 정보 유출은 없었다.", "caution"),
            ("보험사 해킹 의혹 사실무근 주장", "아직 조사 중이다.", "caution"),
            ("보험사 해킹, 훈련 중 실제 피해", "고객 30명의 정보 유출이 확인됐다. 추가 정보 유출은 없다.", "caution"),
            ("보험사 해킹 훈련 중에도 뚫렸다", "유출 규모는 80명이다. 추가 정보 유출은 없다.", "caution"),
        ]:
            with self.subTest(title=title):
                result = analyzer.apply_context_safety_guardrails(dict(title=title, description=lead))
                self.assertEqual((result["category"], result["tone"], result["alert_eligible"]),
                                 ("industry", tone, False))

    def test_only_active_insurance_participation_counts(self):
        title = "금융그룹, 고령층 안부 서비스 확대"
        for who in ("보험사가 참여하지 않았다.", "생명보험·증권·은행 중 은행만 참여한다."):
            row = dict(title=title, description=f"{who} 지점에서 서비스를 제공한다.")
            self.assertTrue(analyzer.source_role_noise_reason(row))
            self.assertIsNone(analyzer.insurance_headline_focus(row))
        row = dict(title=title, description="손해보험사가 참여했다. 영업점에서 서비스를 제공한다.")
        self.assertEqual(analyzer.insurance_headline_focus(row), ("industry", "neutral"))

    def test_credit_does_not_erase_an_independent_policy_reason(self):
        row = dict(title="보험 가입한도 조정", description="금융위는 보험사 정액담보 보장한도 규제를 강화한다.",
                   body="금융위는 보험사 정액담보 보장한도 규제를 강화한다.\n※자료협조: 인카금융서비스")
        ctx = analyzer.apply_context_safety_guardrails(row)
        for _ in range(2):
            self.assertEqual((ctx["category"], ctx["tone"]), ("regulation", "caution"))
            self.assertFalse(ctx["own_mentioned"] or ctx["alert_eligible"])
            self.assertEqual(ctx["reason"].count("한도"), 1)
            self.assertEqual(ctx["reason"].count("자료협조"), 1)
            ctx = analyzer.apply_classification_contract(row, ctx)

    def test_unconfirmed_coverage_cap_is_not_a_verified_restriction(self):
        row = dict(title="금융당국, 보험 가입한도 조정 보도 부인",
                   description="금융위는 보험사 정액담보 보장한도 규제를 강화한다는 보도가 사실이 아니라고 설명했다.")
        self.assertNotEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))

    def test_personal_history_and_other_finance_are_not_insurance_subjects(self):
        for title, lead in [
            ("택시 기사, 헌혈 봉사", "이전에는 보험설계사로 일했다."),
            ("금감원, ELS 판매 점검", "금융사 내부통제를 살핀다."),
            ("V리그 자유계약 시장", "KB손해보험의 외국인 선수"),
            ("은행장, 30년 금융 인생 회고", "입행 후 주요 보직을 거쳐 KB손해보험 대표에 올랐다. 이후 금융지주 부회장을 역임했다."),
            ("금감원과 금융위, 조직 개편 갈등", "금융감독원 노조는 기관 구성에 이의를 제기했다."),
            ("고령자 운전면허 반납 관련 설문", "운전자 70%는 반대했다."),
            ("일상을 돌아본 인터뷰", "유언장을 쓰고 자녀에게 생명보험을 준비했다고 말했다."),
            ("OO은행 여성 임원 승진 인사", "▲A 농협생명 법인보험대리점(GA)사업부장 ▲B 영업본부장"),
            ("흥국생명 3-0 완파…3승1패", "외국인 선수 교체"),
            ("금감원, 주식 거래 수수료 점검", "증권사 정기 검사"),
            ("지분 제한 대상은 어디까지", "초과 지분 처분을 금융위가 명령한다."),
            ("노총 위원장 선거 결선", "생명보험지부 투표가 무효가 됐다."),
            ("XX증권 인수", "DB손해보험은 이번 거래에서 빠졌다. 다른 회사가 지분을 인수한다."),
            ("XX증권 NCR 개선", "보험사·공제회 12곳이 나눠 샀다. 자본 확보가 목적이다."),
            ("지역 모금 목표 발표", "△A기업 100만원 △굿리치 100만원 △B기업 200만원"),
            ("OO금융, 사회공헌 공동 사업", "은행·생명보험·증권 등 자회사가 공동으로 참여한다."),
        ]:
            with self.subTest(title=title):
                article = dict(title=title, description=lead, keyword="인카금융서비스")
                self.assertTrue(analyzer.source_role_noise_reason(article))
                article["description"] += " 보험계약의 설명의무 위반도 확인됐다."
                self.assertFalse(analyzer.source_role_noise_reason(article))

    def test_specific_insurance_obligations_in_policy_lead_are_material(self):
        article = dict(title="디지털 금융 보안 규정 논의",
                       description="발의를 앞둔 법안은 보험대리점에 보안규율을 적용한다.")
        self.assertEqual(analyzer.insurance_headline_focus(article), ("regulation", "caution"))
        article["description"] = "발의된 법안에서 보험대리점은 보안규율 적용 제외 대상이다."
        self.assertIsNone(analyzer.insurance_headline_focus(article))
        article["description"] = "거래소에 보안규율을 적용하는 법안을 발의했다."
        article["keyword"] = "보험대리점"
        self.assertIsNone(analyzer.insurance_headline_focus(article))

    def test_syndicated_suffix_is_not_a_topic_or_a_license_to_strip_title_text(self):
        row = dict(title="고령 운전자 면허 반납 찬반 - 보험저널", source="보험저널")
        self.assertEqual(analyzer.categorize(row), "other")
        row["description"] = "자동차보험 특약을 함께 논의했다."
        self.assertFalse(analyzer.source_role_noise_reason(row))
        row["title"] = "오늘의 쟁점 - 보험업감독규정 개정"
        self.assertEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))

    def test_sector_price_change_is_not_the_company_move(self):
        for lead in ["", "인카금융서비스 4.19% 상승, 주요 10종목 중 5종목 하락"]:
            row = dict(title="[업앤다운] 보험 5종목 상승…현대해상 연속 하락", description=lead)
            context = analyzer.apply_context_safety_guardrails(row)
            self.assertEqual((context["category"], context["tone"]), ("industry", "neutral"))
        self.assertIsNone(analyzer.insurance_headline_focus(
            {"title": "[업앤다운] 보험주 상승…인카금융서비스 3% 하락"}))
        context = analyzer.apply_context_safety_guardrails(dict(
            title="[업앤다운] 보험주 상승…현대해상 하락",
            description="인카금융서비스 4.19% 상승. 인카금융서비스는 허위계약으로 과징금 처분을 받았다.",
        ))
        self.assertTrue(context["alert_eligible"])

    def test_roundup_requires_the_price_and_rank_to_belong_to_the_same_stock(self):
        title = "[보험주 마감시황] 보험사 4종목 상승"
        for lead, tone in [
            ("인카금융서비스 2.14% 급등해 상승률 1위", "positive"),
            ("인카금융 3% 내려 하락률 1위", "caution"),
            ("인카금융서비스 2% 올라, 다른 보험사가 상승률 1위", None),
            ("인카금융서비스 2% 올라 상승률 1위권", None),
            ("인카금융서비스 2% 올라 상승률 1위 실패", None),
            ("인카금융서비스 -2% 올라 상승률 1위", None),
            ("인카금융서비스 0% 내려 하락률 1위", None),
            ("인카금융서비스 3% 올라 하락률 1위", None),
            ("인카금융서비스 3% 올라 상승률 11위", None),
        ]:
            with self.subTest(lead=lead):
                context = analyzer.apply_context_safety_guardrails(dict(title=title, description=lead))
                self.assertEqual((context["category"], context["tone"]),
                                 ("own", tone) if tone else ("industry", "neutral"))
                self.assertFalse(context["alert_eligible"])

    def test_ga_fee_ranking_and_sales_law_are_different_topics(self):
        for title, expected in [
            ("대형 GA 인당 수수료 순위 공개", ("competitor", "neutral")),
            ("금감원, GA 수수료 상한 기준 논의", ("regulation", "caution")),
            ("AI 보험설계 무자격 모집 논의", ("regulation", "caution")),
        ]:
            with self.subTest(title=title):
                self.assertEqual(analyzer.insurance_headline_focus({"title": title}), expected)

    def test_insurer_earnings_and_policy_signals(self):
        for title, expected in [
            ("삼성화재 3분기 누적 순이익 1조원", ("industry", "neutral")),
            ("생보사 분기 순손실 확대", ("industry", "caution")),
            ("신계약 부진에 CSM 배수 하락", ("industry", "caution")),
            ("손보사 영업이익 급감", ("industry", "caution")),
            ("금감원, 보험사 건전성 평가 개편", ("regulation", "caution")),
            ("GA 수수료 비중 비교", ("competitor", "neutral")),
            ("생보사 순손실 축소", None),
            ("전자기업 영업이익 급감", None),
        ]:
            with self.subTest(title=title):
                row = dict(title=title, description="금감원은 GA 판매수수료 기준을 개정한다.")
                self.assertEqual(analyzer.insurance_headline_focus(row), expected)

    def test_insurers_in_a_lead_are_not_automatically_ga_competitors(self):
        for lead, expected in [
            ("현대해상이 공동 운영하는 지원 사업이다.", "industry"),
            ("지에이코리아가 공동 운영하는 지원 사업이다.", "competitor"),
        ]:
            row = dict(title="공동 지원 사업 개시", description=lead, keyword_category="competitor")
            self.assertEqual(analyzer.categorize(row), expected)
        row = dict(title="KB라이프, 제휴 GA와 세미나", description="판매 채널 교육")
        self.assertEqual(analyzer.insurance_headline_focus(row), ("industry", "neutral"))
        row["title"] = "KB라이프, GA와 불법 보험 모집으로 제재"
        self.assertEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))

    def test_generated_summary_is_not_a_source_even_if_description_is_missing(self):
        row = {"title": "후원 사업 발표", "raw": {"summary": "별개 기사의 인카금융서비스 제재"}}
        self.assertNotIn("인카금융", analyzer.article_summary_text(row))

    def test_business_subject_is_invariant_to_query_and_generated_summary(self):
        cases = [
            dict(title="금융감독원 9월 보험회사 대출채권 현황", source="금융감독원",
                 regulator_department="보험감독국"),
            dict(title="중소 GA 시장점유율", description="GA 업계 매출 순위 비교"),
            dict(title="자동차보험 약관 변경", description="보험사가 계약자에게 안내한다."),
            dict(title="남자 프로배구 5세트 접전", description="새 외국인 선수 영입"),
            dict(title="인카금융서비스 과태료 처분", description="허위계약이 확인됐다."),
        ]
        for row in cases:
            outcomes = set()
            for category, keyword in [("own", "인카금융서비스"), ("competitor", "보험대리점"),
                                      ("regulation", "금융위원회"), ("industry", "보험"), ("other", "")]:
                article = dict(row, keyword=keyword, keyword_category=category,
                               raw={"summary": keyword + " 보험 영업 위반 제재"})
                ctx = analyzer.apply_context_safety_guardrails(article)
                outcomes.add(tuple(ctx[k] for k in ("category", "tone", "own_mentioned", "alert_eligible")))
            self.assertEqual(len(outcomes), 1, (row, outcomes))

    def test_a_ga_mentioned_in_an_enforcement_release_is_not_the_topic(self):
        for title in ["보험광고 위반 제재", "당국, 동영상 광고에 첫 과태료"]:
            row = dict(title=title, description="금융위는 법인보험대리점(GA)에 과태료를 부과했다.")
            self.assertEqual(analyzer.categorize(row), "regulation")
        row = dict(title="보험사 투자손실에도 순익 성장")
        self.assertNotEqual(analyzer.insurance_headline_focus(row), ("industry", "caution"))

    def test_named_participant_in_a_donation_list_is_not_ignored_when_it_is_our_company(self):
        row = dict(title="지역 모금 행사", description="△A기업 500만원 △인카금융서비스 100만원")
        self.assertFalse(analyzer.source_role_noise_reason(row))
        self.assertTrue(analyzer.is_own_article(row))

    def test_broker_investigation_requires_an_insurance_connection(self):
        row = dict(title="알선 브로커 검거", keyword="보험설계사")
        self.assertIsNone(analyzer.insurance_headline_focus(row))
        row["description"] = "보험설계사가 모집책으로 가담한 것으로 드러났다."
        self.assertEqual(analyzer.insurance_headline_focus(row), ("industry", "caution"))

    def test_action_and_actor_are_more_specific_than_the_agency_name(self):
        cases = [
            ('불법 영업, 금융당국 대형 GA 조사', '금융감독원이 대리점 등록 취소 예고 통보', 'regulation', 'caution'),
            ('보험사 건전성 공시 개편, GA 위험액 반영', '', 'regulation', 'caution'),
            ('보험상품 연계 서비스 점검', '금융감독원이 보험사를 대상으로 실태점검에 나섰다.', 'regulation', 'caution'),
            ('손해사정사법 제정 논의', '감독당국 제도 정비', 'regulation', 'caution'),
            ('종신보험 절판 마케팅', '금감원의 판매중단 방침', 'regulation', 'caution'),
            ('보험 가입 리베이트 일당 송치', '설계사가 모집수수료를 나눠 줬다.', 'industry', 'caution'),
            ('허위 판정 일당 검거', '보험설계사 등 일당이 보험금을 청구했다.', 'industry', 'caution'),
            ('실손보험료 부담 완화', '계약 전환에 숙려기간을 두는 제도 개선', 'regulation', 'neutral'),
        ]
        for title, description, category, tone in cases:
            with self.subTest(title=title):
                article = dict(title=title, description=description, keyword_category='competitor')
                result = analyzer.apply_context_safety_guardrails(article, {})
                self.assertEqual((result['category'], result['tone']), (category, tone))
                self.assertFalse(result['alert_eligible'])
        self.assertIsNone(analyzer._insurance_action_focus('리베이트 일당 검거', '약국과 제약사', False))
        self.assertIsNone(analyzer._insurance_action_focus('보험상품 자체 점검', '금감원 지침을 참고한 회사 자체 조치', True))
        self.assertFalse(analyzer.source_role_noise_reason(dict(title='금감원, 주민센터 직원 사칭 피싱에 주의보')))

    def test_policy_scope_depends_on_actor_and_action(self):
        cases = [
            (dict(title='퇴직연금 실물이전 허용', description='과거 민원과 불완전판매 우려로 제외됐었다.'), 'regulation', 'neutral'),
            (dict(title='금감원, IRP 계좌전환 서비스 도입'), 'regulation', 'neutral'),
            (dict(title='보험사기 전력자 보험모집 진입 제한'), 'regulation', 'caution'),
            (dict(title='보험판매전문회사 제도화 의견 수렴'), 'regulation', 'caution'),
            (dict(title='보험사기 예방 안내', source='금융감독원', regulator_department='소비자보호'), 'regulation', 'neutral'),
            (dict(title='보험사기 예방 안내', source='금융감독원', raw={'regulator_department': '소비자보호'}), 'regulation', 'neutral'),
            (dict(title='보험사기 예방 안내', source='일간지', raw={'regulator_department': '소비자보호'}), 'industry', 'neutral'),
            (dict(title='보험사 기본자본 규제 강화'), 'regulation', 'caution'),
            (dict(title='DB손보, GA와 협력해 불완전판매 예방'), 'industry', 'neutral'),
            (dict(title='전화 판매, 불완전판매 사전 차단'), 'industry', 'neutral'),
            (dict(title='삼성생명, 대형 GA 지분 투자 검토'), 'industry', 'neutral'),
            (dict(title='교보생명 보장 안내 설명회', description='불완전판매를 사전에 차단'), 'industry', 'neutral'),
        ]
        for article, category, tone in cases:
            with self.subTest(title=article['title']):
                self.assertEqual(analyzer.insurance_headline_focus(article), (category, tone))
        self.assertFalse(analyzer._pension_transfer_reform('퇴직연금 실물이전 도입 무산'))
        self.assertFalse(analyzer._pension_transfer_reform('증권사 계좌 전환 도입'))

    def test_actual_impact_and_changes_in_terms_take_priority(self):
        cases = [
            ('차기 생보협회장 임기 만료 및 인선', '판매수수료 분급제가 시행된다.', 'industry', 'neutral'),
            ('생명보험사 자금세탁방지 표창', '금융위원장이 행사에 참여했다.', 'industry', 'neutral'),
            ('교보생명, 순익 50% 급감에 감봉까지…대표 연임 빨간불', '', 'industry', 'caution'),
            ('한화손보 사장 연임, 영업이익 15% 감소', '', 'industry', 'caution'),
            ('GA의 법적 책임, 고객정보 보호 의무는', '', 'regulation', 'caution'),
            ('의무보험 도입 시점은', '책임보험 가입이 의무화된다.', 'regulation', 'caution'),
            ('5세대 실손 반값 할인', '금융당국의 계약 전환 할인제도', 'regulation', 'neutral'),
            ('자동차보험료 초과 징수 환급 논란', '', 'industry', 'caution'),
            ('차보험 특약 축소로 보험료 인상 우려', '', 'industry', 'caution'),
            ('중소 GA 인수합병 지연', '', 'competitor', 'caution'),
            ('서비스 장애 복구', '금전적 손실이 다수의 보험금 청구로 이어질 수도 있다.', 'industry', 'caution'),
            ('신입 설계사 교육', '법인보험대리점이 주최했다.', 'competitor', 'neutral'),
            ('신임 부사장 NH농협생명, GA 채널 거쳐 승진', '', 'industry', 'neutral'),
        ]
        for title, description, category, tone in cases:
            with self.subTest(title=title):
                self.assertEqual(analyzer.insurance_headline_focus(dict(title=title, description=description)),
                                 (category, tone))
        for title in ('보험료 과다 납부 조회', '보험료 이중 납부 정산 안내', '보험료 환급 공지'):
            self.assertNotEqual(analyzer.insurance_headline_focus(dict(title=title)), ('industry', 'caution'))

    def test_carrier_incident_and_prevention_are_not_interchangeable(self):
        for title, tone in [
            ('미등록손해보험 고객 200명 개인정보 유출', 'caution'),
            ('교보생명 고객정보 1,200여 건 유출', 'caution'),
            ('한화생명 개인정보 288명 유출', 'caution'),
            ('삼성화재 개인정보가 누출됐다', 'caution'),
            ('DB손보 개인정보 유출 사실 없어', 'neutral'),
            ('삼성화재 개인정보 유출 차단 실패', 'caution'),
            ('DB손보 고객정보 유출 방지 훈련', 'neutral'),
            ('신규생명보험 해킹 차단 실패', 'caution'),
            ('신규생명보험 해킹 예방 교육 실시', 'neutral'),
            ('미등록손해보험 고객정보 유출 없어', 'neutral'),
            ('DB손보, 불완전판매 원천 차단 시스템 공개', 'neutral'),
            ('생보사 실적 희비, 일부는 역성장', 'caution'),
            ('보험사 대출 연체율 급증', 'caution'),
            ('보험사 대출 연체율 급증 억제, 안정세', None),
        ]:
            with self.subTest(title=title):
                result = analyzer.insurance_headline_focus(dict(title=title))
                self.assertEqual(result, ('industry', tone) if tone else None)

    def test_insurance_business_roles_and_outcomes(self):
        cases = [
            ('한화생명, GA 3개사 초청 세미나 개최', '민원 예방 교육', 'industry', 'neutral'),
            ('중소 GA 판매수수료 교섭 시작', '소속 설계사 현황', 'competitor', 'neutral'),
            ('GA 수수료 협상권 논의', '보험판매전문회사 제도 도입을 위한 의견 수렴', 'regulation', 'caution'),
            ('[인터뷰] 재무설계 회사 대표이사', '강소 GA의 설계사 정착 과정', 'competitor', 'neutral'),
            ('하나생명, 흑자 전환과 자본구조 재편 과제', '', 'industry', 'caution'),
            ('교보생명, 보장성 신계약 건수와 단가 발표', 'GA 수수료 규제 강화', 'industry', 'neutral'),
            ('내년 실손 15% 오를 전망', '손해율 상승으로 보험료 인상', 'industry', 'caution'),
            ('내년 경제 전망 발표', '생보사 성장세 둔화 예상', 'industry', 'caution'),
            ('학교 단체 보장 확대', '단체보험 주관사로 보험사가 선정됐다.', 'industry', 'neutral'),
            ('AI 도입 과제', '보험사기 탐지와 불완전판매 예방에 활용', 'industry', 'neutral'),
        ]
        for title, description, category, tone in cases:
            with self.subTest(title=title):
                article = dict(title=title, description=description)
                self.assertEqual(analyzer.insurance_headline_focus(article), (category, tone))
        for title in ('한화생명, 흑자 전환 성공', '교보생명, 자본 확충 부담 해소',
                      '실손 보험금 지급률 12% 올라', '실손 보험료 10% 인상 철회'):
            with self.subTest(title=title):
                self.assertNotEqual(analyzer.insurance_headline_focus(dict(title=title)), ('industry', 'caution'))
        self.assertEqual(analyzer.insurance_headline_focus(dict(title='금감원, GA 수수료 협상 관련 과태료 부과')),
                         ('regulation', 'caution'))

    def test_excerpt_is_not_automatically_the_subject(self):
        cases = [
            ("자산가의 투자 철학", "과거 설계사에게 수수료를 선지급하는 관행이었다."),
            ("기온 뚝, 강원도 첫서리 관측", "허위 보험금을 수령한 일당을 경찰이 검거했다."),
            ("미술품 보험가액 30억원", "전시 계약 조건이 공개되지 않았다."),
            ("은행 예금 금리 조정", "생명보험·증권·은행의 공동 브랜드 공개"),
            ("증권 감독 강화", "보험사기와 저축은행 검사 등도 점검 대상으로 꼽았다."),
        ]
        for title, lead in cases:
            with self.subTest(title=title):
                row = dict(title=title, description=lead, keyword="보험업계")
                self.assertEqual(analyzer.insurance_headline_focus(row), ("other", "neutral"))
                for evidence in ({"body": "보험사도 특별 검사 대상이 됐다."},
                                 {"description": lead + " 인카금융서비스가 직접 참여했다."},
                                 {"description": lead + " 보험업법 위반으로 영업정지를 받았다."}):
                    self.assertNotEqual(analyzer.insurance_headline_focus({**row, **evidence}), ("other", "neutral"))

    def test_retrospective_requires_a_source_date(self):
        row = dict(title="[칼럼] 시장의 경쟁", description="2015년 보험사 과징금을 부과했다. 그러나 법원은 달랐다.")
        for date in ("", "2016-04-01"):
            self.assertNotEqual(analyzer.insurance_headline_focus(dict(row, pub_date=date)), ("other", "neutral"))
        self.assertEqual(analyzer.insurance_headline_focus(dict(row, pub_date="2026-03-01")), ("other", "neutral"))

    def test_historical_practice_is_not_a_current_rule_change(self):
        row = dict(title="영업 전문가 인터뷰", description="당시에는 보험계약 때 수수료를 선지급하는 관행이었다.")
        self.assertEqual(analyzer.insurance_headline_focus(row), ("industry", "neutral"))
        row["description"] += " 금감원은 불법 영업을 적발하고 제재했다."
        self.assertNotEqual(analyzer.insurance_headline_focus(row), ("industry", "neutral"))

    def test_sector_specific_outlook_and_implemented_services(self):
        row = dict(title="내년 경제 전망", description="생보사의 수익성 악화가 예상되고, 손보사의 실적은 개선될 전망이다.")
        self.assertEqual(analyzer.insurance_headline_focus(row), ("industry", "caution"))
        row["description"] = "생보사의 수익성 악화가 해소되고 실적은 회복될 전망이다."
        self.assertNotEqual(analyzer.insurance_headline_focus(row), ("industry", "caution"))
        group = dict(title="금융지주, 고령 고객을 위한 돌봄 확대",
                     description="은행·생명보험·증권 등 자회사가 참여했다. 시범영업점에서 상담 서비스를 제공한다.")
        self.assertFalse(analyzer.source_role_noise_reason(group))
        self.assertEqual(analyzer.insurance_headline_focus(group), ("industry", "neutral"))
        group["description"] = "은행·생명보험·증권 등 자회사가 참여했다."
        self.assertTrue(analyzer.source_role_noise_reason(group))

    def test_impact_requires_evidence_not_a_routing_keyword(self):
        cases = [
            ("교통사고 합의금 축소안", "정부가 자동차보험 약관 기준을 발표했다.", "regulation", "caution"),
            ("금융 범죄 계좌 동결 강화", "금융위원회가 자금세탁 방지 계획을 밝혔다.", "regulation", "neutral"),
            ("수술 급행료 논란", "실손 청구액이 지난해 12억원에서 올해 24억원으로 늘었다.", "industry", "caution"),
            ("행사보험 환급 거절에 소비자 반발", "기존 책임보험의 보상 한도 사례", "industry", "caution"),
            ("영업 전략 다시 보기", "보험사의 모집 수수료 인상으로 출혈 경쟁이 우려된다.", "industry", "caution"),
            ("[칼럼] 보험금 분쟁의 해법", "최근 개정안을 놓고 논의가 많다.", "industry", "caution"),
            ("특허 분쟁, 정책보험으로 풀어야", "기술 분쟁과 특허 소송이 잦아지고 있다.", "other", "neutral"),
        ]
        for title, lead, category, tone in cases:
            with self.subTest(title=title):
                for keyword in ("인카금융서비스", "금감원", ""):
                    article = dict(title=title, description=lead, keyword=keyword)
                    self.assertEqual(analyzer.insurance_headline_focus(article), (category, tone))
                self.assertIsNone(analyzer.insurance_headline_focus(dict(title=title, keyword=lead)))

    def test_material_contracts_and_real_risks_are_not_background(self):
        for title, lead in [
            ("특허 보호 정책보험으로 풀어야", "특허 소송 보험의 가입 요건이 정해졌다."),
            ("전시 미술품의 보험가액", "전시 계약 조건이 공개되지 않았지만 보험사가 계약을 체결했다."),
            ("강원 첫눈", "눈길 사고 후 허위 보험금 피해가 생겼다."),
            ("은행 적금 우대금리 결정", "은행·생명보험·증권 공동 브랜드 보험상품 출시"),
            ("금감원 증권 감독 강화", "보험사기와 은행 대출 등도 관리 대상으로 지정해 과징금을 부과했다."),
        ]:
            with self.subTest(title=title):
                self.assertNotEqual(analyzer.insurance_headline_focus(dict(title=title, description=lead)),
                                    ("other", "neutral"))

    def test_noninsurance_finance_with_an_actual_insurance_issue(self):
        cases = [
            ("지방銀 영업점 현장 점검", "대출 서류를 살핀다."),
            ("지주 금융그룹 본사에서 횡령", "본사 소속 직원의 회계 문제다."),
            ("개인회생 신청 증가", "채무 상담을 지원한다."),
            ("직장인의 월급 투자 비결", "보험설계사 활동을 부업으로 병행해 왔다."),
            ("차기 은행장 인선 돌입", "전 행장은 생명보험 대표를 역임했다."),
            ("국내 금융권 해외법인 증가", "은행, 손해보험, 증권, 카드 등 4개사"),
            ("문학상 시상식 개최", "생명보험의 문화재단이 시상식을 개최했다."),
        ]
        for title, lead in cases:
            with self.subTest(title=title):
                article = dict(title=title, description=lead)
                self.assertTrue(analyzer.source_role_noise_reason(article))
                article["body"] = "손해보험사의 보험계약 불완전판매 피해와 제재도 확인됐다."
                self.assertFalse(analyzer.source_role_noise_reason(article))

    def test_supervisory_action_and_customer_harm(self):
        cases = [
            ("보험회사 위험 공시 의무 확대", "보험회사는 건전성을 공개해야 한다.", "regulation"),
            ("금감원, 기후변화 추가 손실 분석", "손보사 대상 스트레스 테스트를 실시했다.", "regulation"),
            ("금융위, 손보사 인수 지연", "대주주 변경 문제다.", "regulation"),
            ("국회, GA 제도 공청회 개최", "설계사 관리와 불완전판매 방지책을 논의한다.", "regulation"),
            ("단체보험의 보장 사각지대 여전", "", "industry"),
            ("보험금 지급한 뒤 가입자 상대 소송", "", "industry"),
            ("실손 과잉 진료에 보험료 인상", "", "industry"),
            ("금융지주 실적 발표", "생명보험사의 실적이 16% 감소했다. 보험 손익도 하락했다.", "industry"),
        ]
        for title, lead, expected in cases:
            with self.subTest(title=title):
                row = dict(title=title, description=lead)
                context = analyzer.apply_context_safety_guardrails(row)
                self.assertEqual((context["category"], context["tone"], context["alert_eligible"]),
                                 (expected, "caution", False))

    def test_no_new_warning_without_verified_pressure(self):
        for title, lead in [
            ("금감원, 추가 손실 없음", "보험사 대상 스트레스 테스트를 실시했다."),
            ("금융위, 손보사 인수 난항 해소", "대주주 변경 승인 심사를 마쳤다."),
            ("보험사 위험 공시 강화설", "추가 공시 의무가 없으며 관련 보도는 사실무근이다."),
            ("단체보험 보장 공백 해소", ""),
            ("보험금 지급 거절 예방 안내", "책임보험 가입자에게 필요한 사항이다."),
        ]:
            with self.subTest(title=title):
                focus = analyzer.insurance_headline_focus(dict(title=title, description=lead))
                self.assertNotIn(focus, (("industry", "caution"), ("regulation", "caution")))

    def test_source_body_can_replace_a_subscription_notice(self):
        row = dict(title="건강보험 가입한도 조정", description="※유튜브 채널",
                   content="※유튜브 채널 구독 안내\n금융당국이 보험사 정액담보 가입한도 규제를 강화한다.")
        self.assertTrue(analyzer.original_article_lead(row).startswith("금융당국"))
        self.assertEqual(analyzer.insurance_headline_focus(row), ("regulation", "caution"))
        row["description"] = "기존 상품 안내"
        self.assertEqual(analyzer.original_article_lead(row), row["description"])

    def test_policy_subject_survives_a_company_search_and_direct_risk_still_wins(self):
        row = {"title":"금감원, GA 등록취소 기준 논의", "keyword_category":"own",
               "description":"비교 대상은 인카금융서비스 등 대형 대리점이다."}
        context = analyzer.apply_context_safety_guardrails(dict(row))
        self.assertEqual((context["category"], context["tone"]), ("regulation","caution"))
        row["body"] = "금감원은 인카금융서비스에 과징금을 부과했다."
        self.assertTrue(analyzer.apply_context_safety_guardrails(row)["alert_eligible"])

    def tearDown(self):
        analyzer.configure_context_rules([])

    def test_incidental_roles_are_noise_even_with_insurance_query(self):
        cases = [
            ('산업단지 입주 업종 논란', '보험설계사 사무실과 판매점 등 일반 업종이 입주했다.'),
            ('전단채 피해 사태', '투자자 피해와 불완전판매 책임을 논의했다.'),
            ('이달의 독자 의견', '앞 문장에서 생명보험사라는 용어를 썼다.'),
            ('금주 금융당국 주요 일정', '※ 실손보험 토론회 개최(14:00)'),
            ('배구 올 시즌 인터뷰', '홈경기에서 KB손해보험 상대로 22득점, 공격 성공률 50%'),
            ('방송 사연자 인터뷰', '20대 시절부터 보험설계사로 활동한 인물이다.'),
            ('새로 편입한 상위 20선', '편입된 종목은 주식회사, 한화손해보험, 통신사, 자동차사 등이다.'),
            ('상조서비스 평가', '장례용품과 의전 인력 환불, 불완전판매 예방 제도'),
            ('신분증 확인 절차 강화', '기존 은행·보험사 등과 동일한 수준으로 조정한다.'),
            ('음주운전 실태', '손해보험의 교통 실태 조사에서 응답률이 높았다.'),
            ('개발사 분기 실적 발표', '보험사의 전산 시스템을 공급하고 있다.'),
            ('국민연금 가입기간 연장', '군 복무 중 보험료를 내지 않아도 인정한다.'),
            ('배구 대표팀 감독 모집', '생명보험사 구단 감독 부임으로 공석이 됐다.'),
            ('IBK기업은행, 흥국생명 3-0 완파', '경기 결과'),
            ('바리스타도 보험설계사 자격증도, 배우의 일상', '다양한 취미를 소개했다.'),
            ('금융 시상식', '왼쪽부터 금융위원장, 손해보험협회 전무 순이다.'),
            ('금융지주 회장 퇴임', '손해보험 대표와 금융지주 부회장을 역임한 뒤 취임했다.'),
            ('특수고용 근로자 실태 조사', '교사·배달원·작가·보험설계사·검침원 등의 직종을 조사했다.'),
            ('은행 정기검사에서 기관경고', '금감원이 은행 자금세탁방지 위반을 제재했다.'),
            ('은행, AI 학회 논문 발표', '은행의 금융소비자보호법 안내 누락은 불완전판매로 이어진다.'),
            ('피싱 수법 확산', '금융감독원 직원을 사칭한 피싱 피해가 늘었다.'),
            ('국민연금, 보험설계사와 배달 라이더 납부예외', '프리랜서 대상 서류 간소화'),
            ('금융그룹 디지털 포럼', '은행, 증권, 손해보험, 카드 등 계열사 직원이 참여했다.'),
            ('드라마 시청률 자체 최고', '등장인물이 사채 조직을 금융감독원에 신고했다.'),
            ('듀오, 청년층 데이트 불황 분석',
             '한화손해보험 펨테크연구소가 의뢰한 미혼 남녀 조사에서 연애 의향에 응답했다.'),
            ('남자배구, 태국에 또 패배',
             '차영석(KB손해보험)의 블로킹과 서브 에이스로 3세트를 만회했다.'),
            ('소비자민원평가-통신, 불완전판매 분쟁',
             '가입부터 해지까지 통신 상품 민원이 쏟아졌다.'),
            ('한투증권, 벨기에펀드 전액 손실 배상',
             '투자자들이 불완전판매를 주장해 금감원이 현장검사에 나섰다.'),
            ('[시험대 오른 AIBK] AI 리스크 관리',
             'IBK기업은행의 여신 사고와 불완전판매 점검 시스템을 분석한다.'),
        ]
        for title, description in cases:
            with self.subTest(title=title):
                article = dict(title=title, description=description,
                               keyword='인카금융서비스 보험상품', keyword_category='competitor',
                               summary='보험상품 GA 업계 분석')
                self.assertTrue(analyzer.source_role_noise_reason(article))
                self.assertTrue(analyzer.is_non_business_noise(article))
                self.assertEqual(analyzer.categorize(article), 'other')
                context = analyzer.apply_context_safety_guardrails(article, {
                    'category': 'competitor', 'tone': 'caution', 'own_mentioned': False,
                })
                self.assertEqual(context['category'], 'other')
                self.assertFalse(context['alert_eligible'])
                self.assertTrue(context['classification_decision_path']['relevance_exclusion_reason'])

    def test_material_insurance_and_sponsorship_are_preserved(self):
        cases = [
            ('금감원 보험료 조정 일정', '※ 보험료 조정안을 확정했다.'),
            ('금주 금융당국 주요 일정', '※ 인카금융서비스 제재 예고'),
            ('배구 홈경기 22득점', '보험사가 후원하고 상해보험 보장도 제공한다.'),
            ('방송 사연자 인터뷰', '보험설계사 위반으로 보험금 지급 분쟁이 발생했다.'),
            ('음주운전 실태', '손해보험사의 설문조사 결과 자동차보험 특약을 개선한다.'),
            ('개발사 분기 실적 발표', '보험사 시스템을 공급하고 있다. 고객정보 유출에 과징금 처분을 받았다.'),
            ('국민연금 가입기간과 개인연금', '연금보험 비교'),
            ('배구 대표팀 감독 인터뷰', '산재 사고 관련 보험금 지급 지연 문제'),
            ('은행권 연구 논문 발표', '방카슈랑스 보험상품 불완전판매 사례 분석'),
            ('국민연금 납부예외, 보험설계사와 라이더', '보험설계사 수수료 체계에 미치는 영향'),
            ('방송 속 보험설계사 살인 의혹', '보험금 편취를 노린 보험사기 사건'),
            ('피싱 사고 조사', '금감원 사칭 피싱 피해 보험금 지급 여부를 조사한다.'),
            ("선수 교체, 외국인 선수 30점 합작", "삼성화재는 경기 후 기부를 진행했다."),
            ("고령운전자 면허 반납", "손해보험업계가 안전장치 보급에 나섰다."),
            ("지분 제한 검토", "보험사 초과 지분 매각 명령이 가능하다."),
            ('3954만개 계정 털린 티빙, 사이버보험 필요성', 'KB손해보험 개인정보배상책임보험 보장 한도'),
            ('미혼 남녀 결혼 의향 조사', '한화손해보험 연구소 조사로 보험상품 보장 수요를 분석했다.'),
            ('통신 상품 불완전판매 분쟁', '휴대폰 보험계약의 불완전판매도 확인됐다.'),
            ('배구 V-리그 스폰서 계약', '흥국생명이 후원 계약을 맺고 블로킹 기부 행사를 진행한다.'),
            ('남자배구 선수 인터뷰', 'KB손해보험 소속 선수가 보험사기 혐의로 제재를 받았다.'),
            ('상금왕 경쟁, 골프 대회', '인카금융서비스 소속 선수의 대회 성적'),
            ('GA 설계사 보험사기 제재', '인카금융서비스 전직 설계사 제재'),
            ('은행 불완전판매 점검', '방카슈랑스 보험상품 판매와 보험계약 설명의무 점검'),
            ('삼성생명, 증권 투자 전략', '펀드 투자자를 위한 자산운용 계획'),
            ('얼라인파트너스, 신한증권과 헤지펀드 협력', '에이플러스에셋 지분을 담고 감사위원 선임과 주주환원을 요구했다.'),
            ('은행 불완전판매 규제 개편', '금융소비자보호법의 설명 의무를 개정한다.'),
        ]
        for title, description in cases:
            with self.subTest(title=title):
                self.assertEqual(analyzer.source_role_noise_reason(dict(title=title, description=description)), '')

    def test_headline_subject_beats_incidental_finance_and_publisher_suffix(self):
        for title in ('삼성화재, ESG 우수기업 선정', 'DB손보, 변호사 특약 가입 확대',
                      '전세 보증보험료 환급 안내', '한화손보 간병 보장 확대 카드 꺼냈다'):
            with self.subTest(title=title):
                article = dict(title=title + ' - 보험저널', source='보험저널',
                               description=title + ' 채권 관련 배경 설명')
                self.assertFalse(analyzer.is_incidental_insurance_mention_noise_article(article))
                self.assertFalse(analyzer.is_general_finance_noise_article(article))

    def test_company_must_be_party_to_a_completed_partnership(self):
        article = dict(title='협력사 분기 실적 공개', description='인카금융서비스와 공동 개발 업무협약(MOU)을 체결했다.')
        self.assertTrue(analyzer.is_substantive_list_mention(article, 'secondary'))
        for description in ('인카금융서비스와 업무협약 체결 검토 중', '인카금융서비스와 협상했다. 다른 회사와 MOU를 맺었다.',
                            '인카금융서비스와 업무협약을 체결한 적이 없다.'):
            self.assertFalse(analyzer.is_substantive_list_mention(dict(article, description=description), 'secondary'))

    def test_raw_source_body_can_preserve_insurance_context(self):
        article = dict(title='통신 불완전판매 분쟁', raw={'body': '실제 보험계약과 보험료 분쟁도 포함됐다.'})
        self.assertEqual(analyzer.source_role_noise_reason(article), '')

    def test_insufficient_evidence_is_not_a_noise_decision(self):
        self.assertEqual(analyzer.source_role_noise_reason({'title': '연애와 결혼의 미래'}), '')

    def test_archived_category_and_context_are_corrected_together(self):
        original = dict(title='통신 민원, 불완전판매 분쟁', category='regulation',
                        _ai_context={'category': 'regulation', 'tone': 'caution'})
        normalized = classification_normalizer.normalize_article(original)
        self.assertEqual(normalized['category'], 'other')
        self.assertEqual(normalized['_ai_context']['category'], 'other')
        self.assertEqual(original['category'], 'regulation')
        self.assertEqual(original['_ai_context']['category'], 'regulation')

    def test_new_display_guard_respects_manual_feedback(self):
        article = dict(title='통신 민원, 불완전판매 분쟁', category='regulation', _feedback_applied=True)
        self.assertEqual(classification_normalizer.normalize_article(article)['category'], 'regulation')


if __name__ == '__main__':
    unittest.main()
