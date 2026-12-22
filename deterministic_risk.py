"""Deterministic, source-only classifier for direct Incar risk alerts.

The alert path deliberately favors precision over recall.  An article is an
alert only when original source text binds the company to a concrete risk
event in the same sentence.  Search keywords, generated summaries, cached AI
output, and provider confidence are never accepted as evidence.
"""

from __future__ import annotations

import html
import re
from typing import Any, Iterable

import article_body


OWN_PATTERN = re.compile(
    r"(?:인카금융서비스|인카금융|(?<![0-9A-Za-z가-힣])인카(?![0-9A-Za-z가-힣]|\s*디지털))",
    re.I,
)

_CREDIT_COMPANY = r"인카(?:\s*금융(?:\s*서비스)?)?(?:\s*(?:상품전략연구(?:소|(?=$|\.{3}|…))|홍보실|마케팅팀))?"
_CREDIT_END = r"(?=$|[\s)\]}>.,;·/|…])"
SOURCE_CREDIT_PATTERN = re.compile(
    rf"(?:(?:자료\s*(?:협조|제공|출처)|사진\s*(?:제공|출처)|이미지\s*(?:제공|출처))\s*[:=：]?|"
    rf"(?:사진|자료|이미지|출처|제공)\s*[:=：])\s*(?:㈜|\(주\))?\s*{_CREDIT_COMPANY}{_CREDIT_END}|"
    rf"(?:^|[\n(\[{{<])\s*{_CREDIT_COMPANY}\s*(?:(?:사진|자료|이미지)\s*)?제공\s*(?=$|[)\]}}>])",
    re.I | re.M,
)


def strip_source_credits(value: object) -> str:
    """Remove attribution spans, never the surrounding editorial sentence."""
    return SOURCE_CREDIT_PATTERN.sub(" ", _clean_text(value, preserve_lines=True))

INCIDENTAL_PATTERN = re.compile(
    r"(?:인카금융서비스|인카금융).{0,80}(?:출신|거쳐|역임|근무|퇴직|경력)|"
    r"(?:출신|거쳐|역임|근무|퇴직|경력).{0,80}(?:인카금융서비스|인카금융)",
    re.I,
)

EVENT_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "sanction",
        "risk_alert_sanction",
        re.compile(
            r"제재|처분|등록(?:을)?\s*취소|업무(?:를)?\s*정지|기관\s*(?:주의|경고)|"
            r"과징금|과태료|시정\s*명령|영업(?:을)?\s*정지",
            re.I,
        ),
    ),
    (
        "fraud",
        "risk_alert_fraud",
        re.compile(
            r"보험\s*사기|사기|편취|횡령|배임|고의\s*사고|허위\s*(?:계약|입원|서류)|"
            r"가공\s*계약|불법\s*(?:보험\s*)?계약(?:을|이)?\s*(?:적발|확인)(?!\s*(?:시스템|예방|교육|방안))|"
            r"(?:판매|계약|모집|청약|회계|영업|매출|유지율|불판율|실적)(?:\s*(?:실적|자료|수치|서류|장부))?"
            r"(?:을|를)?\s*(?:조작|위조|변조|허위\s*보고|부풀리기)\s*(?:적발|확인|혐의|의혹|지시|드러나)"
            r"(?!\s*(?:시스템|사례|방지|기술|교육|방법|없|부인|사실무근))|"
            r"불법\s*사채|사채\s*놀이|보험\s*꺾기|약탈\s*영업",
            re.I,
        ),
    ),
    (
        "consumer_harm",
        "risk_alert_consumer_harm",
        re.compile(
            r"소비자\s*피해|불완전\s*판매|부당\s*승환|보장\s*공백|민원\s*(?:급증|증가)|"
            r"고객\s*(?:정보|DB)\s*(?:유출|무단|침해)",
            re.I,
        ),
    ),
    (
        "legal",
        "risk_alert_legal",
        re.compile(
            r"압수\s*수색|기소|구속|입건|고발|검찰\s*송치|경찰\s*수사|"
            r"소송\s*(?:제기|패소)|수사\s*착수",
            re.I,
        ),
    ),
    (
        "governance",
        "risk_alert_governance",
        re.compile(
            r"내부\s*통제\s*(?:부실|실패|구멍)|관리\s*(?:부실|구멍|소홀)|"
            r"관리\s*책임|영업\s*관리\s*부실|모집\s*질서\s*위반",
            re.I,
        ),
    ),
    (
        "reputational",
        "risk_alert_reputational",
        re.compile(
            r"스캔들|약탈\s*영업|불법\s*영업|그늘|과제\s*직면|도덕적\s*해이|"
            r"평판\s*훼손|신뢰\s*추락|막차\s*리크루팅|영입\s*경쟁\s*과열|"
            r"정착지원금.{0,35}(?:급증|과열|논란)|관리\s*부실\s*논란|"
            r"수만\s*늘렸나|외형\s*성장\s*뒤",
            re.I,
        ),
    ),
)

REVIEW_PATTERN = re.compile(
    r"점검|검사|조사|논란|의혹|우려|경고|주시|모니터링|전격\s*점검|"
    r"정착지원금|1200%|판매\s*수수료|내부\s*통제|근로자성|리스크",
    re.I,
)

PENDING_SANCTION_PATTERN = re.compile(
    r"(?:제재|행정\s*처분|징계)(?:\s*(?:여부|수위|수준|규모))?"
    r"(?:\s*(?:와|과|및|·)\s*(?:여부|수위|수준|규모))?(?:는|은|가|이|도)?\s*"
    r"(?:아직\s*)?(?:전운|미정|미확정|검토(?:\s*중)?|정해지지\s*않|결정되지\s*않|확정되지\s*않|"
    r"추후\s*(?:결정|확정|정해)|결정\s*전|확정\s*전)",
    re.I,
)

NEGATION_PATTERN = re.compile(
    r"혐의\s*(?:없음|없다)|문제\s*(?:없음|없다)|피해\s*(?:없음|없다|미발생)|"
    r"위반\s*(?:아님|아니다)|제재\s*(?:아님|대상\s*아님)|사실\s*무근|"
    r"무관|해당\s*없음|오보|정정\s*보도|예방|방지|대응\s*강화|"
    r"보안\s*강화|회원사\s*가입|업무\s*협약",
    re.I,
)

ROUTINE_STATISTICS_PATTERN = re.compile(
    r"(?:\d{1,2}월|상반기|하반기|분기).{0,60}(?:GA|보험).{0,80}"
    r"(?:실적|M/S|점유율|매출|순위|판매)|"
    r"(?:GA|보험).{0,60}(?:실적|M/S|점유율|매출|순위).{0,60}(?:\d{1,2}월|상반기|하반기|분기)",
    re.I,
)

