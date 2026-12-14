"""A dated INCAR NEWS front page shared by the period report and Telegram."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

import archiver

ROOT = Path(__file__).parent
ARCHIVES = ROOT / "period_reports"
CARDS = ROOT / "logs" / "period-cards"
LABELS = {"weekly": "주간", "monthly": "월간"}
SLOTS = ("08", "13", "18")
ONE_DAY = timedelta(days=1)


def previous_period(kind: str, start: date) -> tuple[date, date]:
    end = start - ONE_DAY
    return (end - timedelta(days=6) if kind == "weekly" else end.replace(day=1)), end


def edition_key(kind: str, start: date, end: date, *, preview: bool = False) -> str:
    if preview:
        return f"{start}-to-{end}"
    if kind == "weekly" and start.weekday() == 0 and end == start + timedelta(days=6):
        return start.isoformat()
    if kind == "monthly" and start.day == 1 and (end + ONE_DAY).day == 1 and start.month == end.month and start.year == end.year:
        return start.strftime("%Y-%m")
    raise ValueError("Expected a complete Monday-Sunday week or calendar month")


def expected_slots(start: date, end: date) -> set[tuple[str, str]]:
    return {((start + timedelta(days=n)).isoformat(), slot)
            for n in range((end - start).days + 1) for slot in SLOTS}


def load_windows(start: date, end: date, *, preview: bool = False) -> list[dict]:
    rows = archiver.load_between(start, end)
    missing = expected_slots(start, end) - {archiver.archive_key(row) for row in rows}
    if not missing or preview:
        return rows

    # Recover the original per-slot counts, never a recount of subsequently edited articles.
    import supabase_store
    try:
        runs = supabase_store.load_report_run_archives(limit=200)
    except Exception as exc:
        print(f"Period archive supplement unavailable: {type(exc).__name__}")
        return rows
    for run in runs:
        day, slot = str(run.get("report_date")), str(run.get("report_slot")).zfill(2)
        metrics = run.get("metrics") or {}
        if (day, slot) not in missing or not {"total_after_cluster", "by_category", "own_negative"} <= metrics.keys():
            continue
        rows.append({"date": day, "window": {"slot": slot}, "metrics": metrics,
                     "articles": [], "counts_only": True})
        missing.remove((day, slot))
    return sorted(rows, key=archiver.archive_sort_key)


def counts(aggregate: dict) -> tuple[int, int, int]:
    return (aggregate["total_after_cluster"], aggregate["by_category"]["own"],
            sum(row["value"] for row in aggregate["daily_own_negative"]))


def representative_stories(rows: list[dict]) -> list[dict]:
    import ai_briefing
    import publish_report
    import supabase_store
    from article_aliases import collapse_portal_article_aliases

    # Don't let the detailed report's score cutoff drop low-scoring company mentions.
    articles = archiver.collect_top_articles(rows, limit=sum(len(r.get("articles", [])) for r in rows))
    if not articles:
        return []
    try:
        reviewed = supabase_store.load_article_consistency_overrides()
    except Exception as exc:
        print(f"Period article overrides unavailable: {type(exc).__name__}")
        reviewed = []
    if reviewed:
        articles = publish_report.apply_canonical_articles(articles, publish_report.canonical_article_index(reviewed))
    candidates = [a for i, a in enumerate(articles) if i < 100 or ai_briefing.edition_own(a)]
    ranked, _ = ai_briefing.edition_stories(collapse_portal_article_aliases(candidates), {}, limit=len(candidates))
    stories, seen = [], set()
    for article in ranked:
        story = ai_briefing.edition_story_view(article)
        title = re.sub(r"\s+", "", story["title"])
        if story["own"]:
            # Different publishers can report one event using substantially different headlines.
            for topic in (r"브랜드평판|GA평판", r"공모자금|볼링채널", r"기관경고|허위계약|부당승환|과태료",
                          r"영업정지|과징금|GA제재", r"누적매출|분기실적", r"자사주소각"):
                if re.search(topic, title):
                    title = topic
                    break
        if title in seen:
            continue
        seen.add(title)
        stories.append(story)
        if len(stories) == 3:
            break
    return stories


def make_cover(kind: str, start: date, end: date, rows: list[dict], aggregate: dict, *, preview: bool = False) -> dict:
    key = edition_key(kind, start, end, preview=preview)
    comparison = "전주" if kind == "weekly" else "전월"
    current = counts(aggregate)
    prior = None
    expected = expected_slots(start, end)
    complete = {archiver.archive_key(row) for row in rows} == expected
    if not preview and complete:
        a, b = previous_period(kind, start)
        previous = load_windows(a, b)
        if {archiver.archive_key(row) for row in previous} == expected_slots(a, b):
            prior = counts(archiver.aggregate_metrics(previous))

    stats = []
    for i, name in enumerate(("분석", "당사 언급", "당사 부정")):
        change = ""
        if prior is not None:
            diff = current[i] - prior[i]
            change = f"{comparison} {diff:+,}건" if diff else f"{comparison} 동일"
        stats.append({"name": name, "value": current[i], "change": change})
        if kind == "weekly":
            stats[-1]["previous"] = prior[i] if prior else None

    total, own, negative = current
    negative_days = sum(day["own_negative"] > 0 for day in aggregate["daily_volume"])
    summary = f"분석 기사 {total:,}건 중 당사 언급은 {own:,}건입니다. "
    if kind == "weekly":
        from weekly_briefing import comparison

        summary = comparison(own, negative, prior)
    elif prior and prior[2] != negative:
        direction = "늘었습니다" if negative > prior[2] else "줄었습니다"
        summary += f"당사 직접 부정은 {comparison} {prior[2]:,}건에서 {negative:,}건으로 {direction}."
    elif negative:
        summary += f"당사 직접 부정 보도는 {negative_days}일에 걸쳐 {negative:,}건 확인됐습니다."
    else:
        summary += "당사 직접 부정 보도는 없었습니다."
    notes = []
    if preview:
        notes.append("집계 중")
    elif not complete:
        notes.append(f"발행 기록 {len(rows)}/{len(expected)}회차 기준")
    elif prior is None:
        notes.append(f"{comparison} 비교 자료 불충분")
    recovered = sum(bool(row.get("counts_only")) for row in rows)
    if recovered:
        notes.append(f"일일 발행 기록 기준 · {recovered}회차는 집계만 반영")
    return {"id": f"{kind}-{key}", "label": LABELS[kind], "start": str(start), "end": str(end),
            "summary": summary, "stats": stats, "note": " · ".join(notes),
            "stories": representative_stories(rows)}


def add_cover(document: str, cover: dict) -> str:
    from ai_briefing import edition_brand_mark

    anchor = '<main class="sheet">'
    if anchor not in document or "<!-- period-edition:" in document:
        raise ValueError("Expected an unmodified period report")
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=True)
    front = env.get_template("period_cover.html").render(cover=cover, mark=edition_brand_mark())
    payload = json.dumps(cover, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    document = document.replace(anchor, front + "\n" + anchor, 1)
    document = re.sub(r"[ \t]+$", "", document.replace("\r\n", "\n"), flags=re.MULTILINE)
    stamp = hashlib.sha256((payload + document).encode()).hexdigest()
    meta = f'<!-- period-edition:{stamp} -->\n<script type="application/json" id="period-edition">{payload}</script>'
    return document.replace("</head>", meta + "\n</head>", 1)


def read_cover(document: str, edition: str) -> tuple[dict, str]:
    document = document.replace("\r\n", "\n")
    match = re.search(r'<!-- period-edition:([a-f0-9]{64}) -->\n<script type="application/json" id="period-edition">(.*?)</script>\n', document)
    if not match:
        raise ValueError("Missing period edition marker")
    cover = json.loads(match[2])
    stamped = match[2] + document.replace(match[0], "", 1)
    if cover.get("id") != edition or hashlib.sha256(stamped.encode()).hexdigest() != match[1]:
        raise ValueError("Period report does not match requested edition")
    return cover, match[1]


def save_edition(path: Path, document: str, cover: dict) -> str:
    html = add_cover(document, cover)
    read_cover(html, path.stem)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w" if "-to-" in path.stem else "x", encoding="utf-8", newline="\n") as output:
        output.write(html)
    return html


def caption(cover: dict, *, include_stories: bool) -> str:
    lines = [f"{cover['label']} 언론 동향 | {cover['start']} ~ {cover['end']}", cover["summary"]]
    changes = [f"{s['name']} {s['change']}" for s in cover["stats"] if s["change"]]
    if cover.get("next_check"):
        lines.append(f"차주 확인 사항: {cover['next_check']}")
    elif changes:
        lines.append(" · ".join(changes))
    if cover["note"]:
        lines.append(cover["note"])
    if include_stories:
        lines.extend(f"{i}. [{s['source'][:30]}] {s['title'][:160]}" for i, s in enumerate(cover["stories"], 1))
    return "\n".join(lines)
