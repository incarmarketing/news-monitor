"""
1회 실행 스크립트
- 수집 → AI 브리핑 → HTML 저장 (이메일은 .env에 설정 있을 때만)
- scheduler.py와 달리 무한루프 없이 종료
"""

import os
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
    articles = collect_news(press_cache=press_cache) if press_cache is not None else collect_news()
    run_briefing(articles)


def main():
    day = os.getenv("PREPARE_FOR", "").strip()
    if not day:
        return finalize()

    now = datetime.now(report_window.KST)
    cutoff = schedule_guard.preparation_cutoff(day, os.getenv("REPORT_SLOT", ""), now)
    if not cutoff:
        raise ValueError("Invalid or stale scheduled edition")
    if now >= cutoff:
        return finalize({})

    from publish_report import prepare_history

    # No report creation, DB writes, email or publication before the actual cutoff.
    with ThreadPoolExecutor(max_workers=1) as pool:
        history = pool.submit(prepare_history)
        cache = prepare_press_cache(report_window.current_window(now))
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
    main()
