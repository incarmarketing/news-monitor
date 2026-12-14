"""Outbound Telegram alerts, daily reports and explicitly requested group previews."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

MONITOR_URL = "https://incarmarketing.github.io/news-monitor/dashboard.html?section=monitoring&tone=negative&category=own"
REPORT_PHOTO_NAME = "incar-news.png"
DAILY_DELIVERY_TARGET = timedelta(minutes=5)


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


def coverage_buttons(candidates: dict[str, dict], scanned_at: str) -> dict[str, dict]:
    """Resolve only persisted stories, using the dashboard's own event and alias rules."""
    import supabase_store as store

    try:
        rows = store.telegram_coverage_rows(scanned_at)
        if len(rows) < 2:
            return {}
        leads = [[key, article_link(article), article.get("link")] for key, article in candidates.items()]
        script = Path(__file__).resolve().parent / "tools" / "telegram_coverage.mjs"
        result = subprocess.run(
            ["node", str(script)], input=json.dumps({"leads": leads, "rows": rows}),
            env={k: os.environ[k] for k in ("PATH", "SystemRoot") if k in os.environ},
            capture_output=True, encoding="utf-8", timeout=4, check=True,
        )
        buttons = {}
        for key, selection in json.loads(result.stdout):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d{4}-\d{2}-\d{2}(?:\.[0-9a-f]{32}){2,48}", selection):
                count = selection.count(".") - 1
                buttons[key] = {"text": f"관련 보도 {count}건", "url": f"{MONITOR_URL}&related={selection}"}
        return buttons
    except Exception:
        # Enrichment must never interrupt a reserved alert or log the DB response.
        print("::warning::Telegram related coverage unavailable; sending the original alert.")
        return {}


def send_message(token: str, chat_id: str, text: str, link: str, *, button_text: str = "기사 원문 보기",
                 related: dict | None = None) -> tuple[str, str]:
    payload = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
    if link:
        buttons = [{"text": button_text, "url": link, "style": "primary"}]
        if related:
            buttons.append(related)
        if link != MONITOR_URL:
            buttons.append({"text": "모니터링 열기", "url": MONITOR_URL})
        payload["reply_markup"] = {"inline_keyboard": [buttons]}
    return _deliver(token, chat_id, "sendMessage", json=payload)


def _deliver(token: str, chat_id: str, method: str, **params) -> tuple[str, str]:
    # The token is in the API path. Neither exceptions nor raw responses are safe to log.
    try:
        response = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                                 **params, timeout=(3, 20 if method == "sendPhoto" else 8), allow_redirects=False)
        data = response.json()
        if (response.status_code == 200 and data.get("ok") is True
                and data["result"]["message_id"] and str(data["result"]["chat"]["id"]) == chat_id
                and (method != "sendPhoto" or data["result"].get("photo"))):
            return "success", ""
        if data.get("ok") is False and isinstance(data.get("error_code"), int):
            code = data["error_code"]
            return "failed", f"api_{code}"
    except requests.ConnectTimeout:
        return "failed", "connect_timeout"
    except (requests.RequestException, ValueError, AttributeError, KeyError, TypeError):
        pass
    return "unknown", "delivery_unconfirmed"


