"""
1회 실행 스크립트
- 수집 → AI 브리핑 → HTML 저장 (이메일은 .env에 설정 있을 때만)
- scheduler.py와 달리 무한루프 없이 종료
"""

import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
if sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

import report_window
import schedule_guard
from news_collector import collect_news, prepare_press_cache
from ai_briefing import run_briefing
from report_recovery import restore_generated_daily_report


def finalize(press_cache=None):
    if restore_generated_daily_report():
        return
    started = time.monotonic()
    print("Final collection started.", flush=True)
    articles = collect_news(press_cache=press_cache) if press_cache is not None else collect_news()
    print(f"Final collection completed in {time.monotonic() - started:.1f}s.", flush=True)
    run_briefing(articles)


def prebuild(cutoff):
    from publish_report import prepare_history

    try:
        return prepare_history()
    finally:
        # Isolate publisher aliases and put a hard deadline on the optional dashboard work.
        if os.getenv("RUNNER_TEMP") and os.getenv("GITHUB_RUN_ID"):
            budget = (cutoff - datetime.now(report_window.KST)).total_seconds() - 30
            if budget >= 120:
                try:
                    subprocess.run(
                        [sys.executable, "-c", "import dashboard_builder; dashboard_builder.prepare_dashboard_history()"],
                        check=True, timeout=budget,
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    print(f"Optional dashboard prebuild skipped ({type(exc).__name__}).")


def main():
    day = os.getenv("PREPARE_FOR", "").strip()
    slot = os.getenv("REPORT_SLOT", "")
    backfill = os.getenv("REPORT_BACKFILL_ONLY", "").lower() in {"1", "true", "yes", "y"}
    if not day and (slot not in report_window.DAILY_SLOTS or backfill):
        return finalize()

    now = datetime.now(report_window.KST)
    if not day:
        # A primary cron dispatch can also arrive early without a watchdog date.
        if now.hour >= int(slot):
            return finalize({})
        day = now.date().isoformat()
    cutoff = schedule_guard.preparation_cutoff(day, slot, now)
    if not cutoff:
        raise ValueError("Invalid or stale scheduled edition")
    if now >= cutoff:
        return finalize({})

    # No report creation, DB writes, email or publication before the actual cutoff.
    with ThreadPoolExecutor(max_workers=2) as pool:
        history = pool.submit(prebuild, cutoff)
        press = pool.submit(prepare_press_cache, report_window.current_window(now))
        try:
            cache = press.result(timeout=max(0, (cutoff - now).total_seconds() - 5))
        except Exception as exc:
            print(f"Press cache unavailable ({type(exc).__name__}); reloading at cutoff.")
            cache = {}
        print(f"Prepared {len(cache)} previous-window articles; waiting for {cutoff.isoformat()}.")
        while (remaining := (cutoff - datetime.now(report_window.KST)).total_seconds()) > 0:
            time.sleep(remaining)
        finalize(cache)
        try:
            count = history.result()
        except Exception as exc:
            print(f"Archive prebuild failed ({type(exc).__name__}); rebuilding during publication.")
        else:
            schedule_guard.github_output("prepared_history", str(count))


if __name__ == "__main__":
    if os.getenv("REPORT_SLOT") in report_window.DAILY_SLOTS:
        # feedparser's URL reader otherwise has no socket timeout.
        socket.setdefaulttimeout(10)
    main()
