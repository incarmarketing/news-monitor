"""Distinguish the reported event from incidental references in a source excerpt."""

import re


def insurer_not_participating(lead: str) -> bool:
    return bool(re.search(
        r"(?:생명보험|손해보험|보험사|생보사|손보사)(?:는|가|의)?[^.,·]{0,25}"
        r"(?:불참|참여(?:하지\s*않|하지\s*못|에서\s*제외)|참여\s*대상에서\s*제외)"
        r"|(?:은행|증권사|카드사)(?:에서)?만\s*(?:참여|시행|운영)", lead
    ))


def customer_rollout(title: str, lead: str) -> bool:
    """A group-wide service operating at branches is more than an affiliate list."""
    return bool(re.search(r"금융|은행|지주", title)
                and re.search(r"돌봄|치매|시니어|고령|취약계층|자산\s*관리|안부", title)
                and re.search(r"(?:생명보험|손해보험|보험사|생보사|손보사).{0,65}(?:참여|시행|운영)", lead)
                and re.search(r"(?:지점|영업점|센터).{0,40}(?:인증|이용|시범|운영|도입|제공)", lead)
                and not insurer_not_participating(lead)
                and not re.search(r"중단|철회|민원|불완전|제재|사고|피해|무산|분쟁|검사", title + lead))


def adverse_outlook(lead: str) -> bool:
    # Improvements offset weakness only within the same sector's assessment.
    for segment in re.split(r"[,;.。]\s*(?=(?:반면\s*)?(?:생명보험사|손해보험사|생보사|손보사|은행|증권사))", lead):
        if (re.search(r"(?:보험업권|생보사|손보사|보험사).{0,48}(?:성장|수익성).{0,30}(?:약화|정체|악화|둔화)", segment)
                and not re.search(r"회복|해소|벗어|개선|(?:약화|정체|악화|둔화).{0,8}(?:없|않|아니)", segment)):
            return True
    return False


_AUTHORITY = re.compile(r"금감원|금융감독원|금융위(?!기|험)|금융당국|감독당국")
_POLICY = re.compile(r"법안|법령|개정|과태료|과징금|시행|제재|행정\s*예고|의무화")
_OPINION = re.compile(
    r"^\s*(?:[\[【(<][^\]】)>]{0,14})?(?:사설|오피니언|칼럼|기고|기자수첩|기자의\s*눈)\s*[\]】)>:-]"
)
_PAYMENT = re.compile(r"간편결제|결제|선불|송금|이체|체크카드|신용카드|가맹점|배달|환전|전자금융업자")


def consumer_fee_commentary(title: str, lead: str, source: str) -> bool:
    """A column questioning the benefit of lower costs is not itself a new rule."""
    if not _OPINION.search(title) or _POLICY.search(title):
        return False
    if not (re.search(r"소비자|가입자|계약자|고객|보험료", title)
            and re.search(r"수수료|사업비|계약체결비용|신계약비", title)
            and re.search(r"인하|감축|깎|절감|줄였|줄인|낮추|낮춰|낮아|축소", title)
            and re.search(r"어디|왜|의문|얼마나|효과|체감|돌아갔|혜택|실효|[?？]|까(?:[.…\s]|$)", title)):
        return False
    if re.search(r"시행일|확정|의결|입법|고시|공시|과징금|제재|판결|위반|적발|상한|한도|개정안", title):
        return False
    if re.search(r"(?:당국|금감원|금융위|정부).{0,50}(?:의결|확정|처분|영업정지|시행일|입법예고|고시했)", lead):
        return False
    different_market = r"은행|증권|수신|대출|거래소|중개보수"
    sector = r"보험료|보험계약|보험\s*판매|설계사|모집수수료|계약체결비용|생보사|손보사|보험사"
    if re.search(sector, title):
        return True
    if _PAYMENT.search(title) or re.search(different_market, title):
        return False
    if re.search(sector, lead):
        return True
    # A trade publication helps disambiguate generic 'fees' only if no
    # different market or product is actually named in the article.
    return "보험" in source and not (_PAYMENT.search(lead) or re.search(different_market, lead))


def security_nonincident(title: str, lead: str) -> bool:
    """A denial alone does not negate evidence of a real incident."""
    if not re.search(r"해킹|보안|침해|뚫렸|정보\s*(?:유출|노출|누출)", title):
        return False
    if not re.search(r"모의\s*훈련|훈련|시뮬레이션|오보|사실무근|정정", title):
        return False
    text = title + " " + lead
    if re.search(r"피해자|위반|제재|과징금|적발|신고|침해\s*확인|통지|차단\s*실패|"
                 r"추가.{0,12}(?:유출|노출|누출|침해)|(?:유출|노출|누출).{0,10}\d+\s*(?:명|건)|"
                 r"\d+\s*(?:명|건).{0,18}(?:유출|노출|누출)|"
                 r"(?:유출|노출|누출)(?:이|을)?\s*(?:확인|발생|됐|되었)", text):
        return False
    return bool(re.search(r"(?:정보(?:가|는|의)?\s*(?:유출|노출|누출|빠져나간|새어\s*나간|유출된|노출된)|"
                          r"침해\s*(?:사고|사실|흔적)|해킹\s*(?:시도|사고))"
                          r"\s*(?:사실|정황|흔적|증거|기록)?(?:이|은|도|는)?\s*(?:없|아니|발생하지\s*않)", text))


def aggregate_ga_performance(title: str) -> bool:
    """Count agencies in the denominator, not insurers ranked within one agency."""
    if not re.search(r"실적|매출|매출액|신계약|영업이익|영업적자|판매량|점유율|M/S", title, re.I):
        return False
    if re.search(r"규제|위반|제재|과징금|감독원|금감원|조사\s*착수|금융위|한도|분급|불완전판매|사기", title):
        return False
    agency = r"(?:(?<![a-zA-Z])GA(?![a-zA-Z])|(?:법인\s*)?보험대리점)"
    multiple = r"(?:[2-9]|\d{2,})\s*(?:개사|곳|사(?![가-힣]))"
    metric = r"(?:합산|합계|총계|전체|평균|통합|종합)"
    period = r"(?:(?:\d{1,2}월|\d분기|[상하]반기|연간)\s*)?"
    return bool(re.search(
        rf"{agency}\s*{multiple}\s*(?:의\s*)?(?:{period}{metric}|중\s*\d+\s*(?:곳|개사))"
        rf"|{multiple}\s*{agency}\s*(?:의\s*)?{period}{metric}"
        rf"|(?:주요|전체|대형|상위\s*\d+\s*개|전국)\s*{agency}\s*{period}(?:합산|평균|합계)\s*"
        rf"(?:판매|영업|신계약|실적|매출|점유율)", title, re.I))


def insurer_funding_commitment(title: str, lead: str) -> bool:
    """A quantified contribution is different from a participant or attendance list."""
    return bool(re.search(r"증안펀드|증시안정펀드|채권시장안정펀드|채안펀드", title)
                and re.search(r"약정액|출자액|출자금|분담금|출연금", lead)
                and re.search(r"(?:손해보험|생명보험|[가-힣A-Z]{2,}생명|생보사|손보사)"
                              r"(?:[·ㆍ,]\s*[가-힣A-Za-z]{2,14}){0,5}(?:은|는|가|이)?\s*\d[\d,.]*\s*(?:억|조)", lead)
                and not re.search(r"전망치|미확정|검토만|사실무근|불참|철회|제외|해지|미참여", title + lead))


def cross_sector_policy(title: str, lead: str) -> bool:
    """An actual market-wide instruction is stronger than a product name or an attendee list."""
    if not re.search(r"금융위(?!기)|금융감독원|금감원|금융당국|정부", title + " " + lead):
        return False
    if re.search(r"취소|무산|철회|백지화|사실무근|계획\s*없|아니|오보|검토만", title):
        return False
    if re.search(r"증안펀드|증시안정펀드", title):
        return bool((re.search(r"보험\s*업계.{0,20}책임|보험\s*업권에.{0,12}요청", lead)
                     and re.search(r"주문|요청|지시", lead))
                    or (_AUTHORITY.search(title) and re.search(r"긴급|소집|가동\s*결정", title)
                        and re.search(r"보험협회|보험업권", lead)))
    if (re.search(r"투자\s*(?:성\s*)?상품|금융상품", title + " " + lead)
            and re.search(r"(?:판매|설명)\s*기준\s*강화|상품\s*제조\s*설계\s*강화", title)
            and re.search(r"금융회사|전\s*업권|금융권\s*전반", lead)
            and re.search(r"설명|내부통제|소비자보호", lead)
            and not re.search(r"은행(?:만|에\s*한)|증권사(?:만|에\s*한)|보험.{0,6}제외", title + lead)):
        return True
    return bool(_AUTHORITY.search(title) and re.search(r"점검|조사|경보|집중\s*검사", title)
                and re.search(r"(?:실손|보험계약|보험금|보험료).{0,40}(?:부당승환|불완전판매|지급거절)", lead)
                and re.search(r"위험요인|위험\s*요소|점검\s*대상|소비자\s*경보", lead))


def _binding_clause_change(title: str, lead: str) -> bool:
    if not re.search(r"보험\s*약관", title):
        return False
    text = title + " " + lead
    if (not re.search(r"조문\s*제목|중요\s*(?:조문|조항)|면책.{0,8}의무", text)
            or re.search(r"제안|자율|검토\s*중|미정|연기|유예|철회|무산|취소|권고|설명회"
                         r"|의무(?:화)?(?:가|는|를)?\s*(?:없|아니|면제|부인|하지\s*않)", text)):
        return False
    # The effective date and clause headings can define the rollout before the action verb.
    if re.search(r"(?:분기|월|일)부터.{0,35}(?:개발.{0,12}신상품|개정.{0,10}상품).{0,50}조문\s*제목", text):
        return True
    if not re.search(r"(?:표시|표기)(?:하(?:여야|라|도록\s*(?:명령|지시|의무))|해야|토록|\s*의무)|의무화", text):
        return False
    deadline = re.search(r"(?:\d+\s*(?:월|일|분기|년)|연말|내년|이달|다음\s*달)\s*(?:말\s*)?(?:부터|까지)", text)
    scope = _AUTHORITY.search(text) or re.search(r"보험사|보험회사|생보사|손보사|신상품|개정\s*상품", text)
    return bool(re.search(r"모든\s*보험회사", text) or (deadline and scope))


