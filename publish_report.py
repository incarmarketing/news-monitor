"""Prepare the latest HTML briefing for static hosting."""

from __future__ import annotations

import os
import shutil
import re
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import requests

import archiver
import analyzer
import ai_briefing
import classification_normalizer
import dashboard_builder
import period_report
import report_window
import stock_collector
import supabase_store
from article_quality import is_non_article_result
from article_aliases import article_link_aliases, collapse_portal_article_aliases

BASE_DIR = Path(__file__).parent
LOG_DIR = BASE_DIR / "logs"
PUBLIC_DIR = BASE_DIR / "public"
REPORTS_DIR = PUBLIC_DIR / "reports"
PERIOD_DIR = BASE_DIR / "period_reports"
ASSETS_DIR = BASE_DIR / "assets"


def latest_report() -> Path:
    files = sorted(LOG_DIR.glob("briefing_*.html"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise FileNotFoundError("No briefing_*.html file found in logs.")
    return files[0]


def canonical_article_index(rows: list[dict]) -> dict[str, dict]:
    index = {}
    for row in rows:
        for identity in [row.get("article_hash"), row.get("link"),
                         *(value for alias in article_link_aliases(row) for value in (alias["articleHash"], alias["link"]))]:
            if identity:
                index[str(identity)] = row
    return index


def apply_canonical_articles(articles: list[dict], index: dict[str, dict]) -> list[dict]:
    result, seen = [], set()
    for article in articles:
        canonical = index.get(str(article.get("article_hash") or "")) or index.get(str(article.get("link") or ""))
        if canonical:
            key = canonical["article_hash"]
            if key in seen:
                continue
            seen.add(key)
            article = {**article, **canonical, "_category": canonical["category"], "_tone": canonical["tone"]}
            # Cached contexts belong to the archived capture, not the reviewed DB row.
            article.pop("_ai_context", None)
            article.pop("ai_context", None)
            if isinstance(article.get("raw"), dict):
                article["raw"] = {key:value for key,value in article["raw"].items() if key not in {"_ai_context", "ai_context"}}
            article["_classification_from_canonical_db"] = True
            article["_ai_context"] = analyzer.normalized_ai_context(article, {
                "category": canonical["category"], "tone": canonical["tone"],
                "own_mentioned": canonical.get("own_mentioned"), "negative_target": canonical.get("negative_target"),
                "evidence": canonical.get("classification_evidence", ""), "reason": canonical.get("classification_reason", ""),
                "provider": canonical.get("classification_provider", ""),
            })
        result.append(article)
    return result


def render_archive_report(payload: dict, canonical_index: dict | None = None) -> tuple[str, str | None, str]:
    timestamp = parse_archive_timestamp(payload.get("timestamp"))
    report_name = f"briefing_{timestamp.strftime('%Y%m%d_%H%M')}.html"
    stable_name = stable_daily_report_name(payload)
    report_md = payload.get("briefing", "")
    articles = classification_normalizer.normalize_articles(collapse_portal_article_aliases([
        article for article in payload.get("articles", [])
        if not is_non_article_result(article)
    ]))
    if canonical_index:
        articles = apply_canonical_articles(articles, canonical_index)
    metrics = classification_normalizer.recompute_metrics(payload.get("metrics", {}), articles)
    previous_day = archiver.load_day(timestamp.date() - timedelta(days=1))
    html_body = ai_briefing.build_html_report(
        report_md,
        articles,
        metrics,
        previous_day,
        window_override=({**payload["window"], "edition_date": payload.get("date")} if payload.get("window") else None),
        generated_at=timestamp,
    )
    if stable_name:
        html_body = html_body.replace("</head>", report_window.edition_marker(payload) + "\n</head>", 1)
    return report_name, stable_name, html_body


def parse_archive_timestamp(value: object) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.now()


def latest_archive_report(canonical_index: dict | None = None) -> tuple[str, str | None, str] | None:
    archives = archiver.load_all_archives()
    if not archives:
        return None

    return render_archive_report(archives[-1], canonical_index)


def stable_daily_report_name(payload: dict) -> str | None:
    date_value = str(payload.get("date") or "").strip()
    slot = str(payload.get("window", {}).get("slot") or "").strip().zfill(2)
    if not date_value or slot not in {"08", "13", "18"}:
        return None
    return f"daily/{date_value}-{slot}.html"


def prepare_history() -> int:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        try:
            index = canonical_article_index(supabase_store.load_article_consistency_overrides())
            break
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
            status = getattr(exc.response, "status_code", None)
            if attempt == 2 or (status and status not in (408, 429) and status < 500):
                raise
            print(f"Retrying prebuild lookup ({status or type(exc).__name__}).")
            time.sleep(2 ** attempt)
    publish_all_daily_slots(index)
    return len(list((REPORTS_DIR / "daily").glob("*.html")))


def history_ready() -> bool:
    expected = os.getenv("PREPARED_HISTORY", "")
    return (expected.isdecimal() and int(expected) > 0
            and len(list((REPORTS_DIR / "daily").glob("*.html"))) == int(expected))


def copy_public_report(source: Path, target: Path) -> None:
    # Stored monthly editions may predate the mobile toolbar. Keep their source archive intact.
    html = source.read_bytes()
    if b"window.print()" in html and b'id="mobile-report-actions"' not in html and b"</head>" in html:
        style = (BASE_DIR / "templates" / "mobile-report-actions.html").read_bytes()
        target.write_bytes(html.replace(b"</head>", style + b"\n</head>", 1))
    else:
        shutil.copy2(source, target)


def _build_dashboard() -> None:
    started = time.monotonic()
    dashboard_builder.publish_dashboard()
    print(f"Dashboard prepared in {time.monotonic() - started:.1f}s.", flush=True)


def publish() -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    if os.getenv("DAILY_DELIVERY_SLOT") in report_window.DAILY_SLOTS:
        # The dashboard and the reports share the finished archive, not the output files.
        # Separate processes keep the dashboard's publisher aliases out of the report renderer.
        publish_assets()
        with ProcessPoolExecutor(max_workers=1) as pool:
            dashboard = pool.submit(_build_dashboard)
            index = _publish_reports()
            dashboard.result()
        return index

    index = _publish_reports()
    publish_assets()
    repair_daily_notification_history()
    _build_dashboard()
    return index


def _publish_reports() -> Path:
    index_target = PUBLIC_DIR / "index.html"
    try:
        canonical_index = canonical_article_index(supabase_store.load_article_consistency_overrides())
    except Exception as exc:
        print(f"Reviewed article overrides unavailable; using original archive data: {type(exc).__name__}")
        canonical_index = {}
    archive = latest_archive_report(canonical_index)
    try:
        source = latest_report()
    except FileNotFoundError:
        source = None

    if archive:
        if not history_ready():
            publish_all_daily_slots(canonical_index)
        report_name, stable_name, html_body = archive
        archive_target = REPORTS_DIR / report_name
        archive_target.write_text(html_body, encoding="utf-8")
        if stable_name:
            stable_target = REPORTS_DIR / stable_name
            stable_target.parent.mkdir(parents=True, exist_ok=True)
            stable_target.write_text(html_body, encoding="utf-8")
        index_target.write_text(html_body, encoding="utf-8")
        print(f"Published latest archived report: {report_name}")
        print(f"Static index: {index_target}")
        print(f"Static archive: {archive_target}")
        if stable_name:
            print(f"Static daily slot: {stable_target}")
    elif source:
        archive_target = REPORTS_DIR / source.name
        copy_public_report(source, archive_target)
        copy_public_report(source, index_target)
        publish_supabase_daily_slots(set(), canonical_index)
        print(f"Published latest report: {source.name}")
        print(f"Static index: {index_target}")
        print(f"Static archive: {archive_target}")
    else:
        index_target.write_text(
            """<!DOCTYPE html>
<html lang="ko">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>언론 동향 보고서</title></head>
<body style="font-family:Malgun Gothic,Arial,sans-serif; padding:32px;">
<h1>언론 동향 보고서</h1>
<p>현재 배포된 일일 보고서가 없습니다. 주간/월간 보고서는 아래 링크에서 확인하세요.</p>
<ul><li><a href="./weekly.html">주간 보고서</a></li><li><a href="./monthly.html">월간 보고서</a></li></ul>
</body></html>
""",
            encoding="utf-8",
        )
        publish_supabase_daily_slots(set(), canonical_index)
        print("No daily briefing found. Published fallback index.")

    refresh_period_reports()
    publish_period_report("weekly")
    publish_period_report("monthly")
    publish_monthly_archives()
    publish_stock_market_data()
    return index_target


def refresh_period_reports() -> None:
    for period in ("weekly", "monthly"):
        if period == "weekly" and os.getenv("SCHEDULED_PERIOD") == "true" and any(LOG_DIR.glob("weekly_report_*.html")):
            # Keep the closed week generated for Monday, not Monday's partial week.
            continue
        try:
            generated = period_report.run(period)
            if generated:
                print(f"Regenerated {period} report from current template: {generated.name}")
        except Exception as exc:
            print(f"{period} report regeneration skipped: {exc}")


def publish_stock_market_data() -> None:
    try:
        stock_collector.publish_stock_market_data()
    except Exception as exc:
        print(f"Stock market data publish skipped: {exc}")


def publish_all_daily_slots(canonical_index: dict | None = None) -> None:
    published: set[str] = set()
    for payload in archiver.load_all_archives():
        report_name, stable_name, html_body = render_archive_report(payload, canonical_index)
        archive_target = REPORTS_DIR / report_name
        archive_target.write_text(html_body, encoding="utf-8")
        if stable_name:
            stable_target = REPORTS_DIR / stable_name
            stable_target.parent.mkdir(parents=True, exist_ok=True)
            stable_target.write_text(html_body, encoding="utf-8")
            published.add(stable_name)
            print(f"Static daily slot: {stable_target}")
    publish_supabase_daily_slots(published, canonical_index)


def publish_supabase_daily_slots(published: set[str], canonical_index: dict | None = None) -> None:
    for payload in load_supabase_daily_archives(published):
        stable_name = stable_daily_report_name(payload)
        if not stable_name or stable_name in published:
            continue
        report_name, stable_name, html_body = render_archive_report(payload, canonical_index)
        archive_target = REPORTS_DIR / report_name
        stable_target = REPORTS_DIR / stable_name
        archive_target.write_text(html_body, encoding="utf-8")
        stable_target.parent.mkdir(parents=True, exist_ok=True)
        stable_target.write_text(html_body, encoding="utf-8")
        published.add(stable_name)
        print(f"Static daily slot from Supabase: {stable_target}")


def load_supabase_daily_archives(published: set[str] | None = None) -> list[dict]:
    try:
        runs = supabase_store.load_report_run_archives()
    except Exception as exc:
        print(f"Supabase report archive source skipped: {exc}")
        return []
    payloads = []
    for run in runs:
        # Don't query and normalize thousands of rows for slots already rendered from Git.
        slot = str(run.get("report_slot") or "").zfill(2)
        if published and f"daily/{run.get('report_date')}-{slot}.html" in published:
            continue
        payload = supabase_run_to_archive(run)
        if payload:
            payloads.append(payload)
    return payloads


def supabase_run_to_archive(run: dict) -> dict | None:
    date_value = str(run.get("report_date") or "")[:10]
    slot = str(run.get("report_slot") or "").zfill(2)
    if not date_value or slot not in {"08", "13", "18"}:
        return None
    try:
        rows = supabase_store.load_articles_for_report_slot(date_value, slot)
    except Exception as exc:
        print(f"Supabase report article source skipped for {date_value}-{slot}: {exc}")
        rows = []
    articles = [
        supabase_article_to_archive_article(row, index)
        for index, row in enumerate(classification_normalizer.normalize_articles(rows), 1)
    ]
    metrics = run.get("metrics") if isinstance(run.get("metrics"), dict) else {}
    metrics = ensure_report_metrics(metrics, articles, run)
    briefing = str(run.get("briefing") or "").strip()
    if not briefing:
        briefing = ai_briefing.fallback_report(articles, metrics)
    return {
        "date": date_value,
        "timestamp": run.get("timestamp") or run.get("window_end") or f"{date_value}T{slot}:00:00",
        "window": {
            "slot": slot,
            "label": run.get("window_label") or "",
            "short_label": run.get("window_label") or "",
            "start": run.get("window_start"),
            "end": run.get("window_end"),
        },
        "metrics": metrics,
        "briefing": briefing,
        "articles": articles,
    }


def supabase_article_to_archive_article(row: dict, index: int) -> dict:
    return {
        "title": row.get("title", ""),
        "link": row.get("link", ""),
        "source": row.get("source", ""),
        "keyword": row.get("keyword", ""),
        "description": row.get("summary", ""),
        "_summary": row.get("summary", ""),
        "pub_date": row.get("pub_date_raw") or row.get("pub_date") or "",
        **({"_late_publication": row["_late_publication"]} if row.get("_late_publication") else {}),
        "_report_id": index,
        "_score": row.get("score", 0),
        "_category": row.get("category", "other"),
        "_tone": row.get("tone", "neutral"),
        "_cluster_size": row.get("cluster_size", 1),
    }


def ensure_report_metrics(metrics: dict, articles: list[dict], run: dict) -> dict:
    normalized = classification_normalizer.recompute_metrics(metrics, articles)
    normalized.setdefault("risk_level", run.get("risk_level") or "LOW")
    return normalized


def publish_assets() -> None:
    if not ASSETS_DIR.exists():
        return
    target = PUBLIC_DIR / "assets"
    target.mkdir(parents=True, exist_ok=True)
    for source in ASSETS_DIR.iterdir():
        if source.is_file():
            shutil.copy2(source, target / source.name)


def publish_period_report(period: str) -> None:
    files = sorted(LOG_DIR.glob(f"{period}_report_*.html"), key=lambda p: p.stat().st_mtime, reverse=True)
    if files:
        source = files[0]
        PERIOD_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, PERIOD_DIR / f"{period}.html")
    else:
        source = PERIOD_DIR / f"{period}.html"

    if not source.exists():
        return

    archive_dir = PUBLIC_DIR / period
    legacy_dir = PUBLIC_DIR / "period_reports"
    archive_dir.mkdir(parents=True, exist_ok=True)
    legacy_dir.mkdir(parents=True, exist_ok=True)
    copy_public_report(source, PUBLIC_DIR / f"{period}.html")
    copy_public_report(source, legacy_dir / f"{period}.html")
    copy_public_report(source, archive_dir / source.name)
    print(f"Published {period} report: {source.name}")


def publish_monthly_archives() -> None:
    monthly_dir = PUBLIC_DIR / "monthly"
    legacy_dir = PUBLIC_DIR / "period_reports"
    monthly_dir.mkdir(parents=True, exist_ok=True)
    legacy_dir.mkdir(parents=True, exist_ok=True)
    latest_by_month: dict[str, Path] = {}
    for source in PERIOD_DIR.glob("monthly-????-??.html"):
        month_key = source.stem.removeprefix("monthly-")
        copy_public_report(source, monthly_dir / f"{month_key}.html")
        copy_public_report(source, legacy_dir / source.name)
    for source in sorted(LOG_DIR.glob("monthly_????_??_report_*.html"), key=lambda p: p.stat().st_mtime):
        match = re.match(r"monthly_(20\d{2})_(\d{2})_report_", source.name)
        if not match:
            continue
        month_key = f"{match.group(1)}-{match.group(2)}"
        latest_by_month[month_key] = source
    for month_key, source in latest_by_month.items():
        copy_public_report(source, monthly_dir / f"{month_key}.html")
        PERIOD_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, PERIOD_DIR / f"monthly-{month_key}.html")
        copy_public_report(source, legacy_dir / f"monthly-{month_key}.html")
        print(f"Published monthly archive {month_key}: {source.name}")


def repair_daily_notification_history() -> None:
    try:
        fixed = supabase_store.repair_daily_notification_links()
    except Exception as exc:
        print(f"Daily notification link repair skipped: {exc}")
        return
    if fixed:
        print(f"Repaired daily notification links: {fixed}")


if __name__ == "__main__":
    publish()