BRAND_REPUTATION_PATTERN = re.compile(r"브랜드\s*평판", re.I)
BRAND_FIRST_PATTERN = re.compile(
    r"(?:1위\s*(?:는|에)?\s*(?:인카금융서비스|인카금융)|"
    r"(?:인카금융서비스|인카금융).{0,45}(?:1위|선두|정상|최고))",
    re.I,
)
CERTIFIED_AGENT_PATTERN = re.compile(r"우수\s*인증\s*설계사", re.I)
CERTIFIED_POSITIVE_PATTERN = re.compile(
    r"선정|배출|인터뷰|최다|증가|성과|인증|규모|실적|지점장",
    re.I,
)
POSITIVE_PERFORMANCE_PATTERN = re.compile(
    r"호실적|양호한\s*실적|매출\s*(?:증가|급증|회복)|실적\s*(?:증가|개선|반등)|"
    r"역대\s*최대|최대\s*실적|1위|최다|수상|선정|배출|돌파|성장|회복|업계\s*최다",
    re.I,
)
POSITIVE_RISK_EXCEPTION_PATTERN = re.compile(
    r"자격\s*취소|허위|제재|처분|사기|피해|부실|위반|논란|의혹|고발|압수\s*수색",
    re.I,
)
SPONSORSHIP_PATTERN = re.compile(
    r"인카금융(?:서비스)?\s*(?:더헤븐|마스터즈|클래식)|KLPGA|골프\s*대회|후원\s*대회",
    re.I,
)
PREVENTIVE_SECURITY_PATTERN = re.compile(
    r"금융보안원.{0,80}(?:가입|회원사|협약)|(?:가입|회원사|협약).{0,80}금융보안원|"
    r"보안\s*(?:체계|역량)\s*강화|취약점\s*점검|예방\s*훈련",
    re.I,
)
RELIEF_SUPPORT_PATTERN = re.compile(r"피해\s*(?:지원|구제)|성금|기부|후원|사회\s*공헌", re.I)
SOCIAL_CONTRIBUTION_PATTERN = re.compile(
    r"사회\s*공헌|봉사\s*(?:단|활동)|성금|후원금|기부|취약\s*계층|모금액|구호\s*기금|복구\s*기금|"
    r"결식\s*아동|홀몸\s*어르신|복지관|장애인\s*자립|이웃\s*돕기",
    re.I,
)
SOCIAL_CONTRIBUTION_ACTION_PATTERN = re.compile(
    r"(?:기부|기탁|후원|전달|지원|봉사)(?:했|하[고며는]|한다|해\s|해왔|할\s|에\s*참여)|"
    r"(?:사회\s*공헌|나눔|봉사).{0,100}(?:이어오|실천|전개|진행|운영|참여)",
    re.I,
)
SOCIAL_CONTRIBUTION_NEXT_ACTOR_PATTERN = re.compile(
    r"[A-Za-z가-힣]+(?:에셋|금융서비스|금융판매|코리아|생명|화재|보험)(?:은|는|이|가)\s",
    re.I,
)
MARKET_ONLY_PATTERN = re.compile(
    r"주가|52주\s*최저가|목표가|투자\s*의견|시가\s*총액|거래량|VI\s*발동",
    re.I,
)
FINANCIAL_ASSET_PATTERN = re.compile(
    r"투자(?:에|로)?\s*(?=\d[\d,.]*\s*(?:조|억|만)\s*원?(?:을|를)?\s*(?:날리|날려|날렸|날린|증발))|"
    r"(?<![A-Za-z])CB(?![A-Za-z])|전환\s*사채|투자금|투자\s*자산|투자\s*주식|"
    r"공모\s*자금|조달\s*자금|장부\s*(?:금액|가액)|인수\s*대금",
    re.I,
)
_DIVERSION = re.compile(
    r"(?:자금|투자금|인수\s*대금|투자\s*자산)(?:을|이|의)?\s*"
    r"(?:.{0,24}?(?:에|으로|로)\s*)?(?:유용|전용|빼돌리|빼돌렸|빼돌린|목적\s*외\s*사용)"
    r".{0,18}?(?:의혹|혐의|정황|적발|확인|감사\s*요구|수사\s*착수)"
)
MATERIAL_FINANCIAL_LOSS_PATTERN = re.compile(
    r"휴지\s*조각|회수\s*(?:불능|불가|불가능)|"
    r"(?:전액|전부|모두).{0,25}(?:손상|손실|상각)|"
    r"(?:투자금|인수\s*대금).{0,30}(?:날렸|떼였|돌려받지\s*못)|"
    r"행방\s*묘연|(?:사용처|사용\s*내역|용도).{0,25}(?:불명|불투명|미공개|밝히지\s*않)",
    re.I,
)
CAPITAL_DESTRUCTION_PATTERN = re.compile(
    r"(?:\d[\d,.]*\s*(?:조|억|만)\s*(?:원)?|투자금|투자\s*원금|공모\s*자금|조달\s*자금)"
    r".{0,20}(?:산산\s*조각|증발|날렸|날려|날리고|날린|날리며|날아갔|사라졌)",
    re.I,
)
FINANCIAL_NEXT_ACTOR_PATTERN = re.compile(
    r"[A-Za-z가-힣0-9]+(?:에셋|금융서비스|금융판매|코리아|생명|화재|보험)(?=[은는이가,\s])",
    re.I,
)
FINANCIAL_LOSS_NEGATION_PATTERN = re.compile(
    r"날리(?:고|며|면|는).{0,15}(?:가정|경우|우려|교육)|날(?:렸|린|려).{0,20}(?:부인|사실무근|아니다|오보)|"
    r"(?:손상(?:\s*처리)?|손실|회수\s*불능|휴지\s*조각|산산\s*조각|증발)(?:은|는|이|가|사실이)?\s*"
    r"(?:없다|없었|아니다|아니라|아닌|미발생)|"
    r"(?:손상|손실)(?:을|를)?\s*(?:막았|방지했|예방했)|"
    r"전액\s*회수(?:했|완료|에\s*성공)|회수\s*완료",
    re.I,
)
PEER_LIST_PATTERN = re.compile(
    r"상위\s*\d+\s*(?:개|사)?\s*GA|(?:한화생명금융서비스|지에이코리아|글로벌금융판매|"
    r"메가금융서비스|에이플러스에셋).{0,100}(?:인카금융서비스|인카금융)|"
    r"(?:인카금융서비스|인카금융).{0,100}(?:한화생명금융서비스|지에이코리아|"
    r"글로벌금융판매|메가금융서비스|에이플러스에셋)",
    re.I,
)

PERFORMANCE_DISCLOSURE_TITLE_PATTERN = re.compile(
    r"(?<![가-힣])최대\s*실적(?!\s*(?:전망|기대|예상|목표|실패|무산))|"
    r"(?:매출|영업\s*이익|순이익|실적|설계사).{0,60}"
    r"(?:역대\s*최대|사상\s*최대|최대치|최대\s*실적|증가|급증|성장|개선|회복|돌파)|"
    r"(?:역대\s*최대|사상\s*최대|최대치|최대\s*실적|호실적).{0,60}"
    r"(?:매출|영업\s*이익|순이익|실적|설계사)",
    re.I,
)
HISTORICAL_ONE_OFF_COST_PATTERN = re.compile(
    r"(?:20\d{2}년|지난해|전년|과거).{0,180}"
    r"(?:정기\s*검사|검사\s*결과|과태료\s*납부|과징금\s*납부|제재\s*비용).{0,220}"
    r"(?:일회성\s*(?:비용|요인)|실적에\s*반영|비용으로\s*반영)",
    re.I,
)
FRESH_ENFORCEMENT_ACTION_PATTERN = re.compile(
    r"(?:과태료|과징금|제재|처분).{0,45}"
    r"(?:부과|통보|결정|확정|착수|적발|확인)|"
    r"(?:부과|통보|결정|확정|착수|적발).{0,45}"
    r"(?:과태료|과징금|제재|처분)",
    re.I,
)