def _supervisory_pressure(title: str, lead: str, ga: bool) -> bool:
    if re.search(r"백지화|계획\s*없|해소|무혐의|철회|오보|사실무근|규제\s*완화|의무화\s*무산", title):
        return False
    if cross_sector_policy(title, lead):
        return True
    if _binding_clause_change(title, lead):
        return True
    if (re.search(r"보험사|생보사|손보사|보험업계", title)
            and re.search(r"(?:경영|위험|건전성)\s*공시\s*(?:강화|개편|확대)", title)
            and re.search(r"알려야|공시\s*항목.{0,8}추가|의무화|요구", title + lead)
            and not re.search(r"강화설|의무.{0,6}(?:없|아니|면제)|미정|확정되지|유예", title + lead)):
        return True
    if (re.search(r"보험사|보험업계", title) and "보험계약" in title and "보장제도" in title
            and re.search(r"정부|감독당국|규제기관", lead) and re.search(r"보호|보장\s*대상|가입\s*의무", lead)
            and re.search(r"도입|시행|적용|보장\s*대상.{0,8}제외", title + " " + lead)
            and not re.search(r"연기|유예|무산|미정|철회", title + lead)):
        return True
    if (re.search(r"생명보험|손해보험|보험회사", title)
            and re.search(r"자금\s*세탁\s*방지.{0,14}(?:강화|의무화|확대)", title)
            and not re.search(r"자율|캠페인|선언|교육|수상|훈련", title)):
        return True
    if (re.search(r"근로자성|근로자\s*지위", title) and re.search(r"임금|법정수당|해고", title)
            and re.search(r"보험설계사.{0,15}(?:위촉|위탁|계약)", lead)
            and re.search(r"소송|원고|재판|판결", lead)):
        return True
    if (re.search(r"보안|해킹|정보\s*유출", title) and re.search(r"위법|위반", title)
            and re.search(r"점검|검사|확인", title)
            and re.search(r"당국|금감원|금융위", title + lead)
            and re.search(r"전\s*업권|보험대리점|생보사|손보사|보험사", title + lead)
            and not re.search(r"위(?:반|법).{0,6}(?:없|아니|미확인)|모의|예방", title)):
        return True
    if (re.search(r"보험|실손|생보|손보", title + lead)
            and re.search(r"예보료|예금보험료율|기본자본\s*규제|자본규제", title)
            and re.search(r"인상안|부담|규제\s*강화", title)
            and not re.search(r"완화|부담\s*(?:줄|덜|감소)|인상\s*없", title)):
        return True
    if (re.search(r"한은|한국은행|금융당국", title) and re.search(r"기후|탄소", title)
            and re.search(r"금융권|금융산업|금융시스템", title) and re.search(r"급감|손실|취약", title)
            and re.search(r"평가\s*대상|스트레스\s*테스트", lead)
            and re.search(r"생명보험사|손해보험사|보험업권", lead)):
        return True
    if (re.search(r"금융지주|금융사", title) and re.search(r"임원|회장|CEO", title)
            and re.search(r"연임|선임", title) and re.search(r"새\s*요건|요건\s*강화", title)
            and _AUTHORITY.search(lead) and re.search(r"책무구조도|관련\s*법안|의결요건", lead)):
        return True
    if _AUTHORITY.search(title):
        if (re.search(r"IFRS\s*17|계리\s*가정|해지율\s*가정", title, re.I)
                and re.search(r"손질|재정비|제한|강화|변경|조정", title)
                and not re.search(r"계획\s*없|보류|유예|오해|아니", title)):
            return True
        if (re.search(r"보험|생보|손보|종신|실손", title)
                and re.search(r"세칙\s*(?:정비|개정)|약관.{0,6}손\s*본|공시\s*(?:확대|강화)", title)
                and not re.search(r"유예|미정|보류|아니|검토만|무산", title)):
            return True
        if re.search(r"수사\s*의뢰|고발", title) and re.search(r"보험사기|보험금\s*편취", title + lead):
            return not re.search(r"의뢰.{0,4}않|고발.{0,4}취하", title)
        if (re.search(r"금융사|금융회사|금융권", title) and "지배구조" in title
                and re.search(r"전\s*금융회사|보험사", lead) and re.search(r"도입|적용|의무", lead)):
            return True
    if ((ga or re.search(r"보험|손보|생보|실손", title))
            and re.search(r"공정위|공정거래위원회|국회|금감원|금융위|금융당국|정부", title)
            and re.search(r"동의\s*의결\s*절차|(?:상법|보험업법|금소법|감독규정)\s*개정|"
                          r"(?:시행령|법안|개정안)\s*(?:통과|발의|의결)", title)
            and not re.search(r"철회|없었|무산|반대|아니다|완화|면제|예방\s*교육", title)):
        return True
    if (re.search(r"보험|실손|손보|생보", title) and re.search(r"보장\s*한도|판매\s*수수료|계약체결비용", title)
            and re.search(r"규제.{0,12}(?:확대|도입|시행|강화)", title)
            and re.search(r"시행|앞두|적용|의무", title + lead)):
        return True
    # New obligations require both a rule-making actor and a concrete action.
    if ((ga or re.search(r"보험|실손|생보사|손보사", title))
            and (_AUTHORITY.search(title + " " + lead) or re.search(r"국회|정무위|당국|법령", title + " " + lead))
            and re.search(r"의무화|의무\s*(?:강화|확대|신설)|기준\s*강화|입법\s*예고|(?:개정안|법안)\s*(?:상정|발의)|의결", title)
            and re.search(r"의무|해야|[가-힣]야\s*(?:한다|된다|하나|할\s*것)|준수|감독\s*규정|법령|법안|규정한다|규정했다|규정(?:을)?\s*개정", lead)
            and not re.search(r"백지화|철회|부인|무산|완화|의무.{0,8}(?:없|면제|유예)|검토\s*안\s*해|아니다|미정", title + lead)):
        return True
    if ((ga or re.search(r"보험|판매\s*채널|모집\s*제도", title))
            and re.search(r"국회|정무위|국정감사", title)
            and re.search(r"토론회|공청회|간담회|청문회", title)
            and re.search(r"모집제도|설계사|보험소비자", lead)
            and re.search(r"불완전판매|소비자\s*피해|제도\s*개선|책임\s*강화", lead)):
        return True
    if (re.search(r"보험사|보험회사|보험업계|생보사|손보사", title)
            and re.search(r"공시.{0,10}(?:강화|확대|의무)|공개\s*의무", title)
            and re.search(r"(?:공시|공개|보고).{0,8}(?:해야|의무|요구)", lead)
            and not re.search(r"의무.{0,6}(?:없|아니|면제|유예)|확정되지|사실무근", lead)):
        return True
    if not _AUTHORITY.search(title):
        return False
    if (re.search(r"보험사|보험업권|손보사|생보사", lead)
            and re.search(r"스트레스\s*테스트|위기\s*상황\s*분석|건전성\s*평가", lead)
            and re.search(r"손실|자본\s*부족|취약|건전성\s*악화", title)
            and not re.search(r"손실.{0,8}(?:없|미미|감소)|이상\s*없|양호", title)):
        return True
    return bool(re.search(r"보험|생보|손보", title + lead)
                and re.search(r"정리|매각|인수|재매각|대주주", title)
                and re.search(r"난항|지연|무산|불발|차질|제동", title)
                and re.search(r"대주주\s*변경|인허가|승인\s*심사|부실금융기관|경영개선명령", lead))


def _policyholder_pressure(title: str) -> bool:
    if not re.search(r"보험|실손|생보|손보", title):
        return False
    if re.search(r"해소|해결|방지|예방|완화|철회|없애|공백.{0,8}(?:메워|메울|줄여)|우려.{0,6}없|사실무근|오보", title):
        return False
    return bool(re.search(r"(?:보장|보상|보호)\s*(?:공백|사각지대).{0,12}(?:여전|심화|확대|방치|지속|커져|우려)", title)
                or (re.search(r"보험금|보상금|급여금", title)
                    and re.search(r"유족|가입자|계약자|수익자|소비자|환자", title)
                    and re.search(r"고소|소송|고발|지급\s*거절|지급\s*거부|법정\s*다툼", title))
                or (re.search(r"과잉\s*(?:이용|진료|청구)|비급여\s*남용", title)
                    and re.search(r"(?:보험료|손해율).{0,6}(?:상승|인상|악화|증가|부담)", title)))


def coverage_limit_change(title: str, lead: str) -> bool:
    return bool(re.search(r"보험|보장|담보", title) and re.search(r"한도|규제", title)
                and _AUTHORITY.search(lead)
                and re.search(r"(?:보장|가입|지급)\s*(?:한도|금액).{0,18}(?:확대|축소|제한|강화)", lead)
                and re.search(r"보험사|정액(?:형)?\s*담보|실손", lead)
                and not re.search(r"철회|사실무근|확정되지|미정|완화|보도\s*부인|사실이\s*아니", title + lead))


_NO_MEASURE = re.compile(
    r"(?:계획|방침|사실|검토한\s*바|예정)(?:이|은|는|가|도)?\s*없|"
    r"아니(?:다|라고|라며)|하지\s*않|확정되지|미정|보류|연기|백지화|전면\s*취소"
)


