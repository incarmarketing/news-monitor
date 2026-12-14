"""Compare coverage of the same subjects in two calendar months."""

import re
from collections import defaultdict
from datetime import date

import archiver
from weekly_briefing import FOLLOW_UP, article_evidence, funding_details, topic_for


def weekly_totals(days):
    """Keep the first and last partial weeks inside the reporting month."""
    weeks = {}
    for day in days:
        current = date.fromisoformat(day["date"])
        week = weeks.setdefault(current.isocalendar()[:2], {"first": current.day, "risk": "LOW"})
        for key in ("total", "analyzed", "own", "own_negative", "market", "regulation"):
            week[key] = week.get(key, 0) + day[key]
        if archiver.RISK_ORDER.get(day["risk"], 0) > archiver.RISK_ORDER[week["risk"]]:
            week["risk"] = day["risk"]
        first = week["first"]
        week["label"] = f"{first}~{current.day}" if first != current.day else str(first)
    return list(weeks.values())


def _subjects(articles):
    groups = defaultdict(list)
    for article in articles:
        title = article["title"]
        topic = topic_for(title)
        if re.search(r"국정감사|(?<!한)국감(?!정)", title):
            groups["국정감사"].append(article)
        if not topic:
            if re.search(r"후원|나눔|취약계층.*지원|겨울나기.*지원", title):
                topic = "사회공헌"
            elif re.search(r"분기\s*(?:순익|매출)", title):
                topic = "영업 실적"
        if topic:
            groups[topic].append(article)
    return dict(sorted(groups.items(), key=lambda pair: (len(pair[1]), pair[1][-1]["day"]), reverse=True))


def _change(label, before, now):
    if before == now:
        return f"{label} 관련 기사는 전월과 같은 {now}건입니다."
    direction = "늘었습니다" if now > before else "줄었습니다"
    return f"{label} 관련 기사는 {before}건에서 {now}건으로 {direction}."


def _follow_up(topic, rows):
    if topic == "국정감사":
        return "국정감사에서 나온 요구에 대해 당사나 금융당국이 이행 일정과 결과를 발표했는지 확인합니다."
    if topic == "제재":
        if any(re.search(r"GA\s*과징금\s*개정안", row["title"]) for row in rows):
            return "GA 과징금 개정안의 의결 여부와 시행일을 금융위 발표에서 확인하고, 당사 적용 여부를 따로 점검합니다."
        return "금융당국의 처분 공시에서 당사에 확정된 조치와 아직 논의 중인 제도 변경을 구분해 확인합니다."
    if topic == "사회공헌" and any("겨울나기" in r["title"] and "지원" in r["title"] for r in rows):
        return "겨울나기 지원 후속 보도에서는 지원 예정 가구 수와 실제 전달 실적을 구분해 확인합니다."
    row = rows[-1]
    return FOLLOW_UP.get(topic) or f"{row['source']}의 {row['day'][5:]} 보도 이후 당사 설명이나 추가 공시가 나왔는지 확인합니다."


def _examples(groups, fallback):
    chosen = []
    for items in groups.values():
        if items[-1] not in chosen:
            chosen.append(items[-1])
        if len(chosen) == 3:
            break
    for row in reversed(fallback):
        if len(chosen) == 3:
            break
        if row not in chosen:
            chosen.append(row)
    return chosen


def _risk_examples(topic, rows, highlights):
    if topic == "공모자금":
        highlights.extend(funding_details(rows))
    if topic != "제재":
        return rows[-3:]
    # Distinguish reporting on a sanction from reporting on a proposed rule.
    warning = next((r for r in rows if "기관경고" in r["title"] and "인카금융" in r["title"]), None)
    proposal = next((r for r in rows if "인카금융" in r["title"] and "영업정지" in r["title"]
                     and re.search(r"과징금\s*개정안", r["title"])), None)
    if warning and proposal and warning["day"] < proposal["day"]:
        first, later = (date.fromisoformat(r["day"]) for r in (warning, proposal))
        highlights.append(f"{first.month}월 {first.day}일에는 기관경고가, {later.day}일에는 "
                          "과징금 개정안과 영업정지 가능성이 보도됐습니다.")
        return [warning, proposal] + [r for r in rows[-1:] if r != proposal]
    return rows[-3:]