_context_rules: list[dict[str, Any]] = []


def configure_rules(rows: Iterable[dict[str, Any]] | None) -> None:
    """Load editable DB policy terms used as deterministic extensions."""
    global _context_rules
    _context_rules = [dict(row) for row in rows or [] if isinstance(row, dict)]


_LINK_HEADING = re.compile(
    r"[\[【▶▷☞◆]?\s*(?:관련\s*기사|함께\s*읽으면\s*좋은\s*기사|"
    r"(?:가장\s*)?많이\s*본\s*(?:뉴스|기사)|추천\s*기사)\s*[\]】:：]?"
)
_END_NOTICE = re.compile(
    r"^(?:copyright\b|ⓒ|©|저작권자).{0,100}(?:재배포\s*금지|전재\s*금지|all rights reserved)", re.I)
_TAG_LIST = re.compile(r"^(?:관련\s*)?(?:키워드|태그)\s*[:：]\s*#[^\n]+$")


def _without_link_lists(text: str) -> str:
    """Plain-text feeds can retain a page's headline rail after DOM extraction."""
    kept = []
    in_links = False
    for line in text.splitlines():
        line = line.strip()
        if _END_NOTICE.match(line) or _TAG_LIST.fullmatch(line) or _LINK_HEADING.fullmatch(line):
            in_links = True
            continue
        if in_links:
            # An embedded list can be followed by real reporting. Preserve prose.
            if len(line) < 130 and not re.search(r"(?:다|요|음)[.。][”’\"']?$", line):
                continue
            in_links = False
        kept.append(line)
    return "\n".join(kept)