def _sector_actor(title: str, lead: str) -> tuple[str, str, str] | None:
    """Separate rule changes from sector responses and regulator-sourced statistics."""
    text = title + " " + lead
    if re.search(r"과징금|시정\s*명령|위반|제재|과태료|피해\s*발생|사실무근|철회|무산|부인|오보", text):
        return None
    authority = _AUTHORITY.search(lead)
    if authority:
        # Do not associate the authority with actions in a different sentence.
        action = re.split(r"[.!?。]\s+|\n", lead[authority.end():], maxsplit=1)[0][:100]
        if (_NO_MEASURE.search(title) or _NO_MEASURE.search(action)
                or re.match(r"(?:원회)?에(?:게)?\s", action)):
            return None
        if (re.search(r"보험료|보험금|보증보험", title)
                and re.search(r"미환급|미수령|미청구|환급금|찾아주", title)
                and re.search(r"(?:환급|반환|지급)\s*(?:안내|통지|절차|대상).{0,12}(?:강화|확대|의무화)", action)
                and not re.search(r"단순\s*안내|제안|요청|촉구|건의", action)):
            return "regulation", "caution", "감독기관이 미수령 보험료·보험금의 안내 절차나 적용 대상을 변경하는 보도입니다."
        if (re.search(r"금융권|금융사|금융업권|금융회사|보험업권", title)
                and re.search(r"인공지능|AI\b|디지털", title, re.I)
                and re.search(r"(?:규제|제도|규정).{0,8}(?:정비|변경|개선|개편|완화|강화)", title)
                and re.search(r"망\s*분리|데이터\s*규제|전자금융\s*감독규정|규제\s*특례", action)
                and re.search(r"실증|시범|허용|시행|개선|조정", action)
                and not re.search(r"건의|제안|요구|요청|촉구", text)):
            return "regulation", "caution", "금융당국의 실증·제도 변경이 금융업권의 데이터 처리나 업무 규정에 영향을 줄 수 있습니다."
        if (re.search(r"집계|통계|현황|자료에\s*따르면", action)
                and len(set(re.findall(r"(?:중도|만기|휴면|미청구|미수령)\s*보험금(?=\s*\d)", lead))) >= 2
                and not re.search(r"의무|개정|시행|규제|검사|점검|거절|지연|반발|분쟁|소송|부실|확대|강화", text)):
            return "industry", "neutral", "보험금 종류별 잔액을 소개한 통계로, 금융당국은 집계 출처입니다."
    if _AUTHORITY.search(text) or re.search(r"입법|개정안|시행령|법안|명령|의무화|고시|적발|처분", text):
        return None
    if (re.search(r"(?:GA|보험\s*대리점)\s*협회", title, re.I)
            and re.search(r"비대위|비상대책위|대책반|태스크포스|TF\b", title, re.I)
            and re.search(r"발족|신설|개편|확대|재편|전환|구성", title)
            and re.search(r"(?:규제|법령|감독제도|제도\s*변화).{0,20}(?:대응|대비|반발)", lead)):
        return "competitor", "caution", "감독기관의 규정 발표가 아니라 규제 변화에 대응하는 보험대리점협회의 활동입니다."
    if (re.search(r"(?:생보|손보|보험)업계", title)
            and re.search(r"소비자\s*보호|고객\s*보호|계약자\s*보호", title)
            and re.search(r"협력|위촉|자율|협약|공동|협업", title)
            and re.search(r"(?:불완전\s*판매|부당\s*승환|민원).{0,8}(?:근절|예방|줄이|방지|차단)", lead)
            and not re.search(r"불법|피해|급증|분쟁|부실|실패|논란|지적|처벌|수사", text)):
        return "industry", "neutral", "업계가 자율적으로 추진하는 소비자보호 활동이며 실제 위반이나 당국의 새 규정 발표가 아닙니다."
    return None


def headline_reason(title: str, lead: str, source: str, category: str, tone: str) -> str:
    if category == "other":
        if _PAYMENT.search(title) and "수수료" in title:
            return "제목의 수수료는 보험 모집이 아니라 결제·송금 등 다른 서비스에 관한 것입니다."
        return "보험 관련 표현은 배경 또는 비교 사례이며 주된 보도 대상은 다른 분야입니다."
    if category == "regulation" and tone == "caution" and coverage_limit_change(title, lead):
        return "금융당국의 보험 보장·가입 한도 관리 범위 변경이 확인돼 정책 주의로 분류했습니다."
    actor = _sector_actor(title, lead)
    if actor and actor[:2] == (category, tone):
        return actor[2]
    if category == "industry":
        if tone == "neutral" and _fraud_prevention_award(title):
            return "보험사의 보험사기 방지·적발 공로에 대한 포상 보도입니다. 당국의 제재나 피해 경보와 구분했습니다."
        if tone == "neutral" and customer_rollout(title, lead):
            return "보험 계열사가 서비스에 참여하고 지점에서 운영한 근거가 있습니다."
        if tone == "caution" and consumer_fee_commentary(title, lead, source):
            return "수수료 조정이 소비자에게 돌아가는지 따지는 논평으로, 새 규정 발표와 구분했습니다."
        if tone == "caution" and re.search(r"해킹|뚫렸|정보\s*(?:유출|침해|노출)", title):
            return "보험업계 보안 침해 관련 위험 신호입니다. 당사 피해가 확인됐다는 뜻은 아닙니다."
    return "검색어가 아닌 원문의 주체와 구체적인 보험·감독 사안으로 구분했습니다."


_CONTROL_TOOL = re.compile(
    r"(?:보험\s*사기|부당\s*승환|불완전\s*판매)\s*(?:탐지|예방|방지|적발|차단)(?:용|을\s*위한)?\s*"
    r"(?:시스템|솔루션|프로그램|체크\s*리스트|매뉴얼|교육|장치|모형|지침|가이드)"
)
_ROUTINE_CHANGE = re.compile(
    r"(?:점검표|서식|체크\s*리스트|양식|업무\s*매뉴얼|조회\s*(?:방식|절차)|전산망|전산\s*시스템|"
    r"신청\s*(?:방식|절차)|상담\s*시스템|로그인\s*방식|전자\s*문서).{0,18}"
    r"(?:개편|조정|도입|전산화|변경|개정|배포|교체|발간|신설|업데이트)"
)


def ordinary_operation(title: str, lead: str, *, own: bool = False) -> bool:
    """The object of a control tool or an appointment is not itself an incident."""
    if not (_CONTROL_TOOL.search(title) or _ROUTINE_CHANGE.search(title) or (not own and re.search(
        r"선임|취임|정기\s*인사|영입|채용|시상식|시상\s*행사|수상|워크숍|"
        r"(?:인수|합병|출자|지분\s*매입|통합)\s*(?:절차\s*)?(?:마무리|완료|최종\s*확정)|"
        r"(?:수수료|수당|판매비|인센티브).{0,14}(?:정산|지급|입금)\s*(?:일|일자|시점|방식|일정|절차).{0,9}(?:안내|변경|조정|공지)|"
        r"(?:고객|상담|전용|지원|모바일|외국인|계약자|가입자).{0,16}(?:창구|센터|서비스|앱|시스템|채널|콜센터)"
        r".{0,15}(?:도입|시행|신설|개설|운영|출시|개시|확대|오픈|개편)|"
        r"(?:제휴|파트너|전용|초청|전담|대상|전문|교육).{0,20}(?:출시|행사|교육|설명회|세미나|간담회|연수|시판|공급)|"
        r"(?:실적|매출|계약|신계약|보험료|판매량|점유율).{0,16}(?:\d+\s*위|선두|최대|기록|증가)", title
    ))):
        return False
    news = _CONTROL_TOOL.sub("", title + " " + lead)
    return not re.search(
        r"당국|금감원|금융위|규제|개정안|감독규정|입법|의무화|분급제|1200\s*%|과태료|과징금|징계|제재|실패|위반|적발|피해|미흡|사고|오류|논란|"
        r"부실|의혹|불법|강요|수사|분쟁|해임|반발|부당|차질|유출|유실|해킹|장애|불완전|사기|횡령|"
        r"부담|취소|급락|급감|하락|적자|손실|악화|무산|부과|중단|우려|감소|지연|조사|경고", news)


def confirmed_insurance_ad_finding(title: str, lead: str) -> bool:
    if "적발" not in title or "광고" not in title or not _AUTHORITY.search(title):
        return False
    if not re.search(r"(?:보험|생보사|손보사|(?<![a-zA-Z])GA(?![a-zA-Z]))"
                     r".{0,32}(?:허위|과장|부당|기만)\s*광고.{0,14}적발", title, re.I):
        return False
    return not re.search(r"공단|국민건강보험|신용카드|주택담보대출|모의|훈련|무혐의|오보|사실무근|"
                         r"적발(?:을\s*위한|을|은|이|에|하지)?\s*(?:계획|방안|예정|실패|부인|아니|않)|"
                         r"적발(?:한|된)?\s*(?:사실|적|사례|정황|보도)(?:이|가|은|는|를|을)?\s*(?:부인|아니|없|사실과\s*다르)", title + " " + lead)


def enforcement_result(title: str, lead: str) -> bool:
    return bool(re.search(r"검사|점검|조사|제재|감독|위반|징계", title)
                and _AUTHORITY.search(lead)
                and re.search(r"적발|과징금|과태료|영업\s*정지|시정\s*명령|등록\s*취소", lead)
                and not re.search(r"무혐의|아니|오보|철회|취소소송|취소\s*판결|사실무근|부인|미부과|없었|예방", lead))


_REVERSED = re.compile(
    r"사실무근|오보|정정|부인|무혐의|아니|오해|우려\s*해소|탈피|탈출|흑자\s*전환|"
    r"(?:손실|적자)에도.{0,16}(?:이익|순익|수익).{0,8}(?:성장|개선|증가)|"
    r"(?:손실|적자|분쟁|민원|부담|불확실성)\s*(?:폭이?|규모가?|이|가|은|는)?\s*(?:축소|해소|감소|개선|줄|벗어)|"
    r"(?:유출|침해|사고|피해).{0,6}(?:막았|미발생|가정한|모의훈련)|"
    r"(?:유출|발생|손실|거절|실패)(?:된|한)?\s*(?:사실|사례|적|정황)?(?:이|은|도)?\s*없"
)
_FINANCIAL_STRESS = re.compile(
    r"순손실|적자\s*전환|투자\s*손실|줄줄이.{0,5}적자|실적\s*부진|"
    r"(?:신계약|영업익|순이익|장기인보험|판매액).{0,15}(?:급감|반토막|뚝|밀려)|"
    r"(?:사업비|영업비용|조달비용).{0,12}(?:급증|폭증|\d{2,3}(?:\.\d+)?%\s*증가)|"
    r"(?:매각|인수)\s*(?:실패|불발|무산)|해약환급금준비금.{0,24}부담.{0,10}(?:내후년|수년)|"
    r"(?:계리\s*가정|손해율).{0,20}(?:논란|과소\s*평가)|(?:만기|해지).{0,8}쓰나미"
)


