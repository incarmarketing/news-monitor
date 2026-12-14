"""Weekly briefing and shared issue rules for reports based on archived headlines."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

import ai_briefing
import publisher_identity
from article_aliases import collapse_portal_article_aliases


# These identify subjects, not incidents. Do not infer that two articles describe the same event.
TOPICS = (
    ("공모자금", r"공모(?:자금|금사용|금운용|금투자)"),
    ("제재", r"과징금|과태료|영업정지|기관경고|등록취소|제재"),
    ("정보 유출", r"(?:고객|개인)정보(?:유출|유실)"),
    ("판매수수료", r"판매수수료|수수료(?:환수|개편)|1200%룰|분급제"),
    ("브랜드평판", r"브랜드평판|GA평판"),
    ("영업 실적", r"영업이익|누적매출|분기실적|순이익"),
    ("자사주", r"자사주|주식소각"),
    ("지분 변동", r"지분.{0,20}(?:신규|보고|매수|매도|%|확대|축소)"),
    ("사회공헌", r"기부|봉사활동|사회공헌|후원금"),
    ("업무협약", r"업무협약|MOU"),
)
FOLLOW_UP = {
    "공모자금": "공모자금 투자 경위와 회수 가능성에 관한 새 공시나 당사 설명이 후속 보도에 인용되는지 확인합니다.",
    "제재": "금융당국이 처분을 확정했는지, 보도된 제재 대상과 범위가 최종 발표와 일치하는지 확인합니다.",
    "정보 유출": "당사가 확인한 피해 범위와 고객 통지·보호 조치가 후속 기사에 반영되는지 확인합니다.",
    "판매수수료": "판매수수료 변경안의 적용 대상과 시행일이 확정됐는지, 기존 계약에도 적용되는지 확인합니다.",
    "브랜드평판": "순위 발표를 인용한 기사 외에 당사의 서비스나 영업 성과를 독자적으로 다룬 보도가 나오는지 확인합니다.",
    "영업 실적": "매출과 이익을 구분하고, 보도에 쓰인 비교 기간과 수치가 공시와 일치하는지 확인합니다.",
    "자사주": "자사주 취득·소각 계획과 실제 집행 수량 및 일정을 공시와 대조합니다.",
    "지분 변동": "지분 변동 공시에서 보유 목적이나 주요 주주의 지분율이 다시 바뀌는지 확인합니다.",
    "사회공헌": "행사 소개 외에 지원 대상과 실제 지원 결과를 다룬 후속 보도가 있는지 확인합니다.",
    "업무협약": "업무협약 이후 서비스 출시 일정이나 구체적인 협력 범위가 발표되는지 확인합니다.",
}


def comparison(own: int, negative: int, prior: tuple | None, *, previous_label="전주") -> str:
    if prior is None:
        return f"집계 기간 당사 언급은 {own:,}건, 당사 부정 보도는 {negative:,}건입니다."

    def change(before, after, ending=None):
        if before == after:
            same = "전주와" if previous_label == "전주" else "전월과"
            return f"{same} 같은 {after:,}건이며" if ending else f"{same} 같은 {after:,}건입니다"
        direction = "늘었" if after > before else "줄었"
        return f"{before:,}건에서 {after:,}건으로 {direction}{ending or '습니다'}"

    _, prev_own, prev_negative = prior
    if previous_label == "전월" and (own - prev_own) * (negative - prev_negative) > 0:
        direction = "늘었습니다" if own > prev_own else "줄었습니다"
        return (f"당사 언급은 전월 {prev_own:,}건에서 {own:,}건으로, "
                f"당사 부정 보도는 {prev_negative:,}건에서 {negative:,}건으로 {direction}.")
    contrast = (own - prev_own) * (negative - prev_negative) < 0
    prefix = previous_label + " " if own != prev_own else ""
    first = change(prev_own, own, "지만" if contrast else "고")
    second = change(prev_negative, negative)
    return f"당사 언급은 {prefix}{first}, 당사 부정 보도는 {second}."


def _period(days: list[str]) -> str:
    dates = sorted({date.fromisoformat(day) for day in days})
    first, last = dates[0], dates[-1]
    if len(dates) == 1:
        return f"{first.month}월 {first.day}일"
    if (last - first).days + 1 == len(dates):
        if first.month == last.month:
            return f"{first.month}월 {first.day}~{last.day}일"
        return f"{first.month}월 {first.day}일~{last.month}월 {last.day}일"
    return "·".join(f"{d.month}/{d.day}" for d in dates)


def topic_for(title: str) -> str:
    compact = re.sub(r"\s+", "", title)
    return next((name for name, match in TOPICS if re.search(match, compact, re.I)), "")


def _groups(articles):
    groups = defaultdict(list)
    for article in articles:
        topic = topic_for(article["title"])
        groups[topic or article["link"]].append(article)
    return sorted(groups.values(), key=lambda group: (len(group), group[-1]["day"]), reverse=True)


def _describe(group, *, negative_count=0):
    first = group[0]
    topic = topic_for(first["title"])
    days = sorted({row["day"] for row in group})
    when = _period(days)
    if not topic or len(group) == 1:
        label = "부정 보도" if negative_count else "보도"
        return f'{when} {first["source"]} {label}: 「{first["title"]}」'
    if negative_count:
        streak = f" {len(days)}일 연속" if "~" in when else ""
        if len(group) == negative_count:
            return f"{when}{streak} 나온 당사 부정 보도 {negative_count}건 모두 {topic} 관련 기사였습니다."
        return f"당사 부정 보도 {negative_count}건 중 {len(group)}건은 {topic} 관련 기사로, {when}{streak} 집계됐습니다."
    if topic == "브랜드평판" and all(_own_first(row) for row in group):
        sector = "GA " if all(re.search(r"GA|보험대리점", row["title"]) for row in group) else ""
        return f"{when}에는 인카금융서비스가 {sector}브랜드평판 1위에 올랐다는 보도가 {len(group)}건 나왔습니다."
    return f"{when} 당사 {topic} 관련 보도 {len(group)}건이 집계됐습니다."


def _own_first(row):
    headline = row["title"].split("2위", 1)[0]
    return row["tone"] == "positive" and re.search(
        r"인카금융(?:서비스)?[,\s]*(?:(?:독립|보험대리점|GA|브랜드평판|평판|빅데이터|\d+(?:[년월]|만\s*점)|‘)\s*)*(?<!\d)1위|(?<!\d)1위\s*인카금융",
        headline)


def funding_details(group):
    # Quote only details explicitly present in the same headline as the subject.
    investments = defaultdict(list)
    borrowing = None
    for row in group:
        title = row["title"]
        amounts = re.findall(r"([\d,]+(?:\.\d+)?)\s*억", title)
        if len(amounts) == 1 and re.search(r"볼링['’”\s]*채널", title):
            investments[amounts[0]].append(row["day"])
        match = re.search(r"(?:대표\s*)?친인척\s*회사\s*([\d,]+)\s*억(?:\s*원)?\s*무담보\s*차입", title)
        if match:
            borrowing = f'{_period([row["day"]])} 보도는 대표 친인척 회사 관련 {match[1]}억 원 무담보 차입도 함께 다뤘습니다.'
    notes = []
    if len(investments) == 1:
        amount, days = next(iter(investments.items()))
        notes.append(f"{_period(days)} 보도에서는 볼링채널에 대한 {amount}억 원 규모의 투자가 쟁점이었습니다.")
    if borrowing:
        notes.append(borrowing)
    return notes


def article_evidence(source, *, stories=()):
    verified = {item["link"]: item["title"] for item in stories}
    articles, seen = [], set()
    for raw in collapse_portal_article_aliases(source):
        if (raw.get("_category") or raw.get("category")) not in {"own", "regulation"}:
            continue
        link = raw.get("link") or ""
        title = publisher_identity.display_headline(raw)
        if link in verified and title.endswith(("...", "…")) and verified[link].startswith(title.rstrip(".… ")):
            title = verified[link]
        day = raw["_date"][:10]
        if not title or not re.match(r"^https?://[^/\s]+", link) or link in seen or not day:
            continue
        seen.add(link)
        articles.append({"title": title, "day": day, "source": ai_briefing.report_source_label(raw),
                         "link": link, "own": ai_briefing.edition_own(raw),
                         "negative": ai_briefing.edition_own_negative(raw),
                         "tone": raw.get("_tone") or raw.get("tone"), "category": raw.get("_category") or raw.get("category")})
    policy = [row for row in articles if not row["own"] and row["category"] == "regulation"
              and re.search(r"보험|설계사|GA(?![a-z])|분급제|판매수수료|1200%룰", row["title"])]
    articles.sort(key=lambda row: row["day"])
    negatives = [row for row in articles if row["negative"]]
    other = [row for row in articles if row["own"] and row["tone"] != "negative"]
    return negatives, other, policy


def build(source, current):
    _, own, negative = current
    negatives, other, policy = article_evidence(source)
    risks, topics = _groups(negatives), _groups(other)
    highlights, checks = [], []
    if negative and risks:
        for group in risks[:2]:
            topic = topic_for(group[0]["title"])
            highlights.append(_describe(group, negative_count=negative))
            if topic == "공모자금" and len(group) > 1:
                highlights.extend(funding_details(group))
            elif topic and len(group) > 1:
                highlights.append(_describe([group[-1]]))
            checks.append(FOLLOW_UP.get(topic) or f'{group[0]["source"]}의 {_period([group[0]["day"]])} 보도에 당사 답변이나 새 자료가 추가됐는지 확인합니다.')
    if negative > len(negatives):
        highlights.append(f"당사 부정 {negative}건 중 원문 링크를 확인한 기사는 {len(negatives)}건입니다.")
        checks.insert(0, "원문이 빠진 당사 부정 보도의 발행 기록과 기사 링크를 먼저 대조합니다.")
    if own and topics:
        highlights.append(_describe(topics[0]))
        if not negative:
            topic = topic_for(topics[0][0]["title"])
            checks.append(FOLLOW_UP.get(topic) or f'{topics[0][0]["source"]} 보도 이후 당사 발표나 후속 취재가 있었는지 확인합니다.')
    elif not negative and policy:
        highlights.append(_describe([policy[0]]))
        checks.append("해당 정책의 적용 대상에 법인보험대리점이 포함되는지 당국 발표와 대조합니다.")
    elif not highlights:
        highlights.append("당사 관련 기사 원문이 없어 세부 보도 내용을 확인할 수 없습니다." if own else "집계 기간 당사 관련 보도는 없었습니다.")

    groups = []
    for label, items in (("당사 부정 보도", negatives), ("당사 주요 보도", topics[0] if topics else []), ("정책·감독", policy[:3])):
        if items:
            groups.append({"title": label, "articles": items[-3:]})
    return {"highlights": highlights, "checks": checks[:2], "groups": groups}