def _clean_text(value: object, *, preserve_lines: bool = False) -> str:
    text = html.unescape(str(value or ""))
    if "<" in text:
        text = re.sub(r"<(?:br\s*/?|/p)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    if "\n" in text:
        text = _without_link_lists(text)
    if preserve_lines:
        return "\n".join(line.strip() for line in re.sub(r"[^\S\n]+", " ", text).splitlines() if line.strip())
    return re.sub(r"\s+", " ", text).strip()


def source_values(article: dict[str, Any], *, preserve_lines: bool = False, include_credits: bool = False) -> list[str]:
    """Return unique source fields; never include keyword, summary, or AI output."""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    values: list[str] = []
    seen: set[str] = set()
    for value in (
        article.get("title"),
        article.get("description"),
        article_body.verified_source_evidence(article),
        article.get("content"),
        article.get("body"),
        raw.get("title"),
        raw.get("description"),
        raw.get("content"),
        raw.get("body"),
    ):
        cleaned = _clean_text(value, preserve_lines=True)
        if not include_credits:
            cleaned = SOURCE_CREDIT_PATTERN.sub(" ", cleaned).strip()
        if not preserve_lines:
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            values.append(cleaned)
    return values


def source_text(article: dict[str, Any]) -> str:
    return " ".join(source_values(article))


def source_sentences(article: dict[str, Any]) -> list[str]:
    sentences: list[str] = []
    seen: set[str] = set()
    for value in source_values(article, preserve_lines=True):
        # A publisher byline separates the deck from the first body sentence.
        value = re.sub(r"\[[^\]\n]{1,60}(?:기자|특파원)\s*\]", "\n", value)
        for sentence in re.split(r"(?<=[.!?。！？])(?:\s+|(?=[가-힣\[]))|[\r\n]+", value):
            cleaned = _clean_text(sentence)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                sentences.append(cleaned)
    return sentences


def contains_own_source(article: dict[str, Any]) -> bool:
    return bool(OWN_PATTERN.search(source_text(article)))


def is_credit_only_reference(article: dict[str, Any]) -> bool:
    return (not contains_own_source(article)
            and any(OWN_PATTERN.search(value) for value in source_values(article, include_credits=True)))


def _title(article: dict[str, Any]) -> str:
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    return _clean_text(strip_source_credits(article.get("title") or raw.get("title")))


def _source_leads(article: dict[str, Any]) -> list[str]:
    """Return original body leads without title, keyword, or generated text."""
    raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
    leads: list[str] = []
    seen: set[str] = set()
    for value in (
        article.get("description"),
        article.get("content"),
        article.get("body"),
        raw.get("description"),
        raw.get("content"),
        raw.get("body"),
    ):
        cleaned = _clean_text(strip_source_credits(value))
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            leads.append(cleaned[:500])
    return leads


def _own_is_primary_subject(article: dict[str, Any]) -> bool:
    """Recognize the company as a grammatical subject in the title or source lead."""
    title = _title(article)
    if OWN_PATTERN.search(title):
        return True
    if social_contribution_evidence(article):
        return True

    for lead in _source_leads(article):
        first_sentence = re.split(r"(?<=[.!?。！？])\s+|[\r\n]+", lead, maxsplit=1)[0]
        if INCIDENTAL_PATTERN.search(first_sentence):
            continue
        # Portal snippets can start at our quote within a market-wide list.
        # A direct, evidenced sanction still takes precedence in classify().
        if (re.search(r"마감시황|업앤다운|보험주\s*(?:상승|하락|등락|종가|시황)", title)
                and re.search(r"인카금융(?:서비스)?(?:는|가|도)?\s*(?:주가(?:는|가)?\s*)?"
                              r"(?:(?:전|직전)\s*(?:거래일|영업일|일)(?:\s*(?:종가|보다|대비))?\s*)?"
                              r"[+-]?[\d,.]+(?:만[\d,]*)?\s*(?:%|원)", first_sentence)):
            continue
        if re.search(
            r"^(?:\[[^\]]{1,60}\]\s*)?"
            r"(?:인카금융서비스|인카금융)(?:은|는|이|가|의|에서|도|측|\s)",
            first_sentence,
            re.I,
        ):
            return True
        if re.search(
            r"(?:인카금융서비스|인카금융)(?:은|는|이|가)\s*.{0,180}"
            r"(?:밝혔|발표했|기록했|선정됐|선정되|수상했|배출했|증가했|성장했|"
            r"개선했|강화했|가입했|체결했|출시했|마감했|회복했|유지했|"
            r"하락했|감소했|낮아졌|상향됐|하향됐)",
            first_sentence,
            re.I,
        ):
            return True
    return False


def social_contribution_evidence(article: dict[str, Any]) -> str:
    """Require a source sentence binding the company to its charitable activity."""
    title = _title(article)
    # The staff group may be the named donor, but require an explicit employer link.
    staff_gift = (re.search(r"인카나누미(?:가|의|는)?\s*(?:후원금|기부금|성금|봉사활동)", title)
                  and not re.search(r"논란|의혹|중단|거부|취소|철회", title))
    for sentence in source_sentences(article):
        if staff_gift and re.search(r"인카나누미(?:는|가).{0,45}인카금융서비스(?:\(주\))?의\s*사내\s*봉사단", sentence):
            return f"{title} / {sentence}"[:500]
        own = OWN_PATTERN.search(sentence)
        if not own or INCIDENTAL_PATTERN.search(sentence):
            continue
        clause = sentence[own.end():own.end() + 320]
        if not re.match(r"(?:은|는|이|가)\s|\s*(?:의\s*)?(?:사내\s*)?(?:봉사단|임직원)", clause):
            continue
        clause = SOCIAL_CONTRIBUTION_NEXT_ACTOR_PATTERN.split(clause, maxsplit=1)[0]
        if SOCIAL_CONTRIBUTION_PATTERN.search(clause) and SOCIAL_CONTRIBUTION_ACTION_PATTERN.search(clause):
            return sentence[:500]
    return ""


def _infer_own_role(article: dict[str, Any], own_sentences: list[str]) -> str:
    if not own_sentences:
        return "absent"
    # Do not bind a prior employer in one sentence to an event in the next.
    if (not OWN_PATTERN.search(_title(article))
            and all(INCIDENTAL_PATTERN.search(sentence) for sentence in own_sentences)):
        return "incidental"
    return "primary" if _own_is_primary_subject(article) else "secondary"


_SETTLED_COST = re.compile(
    r"(?:지난해|작년|전년(?:도)?|지난\s*분기|과거)\s*(?:의\s*)?(?:일회성\s*)?"
    r"(?:과징금|과태료|제재금)\s*(?:관련\s*)?(?:비용|부담)(?:이|을|의)?\s*"
    r"(?:해소|소멸|반영\s*종료|기저\s*효과|사라져|털어내)(?!\s*(?:실패|불발|되지|못))"
)


def financial_performance_tone(article: dict[str, Any]) -> str | None:
    title = _title(article)
    own = OWN_PATTERN.search(title)
    if not own or not re.search(r"매출|영업\s*이익|영업익|순이익|순익|실적", title):
        return None
    # Financial changes before the company name can belong to a competing GA.
    before = re.sub(r"^(?:\[[^\]]+\]\s*)+", "", title[:own.start()]).strip()
    if before and not re.fullmatch(r"(?:상장\s*GA|규제\s*재편\s*속)\s*", before, re.I):
        return None
    title = _SETTLED_COST.sub(" ", title)
    if any(pattern.search(title) for _event, _key, pattern in EVENT_PATTERNS):
        return None
    if re.search(r"M/S|점유율|생보사\s*실적|생보\s*실적", title, re.I):
        return None
    # A peer's result after a contrast marker does not describe the company.
    title = re.split(r"(?:[,;…]|\.{2,}|반면)\s*(?:동종사|경쟁사|타사|다른\s*(?:GA|대리점|보험사))",
                     title, maxsplit=1)[0]
    # A decline in complaints or lapse rates isn't a decline in earnings.
    earnings = re.split(r"(?:소비자\s*)?민원(?:건수)?|해지율|불완전\s*판매(?:율|비율)", title)
    if any(re.search(r"(?:매출|이익|이익률|영업익|순익|실적).{0,35}"
                     r"(?:감소|급감|하락|악화|적자|둔화|후퇴|역성장|뒷걸음|↓|마이너스)", clause)
           for clause in earnings):
        return "caution"
    # A cumulative figure by Q3 is compared to the *entire* previous year.
    # A normal year-on-year ratio of 97% is not growth.
    if re.search(r"(?:1|2|3)분기.{0,16}누적\s*매출.{0,30}(?:작년|전년|지난해)\s*연간\s*"
                 r"(?:실적|매출)(?:의)?\s*(?:9\d|100)(?:\.\d+)?\s*%", title):
        return "positive"
    if re.search(r"(?:분기|연간|반기)\s+(?:사상\s*)?(?:최대|최고)\s*실적(?!\s*(?:전망|기대|예상|목표|실패|무산))", title):
        return "positive"
    if PERFORMANCE_DISCLOSURE_TITLE_PATTERN.search(title) or any(
        OWN_PATTERN.search(lead) and PERFORMANCE_DISCLOSURE_TITLE_PATTERN.search(lead)
        for lead in _source_leads(article)
    ):
        return "positive"
    return None


def _own_financial_scopes(article: dict[str, Any]) -> Iterable[tuple[str, str]]:
    """Keep the actor and its assets together, including a short source lead."""
    title = _title(article)
    sentences = source_sentences(article) + _source_leads(article)
    # A headline ellipsis often separates the company from its funding decision.
    if "..." in title and not re.search(r"[.!?。！？]", re.sub(r"\.{3,}", "", title)):
        sentences.insert(0, title)
    for sentence in dict.fromkeys(sentences):
        own = OWN_PATTERN.search(sentence)
        if not own or INCIDENTAL_PATTERN.search(sentence):
            continue
        clause = sentence[own.end():own.end() + 400]
        clause = FINANCIAL_NEXT_ACTOR_PATTERN.split(clause, maxsplit=1)[0]
        if not FINANCIAL_ASSET_PATTERN.search(clause):
            continue
        # A headline may place 'missing IPO funds' before the company name.
        prefix = sentence[:own.start()] if sentence == title else ""
        if FINANCIAL_NEXT_ACTOR_PATTERN.search(prefix):
            prefix = ""
        scope = prefix + clause
        yield sentence, scope


def own_financial_context(article: dict[str, Any], *, preview_only: bool = False) -> bool:
    if preview_only:
        # Later corporate background must not change a sports story's subject.
        raw = article.get("raw") if isinstance(article.get("raw"), dict) else {}
        article = {"title": article.get("title") or raw.get("title"),
                   "description": article.get("description") or raw.get("description")}
    return next(_own_financial_scopes(article), None) is not None


def financial_risk_evidence(article: dict[str, Any]) -> str:
    """Bind a material loss or opaque funding use to the company's own assets."""
    title = _title(article)
    for sentence, scope in _own_financial_scopes(article):
        if (_DIVERSION.search(scope) and not re.search(
                r"사실무근|해명|부인|정정|무혐의|아니|없(?:다|었|음)|혐의\s*없|오보|예방|방지|가정|"
                r"(?:경쟁사|타사|외부인|상대방|관계사|거래처)(?:가|는|의)|신고|제보", scope)):
            return sentence[:500]
        solid_loss = MATERIAL_FINANCIAL_LOSS_PATTERN.search(scope)
        capital_loss = CAPITAL_DESTRUCTION_PATTERN.search(scope)
        if (sentence == title and re.search(r"(?:특수\s*관계|친인척|관계사).{0,25}무담보\s*(?:차입|대출|대여)", scope)
                and re.search(r"(?:공모|조달)\s*자금\s*투자\s*손실", scope)
                and not re.search(r"없(?:다|음)|부인|예방|우려|전망|사실무근|가정|가능성|오보|해명", scope)
                and not FINANCIAL_LOSS_NEGATION_PATTERN.search(scope)):
            return sentence[:500]
        if not solid_loss and not capital_loss:
            continue
        if not solid_loss and re.search(r"(?:시가\s*총액|시총|주가).{0,45}(?:증발|산산\s*조각|날렸|날려|날리고|날린|날리며|사라졌)", scope):
            continue
        if capital_loss and re.search(r"(?:고객|투자자|소비자|계약자|경쟁사|타사)(?:가|는|의|들|이|은)?\s*.{0,16}투자", scope):
            continue
        if FINANCIAL_LOSS_NEGATION_PATTERN.search(scope):
            continue
        if re.search(r"(?:투자자|소비자|고객).{0,25}(?:교육|안내)|예방\s*교육", scope):
            if not re.search(r"(?:손상\s*처리|손실).{0,12}(?:했다|됐다|발생|확정)|휴지\s*조각.{0,8}(?:됐|된)", scope):
                continue
        if (sentence != title and financial_performance_tone(article) == "positive"
                and not FINANCIAL_ASSET_PATTERN.search(title)
                and re.search(r"과거|지난해|전년|20\d{2}년", scope)
                and re.search(r"(?:이미|기)\s*반영|일회성\s*비용|해소된", scope)):
            continue
        return sentence[:500]
    return ""


def _positive_document_override(article: dict[str, Any]) -> tuple[str, str] | None:
    title = _title(article)
    text = source_text(article)
    if not OWN_PATTERN.search(text):
        return None
    earnings_tone = financial_performance_tone(article)
    if earnings_tone:
        return "industry_news", earnings_tone
    if ROUTINE_STATISTICS_PATTERN.search(text) and not POSITIVE_RISK_EXCEPTION_PATTERN.search(title):
        return "routine_statistics", "neutral"
    if any(OWN_PATTERN.search(sentence) and _is_improving_sales_quality(sentence)
           for sentence in source_sentences(article)):
        return "routine_statistics", "neutral"
    if BRAND_REPUTATION_PATTERN.search(text) and BRAND_FIRST_PATTERN.search(text):
        return "brand_reputation", "positive"
    if (
        CERTIFIED_AGENT_PATTERN.search(text)
        and CERTIFIED_POSITIVE_PATTERN.search(text)
        and not POSITIVE_RISK_EXCEPTION_PATTERN.search(text)
    ):
        return "certified_agent", "positive"
    if SPONSORSHIP_PATTERN.search(text) and not POSITIVE_RISK_EXCEPTION_PATTERN.search(text) and not own_financial_context(article, preview_only=True):
        return "sponsorship", "neutral"
    if PREVENTIVE_SECURITY_PATTERN.search(text) and not re.search(r"(?:인카금융서비스|인카금융).{0,80}(?:유출|해킹\s*발생|침해\s*사고)", text, re.I):
        return "industry_news", "neutral"
    if RELIEF_SUPPORT_PATTERN.search(text) and not re.search(r"(?:인카금융서비스|인카금융).{0,80}(?:가해|위반|제재)", text, re.I):
        return "industry_news", "neutral"
    if (
        OWN_PATTERN.search(title)
        and POSITIVE_PERFORMANCE_PATTERN.search(title)
        and not POSITIVE_RISK_EXCEPTION_PATTERN.search(title)
        and not any(pattern.search(title) for _event, _key, pattern in EVENT_PATTERNS)
    ):
        return "industry_news", "positive"
    return None


def _db_suppression(article: dict[str, Any]) -> tuple[str, str] | None:
    text = source_text(article)
    for rule in sorted(_context_rules, key=lambda item: int(item.get("priority") or 100)):
        decision = str(rule.get("decision") or "")
        if decision not in {
            "suppress_negative_alert",
            "exclude_from_alert",
        }:
            continue
        triggers = [str(term) for term in rule.get("trigger_terms") or [] if str(term)]
        required = [str(term) for term in rule.get("required_terms") or [] if str(term)]
        excludes = [str(term) for term in rule.get("exclude_terms") or [] if str(term)]
        trigger_matches = [term in text for term in triggers]
        required_matches = [term in text for term in required]
        if triggers and (
            not all(trigger_matches)
            if str(rule.get("trigger_mode") or "any") == "all"
            else not any(trigger_matches)
        ):
            continue
        if required and (
            not all(required_matches)
            if str(rule.get("required_mode") or "any") == "all"
            else not any(required_matches)
        ):
            continue
        if excludes and any(term in text for term in excludes):
            continue
        return str(rule.get("rule_key") or "db_guardrail"), decision or "guardrail"
    return None


def _is_peer_list(sentence: str) -> bool:
    if not PEER_LIST_PATTERN.search(sentence):
        return False
    direct_subject = re.search(
        r"(?:인카금융서비스|인카금융)(?:의|는|가|에서|소속|\s+전직).{0,90}"
        r"(?:제재|처분|등록(?:을)?\s*취소|업무(?:를)?\s*정지|사기|편취|횡령|배임|압수\s*수색|"
        r"내부\s*통제\s*부실|관리\s*(?:부실|구멍))",
        sentence,
        re.I,
    )
    return not bool(direct_subject)


def _event_in_sentence(sentence: str) -> tuple[str, str, re.Match[str]] | None:
    # Asset disposal is not an administrative sanction; keep offsets unchanged.
    sentence = re.sub(r"처분(?=\s*(?:손익|손실|이익|대금|가액|금액))", "매각", sentence)
    sentence = re.sub(
        r"((?:주식|지분|자산|증권|부동산|토지|\d\s*만?\s*주)(?:을|를)?\s*(?:각각|모두|전량|일부|전부)?\s*)처분"
        r"(?!\s*(?:명령|요구|조치|의무)|하(?:라|도록))(?=했|하|해|할|한|\s|[.,…]|$)",
        r"\1매각", sentence,
    )
    # A zero/improving rate is a quality statistic, not a newly harmed customer.
    # Only skip the statistical term: independent incidents in this sentence
    # or elsewhere still pass through the normal event binding checks.
    if _is_improving_sales_quality(sentence):
        sentence = re.sub(r"불완전\s*판매(?:\s*(?:비율|율|률))?", "판매품질지표", sentence)
    for rule in sorted(_context_rules, key=lambda item: int(item.get("priority") or 100)):
        if str(rule.get("decision") or "") != "alert_direct_own_risk":
            continue
        terms = [str(term).strip() for term in rule.get("trigger_terms") or [] if str(term).strip()]
        required = [str(term).strip() for term in rule.get("required_terms") or [] if str(term).strip()]
        excludes = [str(term).strip() for term in rule.get("exclude_terms") or [] if str(term).strip()]
        matches = [re.search(re.escape(term), sentence, re.I) for term in terms]
        trigger_mode = str(rule.get("trigger_mode") or "any")
        trigger_ok = bool(matches) and (all(matches) if trigger_mode == "all" else any(matches))
        required_matches = [re.search(re.escape(term), sentence, re.I) for term in required]
        required_mode = str(rule.get("required_mode") or "any")
        required_ok = not required or (
            all(required_matches) if required_mode == "all" else any(required_matches)
        )
        if not trigger_ok or not required_ok or any(re.search(re.escape(term), sentence, re.I) for term in excludes):
            continue
        match = next((item for item in matches if item), None)
        if match:
            group = str(rule.get("rule_group") or "")
            event_type = group.partition(":")[2] or "reputational"
            if event_type not in {
                "sanction",
                "fraud",
                "consumer_harm",
                "legal",
                "governance",
                "reputational",
            }:
                event_type = "reputational"
            return event_type, str(rule.get("rule_key") or "db_risk_alert"), match
    for event_type, rule_key, pattern in EVENT_PATTERNS:
        match = pattern.search(sentence)
        if match:
            return event_type, rule_key, match
    return None


def _is_improving_sales_quality(sentence: str) -> bool:
    metric = re.search(r"불완전\s*판매\s*(?:비율|율|률)|불판율", sentence)
    if not metric:
        return False
    # Do not let '개선' hide an actual incident, penalty, or worsening rate.
    if re.search(r"피해|사기|제재|처분|과태료|과징금|적발|위반|기소|구속|소송|급증|악화|허위|조작|은폐", sentence):
        return False
    tail = sentence[metric.end():metric.end() + 100]
    return bool(re.search(r"(?<![\d.])0(?:\.0+)?\s*%|감소|하락|낮아|낮은|낮게|낮추|낮췄|줄였|줄여|축소|최저|개선", tail))


def _is_historical_one_off_performance_disclosure(
    article: dict[str, Any],
    sentence: str,
) -> bool:
    """Ignore old one-off cost explanations inside a positive earnings article.

    This guardrail is intentionally narrow. A newly imposed or announced
    sanction must still alert even when the article also discusses earnings.
    """
    title = _title(article)
    if not PERFORMANCE_DISCLOSURE_TITLE_PATTERN.search(title):
        return False
    # Only discard the expenditure itself, never another action in the same story.
    remainder, settled = _SETTLED_COST.subn(" ", sentence)
    if settled:
        return not (FRESH_ENFORCEMENT_ACTION_PATTERN.search(remainder)
                    or any(pattern.search(remainder) for _, _, pattern in EVENT_PATTERNS))
    if any(pattern.search(title) for _event, _key, pattern in EVENT_PATTERNS):
        return False
    if not HISTORICAL_ONE_OFF_COST_PATTERN.search(sentence):
        return False
    return not FRESH_ENFORCEMENT_ACTION_PATTERN.search(sentence)


def _adverse_judgment(sentence: str) -> bool:
    decision = re.search(
        r"(?:소송|재판|항소심|[12]심)(?:에서|서)?\s*(?:일부\s*)?패소|"
        r"(?:손해\s*)?배상\s*(?:판결|명령|책임\s*인정|확정)", sentence)
    if not decision or re.search(r"가능성|가정|위험|대비|가상|정정|오보|사실무근|취소|뒤집|아니|무관|면했", sentence):
        return False
    # "고객과의 소송 패소" and "고객이 소송 패소" have opposite subjects.
    return not re.search(r"(?:원고|소비자|고객|계약자|상대방|타사)(?!과|와|을\s*상대|를\s*상대)"
                         r"(?:이|가|는|은|측|측이)?\s*[^,;…]{0,20}$", sentence[:decision.start()])


def _is_direct_binding(sentence: str, event_match: re.Match[str], *, is_title: bool) -> bool:
    own_matches = list(OWN_PATTERN.finditer(sentence))
    if not own_matches:
        return False
    if _is_peer_list(sentence):
        return False
    if NEGATION_PATTERN.search(sentence):
        return False
    if re.fullmatch(r"불완전\s*판매|부당\s*승환", event_match.group()):
        # A sales-quality rate or interview topic is not evidence that misconduct occurred.
        occurrence = re.search(r"피해|발생|적발|위반|혐의|의혹|조사\s*착수|수사|연루|허위|강요|불법|제재|과태료|과징금|급증|증가|악화|높아|높은|반복|문제|질타", sentence)
        if not occurrence and not _adverse_judgment(sentence):
            return False
    if re.fullmatch(r"소송\s*패소", event_match.group()) and not _adverse_judgment(sentence):
        return False

    for own_match in own_matches:
        distance = min(
            abs(event_match.start() - own_match.end()),
            abs(own_match.start() - event_match.end()),
        )
        if distance <= (180 if is_title else 120):
            return True

    if is_title:
        return True
    return bool(
        re.search(
            r"(?:금감원|금융감독원|금융당국|경찰|검찰).{0,100}"
            r"(?:인카금융서비스|인카금융).{0,140}"
            r"(?:제재|처분|등록(?:을)?\s*취소|업무(?:를)?\s*정지|고발|압수\s*수색|기소)",
            sentence,
            re.I,
        )
    )


def _event_context(sentence: str) -> str:
    """Distinguish an actor reporting or reviewing a risk from its perpetrator."""
    own = OWN_PATTERN.search(sentence)
    if not own or OWN_PATTERN.search(sentence, own.end()):
        return ""
    closed = re.search(r"(?:영업\s*정지|과태료|과징금|행정\s*처분|제재)(?:가|는|도)?"
                       r"\s*없이\s*(?:검사|조사|점검)(?:를|을)?\s*(?:종결|종료|마무리)(?:됐다|했다)?[. ]*$", sentence)
    if (closed and closed.start() >= own.end() and not _event_in_sentence(sentence[:closed.start()])
            and not re.search(r"적발|위반|확정|별도|추가|반면|불복|항고|피해|불법|송치|징계", sentence[:closed.start()])):
        return "closed"
    if re.search(r"과징금|과태료|기관\s*경고|영업\s*정지|업무\s*정지|시정\s*명령|"
                 r"압수\s*수색|기소|구속|재수사|고발|처분을?\s*받|제재를?\s*받|"
                 r"위반\s*(?:사실|확인)|고객\s*피해|발생|피해자|유출|은폐", sentence):
        return ""
    if re.search(r"(?:검찰|경찰|수사기관).{0,12}무혐의(?:로)?\s*(?:종결|처분|결정)(?:했다|됐다)?[.\s]*$", sentence):
        if not re.search(r"별도|일부|추가|또\s*다른|반면|불복|항고|기대|촉구", sentence):
            return "closed"
    if PENDING_SANCTION_PATTERN.search(sentence):
        # 검사 착수·종료 뒤 제재 여부·수위가 정해지지 않은 단계는 주의(검토)이지 부정이 아니다.
        # "피해 최소화 한목소리" asks for protection; it does not report harm done by the company.
        if not re.search(r"적발|위반|사기|횡령|배임|허위|확인|불법|조작|혐의|피해",
                         re.sub(r"피해\s*(?:최소화|방지|예방|구제)", " ", sentence)):
            return "pending"
    tail = sentence[own.end():]
    if own.start() > 15:
        return ""
    if re.fullmatch(r"(?:은|는|이|가)?[\s,，]*(?:설계사|임직원|모집인)?\s*"
                    r"(?:등록\s*취소|제재|행정\s*처분)\s*(?:절차|기준)\s*(?:관련|안내|예방)?\s*"
                    r"(?:교육|설명회|연수)(?:\s*(?:실시|진행|개최))?[. ]*", tail):
        return "education"
    if re.fullmatch(r"(?:은|는|이|가)?[\s,，]*(?:(?:타사|외부|업계|해외|타\s*업체)\s*)?"
                    r"(?:불완전\s*판매|보험\s*사기|부당\s*승환|허위\s*계약|내부통제\s*위반)"
                    r"(?:\s*적발)?\s*사례(?:를|로|에\s*대한)?\s*(?:모아|활용한|중심으로|기반)?\s*"
                    r"(?:사내|신입|신규|경력)?\s*(?:임직원|직원|설계사|모집인|지점장)?\s*(?:대상\s*)?"
                    r"(?:교육|연수|강의)(?:\s*(?:실시|진행|개최))?[. ]*", tail):
        return "education"
    # The recipient can precede or follow the object. Require active voice and
    # an explicit recipient, not a complaint *against* the monitored company.
    recipient = r"(?:수사\s*기관|경찰(?:서)?|검찰|금감원|금융감독원)에\s*"
    reported = (r"(?:보험\s*사기|보이스피싱|명의\s*도용)\s*(?:의심\s*)?"
                r"(?:사례|정황|건|외부인|일당|의심자|용의자|피의자)(?:을|를)?\s*")
    if re.fullmatch(r"(?:은|는|이|가)?[\s,，]*(?:" + reported + recipient + "|" + recipient + reported
                    + r")(?:신고|제보)(?:했(?:다|다고))?[. ]*", tail):
        return "reporter"
    return ""


def _background_event(article: dict, title: str, sentence: str, event_type: str) -> bool:
    """Recognize comparisons and conditional commentary, not standalone incidents."""
    if sentence == title or event_type not in {"sanction", "governance"}:
        return False
    # A separate current event in the same sentence must still pass binding.
    if (len(OWN_PATTERN.findall(sentence)) > 1
            or re.search(r"(?:적발|확정|부과|의결|통보|고발|기소|확인)(?:했|됐|되었|한다)|"
                         r"(?:제재|과태료|과징금).{0,18}(?:부과|통보|의결)를?\s*결정", sentence)
            or re.search(r"새(?:로|로운)|이번에|추가(?:로|\s*(?:제재|부과|적발|과태료))|"
                         r"또다시|재차|재발|오늘|금일|별도로|발표했|통보했", sentence)):
        return False
    if event_type == "governance":
        if (not OWN_PATTERN.search(title) and re.search(r"환수\s*(?:규정|조항|관행)", sentence)
                and re.search(r"지적한\s*바\s*있|지적했었다", sentence)
                and any(OWN_PATTERN.search(line) and re.search(r"환수.{0,45}개선\s*계획.{0,10}제출", line)
                        for line in source_sentences(article))):
            return True
        return bool(OWN_PATTERN.search(title) and re.search(r"(?:폐지|개선안|개선책)", title)
                    and re.search(r"부작용을?\s*(?:낳을지|초래할지).{0,50}(?:지켜봐|지켜보)", sentence))
    if OWN_PATTERN.search(title):
        return False
    own = OWN_PATTERN.search(sentence)
    clause = sentence[own.end():] if own else ""
    if re.search(r"(?:사안|사례|전례).{0,55}(?:마무리된|종결된|끝난)\s*것과\s*(?:비교|달리)", clause):
        return True
    if (re.search(r"실적|매출|수익", title)
            and not any(p.search(title) for _, _, p in EVENT_PATTERNS)
            and re.search(r"제재\s*(?:내역|이력)", sentence)
            and re.search(r"등\s*\d+\s*곳이?\s*제재\s*명단에", clause)):
        return True
    if not re.search(r"^.{0,12}(?:지난달|전년도|지난해|과거).{0,25}(?:기관\s*경고|과태료|과징금)", clause):
        return False
    # The prior penalty is background only if a different named company is
    # explicitly the subject of the enforcement story's opening statement.
    for lead in _source_leads(article):
        first = re.split(r"[.!?。！？]\s+|\n", lead, maxsplit=1)[0][:240]
        if not OWN_PATTERN.search(first) and re.search(
            r"[가-힣A-Za-z]+(?:보험금융|금융서비스|에셋|화재|손해보험|생명)(?:이|가|은|는|에)\s"
            r".{0,70}(?:등록\s*취소|기관\s*경고|과태료|과징금|영업\s*정지)", first):
            return True
    return False


def _criticized_commission_recovery(sentence: str) -> re.Match[str] | None:
    """An identified GA was criticized for punitive recovery, not a sector debate."""
    own = OWN_PATTERN.search(sentence)
    if not own or not re.match(r"[은는이가]\s", sentence[own.end():]):
        return None
    clause = FINANCIAL_NEXT_ACTOR_PATTERN.split(sentence[own.end():own.end() + 240], maxsplit=1)[0]
    if not re.search(r"(?:정착\s*지원금|수수료)", clause):
        return None
    rate = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*%\s*(?:까지|를|의)?\s*환수", clause)
    if not ((rate and float(rate[1]) > 100) or re.search(r"(?:징벌적|과도한|과잉|과다)\s*환수", clause)):
        return None
    if re.search(r"폐지|철회|금지|막기|예방|반대|타사|경쟁사|받지\s*않|받았다는.{0,30}(?:부인|사실무근)|"
                 r"(?:받았다고|받았다는)\s*(?:전했|보도|설명)", clause):
        return None
    return re.compile(r"(?:국정감사|국감)(?:에서|서)\s*.{0,22}?(?:질타|지적)(?:를|을)?\s*받(?:았|는)").search(
        sentence, own.end(), own.end() + len(clause))


def _direct_headline_criticism(title: str) -> re.Match[str] | None:
    """Match a publicly attributed accusation, not a finding of legal liability."""
    if re.search(r"반박|부인|정정|해명|사실무근|아니라|무혐의|혐의\s*없", title):
        return None
    return re.search(
        r"인카금융(?:서비스)?(?:은|는|이|가)?\s*[,，:…]?\s*(?:상습적(?:으로)?\s*)?"
        r"(?:법(?:규|령)?\s*위반\s*보험\s*모집|불법\s*보험\s*모집)(?:을)?\s*(?:일삼|반복|강요)|"
        r"(?:국정감사|국감)(?:에서|서)?\s*(?:뭇매(?:를)?\s*맞|질타(?:를)?\s*받)(?:은|는)\s*"
        r"인카금융(?:서비스)?(?=\s|[,…·:]|$)", title)


def governance_review_headline(article: dict[str, Any]) -> bool:
    title = _title(article)
    if not OWN_PATTERN.search(title):
        return False
    return bool(re.search(
        r"(?:지분|보유\s*주식)\s*전량\s*담보(?:로\s*제공|\s*잡힌|\s*설정)|"
        r"(?:회장|최대\s*주주)\s*측\s*차입.{0,20}방어|"
        r"(?:정착률|유지율|내부\s*통제).{0,12}(?:숙제|과제|우려)|"
        r"(?:정보\s*보호|보안).{0,40}(?:뒤처진|때늦은|뒤늦은)\s*인카", title))


def security_capacity_evidence(article: dict[str, Any]) -> str:
    """A disclosed staffing weakness is reviewable, not a confirmed breach."""
    for sentence in source_sentences(article):
        own = OWN_PATTERN.search(sentence)
        if not own:
            continue
        clause = sentence[own.start():own.start() + 240]
        if not re.search(r"(?:정보\s*보호|보안).{0,35}(?:전담\s*인력|인력|투자액|예산)", clause):
            continue
        if re.search(r"(?:부족|미흡|열악|부실|한\s*자릿수|단\s*\d+(?:\.\d+)?\s*명|그쳤다|못\s*미쳤다)", clause):
            if not re.search(r"(?:부족|미흡|부실)(?:하지\s*않|이\s*아니)|(?:확충|증원|강화|해소|개선)(?:했다|한다|할\s*계획)", clause):
                return sentence[:500]
    return ""


def classify(article: dict[str, Any]) -> dict[str, Any]:
    """Return the deterministic risk decision contract for one article."""
    title = _title(article)
    text = source_text(article)
    sentences = source_sentences(article) if OWN_PATTERN.search(text) else []
    own_sentences = [sentence for sentence in sentences if OWN_PATTERN.search(sentence)]
    own_mentioned = bool(own_sentences)
    inferred_role = _infer_own_role(article, own_sentences)
    base = {
        "own_mentioned": own_mentioned,
        "own_role": inferred_role,
        "document_type": "other",
        "risk_event_type": "none",
        "alert_eligible": False,
        "review_required": False,
        "confidence": 1.0 if not own_mentioned else 0.9,
        "evidence": "",
        "matched_rule_keys": [],
        "suggested_tone": "neutral",
        "negative_target": "none",
        "decision": "no_alert",
    }
    if not own_mentioned:
        if is_credit_only_reference(article):
            base.update(decision="credit_only_reference", matched_rule_keys=["source_credit_only"])
        return base

    if inferred_role == "incidental":
        base.update(
            own_role="incidental",
            document_type="company_profile",
            confidence=0.995,
            decision="incidental_reference",
        )
        return base

    historical_disclosure_suppressed = False
    background_evidence = ""
    contextual_role = ""
    for sentence in own_sentences:
        if not OWN_PATTERN.search(title) and INCIDENTAL_PATTERN.search(sentence):
            continue
        # A report to a regulator is a role even when the suspected activity
        # (e.g. impersonation) is not independently an alert trigger.
        role = _event_context(sentence)
        if role in {"reporter", "education", "closed"}:
            contextual_role = role
            continue
        event = _event_in_sentence(sentence)
        if event is None and sentence == title:
            criticism = _direct_headline_criticism(sentence)
            if criticism:
                event = ("reputational", "risk_own_direct_criticism", criticism)
        if event is None:
            scrutiny = _criticized_commission_recovery(sentence)
            if scrutiny:
                event = ("reputational", "risk_own_criticized_commission_recovery", scrutiny)
        if event is None:
            continue
        event_type, rule_key, event_match = event
        if _is_direct_binding(sentence, event_match, is_title=sentence == title):
            if role == "pending":
                background_evidence = background_evidence or sentence[:500]
                continue
            if _is_historical_one_off_performance_disclosure(article, sentence):
                historical_disclosure_suppressed = True
                continue
            if _background_event(article, title, sentence, event_type):
                background_evidence = background_evidence or sentence[:500]
                continue
            base.update(
                own_role="primary",
                document_type="risk_event",
                risk_event_type=event_type,
                alert_eligible=True,
                confidence=0.995,
                evidence=sentence[:500],
                matched_rule_keys=[rule_key, "same_sentence_actor_event_binding"],
                suggested_tone="negative",
                negative_target="own",
                decision="alert",
            )
            return base

    financial_evidence = financial_risk_evidence(article)
    if financial_evidence:
        base.update(
            own_role="primary", document_type="risk_event", risk_event_type="governance",
            alert_eligible=True, confidence=0.995, evidence=financial_evidence,
            matched_rule_keys=["risk_alert_own_financial_loss", "owned_asset_source_binding"],
            suggested_tone="negative", negative_target="own", decision="alert",
        )
        return base

    if governance_review_headline(article):
        base.update(own_role="primary", document_type="industry_news", risk_event_type="governance",
                    review_required=True, evidence=title[:500], suggested_tone="caution",
                    matched_rule_keys=["own_governance_review"], decision="review")
        return base

    capacity_evidence = security_capacity_evidence(article)
    if capacity_evidence:
        base.update(
            own_role="primary", document_type="risk_event", risk_event_type="governance",
            review_required=True, confidence=0.95, evidence=capacity_evidence,
            matched_rule_keys=["own_security_capacity_review"], suggested_tone="caution",
            decision="review",
        )
        return base

    if background_evidence:
        base.update(document_type="regulatory", review_required=True, confidence=0.9,
                    evidence=background_evidence, suggested_tone="caution",
                    matched_rule_keys=["contextual_risk_reference"], decision="review")
        return base

    if contextual_role:
        base.update(document_type="industry_news", decision="non_incident_role",
                    matched_rule_keys=["own_event_" + contextual_role])
        return base

    social_evidence = social_contribution_evidence(article)
    # A disaster relief recipient is not a customer harmed by the donor.
    disaster_recipient = r"(?:수해|홍수|산불|태풍|호우|지진|재난)\s*피해\s*(?:지역|주민|가정|이재민|농가)"
    social_risk_context = bool(social_evidence) and any(
        (OWN_PATTERN.search(sentence) or sentence == title)
        and (REVIEW_PATTERN.search(scoped) or POSITIVE_RISK_EXCEPTION_PATTERN.search(scoped)
             or _event_in_sentence(scoped))
        for sentence in sentences
        for scoped in (re.sub(disaster_recipient, "이재민", sentence),)
    )
    if social_evidence and not social_risk_context:
        base.update(
            own_role="primary", document_type="industry_news", confidence=0.995,
            evidence=social_evidence, suggested_tone="positive",
            matched_rule_keys=["guardrail_own_social_contribution"],
            decision="positive_or_routine_guardrail",
        )
        return base

    positive_override = _positive_document_override(article)
    if positive_override:
        document_type, tone = positive_override
        matched_rule_keys = [f"guardrail_{document_type}"]
        earnings_tone = financial_performance_tone(article)
        if earnings_tone:
            matched_rule_keys.append("guardrail_financial_performance")
        if any(OWN_PATTERN.search(sentence) and _is_improving_sales_quality(sentence)
               for sentence in sentences):
            matched_rule_keys.append("guardrail_sales_quality_improvement")
        if historical_disclosure_suppressed:
            matched_rule_keys.append("guardrail_historical_one_off_performance_disclosure")
        base.update(
            own_role=inferred_role,
            document_type=document_type,
            confidence=0.995,
            suggested_tone=tone,
            evidence=title[:500] if earnings_tone else "",
            decision="positive_or_routine_guardrail",
            matched_rule_keys=matched_rule_keys,
        )
        return base


    if historical_disclosure_suppressed:
        base.update(
            own_role=inferred_role,
            document_type="industry_news",
            confidence=0.995,
            decision="positive_or_routine_guardrail",
            matched_rule_keys=["guardrail_historical_one_off_performance_disclosure"],
        )
        return base

    db_suppression = _db_suppression(article)
    if db_suppression:
        rule_key, decision = db_suppression
        base.update(
            own_role=inferred_role,
            confidence=0.995,
            decision=decision,
            matched_rule_keys=[rule_key],
        )
        return base

    review_sentence = next(
        (
            sentence
            for sentence in own_sentences
            if REVIEW_PATTERN.search(re.sub(
                r"(?:내부\s*통제\s*)?점검\s*(?:표|양식|목록)\s*(?:전산화|개편|교체|배포|변경|개정)(?!\s*(?:실패|논란))",
                "", sentence))
            and not NEGATION_PATTERN.search(sentence)
        ),
        "",
    )
    unbound_event = next(
        (
            sentence
            for sentence in own_sentences
            if _event_in_sentence(sentence) and not NEGATION_PATTERN.search(sentence)
        ),
        "",
    )
    if review_sentence or unbound_event:
        evidence = review_sentence or unbound_event
        event = _event_in_sentence(evidence)
        base.update(
            own_role=inferred_role,
            document_type="risk_event" if event else "regulatory",
            risk_event_type=event[0] if event else "none",
            review_required=True,
            confidence=0.8,
            evidence=evidence[:500],
            matched_rule_keys=["ambiguous_own_risk_review"],
            suggested_tone="caution",
            decision="review",
        )
        return base

    if MARKET_ONLY_PATTERN.search(text):
        base.update(
            own_role=inferred_role,
            document_type="industry_news",
            risk_event_type="market",
            confidence=0.98,
            suggested_tone="caution",
            decision="market_caution",
        )
        return base

    base.update(
        own_role=inferred_role,
        document_type="industry_news",
        confidence=0.95,
    )
    return base