def product_language(title: str) -> bool:
    if re.search(r"국민연금|공적연금|기초연금|공무원연금|연금복권|연금술", title):
        return False
    if (re.search(r"(?:종신|정기|저축성|보장성)\s*보험|단기\s*납\s*종신", title)
            and re.search(r"환급(?:률|율|금)", title)
            and re.search(r"비교|보험사별|생보사별|\d+\s*년\s*(?:납|유지|시점)|\d+(?:\.\d+)?\s*%", title)):
        return True
    return bool(re.search(r"(?:개인|종신|톤틴)\s*연금|연금\s*보험|(?:손보|생보)\s*상품|"
                          r"표준해약공제액|고액\s*보장.{0,30}진단비|약관.{0,25}보장.{0,6}면책|"
                          r"가입\s*설계.{0,32}설계\s*매니저|사업단.{0,25}FP\s*모집", title)
                or ("연금" in title and re.search(r"목돈|평생|장수|\d+세까지", title)))


def non_insurance_reference(title: str, lead: str) -> bool:
    """A glossary entry or a separate past transaction is not the headline event."""
    if re.search(r"보험|손보|생보|계약자|보상|보장|배상|금융지주|금융그룹", title):
        return False
    if (re.search(r"납품|대금|정산|유통", title)
            and re.match(r"\s*(?:☞|※|용어\s*설명)?\s*(?:지급)?보증보험\s*[:：]", lead)
            and not re.search(r"가입\s*의무|의무\s*가입|발급\s*거절|보험금\s*지급", lead)):
        return True
    return bool(re.search(r"(?:전자|반도체|제조사|통신사).{1,28}인수", title)
                and re.search(r"(?:손해보험|화재|생명)(?:은|는).{1,50}보험사.{0,55}인수.{0,12}(?:했다|맺었다)", lead)
                and not re.search(r"공동|참여|투자금|지분\s*투자|자금\s*지원|컨소시엄에", lead))


def _fraud_prevention_award(title: str) -> bool:
    if not re.search(r"보험\s*사기", title):
        return False
    if re.search(r"실패|미흡|부실|논란|의혹|연루|공모|부정\s*수상|취소|환수|박탈|송치|구속|"
                 r"주의보|검사\s*착수|조사\s*착수|(?:등록|영업|업무)\s*정지|적발(?:돼|됐다|되었)", title):
        return False
    if (re.search(r"보험\s*사기.{0,9}(?:예방|방지|차단)", title)
            and re.search(r"수상|공로|포상|표창|시상식", title)):
        return True
    # Feeds can cut off '수상'. The award name is distinct from an action by the regulator.
    return bool(re.search(r"(?:금감원|금융감독원)장상(?:을|도|과)?(?![가-힣])", title)
                and re.search(r"보험\s*사기.{0,12}(?:방지|예방|차단|탐지|적발|대응|잡아)", title))


def insurance_measure(title: str, lead: str, *, carrier: bool, ga: bool) -> tuple[str, str] | None:
    """Distinguish binding measures and realized harm from guidance or recognition."""
    adverse = re.search(r"과징금|과태료|제재|징계|위반|수사|기소|검거|적발된|피해자|편취|혐의", title)
    cancelled = re.search(r"철회|무산|부인|사실무근|오보|계획\s*없|미확정|확정된\s*바\s*없|취소|백지화", title)
    if (re.search(r"정보.{0,9}(?:유출|털렸|탈취)", title) and re.search(r"보상|배상", title)
            and re.search(r"보험업계|배상책임보험|보험사", lead)
            and re.search(r"법정\s*최저|보상\s*한도|보장\s*부족|보상\s*공백", lead)
            and not cancelled and not _AUTHORITY.search(title)):
        return "industry", "caution"
    if carrier and not adverse and not cancelled and _fraud_prevention_award(title):
        return "industry", "neutral"
    if cancelled or adverse:
        return None
    if (re.search(r"폭우|폭설|폭풍|태풍|우박|침수|산불", title)
            and re.search(r"(?:손해보험사|손보사|보험업계|보험사).{0,45}(?:피해|접수).{0,58}\d[\d,]{2,}\s*(?:건|대)", lead)
            and not re.search(r"모의|훈련|예방|대비|가정|전망|예상", title)):
        return "industry", "caution"
    if (re.search(r"(?:생보|손보|보험)\s*(?:업계\s*)?사회공헌(?:협의회|위원회)", title)
            and re.search(r"보급|협약|지원|기부|후원|기탁", title)):
        return "industry", "neutral"
    if (carrier and not ga and not _AUTHORITY.search(title)
            and re.search(r"성장\s*전략|경영\s*전략|사업\s*계획", title)
            and not re.search(r"논란|규제|위기|부실|악화|손실|중단|적자|정지|부담|갈등|난항|부진|실패", title)):
        return "industry", "neutral"
    if _AUTHORITY.search(title):
        if (re.search(r"보험\s*(?:사|업|권|감독)|보험\s*대리점", title) or ga):
            if (re.search(r"(?:공시|공개)(?:\s*체계|\s*제도|\s*기준)?.{0,12}(?:개편|강화|손질|의무)", title)
                    or re.search(r"(?:위탁|수탁|관리\s*책임).{0,20}(?:관리\s*)?(?:주문|지시|점검|강화|촉구)", title)):
                return "regulation", "caution"
            if (re.search(r"인사|인선|부서장\s*교체", title)
                    and not re.search(r"현장\s*검사|압수|관리\s*강화|부당|논란", title)):
                return "regulation", "neutral"
        if "계약체결비용" in title and re.search(r"산식|기준|예시|한도|상한", title):
            return "regulation", "caution"
    if re.search(r"공사\s*손해보험|건설공사.{0,10}손해보험", title):
        public = re.search(r"공공|지자체|정부|(?:^|\s)[가-힣]{2,6}(?:시|도|군|구)(?:청)?[,·]", title)
        if (re.search(r"의무\s*가입|가입\s*의무|의무화", title)
                or (public and "확대" in title and not re.search(r"상품|혜택|특약|보장\s*확대", title))):
            if not re.search(r"검토|희망|자율|면제|제안|해야|권고|의무.{0,6}(?:없|아니)", title):
                return "regulation", "caution"
    if (re.search(r"보험료|해지환급금", title) and re.search(r"해지권|해지\s*시한", title)
            and re.search(r"소멸|환급\s*불가|못\s*받", title + " " + lead)
            and re.search(r"대법원|법원.{0,24}판결", title + " " + lead)):
        return "regulation", "caution"
    if ga and re.search(r"공통비|계약체결비용", title) and re.search(r"공제|분담", title) and re.search(
            r"갈등|이견|평행선|논란|대립", title):
        return "regulation", "caution"
    if "표준해약공제액" in title and "계약체결비용" in title:
        if re.search(r"제동|한도|상한|개정|의무|축소|규제|강화|파장", title):
            return "regulation", "caution"
        if re.search(r"비교|차이|동일|산정\s*(?:예시|방법)", title) and not re.search(r"반발|갈등|논란|기한", title):
            return "regulation", "neutral"
    if (re.search(r"유지관리\s*수수료", title) and re.search(r"서비스|안내|문답", title)
            and not re.search(r"의무|금지|부당|미지급|반대|피해|부담|갈등|준수", title + " " + lead)):
        return "regulation", "neutral"
    if (re.search(r"설계사.{0,10}(?:교체|변경|바꾸)", title) and re.search(r"불편|불만|별따기|거부|어렵", title)
            and not _AUTHORITY.search(title)):
        return "industry", "caution"
    return None