def _configured_group() -> tuple[str, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-[1-9][0-9]*", chat_id):
        raise SystemExit("Check TELEGRAM_BOT_TOKEN and the group TELEGRAM_CHAT_ID.")
    return token, chat_id


def _send_card(token: str, chat_id: str, photo: bytes | None, caption: str, label: str,
               url: str, monitor: str, *, filename: str) -> tuple[str, str]:
    keyboard = {"inline_keyboard": [[
        {"text": label, "url": url, "style": "primary"},
        {"text": "모니터링 열기", "url": monitor},
    ]]}
    if photo is None:
        return _deliver(token, chat_id, "sendMessage", json={
            "chat_id": chat_id, "text": caption, "reply_markup": keyboard,
            "link_preview_options": {"is_disabled": True},
        })
    data = {"chat_id": chat_id, "caption": caption,
            "reply_markup": json.dumps(keyboard, ensure_ascii=False)}
    return _deliver(token, chat_id, "sendPhoto", data=data,
                    files={"photo": (filename, photo, "image/png")})


def _send_test_card(card: Path, caption: str, label: str, url: str, monitor: str, *, filename: str) -> None:
    token, chat_id = _configured_group()
    status, error = _send_card(token, chat_id, card.read_bytes(), "[테스트] " + caption, label, url, monitor,
                               filename=filename)
    if status != "success":
        raise SystemExit(f"Telegram test: {error}. Check the group before any new test.")
    print("Telegram accepted one test card for the configured group.")


def send_daily_test(card: Path, report_id: str) -> None:
    """Send one archived daily edition without triggering any scheduled deliveries."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-(08|13|18)", report_id):
        raise ValueError("Expected YYYY-MM-DD-HH for a published daily report.")
    issue = datetime.strptime(report_id, "%Y-%m-%d-%H")
    base = "https://incarmarketing.github.io/news-monitor/"
    _send_test_card(card, f"일일 언론 동향 · {issue:%Y.%m.%d %H:00}", "보고서 열기",
                    f"{base}reports/daily/{report_id}.html", f"{base}dashboard.html?section=monitoring",
                    filename=REPORT_PHOTO_NAME)


def send_daily(report_id: str, card: Path | None = None) -> None:
    """Only notify the configured group about this exact, already published edition."""
    import report_window
    import supabase_store as store
    from slack_notify import verify_public_report_link

    token, chat_id = _configured_group()
    if not store.is_enabled():
        raise RuntimeError("Telegram delivery history unavailable")
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}-(08|13|18)", report_id):
        raise ValueError("Invalid daily edition")
    due = datetime.strptime(report_id, "%Y-%m-%d-%H").replace(tzinfo=report_window.KST)
    now = datetime.now(report_window.KST)
    if due.date() != now.date() or due > now:
        raise ValueError("Only today's released editions may be sent")
    report = json.loads(Path(f"data/daily/{report_id}.json").read_text(encoding="utf-8"))
    window = report["window"]
    generated = datetime.fromisoformat(report["timestamp"]).astimezone(report_window.KST)
    if (f"{report['date']}-{window['slot']}" != report_id or not due <= generated <= now
            or datetime.fromisoformat(window["end"]) != due):
        raise ValueError("Archive does not match the requested edition")

    base = "https://incarmarketing.github.io/news-monitor/"
    link = f"{base}reports/daily/{report_id}.html"
    title = f"언론 동향 {due:%Y-%m-%d %H}"
    caption = f"일일 언론 동향 · {due:%Y.%m.%d %H:00}"
    photo = card.read_bytes() if card else None
    if card and not photo.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid daily report image")
    verify_public_report_link(link + f"?v={int(generated.timestamp())}", label="Telegram daily",
                              expected_marker=report_window.edition_marker(report), attempts=30)
    accepted = _send_report_once("daily_report", token, chat_id, title, caption, link, photo)
    if accepted:
        elapsed = accepted - due
        result = "late" if elapsed > DAILY_DELIVERY_TARGET else "on time"
        print(f"Daily delivery {report_id} KST ({result}): generated +{(generated - due).total_seconds():.1f}s, "
              f"Telegram accepted +{elapsed.total_seconds():.1f}s (target 300s).")


def _send_report_once(message_type: str, token: str, chat_id: str, title: str, caption: str,
                      link: str, photo: bytes | None = None) -> datetime | None:
    import supabase_store as store
    key = store.notification_dedupe_key(message_type, title, channel="telegram")
    for retry in (False, True):
        if not store.claim_telegram_alert(key, title, caption, link, retry=retry, message_type=message_type):
            if store.notification_already_sent(message_type, title, channel="telegram", strict=True):
                return
            if not retry:
                continue
            raise RuntimeError("Telegram reservation has no confirmed receipt; not resending")
        status, error = _send_card(token, chat_id, photo, caption, "보고서 열기", link,
                                   MONITOR_URL.split("&tone=")[0], filename=REPORT_PHOTO_NAME)
        accepted = datetime.now(timezone.utc) if status == "success" else None
        # A lost response is not proof of rejection. Never send a second card in that case.
        retryable = (not retry and status == "failed"
                     and (error in {"api_429", "connect_timeout"} or error.startswith("api_5")))
        store.complete_telegram_alert(key, status, f"retry:{error}" if retryable else error)
        if status == "success":
            print(f"Telegram accepted {message_type} ({'image' if photo else 'text'}).")
            return accepted
        if not retryable:
            raise RuntimeError(f"Telegram report: {error}")
        time.sleep(10)


def send_period(period: str, month: str = "") -> None:
    import period_edition as edition
    import report_window
    import supabase_store as store
    from slack_notify import verify_public_report_link

    token, chat_id = _configured_group()
    if not store.is_enabled():
        raise RuntimeError("Telegram delivery history unavailable")
    today = datetime.now(report_window.KST).date()
    if period == "weekly" and not month:
        monday = today - timedelta(days=today.weekday())
        preview = os.getenv("PERIOD_PREVIEW") == "true"
        start, end = (monday, today) if preview else edition.previous_period(period, monday)
        # Keep the Monday receipt identity for the scheduler and previously sent reports.
        identity = str(monday)
    elif period == "monthly" and (not month or re.fullmatch(r"20\d{2}-(?:0[1-9]|1[0-2])", month)):
        identity = month or today.strftime("%Y-%m")
        start = datetime.strptime(identity, "%Y-%m").date()
        if start > today:
            raise ValueError("Cannot send a future month")
        preview = start == today.replace(day=1)
        end = today if preview else (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    else:
        raise ValueError("Invalid period or month")
    key = edition.edition_key(period, start, end, preview=preview)
    source = edition.ARCHIVES / f"{period}-{key}.html"
    cover, stamp = edition.read_cover(source.read_text(encoding="utf-8"), source.stem)
    link = f"https://incarmarketing.github.io/news-monitor/{period}/{key}.html"
    title = f"{edition.LABELS[period]} 언론 동향 {key if preview else identity}"
    verify_public_report_link(link + f"?v={stamp}", label="Telegram period",
                              expected_marker=f"<!-- period-edition:{stamp} -->", attempts=30)
    card = edition.CARDS / f"{stamp}.png"
    photo = card.read_bytes() if card.is_file() else None
    if not photo or not photo.startswith(b"\x89PNG\r\n\x1a\n"):
        print("::warning::Period cover unavailable; sending the full summary and headlines as text.")
        photo = None
    caption = edition.caption(cover, include_stories=photo is None)
    _send_report_once(f"{period}_report", token, chat_id, title, caption, link, photo)


def send_group_test(*, card: Path | None = None) -> None:
    """Send exactly one synthetic alert without the watcher or the delivery ledger."""
    monitor = MONITOR_URL
    if card is not None:
        article_url = "https://www.fntimes.com/html/view.php?ud=2026112923185127708a55064dd1_18"
        return _send_test_card(card, "신규 경보가 아닙니다. 11월 30일 수집 당시 제목입니다. 원문 제목은 12월 1일 수정됐습니다.",
                               "기사 원문 보기", article_url, monitor, filename="incar-radar.png")
    token, chat_id = _configured_group()
    now = datetime.now(timezone(timedelta(hours=9)))
    article = {"title": "수신 확인용 테스트입니다. 실제 부정기사가 아닙니다.", "source": "INCAR Radar"}
    status, error = send_message(token, chat_id, "[테스트] " + alert_text(article, now.isoformat()),
                                 monitor, button_text="모니터링 열기")
    if status != "success":
        raise SystemExit(f"Telegram test: {error}. Check the group before any new test.")
    print("Telegram accepted one test alert for the configured group.")


def notify(candidates: dict[str, dict], scanned_at: str, *, required: bool = False) -> None:
    import supabase_store as store

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not candidates:
        return
    if required:
        token, chat_id = _configured_group()
    if not token and not chat_id:
        return
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?[1-9][0-9]*", chat_id):
        print("::warning::Check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. Telegram skipped.")
        return
    if not store.is_enabled():
        if required:
            raise RuntimeError("Telegram delivery history unavailable")
        print("::warning::Telegram skipped: delivery history unavailable.")
        return

    history = store.recent_telegram_alerts()
    previous = {row["dedupe_key"]: row for row in history}
    used_links = {row["link_url"] for row in history if row.get("link_url")
                  and row["status"] in {"pending", "success", "unknown"}}
    confirmed_links = {row["link_url"] for row in history if row.get("link_url") and row["status"] == "success"}
    last_send = None
    coverage = None
    failures = 0
    for title, article in candidates.items():
        key = store.notification_dedupe_key("negative_alert", title, channel="telegram")
        row = previous.get(key)
        retry = bool(row and row["status"] == "failed" and str(row.get("error")).startswith("retry:"))
        if row and not retry:
            failures += int(required and row["status"] != "success")
            continue
        link = article_link(article)
        links = {url for url in (link, *article.get("alias_links", [])) if url}
        if links & used_links:
            failures += int(required and not links & confirmed_links)
            continue
        text = alert_text(article, scanned_at)
        if last_send is not None:
            time.sleep(max(0, 3.1 - (time.monotonic() - last_send)))
        if not store.claim_telegram_alert(key, title, text, link, retry=retry):
            if required and not store.notification_already_sent("negative_alert", title, channel="telegram", strict=True):
                failures += 1
            continue
        if link and coverage is None:
            coverage = coverage_buttons(candidates, scanned_at)
        last_send = time.monotonic()
        status, error = send_message(token, chat_id, text, link, related=(coverage or {}).get(title))
        if status != "success":
            failures += 1
            print(f"::warning::Telegram negative alert: {error}")
            if not retry and (error in {"connect_timeout", "api_429"} or error.startswith("api_5")):
                error = f"retry:{error}"
        else:
            print("Telegram negative alert sent.")
            confirmed_links.update(links)
        store.complete_telegram_alert(key, status, error)
        used_links.update(links)
    if required and failures:
        raise RuntimeError(f"{failures} Telegram delivery result(s) not confirmed")


def main() -> None:
    try:
        path = Path(os.environ["TELEGRAM_CANDIDATES_PATH"])
        payload = json.loads(path.read_text(encoding="utf-8"))
        notify(payload["candidates"], payload["scanned_at"], required=True)
    except Exception:
        print("::warning::Telegram alert processing failed. Check the delivery history.")
        raise SystemExit(1) from None


if __name__ == "__main__":
    import sys
    if len(sys.argv) in {3, 4} and sys.argv[1] == "period":
        send_period(*sys.argv[2:])
    elif len(sys.argv) == 1:
        main()
    else:
        raise SystemExit("Expected no arguments or: period weekly|monthly [YYYY-MM]")