def build(source, current, previous, *, stories=()):
    _, own, negative = current
    risks, other, policy = article_evidence(source, stories=stories)
    subjects, main = _subjects(risks), _subjects(other)
    old_subjects = old_main = None
    if previous:
        prior = archiver.collect_top_articles(previous, limit=sum(len(row.get("articles", [])) for row in previous))
        old_risks, old_other, _ = article_evidence(prior)
        old_negative = sum(row["metrics"].get("own_negative", 0) for row in previous)
        old_own = sum(row["metrics"].get("by_category", {}).get("own", 0) for row in previous)
        # Counts-only slots can still establish zero negatives, but not the topics of missing headlines.
        if len(old_risks) == old_negative and len(risks) == negative:
            old_subjects = _subjects(old_risks)
            if len(old_other) == old_own - old_negative and len(other) == own - negative:
                old_main = _subjects(old_other)
    highlights, checks, groups = [], [], []
    lead_topic = next(iter(subjects), None)
    if lead_topic:
        rows = subjects[lead_topic]
        if old_subjects is not None:
            highlights.append("당사 부정 보도 중 " + _change(lead_topic, len(old_subjects.get(lead_topic, [])), len(rows)))
        else:
            highlights.append(f"제목을 확인한 당사 부정 보도 {len(risks)}건 중 {len(rows)}건은 {lead_topic} 관련 기사였습니다.")
        checks.append(_follow_up(lead_topic, rows))
        groups.append({"title": f"당월 부정 · {lead_topic}", "articles": _risk_examples(lead_topic, rows, highlights)})
    elif risks:
        lead = risks[-1]
        highlights.append(f"당사 부정 보도: {lead['source']} 「{lead['title']}」")
        checks.append(_follow_up("", risks))
        groups.append({"title": "당월 부정 보도", "articles": risks[-3:]})
    if old_subjects:
        previous_top = next(iter(old_subjects))
        if previous_top != lead_topic:
            before = len(old_subjects[previous_top])
            if previous_top not in subjects:
                highlights.append(f"전월에 {before}건이었던 {previous_top} 관련 부정 보도는 이달에는 없었습니다.")
            else:
                highlights.append("당사 부정 보도 중 " + _change(previous_top, before, len(subjects[previous_top])))
        comparison = {name: old_subjects[name] for name in (previous_top, lead_topic)
                      if name in old_subjects}
        groups.append({"title": "전월 부정 보도", "articles": _examples(comparison, old_subjects[previous_top])})
        if not checks:
            checks.append(_follow_up(previous_top, old_subjects[previous_top]))
    if negative > len(risks):
        highlights.append(f"당사 부정 {negative}건 중 원문 링크를 확인한 기사는 {len(risks)}건입니다.")
        checks.insert(0, "원문이 빠진 당사 부정 보도의 발행 기록과 기사 링크를 먼저 대조합니다.")
    if main:
        topic = next(iter(main))
        if old_main is not None:
            highlights.append("그 밖의 당사 보도 중 " + _change(topic, len(old_main.get(topic, [])), len(main[topic])))
        else:
            counts = ", ".join(f"{name} {len(items)}건" for name, items in list(main.items())[:3])
            highlights.append(f"그 밖에 당사 기사 제목에서 {counts}이 확인됐습니다.")
        checks.append(_follow_up(topic, main[topic]))
    elif other:
        lead = other[-1]
        highlights.append(f"당사 주요 보도: {lead['source']} 「{lead['title']}」")
        checks.append(_follow_up("", other))
    if other:
        groups.append({"title": "당월 주요 보도", "articles": _examples(main, other)})
    if len(groups) < 3 and policy:
        groups.append({"title": "정책·감독", "articles": policy[:3]})
        if not checks:
            highlights.append(f"정책 보도: {policy[0]['source']} 「{policy[0]['title']}」")
            checks.append("해당 정책의 적용 대상에 법인보험대리점이 포함되는지 당국 발표와 대조합니다.")
    if not highlights:
        highlights.append("당사 관련 기사 원문을 확인할 수 없습니다." if own else "집계 기간 당사 관련 보도는 없었습니다.")
    return {"highlights": highlights, "checks": list(dict.fromkeys(checks))[:2], "groups": groups}