def reported_event(title: str, lead: str, *, carrier: bool, carrier_actor: bool, ga: bool) -> tuple[str, str] | None:
    """Separate an actual operating result from the sales channel or a regulatory backdrop."""
    measure = insurance_measure(title, lead, carrier=carrier, ga=ga)
    if measure:
        return measure
    if (_AUTHORITY.search(title) or _POLICY.search(title) or _REVERSED.search(title)
            or re.search(r"전산\s*훈련|가상\s*시나리오|영업\s*정지|등록\s*취소|보험업법", title)):
        return None
    if insurer_funding_commitment(title, lead) and not cross_sector_policy(title, lead):
        return "industry", "neutral"
    if (re.search(r"생보|생명보험", title) and re.search(r"손보|손해보험", title)
            and re.search(r"신계약|계약\s*건수|판매량", title)
            and "수수료" in title and re.search(r"비교|앞서|앞섰|엇갈|비중|차이", title)
            and not re.search(r"한도|당국|분급|규제|과다|논란|위반|감독|상한|의무|불법|부당|편법|제한", title)):
        return "industry", "neutral"
    if (_OPINION.search(title) and re.search(r"보험산업|보험업계|보험시장", title)
            and re.search(r"공존|상생|과열|출혈\s*경쟁", title)
            and re.search(r"판매\s*수수료|분급제|지급\s*한도", lead)
            and re.search(r"과도한|과열|불건전|출혈\s*경쟁|부담", lead)
            and not re.search(r"당국|규제|제도|한도|법령|상한", title)):
        return "industry", "caution"
    if (re.search(r"보험사|생보사|손보사", title) and re.search(r"분쟁", title)
            and re.search(r"연금|보험금|보험료", title)
            and re.search(r"종결|마무리|합의|분쟁.{0,10}끝", title)
            and re.search(r"보상|돌려주|가입자에.{0,12}준", title)
            and not re.search(r"불발|거절|부인|명령|지시|불응|무산|합의\s*실패|없다", title)):
        return "industry", "caution"
    if (re.search(r"보험사|손보사|생보사", title)
            and re.search(r"(?:CEO|대표이사).{0,18}사외이사\s*후보\s*추천", title)
            and re.search(r"임추위|임원후보추천위원회", title)
            and not re.search(r"배제|제한|제외|불참|금지", title)):
        return "industry", "caution"
    if (re.search(r"실손\s*보험료", title) and re.search(r"인상|보험료\s*부담", title)
            and re.search(r"(?:큰\s*폭|두\s*자릿수).{0,10}인상", lead)
            and re.search(r"보험료보다\s*보험금|손해율.{0,10}(?:악화|상승|돌파)", lead)
            and not re.search(r"동결|인하\s*결정|인상\s*철회", title)):
        return "industry", "caution"
    if (re.search(r"실손\s*24|보험금\s*청구|실손\s*청구", title)
            and re.search(r"미연계|미참여|연계\s*(?:지연|차질|중단)|서비스\s*마비", title)
            and not re.search(r"해소|해결|정상화|복구|연계\s*완료", title)):
        return "industry", "caution"
    if (carrier_actor and re.search(r"불완전\s*판매.{0,8}(?:막는다|예방|사전\s*차단)", title)
            and re.search(r"가상|교육|시뮬레이션|모의|체험", title + lead)
            and not re.search(r"실패|미흡|적발|위반|민원|피해|분쟁|징계|제재|과징금|부실|논란", title + lead)):
        return "industry", "neutral"
    if (not ga and re.search(r"보험\s*영업|보험\s*모집", title)
            and re.search(r"불법\s*리베이트|불법\s*알선|부당\s*지급", title)
            and not re.search(r"예방|방지|근절|단속|차단|정부|당국|법안|감독규정", title)):
        return "industry", "caution"
    insurer = ((carrier and not ga) or carrier_actor or re.search(r"보험사(?!기)|보험협회|생보사|손보사|보험업종|손보\s*GA채널", title)
               or ("건강보험" in title and "건강보험사" in lead))
    if insurer and not re.search(r"보험주|주가|마감시황|목표가|업앤다운", title):
        if (re.search(r"M&A|인수합병|매각", title, re.I)
                and re.search(r"급랭|매각\s*난항|(?:가치|자본|재무).{0,12}(?:부담|관건|걸림돌)", title)
                and not re.search(r"완료|극복|해소|회복|인수\s*성공", title)):
            return "industry", "caution"
        if (re.search(r"기본\s*자본\s*비율|지급\s*여력\s*비율|가용\s*자본", title)
                and re.search(r"(?:%p?|조원?|억\s*원)\s*(?:하락|감소|급감|줄어)|규제선\s*미달", title, re.I)
                and not re.search(r"개선|하락\s*(?:폭\s*)?(?:축소|둔화)|방어|회복|상승\s*전환", title)):
            return "industry", "caution"
        if (re.search(r"협회장|대표이사|CEO|사외이사", title)
                and re.search(r"인선|후보|임추위|선임|연임", title)
                and (re.search(r"파행|장기\s*공백|인선\s*지연|난항|갈등", title)
                     or (re.search(r"안갯속|불투명", title)
                         and re.search(r"(?:인선|선임|선출|추천|임추위).{0,14}(?:지연|연기|파행|무산|난항)", lead)))
                and not re.search(r"(?:갈등|지연|난항|공백).{0,6}(?:일단락|해소|없|끝)|선임\s*완료", title)):
            return "industry", "caution"
        if (re.search(r"예실차\s*손실|가용\s*자본.{0,15}(?:감소|줄어|축소)|자본.{0,6}흔들", title)
                and not re.search(r"손실\s*(?:만회|회복|보전)|확충\s*완료|흔들림\s*없", title)):
            return "industry", "caution"
        if (re.search(r"저축성\s*보험|약정\s*이자율", title)
                and re.search(r"운용자산이익률|이차역마진", lead)
                and re.search(r"약정\s*(?:이자율|이율).{0,12}(?:미치지\s*못|밑돌)", lead)):
            return "industry", "caution"
        if (re.search(r"보험업종|보험업계", title) and re.search(r"투자의견|선호주", title)
                and re.search(r"비중\s*확대|매수|추천", title)
                and not re.search(r"하향|매도|낮춰|부진|논란|우려|위반|제재", title)):
            return "industry", "neutral"
        if (re.search(r"보험사.{0,12}감사.{0,12}강화", lead)
                and re.search(r"보험금.{0,16}환수", lead)
                and re.search(r"추락|폭락|급락|악재", title)):
            return "industry", "caution"
        if (not re.search(r"전망|예상|시나리오|가정하면|모의|대비(?!\s*\d)", title)
                and _FINANCIAL_STRESS.search(title)):
            return "industry", "caution"
        if (re.search(r"계리\s*가정.{0,10}(?:논란|문제)", title)
                and re.search(r"(?:부채|지급액).{0,10}(?:축소|과소)|낙관적.{0,6}추정", lead)):
            return "industry", "caution"
        if (re.search(r"(?:해킹|침해|뚫렸)", title)
                and re.search(r"(?:고객|개인)정보.{0,15}\d+\s*(?:명|건)\s*유출", title)
                and not re.search(r"모의|훈련|예방|차단|미발생|유출\s*위험", title)):
            return "industry", "caution"
        if (re.search(r"K-?ICS|지급여력|기본자본", title, re.I)
                and re.search(r"턱걸이|미달|밑돌|하회", title)):
            return "industry", "caution"
    if (re.search(r"이익|수익\s*구조|실적", title) and re.search(r"급변|악화|위축|부진", title)
            and re.search(r"CSM|보험계약마진", lead)
            and re.search(r"(?:마이너스|순유출).{0,30}(?:잔액|잔고)\s*감소", lead)):
        return "industry", "caution"
    if (re.search(r"자기부담금", title) and re.search(r"보험료|차보험|손보사", title + lead)
            and re.search(r"(?:사고|청구).{0,12}부담.{0,6}(?:커|늘|확대|증가)", title)):
        return "industry", "caution"
    if (re.search(r"책임|보상", title) and re.search(r"불분명|불확실|공백", title)
            and re.search(r"보험사.{0,25}보험금", lead)
            and re.search(r"구상|배상.{0,12}분쟁", lead)):
        return "industry", "caution"
    if (re.search(r"보험금.{0,5}(?:노렸|노린|노려|목적)", title)
            and re.search(r"범행|피의자|구속|검찰|살해|살인", lead)
            and not re.search(r"예방|무죄|무관|사실무근", title + lead)):
        return "industry", "caution"
    if (ga and re.search(r"깜깜이|갑질|부당\s*환수|부당\s*정산", title)
            and re.search(r"정산|수수료|설계사", title) and not re.search(r"근절|예방|방지|교육", title)):
        return "competitor", "caution"
    if (ga and re.search(r"생명|손해|제3보험", title)
            and re.search(r"(?:취급|등록|판매).{0,8}(?:전무|중단)", title)):
        return "competitor", "caution"
    if ("경영공시" in lead and re.search(r"보험대리점|\bGA\b", lead)
            and re.search(r"신계약.{0,15}수수료.{0,15}(?:엇갈|괴리|불일치)", lead)
            and re.search(r"\d+건.{0,16}\d+\s*만\s*원", title)):
        return "competitor", "caution"
    if (re.search(r"보험금.{0,12}(?:거절당|거부당|허위|새는|절차.{0,18}상이)", title)
            or (re.search(r"보험|보험사", title) and re.search(r"뒷돈|리베이트", title)
                and re.search(r"덜미|갑질|적발|구속", title))
            or (re.search(r"보험설계사.{0,20}(?:알선책|브로커)", lead)
                and re.search(r"경찰|검찰|기소", lead) and re.search(r"뒤로\s*챙|불법|알선", title))):
        if not re.search(r"예방|없애|막는다|해결|반환|막으려|개선", title):
            return "industry", "caution"
    if (re.search(r"(?:즉시연금|보험금).{0,8}분쟁", title)
            and re.search(r"떳떳|비판|질타|책임론", title)):
        return "industry", "caution"
    if re.search(r"위반|불법|부당|제재|사고|미흡|유출|불완전판매(?!\s*예방)|피해|경고|처벌|규제|분쟁|소송", title):
        return None
    if carrier_actor:
        if ga and re.search(r"영업|권역장|지점장|세미나|위촉|봉사|환경정화|플로깅|소비자보호.{0,14}협력", title):
            return "industry", "neutral"
        if re.search(r"특허|배타적\s*사용권", title) and re.search(r"취득|획득|등록|\d+\s*건|업계\s*\d+위", title):
            return "industry", "neutral"
        if re.search(r"IRP|연금|특약|보장성", title) and re.search(r"출시|판매\s*개시", title):
            return "industry", "neutral"
    if (ga and carrier and re.search(r"봉사|플로깅|환경정화", title)
            and re.search(r"영업현장|본사|권역장|영업\s*조직", title)):
        return "industry", "neutral"
    if (not carrier and "전속" not in title and re.search(r"설계사.{0,12}(?:교육|키운|영입|육성|채용)", title)
            and re.search(r"보험\s*대리점\s*\(GA\)", lead[:90])):
        return "competitor", "neutral"
    return None


