"""Same-event judgement shared with frontend/src/issueEventModel.js.

Both files must give the same answer for the same pair. tests/test_issue_events.py replays
tests/fixtures/issue_event_pairs.json, which frontend/tests/issueEventModel.test.mjs also reads.
Only headlines are evidence: summaries and sidebars can carry another story's words.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import publisher_identity

ORGANIZATIONS = [
    ("인카금융서비스", r"인카금융(?:서비스)?"), ("에이플러스에셋", r"에이플러스에셋"),
    ("한화생명금융서비스", r"한화생명금융서비스"), ("글로벌금융판매", r"글로벌금융판매"),
    ("지에이코리아", r"지에이코리아|GA코리아"), ("한국보험금융", r"한국보험금융"),
    ("프라임에셋", r"프라임에셋"), ("KGA에셋", r"KGA에셋"), ("메가", r"메가금융서비스|메가인포에셋"),
    ("DB손해보험", r"DB손해보험|DB손보"), ("KB손해보험", r"KB손해보험|KB손보"),
    ("한화손해보험", r"한화손해보험|한화손보"), ("삼성화재", r"삼성화재"), ("현대해상", r"현대해상"),
    ("메리츠화재", r"메리츠화재"), ("롯데손해보험", r"롯데손해보험|롯데손보"),
    ("삼성생명", r"삼성생명"), ("한화생명", r"한화생명(?!금융서비스)"), ("교보생명", r"교보생명"),
    ("미래에셋생명", r"미래에셋생명"), ("동양생명", r"동양생명"), ("푸본현대생명", r"푸본현대생명"),
    ("NH농협생명", r"NH농협생명|농협생명"), ("NH농협손해보험", r"NH농협손해보험|농협손해보험"),
    ("아이지넷", r"아이지넷"), ("KDB생명", r"KDB생명"), ("KB라이프", r"KB라이프"),
    ("코리안리", r"코리안리"), ("흥국화재", r"흥국화재"), ("흥국생명", r"흥국생명"),
]
ACTION_RULES = [
    ("fraud", r"보험사기|고의.{0,3}(?:사고|자해)|보험금.{0,4}편취"),
    ("arrest", r"검거|구속|적발|압수수색|수사의뢰|수사 의뢰"),
    ("admission", r"결격|전력자|전과자|진입.{0,5}(?:차단|제한)|설계사.{0,5}(?:금지|못|퇴출)"),
    ("sanction", r"제재|과징금|영업정지|업무정지|등록.?취소"),
    ("commission-cap", r"수수료.{0,7}(?:한도|상한)|지급한도|사업비.{0,6}공시"),
    ("1200", r"1200\s*%|1200\s*룰"), ("installment", r"분급|이연.?수당"),
    ("recruiting", r"정착지원금|스카우트|리쿠르팅"), ("partnership", r"협약|MOU|제휴"),
    ("donation", r"후원|기부|사회공헌|성금|기탁|나눔|이웃돕기|봉사"),
    ("performance", r"(?i:실적|매출|순이익|순익|손익|CSM)"),
    ("award", r"수상|어워즈|인증|지속가능성|등급.{0,4}획득"),
    ("product", r"출시|신상품|특약|배타적사용권"), ("seminar", r"토론회|설명회|세미나|포럼"),
]
RISK_ACTIONS = {"fraud", "arrest", "admission", "sanction"}
# A negative story must never be folded into a routine announcement of the same company.
RISK_WORDS = re.compile(r"논란|의혹|피해|소송|분쟁|횡령|유출|적자|손실|부실|불완전판매|민원|반발|우려|그늘|리스크|"
                        r"하락|급락|휴지조각|행방묘연|날려|날리|무담보|차입|고발|기소|징계|해고|갑질|폭로")
GENERIC = set((
    "보험 금융 서비스 보험업계 보험사 보험설계사 설계사 대리점 보험대리점 법인보험대리점 GA 업계 시장 소비자 보호 강화 확대 "
    "지원 관련 기준 관리 판매 상품 실적 규제 정책 회사 기업 대표 최근 오늘 이번 지난 국내 전체 분석 공시 기사 보도 뉴스 "
    "생명보험 손해보험 금융위 금융위원회 금감원 금융감독원 금융당국 발표 추진 시행 개편 제도 논란 우려 성장 최대 역대 신규 "
    "올해 내년 내일부터 다음달 부터 대한 위한 통해 한다 했다 된다 나선다 늘린다 1위 2위 3위 기자 종합 단독 속보 영상 뉴스픽 팩트체크"
).lower().split())
# Personnel and notice briefs name different people under one template; never merge them by anchor.
NOTICE = re.compile(r"^\s*\[(?:프로필|인사|부고|동정|포토|게시판|오늘의[^\]]*)\]")
DAY = 86400.0
_JOSA = re.compile(r"(?:에서는|으로는|으로|에서|까지|부터|에게|에도|은|는|이|가|을|를|의|에|와|과)$")
_EXTRA_NAMED = re.compile(r"[가-힣a-z0-9]{2,24}(?:농협|축협|에셋|금융그룹|사업단|사업국|복지관|인슈어런스)")
# A release's exact tally ("155건") travels unchanged across outlets; two-digit minimum avoids chance hits.
_COUNT = re.compile(r"(^|[^\d.])(\d{2,}(?:건|명|곳|개사|가구))")
_HOLDING = re.compile(r"지분|주식|소유|보유|처분|취득|장내\s*매[도수]")
_SHARES = re.compile(r"(?<![\d.만])((?:\d+만)?\d{2,})주(?![가-힣])")
_PERIODS = [("year", r"20\d{2}\s*년"), ("month", r"\d{1,2}\s*월"), ("quarter", r"[1-4]\s*분기"),
            ("half", r"상반기|하반기"), ("day", r"\d{1,2}\s*월\s*\d{1,2}\s*일")]


def normalize_title(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value)).lower()
    text = re.sub(r"\[(?:단독|종합|속보|뉴스픽|팩트체크|영상)\]|\(종합\)|\(영상\+?\)", " ", text)
    text = re.sub(r"(\d),(?=\d{3}(?:\D|$))", r"\1", text)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*(억|조|만)\s*(?:원|명|건)?", r"\1\2", text)
    text = re.sub(r"[^\w%\s]|_", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _timestamp(article: dict) -> float | None:
    value = str(article.get("date") or article.get("pubDate") or article.get("pub_date") or "")
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}", value):
            return datetime.strptime(value[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        return parsedate_to_datetime(value).timestamp() if value else None
    except (TypeError, ValueError, IndexError):
        return None


def evidence(article: dict) -> dict:
    headline = publisher_identity.display_headline(article)
    canonical = normalize_title(headline)
    named: set[str] = set()
    detail = canonical
    for name, pattern in ORGANIZATIONS:
        if re.search(pattern, headline, re.I):
            named.add(name)
        detail = re.sub(pattern, " ", detail, flags=re.I)
    named.update(match.group(0) for match in _EXTRA_NAMED.finditer(detail))
    tokens = {_JOSA.sub("", value) for value in detail.split()}
    tokens = {value for value in tokens if len(value) >= 3 and value not in GENERIC and not value.isdigit()}
    compact = canonical.replace(" ", "")
    grams = {compact[index:index + 3] for index in range(max(0, len(compact) - 2))}
    actions = {key for key, rule in ACTION_RULES if re.search(rule, headline)}
    facts = set(re.findall(r"\d+(?:\.\d+)?(?:억|조|만|%)", canonical))
    counts = {match.group(2) for match in _COUNT.finditer(canonical)}
    # An insider holding filing ("최동락 상무 1800주 감소") keeps the exact share count in every rewrite.
    shares = ({match.group(1) for match in _SHARES.finditer(canonical)} if _HOLDING.search(headline) else set())
    periods = {key: {re.sub(r"\s", "", match) for match in re.findall(rule, headline)} for key, rule in _PERIODS}
    series = re.search(r"\[([^\]]{4,60}?)[\s-]*([①-⑳]|\d{1,2})\s*\]", headline)
    subject = re.search(r"\[[^\]]*(?:M\s*/\s*S|실적)[^\]]*\]\s*([가-힣A-Za-z0-9]+)(?:[,…]|\.{2,})", headline, re.I)
    brand = bool(re.search(r"브랜드\s*평판|GA\s*평판", headline, re.I))
    brand_risk = brand and bool(re.search(r"보험사기|횡령|제재|불법|과징금|영업정지|압수수색|기소|유출|논란|의혹|적자", headline))
    return {
        "canonical": canonical, "compact": compact, "tokens": tokens, "grams": grams, "named": named,
        "actions": actions, "facts": facts, "counts": counts, "shares": shares, "periods": periods, "brand": brand, "brand_risk": brand_risk,
        "report_subject": subject.group(1) if subject else "",
        "daily": bool(re.search(r"마감시황|업앤다운|자사주.{0,25}매수\s*신청|시즌\s*우승자\s*명단", headline)),
        "series": ":".join([normalize_title(series.group(1)), series.group(2)]) if series else "",
        "timestamp": _timestamp(article),
        "truncated": bool(re.search(r"(?:\.{3}|…)\s*$", headline)),
        "risk": bool(actions & RISK_ACTIONS or RISK_WORDS.search(headline)),
        "notice": bool(NOTICE.search(headline)),
    }


def same_event(a: dict, b: dict) -> bool:
    if not a.get("canonical") or not b.get("canonical") or a["brand"] != b["brand"] or a["brand_risk"] != b["brand_risk"]:
        return False
    if a["report_subject"] and b["report_subject"] and a["report_subject"] != b["report_subject"]:
        return False
    if a["series"] and b["series"] and a["series"] != b["series"]:
        return False
    for key, values in a["periods"].items():
        if values and b["periods"][key] and not values & b["periods"][key]:
            return False
    age = abs(a["timestamp"] - b["timestamp"]) / DAY if a["timestamp"] is not None and b["timestamp"] is not None else None
    if age is not None and age > 7:
        return False
    if (a["daily"] or b["daily"]) and age != 0:
        return False
    shared_named = len(a["named"] & b["named"])
    if a["named"] and b["named"] and not shared_named:
        return False
    if (age is not None and age <= 3 and shared_named and a["shares"] & b["shares"] and not a["daily"] and not b["daily"]
            and len(a["tokens"] & b["tokens"]) >= 2):
        return True
    shared_facts = len(a["facts"] & b["facts"])
    if a["facts"] and b["facts"] and not shared_facts:
        return False
    if a["compact"] == b["compact"] and len(a["compact"]) >= 16:
        return True
    short, long = (a, b) if len(a["compact"]) < len(b["compact"]) else (b, a)
    if short["truncated"] and len(short["compact"]) >= 28 and long["compact"].startswith(short["compact"]):
        return True
    shared = len(a["tokens"] & b["tokens"])
    token_ratio = shared / max(1, min(len(a["tokens"]), len(b["tokens"])))
    similarity = 2 * len(a["grams"] & b["grams"]) / max(1, len(a["grams"]) + len(b["grams"]))
    if shared >= 2 and token_ratio >= 0.65 and similarity >= 0.52:
        return True
    # Different descriptions of a loss can share the issuer, investment target and amount.
    if (age is not None and age <= 3 and shared_named and shared_facts and not a["brand"]
            and all(re.search(r"투자|투입|공모자금|전환사채", item["compact"]) for item in (a, b))
            and any(re.search(r"[억조]$", value) and value in b["facts"] for value in a["facts"])):
        target = re.compile(r"[가-힣a-z]{2,}(?:채널|사업단|사업부|프로젝트|펀드|플랫폼|리조트|개발사업)$")
        if any(target.search(token) and token in a["compact"] and token in b["compact"] for token in a["tokens"] | b["tokens"]):
            return True
    # Several outlets rewrite one company announcement under different headlines. Only a single
    # named company, no risk wording, and a shared headline anchor (amount, place, count) qualify.
    if (age is not None and age <= 2 and len(a["named"]) == 1 and a["named"] == b["named"]
            and not a["risk"] and not b["risk"] and not a["brand"] and not a["notice"] and not b["notice"]):
        if (a["actions"] & b["actions"] and (shared_facts or shared)) or shared >= 2:
            return True
    # A regulator or industry release names no company, but every outlet keeps its exact tally.
    if (age is not None and age <= 1 and not a["named"] and not b["named"] and not a["notice"] and not b["notice"]
            and not a["brand"] and a["actions"] & b["actions"] and a["counts"] & b["counts"]):
        return True
    # A topic or company alone is only a search bucket, never proof of the same event.
    if age is None or age > 3 or not a["actions"] & b["actions"]:
        return False
    if shared_named and shared >= 3 and token_ratio >= 0.5 and similarity >= 0.3:
        return True
    if shared_named >= 2 and shared >= 2 and similarity >= 0.25:
        return True
    if shared_facts and shared >= 2 and similarity >= 0.25 and (shared_named or ("fraud" in a["actions"] and "fraud" in b["actions"])):
        return True
    return False


def group_same_events(articles: list[dict]) -> list[list[dict]]:
    """Group in the given order; the first member of each group is its representative."""
    seeds = [evidence(article) for article in articles]
    parent = list(range(len(articles)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(articles)):
        for j in range(i + 1, len(articles)):
            if root(i) != root(j) and same_event(seeds[i], seeds[j]):
                parent[max(root(i), root(j))] = min(root(i), root(j))
    groups: dict[int, list[dict]] = {}
    for index, article in enumerate(articles):
        groups.setdefault(root(index), []).append(article)
    return list(groups.values())
