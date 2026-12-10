"""Optional, outbound-only delivery for the negative article watcher."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests

import supabase_store as store


def article_link(article: dict) -> str:
    for field in ("_original_url", "link"):
        url = str(article.get(field) or "").strip()
        try:
            parts = urlsplit(url)
            if (parts.scheme in {"http", "https"} and parts.hostname and not parts.username
                    and not parts.password and not re.search(r"[\s\\]", url) and len(url) <= 2048):
                return url
        except ValueError:
            continue
    return ""


def alert_text(article: dict, scanned_at: str) -> str:
    title = " ".join(str(article.get("title") or "").split())[:650]
    source = " ".join(str(article.get("source") or "").split())[:60]
    if source.lower() in {"google", "naver", "rss", "daum"}:
        source = ""
    stamp = datetime.fromisoformat(scanned_at).strftime("%Y.%m.%d %H:%M")
    meta = " · ".join(filter(None, (source, f"{stamp} 감지 (한국시간)")))
    return f"[인카금융서비스 부정기사 감지]\n\n{title}\n\n{meta}"


def send_message(token: str, chat_id: str, text: str, link: str) -> tuple[str, str]:
    payload = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
    if link:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": "기사 원문 보기", "url": link}]]}
    # The token is in the API path. Neither exceptions nor raw responses are safe to log.
    try:
        response = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                                 json=payload, timeout=(3, 8), allow_redirects=False)
        data = response.json()
        if (response.status_code == 200 and data.get("ok") is True
                and data["result"]["message_id"] and str(data["result"]["chat"]["id"]) == chat_id):
            return "success", ""
        if data.get("ok") is False and isinstance(data.get("error_code"), int):
            code = data["error_code"]
            return "failed", f"api_{code}"
    except requests.ConnectTimeout:
        return "failed", "connect_timeout"
    except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError):
        pass
    return "unknown", "delivery_unconfirmed"


def notify(candidates: dict[str, dict], scanned_at: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token and not chat_id:
        return
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?[1-9][0-9]*", chat_id):
        print("::warning::Check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. Telegram skipped.")
        return
    if not candidates:
        return
    if not store.is_enabled():
        print("::warning::Telegram skipped: delivery history unavailable.")
        return

    history = store.recent_telegram_alerts()
    previous = {row["dedupe_key"]: row for row in history}
    used_links = {row["link_url"] for row in history if row.get("link_url")
                  and row["status"] in {"pending", "success", "unknown"}}
    last_send = None
    for title, article in candidates.items():
        key = store.notification_dedupe_key("negative_alert", title, channel="telegram")
        row = previous.get(key)
        retry = bool(row and row["status"] == "failed" and str(row.get("error")).startswith("retry:"))
        if row and not retry:
            continue
        link = article_link(article)
        if link and link in used_links:
            continue
        text = alert_text(article, scanned_at)
        if last_send is not None:
            time.sleep(max(0, 3.1 - (time.monotonic() - last_send)))
        if not store.claim_telegram_alert(key, title, text, link, retry=retry):
            continue
        last_send = time.monotonic()
        status, error = send_message(token, chat_id, text, link)
        if status != "success":
            print(f"::warning::Telegram negative alert: {error}")
            if not retry and (error in {"connect_timeout", "api_429"} or error.startswith("api_5")):
                error = f"retry:{error}"
        else:
            print("Telegram negative alert sent.")
        store.complete_telegram_alert(key, status, error)
        if link:
            used_links.add(link)


def main() -> None:
    try:
        path = Path(os.environ["TELEGRAM_CANDIDATES_PATH"])
        payload = json.loads(path.read_text(encoding="utf-8"))
        notify(payload["candidates"], payload["scanned_at"])
    except Exception:
        print("::warning::Telegram alert processing failed. Check the delivery history.")
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