def insurance_impact(title: str, lead: str, *, carrier: bool, ga: bool) -> tuple[str, str] | None:
    """Resolve the affected party and action, without using the collection keyword."""
    if _supervisory_pressure(title, lead, ga):
        return "regulation", "caution"
    if (re.search(r"실손\s*24|미청구\s*보험금", title) and re.search(r"찾는|찾기|조회", title)
            and re.search(r"점검할\s*계획|안내|시행", lead)
            and not re.search(r"위반|피해|민원|신고|적발|제재|논란|유출", title + lead)):
        return "regulation", "neutral"
    if (re.search(r"저축성\s*보험|연금보험", title) and re.search(r"만기", title)
            and re.search(r"연금\s*전환.{0,6}(?<!불)가능|전환\s*허용", title)
            and re.search(r"(?:월|일|년)부터", lead)
            and not re.search(r"불가능|거절|분쟁|피해|위반|무산|판매\s*중지", title)):
        return "regulation", "neutral"
    if ("적극행정" in title and re.search(r"보험금.{0,12}(?:청구|서류|지급)", title)
            and re.search(r"불편.{0,8}(?:해소|없앴|없앤)|간소화|기간\s*단축", lead)):
        return "regulation", "neutral"
    if (re.search(r"시론|기고|칼럼|사설", title) and re.search(r"공시|정책|제도", title)
            and re.search(r"보험계약자|보험소비자", title)
            and re.search(r"마련할\s*필요|제안한다|제언", lead)
            and not re.search(r"규제|제재|위반|의무화|피해|사고|적발|논란|분쟁|법안|우려", title)
            and not re.search(r"제재|위반|피해|적발|소송|(?:분쟁|민원).{0,12}(?:증가|발생|확산|급증)", lead)):
        return "regulation", "neutral"
    if (re.search(r"형사합의금|교통사고\s*처리\s*지원금", title)
            and re.search(r"사고와\s*보상|운전자\s*보상", title)
            and re.search(r"손해사정|운전자보험", lead) and not re.search(r"피해|거절|사기|분쟁|제재", title)):
        return "industry", "neutral"
    if (re.search(r"미청구.{0,6}보험금|숨은\s*보험금", title) and re.search(r"조회|확인", title)
            and _AUTHORITY.search(lead) and re.search(r"불완전판매.{0,18}없도록|사전\s*예방", lead)
            and not re.search(r"피해|유출|조사\s*착수|제재|미흡|적발|처분|혐의|신고|위반|분쟁", title + lead)):
        return "regulation", "neutral"
    actor = _sector_actor(title, lead)
    if actor:
        return actor[:2]
    policy_news = _AUTHORITY.search(title) or _POLICY.search(title)
    if (not policy_news and (carrier or ga or re.search(r"보험|생보|손보", title))
            and re.search(r"지급\s*(?:지연|거부|거절)|미지급|보험금\s*삭감|부지급|보장\s*거부|민원|분쟁", title)
            and re.search(r"(?:분쟁|민원|불만|거부|거절|지연|피해|부지급).{0,10}(?:속출|확산|급증|악화|증가|최다)|"
                          r"집단\s*소송|소송을?\s*(?:제기|냈|내고)|반발|법적\s*대응", title + " " + lead)
            and not re.search(r"사실무근|예방|해소|오보|감소|완화|억제|무관|해결|중재|훈련|모의", title)):
        return ("competitor" if ga else "industry"), "caution"
    if not policy_news and _policyholder_pressure(title):
        return "industry", "caution"
    if not lead:
        return None
    if (carrier and not policy_news
            and re.search(r"인수\s*조건|가입\s*조건|상품\s*구성|인수\s*기준", title)
            and re.search(r"손봤|바꿨|조정했|개편했|새로\s*적용", title)
            and re.search(r"상품|인수\s*전략|심사\s*기준", lead)
            and not re.search(r"위반|논란|불리|축소|인상|거절|민원|분쟁|차질|부담|제한|중단", title)):
        return "industry", "neutral"
    if coverage_limit_change(title, lead):
        return "regulation", "caution"
    if (_AUTHORITY.search(title) and (ga or "보험" in title)
            and re.search(r"(?:연수|교육).{0,16}(?:일정|신청|접수|모집)", title)
            and not re.search(r"의무화|제재|위반|기준\s*강화|개정|점검|적발", title + lead)):
        return "regulation", "neutral"
    if ((ga or re.search(r"보험|생보사|손보사", title))
            and re.search(r"(?:영업|업무)\s*정지|등록\s*취소|시정\s*명령", title)
            and _AUTHORITY.search(title + " " + lead)
            and re.search(r"처분|제재|과징금|시정\s*명령|위반|적발", lead)
            and not re.search(r"무산|무혐의|철회|취소\s*소송|중단|해제|효력\s*정지|가정|교육|예방|사실무근", title + lead)):
        return "regulation", "caution"
    if (re.search(r"경상\s*환자|중상\s*환자|교통사고|자동차보험", title)
            and re.search(r"(?:합의금|보상|보장|치료비).{0,14}(?:축소|강화|줄|제한|개편|확대)", title)
            and re.search(r"자동차보험.{0,20}(?:약관|지급|치료비|보상)", lead)
            and re.search(r"국토(?:교통)?부|금융위|금감원|금융당국|정부", lead)
            and not re.search(r"특약\s*출시|신상품|가입\s*방법|개편\s*철회", title)):
        return "regulation", "caution"
    if (re.search(r"자금\s*세탁|금융\s*범죄", title)
            and re.search(r"계좌\s*(?:정지|동결)|지급\s*정지|방지\s*대책", title)
            and re.search(r"금융위|금감원|금융정보분석원|금융당국", lead)
            and re.search(r"자금세탁\s*방지|범죄\s*예방", lead)
            and not re.search(r"제재|의혹|적발|위반|피해|과태료|미흡|과징금|가담", title + lead)):
        return "regulation", "neutral"

    # Commentary on consumer exposure is distinct from an official enforcement action.
    if policy_news:
        return None
    if (re.search(r"고의\s*사고|고의\s*충돌", title) and "보험사기" in lead
            and re.search(r"혐의자|피의자", lead) and re.search(r"보험금.{0,8}청구", lead)
            and not re.search(r"주의보|수사\s*의뢰|경보|제도|단속|합동\s*조사", title)):
        return "industry", "caution"
    if (re.search(r"퇴직연금|연금\s*계좌", title) and re.search(r"옮기|옮겼|이전|이관", title)
            and re.search(r"(?:월|년|일)부터\s*허용", title)
            and not re.search(r"위반|논란|피해|불법|취소|중단\s*위기|실패|손실|사기", title)):
        return "regulation", "neutral"
    if (re.search(r"\d세대\s*실손|실손(?:보험)?\s*\d세대", title)
            and re.search(r"전환|재가입|개편|갈아타|할인|유인책|정상화", title)
            and re.search(r"실손보험\s*개편|당국|금융위|재가입\s*대상|제도|정책|계약\s*전환", title + lead)
            and not re.search(r"가입\s*거절|피해|소송|분쟁|과태료|불완전판매|출시|신중|주의|경고|조심|보장\s*달라", title)):
        if re.search(r"냉담|반발|시큰둥|전환.{0,8}더딘|전환율.{0,8}저조|유인\s*부족", title):
            return ("regulation" if re.search(r"당국|정책|정부|반값\s*할인", title + lead) else "industry"), "caution"
        return "regulation", "neutral"
    if (re.search(r"자동차보험|車보험", title) and re.search(r"\d+주\s*룰", title)
            and re.search(r"치료\s*신청|치료\s*필요성", title + lead)
            and not re.search(r"거부|제한|피해|중단|무산|반발|개정", title)):
        return "regulation", "neutral"
    if (re.search(r"보험\s*약관", title)
            and (re.search(r"\d+\s*(?:쪽|면).{0,20}\d+\s*(?:쪽|면)", title + " " + lead)
                 or re.search(r"가입(?:한)?\s*특약만|미가입\s*특약\s*제외|맞춤형?\s*약관", title))
            and re.search(r"줄(?:어|이|인)|간소화|축소|단축|얇아|담|바꾸|재정비|개편|→", title + lead)
            and not re.search(r"보장.{0,6}(?:축소|제한)|피해|분쟁|위반|거절|논란|불리|제재|누락|반발", title + lead)):
        return "regulation", "neutral"
    if ("비급여" in title and re.search(r"(관리|규제)법|법안", title)
            and re.search(r"실손|보험사|보험금", lead) and re.search(r"통제|제한|반대|반발|논란", title)):
        return "regulation", "caution"
    if (re.search(r"보험\s*협력|보험사.{0,12}해외\s*진출", title)
            and re.search(r"금융위원장|금융감독원장", lead) and re.search(r"논의|면담|협약", title)):
        return "regulation", "neutral"
    if (re.search(r"미청구\s*보험금|숨은\s*보험금", title) and re.search(r"조회|찾기|확인법", title)
            and re.search(r"보험협회|내보험찾아줌", lead) and not re.search(r"유출|사기|거절|주의", title)):
        return "industry", "neutral"
    if (re.search(r"민간\s*주택연금|지수형\s*기후보험", lead)
            and re.search(r"생명보험사|보험사(?:는|가)", lead)
            and re.search(r"은퇴|노후|기후위기", title) and not re.search(r"피해|거절|분쟁|실패|지연|지적", title)):
        return "industry", "neutral"
    if (re.search(r"기부|봉사활동|나눔", title) and re.search(r"보험.{0,10}(?:계약\s*체결|약정식)", lead)
            and not re.search(r"보험대리점|GA\b|제재|논란|피해", title, re.I)):
        return "industry", "neutral"
    if (re.search(r"정착지원금.{0,6}폐지\s*이후", title)
            and re.search(r"폐지한\s*(?:GA|보험대리점)", lead) and not _AUTHORITY.search(lead)):
        return "competitor", "neutral"
    if (re.search(r"보험|생보|손보", title)
            and re.search(r"민원\s*(?:접수|상담|처리)?\s*(?:창구|센터|시스템).{0,10}(?:신설|개설|공개|출시)", title)
            and not re.search(r"피해|적발|위반|중단|실패|급증|폭증|지연|부실|분쟁|악화|제재|논란", title + lead)):
        return "industry", "neutral"
    if (re.search(r"보험|생보사|손보사", title)
            and re.search(r"전산\s*장애|시스템\s*(?:오류|장애)|서비스\s*장애", title)
            and re.search(r"(?:접수|청구|지급|출동|보상).{0,15}(?:중단|지연|마비)", title + lead)
            and not re.search(r"모의|훈련|예방|대비|차질\s*없|중단\s*없|지연\s*없", title + lead)):
        return "industry", "caution"
    if ((carrier or re.search(r"보험사|생보사|손보사", title))
            and re.search(r"피싱|도용|유출", title)
            and re.search(r"차단\s*실패|피해\s*확산|\d+\s*명\s*피해", title)
            and not re.search(r"모의|훈련|오보|피해.{0,6}(?:없|막아|방지)", title)):
        return "industry", "caution"
    if (re.search(r"금융지주|금융그룹|금융.{0,12}(?:실적|성적표|평가)", title)
            and re.search(r"(?:손해보험|생명보험|손보사|생보사|보험사).{0,60}\d+(?:\.\d+)?%\s*(?:줄|감소|하락|급감)", lead)
            and re.search(r"손실계약|보험\s*손익|수익성\s*악화|순손실|적자\s*전환", lead)
            and not re.search(r"손해율.{0,25}%|민원.{0,20}%|손실.{0,20}%|회복|흑자\s*전환", lead)):
        return "industry", "caution"
    if _OPINION.search(title) and re.search(r"보험금.{0,12}(?:분쟁|갈등|미지급)", title):
        return "industry", "caution"
    if (re.search(r"수술|치료|의료비|진료", title) and re.search(r"과잉|급행료|폭리|폭증|과다", title)
            and re.search(r"(?:보험사|생보사|손보사|실손).{0,65}(?:청구액|지급액|청구\s*금액)", lead)
            and (len(re.findall(r"\d[\d,.]*\s*억\s*원", lead)) >= 2 or re.search(r"급증|폭증|증가|배로", lead))
            and not re.search(r"과잉.{0,10}아니|사실무근|오해|감소|해소", title + lead)):
        return "industry", "caution"
    if (re.search(r"보험", title) and re.search(r"(?:환급|지급|환불)\s*거절|손해\s*막심|돌려주(?:지|질)\s*않|못\s*돌려받", title)
            and re.search(r"책임보험|상해보험|취소보험|손해보험|보험계약|보상\s*한도", lead)
            and not re.search(r"대처법|예방|받는\s*법|철회|해결|구제\s*완료|사실무근|오보", title)):
        return "industry", "caution"
    if (re.search(r"보험대리점|보험업계|보험사", lead)
            and re.search(r"(?:판매|모집|영업)\s*수수료.{0,6}(?:인상|확대|증액)", lead)
            and re.search(r"출혈\s*경쟁|수익성.{0,10}악화|노조.{0,6}반발", lead)
            and not re.search(r"당국|규제|시행|개정|제재|위반|금융위|금감원|보험업법", lead)):
        return "industry", "caution"
    if customer_rollout(title, lead):
        return "industry", "neutral"
    return None


