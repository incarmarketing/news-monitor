"""Operator alert from GitHub when the watch job fails and Supabase itself cannot be reached.

The Supabase health check (trigger-news-collection, action "health") is the main operator alert.
It cannot run when Supabase is down, so the negative-watch job calls this on failure:
- Supabase answers  -> do nothing; the health check will report the failure if it persists.
- Supabase silent   -> send one Telegram message to the operator chat, at most once an hour
  (only runs that fail in the first ten minutes of an hour send).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))
ACTIONS_URL = "https://github.com/incarmarketing/news-monitor/actions"


def supabase_reachable() -> bool:
    url = os.getenv("SUPABASE_URL", "").rstrip("/")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not key:
        return False
    try:
        response = requests.get(
            f"{url}/rest/v1/negative_watch_runs?select=scanned_at&limit=1",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            timeout=10,
        )
    except requests.RequestException:
        return False
    return response.ok


def send(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_OPS_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("operator Telegram chat is not configured")
    try:
        response = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=10,
        )
        accepted = response.ok and response.json().get("ok") is True
    except (requests.RequestException, ValueError):
        # Never print the exception: its URL carries the bot token.
        raise RuntimeError("Telegram request failed") from None
    if not accepted:
        raise RuntimeError(f"Telegram refused the message (HTTP {response.status_code})")


def github_fallback(now: datetime | None = None) -> str:
    now = (now or datetime.now(KST)).astimezone(KST)
    if now.minute >= 10:
        return "hourly_throttle"
    if supabase_reachable():
        return "supabase_reachable"
    run_url = os.getenv("RUN_URL", "") or ACTIONS_URL
    send(
        f"🚨 [뉴스모니터 시스템 경보] {now:%m-%d %H:%M}\n"
        "- 부정기사 감시 실패 + Supabase 응답 없음 (매시 1회 알림)\n\n"
        f"{run_url}"
    )
    return "sent"


if __name__ == "__main__":
    if sys.argv[1:] != ["github-fallback"]:
        raise SystemExit("usage: python ops_alert.py github-fallback")
    try:
        print(f"ops_alert: {github_fallback()}")
    except RuntimeError as error:
        print(f"::warning::ops_alert not sent: {error}")