def incidental_role(title: str, lead: str) -> str:
    """A name in a participant list, quote or supplier portfolio is not the news subject."""
    if not lead:
        return ""
    if (re.search(r"이력|경력|경험|거쳐", lead)
            and re.search(r"보험업계에서.{0,35}(?:쌓은|경험|근무)", lead)
            and re.search(r"컨설팅|컨설턴트|세무|법무|벤처|이직|영입", title)
            and not re.search(r"보장|특약|보험상품|판매\s*채널|설계사|보상", title + lead)):
        return "보험업계는 다른 업종에서 활동하는 인물의 경력 소개에 등장합니다."
    if (re.search(r"지수|증시|주가|종목", title) and re.search(r"업종별|종목별|시황|브리핑|증시", title)
            and re.search(r"보험주도|주요\s*기업\s*공시", lead)
            and not re.search(r"보험주|보험업|실적|제재|위반|소송|피해", title)):
        return "전체 시장 동향이나 공시 목록의 일부로 보험 종목을 열거했습니다."
    if (re.search(r"근로자|노무|일하는\s*방식|노동자", title)
            and re.search(r"교사|배달|라이더|운전|방문판매", lead)
            and re.search(r"보험설계사\s*등.{0,35}(?:특고|특수형태|프리랜서)", lead)
            and not re.search(r"위촉계약|수수료|보험사.{0,12}근로|판결|해고", title + lead)):
        return "포괄적인 고용 형태를 설명하는 여러 직종 중 하나로 보험설계사가 등장합니다."
    if (re.search(r"브랜드|상표|간판", title) and re.search(r"브랜드\s*사용|상표권", lead)
            and re.search(r"보험.{0,22}(?:유예기간|허용했|사용했)", lead)
            and not re.search(r"상품|출시|영업권|제휴|신규\s*계약", title + lead)):
        return "다른 기업의 브랜드 사용 조건을 설명하면서 보험사의 과거 사례를 인용했습니다."
    if (re.search(r"주택|집값|부동산|거시경제|국가신용등급", title)
            and re.search(r"금융위|금감원|금융감독원", lead) and re.search(r"방문|협의단|면담", lead)
            and not re.search(r"보험|손보|생보|전\s*업권|금융회사", lead)):
        return "금융당국이 정책 발표 기관이 아닌 방문·면담 대상입니다."
    if (re.search(r"결함|리콜|제조물|제품\s*화재", title)
            and re.search(r"보험사(?:가|는).{0,65}상대로.{0,10}제조물\s*책임.{0,8}소송", lead)
            and not re.search(r"구상권|손해사정|약관|보장|지급|보험사.{0,6}상대로", title + lead)):
        return "제품 결함이 쟁점인 제조물책임 소송에서 보험사는 공동 원고입니다."
    if (re.search(r"조합|자회사", lead) and re.search(r"부실채권.{0,12}매입|채권.{0,12}회수", lead)
            and re.search(r"금융권|금융사|조합", title) and not re.search(r"보험|설계사|전\s*업권|당국", title + lead)):
        return "부실채권을 관리하는 조직의 운영 내용으로 보험업 관련 근거가 없습니다."
    if (re.search(r"신용|대출\s*시장|회사채", title)
            and re.search(r"펀드.{0,8}보험사.{0,15}펀드", lead)
            and re.search(r"위험|신용불안|차환", lead)
            and not re.search(r"평가\s*손실|투자액|부실\s*투자|대손|충당금|지급여력|직접\s*투자", lead)):
        return "시장 분석에서 금융기관을 열거할 뿐 보험사의 구체적 투자나 손실은 확인되지 않습니다."
    if (re.search(r"약가|바이오시밀러|신약", title)
            and re.search(r"의약품|바이오시밀러|처방집", lead) and re.search(r"경쟁력|제약|품목", title)
            and not re.search(r"보장|약관|지급|본인부담|손해율|특약", title + lead)):
        return "의약품 시장·가격이 주제이며 보험사는 처방 목록 설명에 등장합니다."
    if (re.search(r"회계부정|부실감사|외부감사", title)
            and re.search(r"회계법인|공인회계사|부실감사|감사시간|외부감사인", lead)
            and not re.search(r"보험|설계사|IFRS\s*17|금융회사", title + lead, re.I)):
        return "회계법인의 외부감사 관련 사안이며 보험사 또는 보험 회계기준에 대한 조치가 아닙니다."
    if (re.search(r"시험|수능|입시|합격", title) and re.search(r"공인회계사|세무사|CPA", title + lead, re.I)
            and not re.search(r"보험|계리사|손해사정|설계사|모집", title + lead)):
        return "금융당국은 보험 감독이 아니라 다른 전문자격 시험 관리 기관으로 등장합니다."
    if (re.search(r"지분\s*매각|기업결합|기업구조조정", title)
            and re.search(r"전\s*금융위(?:원회)?\s*근무|금융위(?:원회)?\s*자료에\s*따르면", lead)
            and not re.search(r"보험|손보|생보|금융회사|금융지주|전\s*업권", title + lead)):
        return "금융위는 기업 관련 법안의 통계 출처 또는 인터뷰 대상자의 전 직장입니다."
    if ((re.search(r"포럼|축제|행사|공연|크리스마스|콘서트|스타트업|객석", title)
         or re.search(r"축제에서.{0,30}부스", lead))
            and re.search(r"손해보험|생명보험|보험회사|보험설계사|보험사", lead)
            and re.search(r"사례\s*발표|부스.{0,6}운영|참가자.{0,5}모집|고객도\s*함께|참가자.{0,36}고객을\s*대상", lead)
            and not re.search(r"보험\s*(?:상품|가입|서비스)|출시|제휴|지원금|투자|기부|협약|후원", title + lead)):
        return "행사 참가자 또는 초청 고객의 소속을 설명하는 부수적인 언급입니다."
    if (re.search(r"주가|지수|환율|금리|엔화|달러", title)
            and re.search(r"(?:생명보험|손해보험|보험사).{0,20}(?:과장|팀장|부장|연구원|애널리스트)(?:은|는)", lead)
            and not re.search(r"운용\s*손실|지급여력|보유\s*채권|자본\s*확충|매각", lead)):
        return "금융시장 전망을 인용한 전문가의 소속만 보험사입니다."
    if (re.search(r"클라우드|ERP|IT\s*서비스|AI|시스템", title, re.I)
            and re.search(r"매출|영업익|표창|공로상|수상", title)
            and re.search(r"시스템.{0,12}(?:공급|구축)|클라우드.{0,12}사업.{0,6}수행", lead)
            and re.search(r"보험|금융감독원", lead)
            and not re.search(r"신규\s*계약|도입|서비스\s*개시|개인정보|해킹|장애|위반|제재", title + lead)):
        return "기술 공급업체의 실적·수상 기사에 보험 관련 고객이나 사업이 열거됐습니다."
    if (re.search(r"시험제도|시험\s*평가|자격시험|입시", title)
            and re.search(r"교육부|고용노동부|대학", lead)
            and re.search(r"토론|참석|참여", lead) and not re.search(r"보험|설계사", lead)):
        return "교육 관련 토론의 참석자 목록에 금융기관이 등장합니다."
    if (re.search(r"교육|금융역량|체험", title) and re.search(r"어린이|청소년|학생", title)
            and re.search(r"보험협회.{0,10}교육\s*(?:자료|콘텐츠)", lead)
            and not re.search(r"주최|후원|지원금|공동\s*개발", lead)):
        return "금융 교육 과정에서 참고한 콘텐츠의 제공처가 보험 기관입니다."
    if (re.search(r"기사에|기사의|보도에", lead) and re.search(r"기자(?:의|가)\s*[<〈「]", lead)
            and re.search(r"독자위원|모니터단|지적.{0,4}의견|독자\s*의견", title)):
        return "다른 기사 제목을 인용한 독자 의견·편집 평가입니다."
    if (re.search(r"단말기\s*영업자|통신\s*판매원", lead) and "설계사" in lead
            and not re.search(r"보험|금융|보상|배상", lead)):
        return "설계사 표현이 통신 단말기 판매 조직을 가리킵니다."
    if (re.search(r"상환\s*중단|전단채|PF\s*부실|PEF\s*연합회|탄소\s*감축|탄소\s*배출", title, re.I)
            and re.search(r"대주단|연대보증|전업\s*PEF|공급망|협력사", title + lead, re.I)
            and not re.search(r"보험|설계사|전\s*업권|전\s*금융|금융회사|보험산업", lead)):
        return "보험업 적용 근거 없이 별도 산업의 자금 조달·공시·조직에 한정된 사안입니다."
    return ""


def _cross_sector_example(title: str, lead: str) -> bool:
    """Require a second sector and a list/comparison, not just a non-insurance headline."""
    if (not re.search(r"생명보험|손해보험|보험사|보험업계|손보사|생보사", lead)
            or re.search(r"보장|인수\s*심사|손해율|피보험자|약관|보험\s*영업|보험사기|배상\s*책임|"
                         r"제재|위반|과태료|과징금|유출|불완전|가입자|특약|보험\s*분쟁|보험\s*모집", title + lead)):
        return False
    if (re.search(r"기관\s*투자자|채권단|기관\s*주주", title)
            and re.search(r"소송|소제기|반환\s*청구|피고", title)
            and re.search(r"은행|증권|금고|신협|신용협동조합", lead)
            and re.search(r"등\s*(?:기관\s*투자자|채권단|기관\s*주주|금융기관)", lead)
            and not re.search(r"담보|재보험|구상권|손해\s*사정|부실\s*투자|평가\s*손실", lead)):
        return True
    if not re.search(r"스타트업|벤처|창업|신기술|인공지능|\bAI\b", title, re.I):
        return False
    if re.search(r"(?:보험사|보험업계|보험업권)(?:을|를)?\s*(?:넘어|넘어서|이외에도).{0,25}(?:분야|산업|업종|업계)", lead):
        return True
    return bool(re.search(r"선발|선정|모집|육성", title)
                and re.search(r"계열사|그룹사|협업|공동\s*과제", title + lead)
                and re.search(r"은행|증권|카드사", lead)
                and re.search(r"과제|프로젝트|협업", lead)
                and not re.search(r"보험.{0,40}(?:출시|상용화|시판|청약|시행|운영|판매|도입|개시)", lead))


def secondary_reference(title: str, lead: str, published: str) -> bool:
    """Only for non-sector headlines without a corroborating article body."""
    if not lead:
        return False
    # A proposed remedy for another sector is not an insurance launch or order.
    if (re.search(r"(?:정책보험|보험제도)(?:으)?로.{0,12}(?:해야|풀어야|바란다|하자|필요)", title)
            and re.search(r"저작권|지식재산|기술\s*분쟁|데이터\s*분쟁|특허", title)
            and re.search(r"저작권|지식재산|특허|기술\s*분쟁", lead)
            and not re.search(r"보험|보장|가입|설계사|약관|출시|금융위|의무화", lead)
            and not re.search(r"금감원|금융위|법안|출시|시행|개정|의무화", title)):
        return True
    if re.search(r"보험(?!가액)|설계사|생보|손보|실손|방카슈랑스|약관|특약", title):
        return False
    if (re.search(r"배달|운송|쇼핑몰|숙박|택배|배차|외식|음식점|물류|온라인\s*몰|중고\s*거래", title)
            and re.search(r"수수료|중개료|배달료|배달비", title)
            and not re.search(r"보험|생보|손보|GA\b|보장|약관|보상|손해율|설계사|배상|금융위|금감원", title + lead, re.I)):
        return True
    if re.search(r"보험업법|보험금\s*(?:부지급|미지급)|영업\s*정지|불완전판매|"
                 r"(?:보험사|생보사|손보사|대리점).{0,20}(?:검사\s*착수|수사|제재|징계)", lead):
        return False
    if (re.search(r"휴대폰|휴대전화|단말기|스마트폰|통신사", title)
            and re.search(r"대리점|판매점", title)
            and not re.search(r"보험|가입자\s*피해|보상|배상|파손\s*보장|제휴|금융당국", lead)):
        return True

    # A portal can choose the last paragraph of a payments digest as its excerpt.
    # Never discard an actual insurance fee story or an enforcement signal.
    if (_PAYMENT.search(title) and "수수료" in title
            and not re.search(r"계약체결비용|모집|판매수수료|방카슈랑스|대리점|위반|제재|유출\s*사고", title)
            and not re.search(r"과태료|과징금|위반|조사\s*착수|보험사기|계약자\s*피해|불법|제재", lead)):
        sections = re.split(r"(?:^|[.。]\s*)(?:한편|이와\s*별개로|별도로)\s*", lead, maxsplit=1)
        if (len(sections) == 2 and not re.search(r"보험|설계사|약관|모집", sections[0])
                and re.search(r"보험\s*(?:모집|판매)수수료|계약체결비용", sections[1])
                and not _PAYMENT.search(sections[1])):
            return True
        if (_PAYMENT.search(lead) and not re.search(
                r"보험|생보|손보|방카|설계사|계약체결비용|모집|대리점|연금|전\s*업권|GA\b", lead, re.I)):
            return True

    # A valuation does not establish a contract; a source of funds isn't a claims story.
    if "보험가액" in title and re.search(r"전시|미술품|유물|문화재", title + lead):
        return bool(re.search(r"(?:계약\s*조건|담보\s*범위).{0,35}(?:확인되지|미공개|공개되지)", lead)
                    and not re.search(r"인수했|계약을?\s*체결|보상\s*분쟁", lead))
    if re.search(r"소비|생활비|재테크", title) and re.search(
            r"(?:비용|재원|자금).{0,14}보험(?:금)?(?:과|으로).{0,25}(?:마련|충당)", lead):
        return not re.search(r"청구|지급\s*거절|분쟁|약관|보험사기", lead)

    # Retrospective examples require explicit past markers, not today's rules or penalties.
    if re.search(r"투자\s*(?:원칙|철학|격언|비결)", title) and re.search(
            r"(?:당시|과거).{0,32}(?:보험계약|설계사).{0,40}(?:쓰였|관행이었|지급했)", lead):
        return not re.search(r"시행|개정|제재|최근|올해|내년", lead)
    if re.search(r"칼럼|기고|사설|세상\s*보기|오피니언", title):
        past = re.search(r"(19\d{2}|20\d{2})년.{0,32}보험사.{0,80}과징금.{0,14}(?:부과|처분)", lead)
        if (past and re.match(r"\d{4}", published) and int(published[:4]) - int(past[1]) >= 5
                and re.search(r"(?:그러나|하지만|반면).{0,12}법원", lead)
                and not re.search(r"올해|최근|이번|재조사|확정\s*판결", lead)):
            return True

    # Do not turn a syndicated excerpt from an unrelated crime story into a weather risk.
    if re.search(r"(?:첫\s*눈|첫서리|첫얼음|첫\s*폭설)(?:\s*관측)?[. ]*$", title):
        return bool(re.search(r"허위\s*보험금|보험사기", lead)
                    and not re.search(r"빙판|한파|강설|제설|눈길|동파|사고|재해|피해", title + lead))

    if re.search(r"성과급|임원\s*보수", title) and re.search(r"은행(?:의|장|에서)", lead):
        return bool(re.search(r"성과급.{0,14}(?:삭감|환수)", lead)
                    and not re.search(r"보험|생보|손보|대리점|전\s*금융|금융권|금융회사", title + lead))
    if re.search(r"자살\s*예방|정신\s*건강|공중\s*보건", title):
        rest = re.sub(r"(?:생명|손해)?보험사회공헌(?:위원회|재단)", "", lead)
        return (rest != lead and not re.search(r"보험|후원금|기부|기탁", rest)
                and bool(re.search(r"대학|시민연합|연구단", rest)
                         and re.search(r"행사.{0,8}주관|주관.{0,8}행사|공동\s*주최", rest)))

    # Banks and asset managers often mention sister companies in membership / branding lists.
    if re.search(r"보험\s*(?:판매|상품|가입|계약|모집|출시)|방카슈랑스|인수\s*심사|보험료|보험금", lead):
        return False
    if _cross_sector_example(title, lead):
        return True
    # The insurer may be the pollster, a past employer or one entry in
    # another sector's award list. These roles don't establish an insurance event.
    if (not re.search(r"금융(?!인)|연금|대출|금감원|규제|감독|투자|손해율|보장|청구|보상|배상|사기", title)
            and not re.search(r"가입|보장|인수|피보험자|손해율|청구|보상|배상|보험사기|약관|의무화|제재|책임|특약|민원", lead)):
        if (re.search(r"(?:공장|건물|공사장|물류창고|사업장|현장).{0,20}(?:화재|사고|침수|붕괴|정전)", title)
                and re.search(r"(?:보험사|손보사)\s*(?:직원|담당자|관계자).{0,12}현장.{0,10}(?:도착|방문|출동)", lead)
                and not re.search(r"손해사정|배상|면책|심사|계약|보험\s*처리|지급|인수|분쟁|조사|거부", lead)):
            return True
        if (re.search(r"(?:보험사|생보사|손보사)(?:(?:가|의|에서).{0,20}(?:설문|여론\s*조사)|"
                      r"\s*(?:설문|여론)?\s*조사(?:에서|에\s*따르면|에선))", lead)
                and re.search(r"%|응답|설문|찬성|반대|\d+\s*명\s*중", title)
                and not re.search(r"당국|수사|감독원|적발|위반|위법|조사\s*착수", lead)):
            return True
        if (re.search(r"인증|수상|표창|수여|선정|시상", title)
                and re.search(r"(?:타|다른|별도|기타)\s*(?:분야|업종|부문).{0,28}(?:보험사|손보사|생보사)", lead)):
            return True
        if (re.search(r"부문|분야", title) and re.search(r"(?:부문|분야)별.{0,22}(?:1위|수상|선정)", lead)
                and re.search(r"보험\s*(?:부문|분야)|[(（](?:생명|손해)?보험[)）]", lead)):
            return True
        if (re.search(r"취임|선임|발탁|선출|임명", title)
                and re.search(r"(?:과거|이전|한때).{0,18}보험사.{0,18}(?:근무|거쳐|재직)", lead)):
            return True
        if re.search(r"보험(?:업계|사).{0,18}(?:등|부터).{0,15}(?:산업|분야|업종).{0,16}(?:활용|적용|사용|이용).{0,6}수\s*있", lead):
            return True
        if re.search(r"보험사\s*(?:직원|담당자|관계자)(?:(?:이라면|라면).{0,40}(?:법하다|만하다|만한|것이다)|"
                     r"(?:는|도|가)[^.!?]{0,80}(?:할|질|했을|을)\s*법하)", lead):
            return True
    if re.search(r"증권|은행|운용", title):
        affiliate_list = re.search(r"생명|보험|생보|손보", lead) and lead.count("·") >= 2
        if affiliate_list and re.search(r"통합\s*멤버십|공동\s*브랜드|(?:채널|운영)\s*노하우", lead):
            return bool(re.search(r"예금|적금|수신\s*금리|운용", title))
        if (re.search(r"금융권|금융사", title) and re.search(r"증가율|순위|\d+\s*위", title)
                and re.match(r"반면|이와\s*달리", lead) and re.search(r"손해보험|생명보험|생보사|손보사", lead)):
            return True
    # A cross-sector list accompanying a securities story is not a new insurer order.
    return bool(re.search(r"ELS|증시|증권|주식시장", title, re.I)
                and re.search(r"보험", lead) and re.search(r"중소금융|은행|여전사|증권사|중도상환수수료", lead)
                and re.search(r"등[도을].{0,14}(?:(?:관리|점검|감독)\s*대상|위험\s*요인.{0,6}관리)", lead)
                and not re.search(r"과태료|과징금|시정\s*명령|특별\s*검사", lead))
