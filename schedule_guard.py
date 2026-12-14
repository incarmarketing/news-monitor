"""Guard scheduled GitHub Actions runs against missed slots and duplicates."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

KST = timezone(timedelta(hours=9))
STATE_DIR = Path(".run-state")
PERIOD_SLOT = "07"
DAILY_SLOTS = ("08", "13", "18")
SCHEDULE_SLOT_MAP = {
    "15 22 * * *": "07",
    "15 23 * * *": "08",
    "15 4 * * *": "13",
    "15 9 * * *": "18",
}
SLOT_DUE_HOUR = {
    "07": 7,
    "08": 8,
    "13": 13,
    "18": 18,
}
DAILY_NOTIFICATION_TITLE_PREFIX = "\uc5b8\ub860 \ub3d9\ud5a5"


def github_output(name: str, value: str) -> None:
    output_path = os.getenv("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as file:
            file.write(f"{name}={value}\n")
    print(f"{name}={value}")


def begin() -> None:
    event_name = os.getenv("GITHUB_EVENT_NAME", "")
    if event_name != "schedule":
        begin_manual_or_push(event_name)
        return

    cron = normalize_cron(os.getenv("SCHEDULE_CRON", ""))
    now = datetime.now(KST)
    if is_period_schedule(cron):
        begin_period_schedule(now)
    else:
        begin_daily_schedule(now, cron)


def begin_daily_schedule(now: datetime, cron: str) -> None:
    today = now.strftime("%Y-%m-%d")
    candidates = due_daily_slots(now)

    if not candidates:
        skip_schedule(
            "Daily report watcher skipped: no daily slot is due at "
            f"KST {now.strftime('%Y-%m-%d %H:%M')}."
        )
        return

    held = []
    for slot in candidates:
        marker_path = STATE_DIR / f"{today}-{slot}.txt"
        if slot_is_complete(today, slot, marker_path):
            print(f"Already completed scheduled slot: {marker_path}")
            continue
        if daily_delivery_held(today, slot):
            held.append(slot)
            continue
        if slot_recently_failed(today, slot, now):
            print(f"Recent report run cooldown is active for {today} {slot}.")
            continue

        github_output("should_run", "true")
        github_output("should_mark", "true")
        github_output("should_period", "true" if slot == PERIOD_SLOT else "false")
        github_output("kst_hour", slot)
        github_output("marker_path", marker_path.as_posix())
        print(
            "Daily report slot is open: "
            f"{marker_path} (current KST {now.strftime('%H:%M')}, cron={cron or 'watchdog'})"
        )
        return

    skip_schedule(f"No open daily report slot for {today}: {', '.join(candidates)}")
    if held:
        report_held(today, held[-1])


def begin_period_schedule(now: datetime) -> None:
    today = now.strftime("%Y-%m-%d")
    marker_path = STATE_DIR / f"{today}-{PERIOD_SLOT}.txt"
    github_output("kst_hour", PERIOD_SLOT)
    github_output("should_period", "true")
    github_output("marker_path", marker_path.as_posix())
    github_output("should_mark", "true")

    if not period_report_due(now):
        github_output("should_run", "false")
        print("Period report slot skipped: not Monday or first day of month.")
        return
    if period_reports_succeeded(now):
        github_output("should_run", "false")
        print("Already completed period report slot in Supabase notification log.")
        return
    if marker_path.exists():
        github_output("should_run", "false")
        print(f"Already completed period report slot: {marker_path}")
        return

    github_output("should_run", "true")
    print(
        "Period report slot is open: "
        f"{marker_path} (current KST {now.strftime('%Y-%m-%d %H:%M')})"
    )


def begin_manual_or_push(event_name: str) -> None:
    manual_slot = os.getenv("MANUAL_REPORT_SLOT", "").strip()
    prepare_for = os.getenv("PREPARE_FOR", "").strip()
    if prepare_for and (
        event_name != "workflow_dispatch"
        or (os.getenv("MANUAL_PERIOD_REPORTS", "none") != "none") != (manual_slot == PERIOD_SLOT)
        or os.getenv("MANUAL_BACKFILL_ONLY", "").lower() == "true"
        or os.getenv("FORCE_REPORT_REBUILD")
        or preparation_cutoff(prepare_for, manual_slot, datetime.now(KST)) is None
    ):
        skip_schedule("Invalid or stale preparation request.")
        return
    is_period_dispatch = manual_slot == PERIOD_SLOT
    is_slot_dispatch = manual_slot in DAILY_SLOTS or is_period_dispatch
    if not is_slot_dispatch:
        manual_slot = "manual"

    marker_path = ""
    should_mark = "false"
    should_run = "true"
    held = False

    if event_name == "workflow_dispatch" and is_slot_dispatch:
        now = datetime.now(KST)
        today = now.strftime("%Y-%m-%d")
        marker = STATE_DIR / f"{today}-{manual_slot}.txt"
        marker_path = marker.as_posix()
        should_mark = "true"
        backfill_only = os.getenv("MANUAL_BACKFILL_ONLY", "").strip().lower() in {"1", "true", "yes", "y"}
        force_send = os.getenv("FORCE_REPORT_REBUILD", "").strip().lower() in {"1", "true", "yes", "y"}
        if is_period_dispatch and not period_report_due(now):
            should_run = "false"
            print("Period report dispatch skipped: not Monday or first day of month.")
        elif is_period_dispatch and not backfill_only and not force_send and period_reports_succeeded(now):
            should_run = "false"
            print("Already completed manually dispatched period report in Supabase notification log.")
        elif not is_period_dispatch and not backfill_only and not force_send and slot_is_complete(today, manual_slot, marker):
            should_run = "false"
            print(f"Already completed manually dispatched slot: {marker}")
        elif not is_period_dispatch and not backfill_only and daily_delivery_held(today, manual_slot):
            should_run = "false"
            held = True
        elif not backfill_only and not force_send and slot_recently_failed(today, manual_slot, now):
            should_run = "false"
            print(f"Manual dispatch skipped during failure cooldown: {marker}")
        elif backfill_only:
            print(f"Backfill dispatch allowed for slot: {marker}")

    github_output("should_run", should_run)
    github_output("should_mark", should_mark)
    github_output("should_period", "true" if is_period_dispatch else "false")
    github_output("kst_hour", manual_slot)
    github_output("marker_path", marker_path)
    if held:
        report_held(datetime.now(KST).strftime("%Y-%m-%d"), manual_slot)


def preparation_cutoff(day: str, slot: str, now: datetime) -> datetime | None:
    current = now.astimezone(KST)
    if slot not in SLOT_DUE_HOUR or current.date().isoformat() != day:
        return None
    if slot == PERIOD_SLOT and not period_report_due(current):
        return None
    cutoff = current.replace(hour=int(slot), minute=0, second=0, microsecond=0)
    return cutoff if cutoff - timedelta(minutes=15) <= current < cutoff + timedelta(minutes=15) else None


def wait_for_release(day: str, slot: str) -> None:
    now = datetime.now(KST)
    if now.date().isoformat() != day or slot not in SLOT_DUE_HOUR:
        raise ValueError("Stale scheduled release")
    cutoff = now.replace(hour=int(slot), minute=0, second=0, microsecond=0)
    if now < cutoff - timedelta(minutes=15):
        raise ValueError("Outside preparation window")
    while (remaining := (cutoff - datetime.now(KST)).total_seconds()) > 0:
        time.sleep(remaining)


def skip_schedule(message: str) -> None:
    github_output("should_run", "false")
    github_output("should_mark", "false")
    github_output("should_period", "false")
    github_output("kst_hour", "")
    github_output("marker_path", "")
    print(message)


def due_daily_slots(now: datetime) -> list[str]:
    return [slot for slot in DAILY_SLOTS if now.hour >= SLOT_DUE_HOUR[slot]]


def period_report_due(now: datetime) -> bool:
    return now.isoweekday() == 1 or now.day == 1


def due_period_reports(now: datetime) -> list[str]:
    reports: list[str] = []
    if now.isoweekday() == 1:
        reports.append("weekly_report")
    if now.day == 1:
        reports.append("monthly_report")
    return reports


def kst_day_bounds(now: datetime) -> tuple[str, str]:
    start = now.astimezone(KST).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return start.astimezone(timezone.utc).isoformat(), end.astimezone(timezone.utc).isoformat()


def period_reports_succeeded(now: datetime) -> bool:
    due = due_period_reports(now)
    if not due:
        return False
    try:
        start_iso, end_iso = kst_day_bounds(now)
        for message_type in due:
            rows = supabase_select(
                "notification_sends",
                "select=id"
                "&channel=eq.telegram"
                f"&message_type=eq.{quote(message_type)}"
                "&status=eq.success"
                f"&sent_at=gte.{quote(start_iso)}"
                f"&sent_at=lt.{quote(end_iso)}"
                "&limit=1",
            )
            if not rows:
                return False
    except RuntimeError as error:
        print(f"Supabase period completion check unavailable: {error}")
        return False
    return True


def slot_is_complete(report_date: str, slot: str, marker_path: Path) -> bool:
    if slot == PERIOD_SLOT:
        return marker_path.exists()

    status = daily_report_succeeded(report_date, slot)
    if status is True:
        return True
    if status is False:
        if marker_path.exists():
            print(
                "Ignoring local marker because Supabase has no confirmed report completion "
                f"for {report_date} {slot}: {marker_path}"
            )
        return False
    return marker_path.exists()


def daily_report_succeeded(report_date: str, slot: str) -> bool | None:
    try:
        report_rows = supabase_select(
            "report_runs",
            f"select=run_key&report_date=eq.{quote(report_date)}"
            f"&report_slot=eq.{quote(slot)}&limit=1",
        )
        job_rows = supabase_select(
            "job_runs",
            "select=run_key"
            f"&run_key=in.({quote(f'daily_report:{report_date}:{slot}')},{quote(f'daily_report:{report_date}:{slot}:generated')})"
            "&status=eq.success"
            "&limit=1",
        )
        notification_rows = supabase_select(
            "notification_sends",
            "select=id"
            "&channel=eq.telegram"
            "&message_type=in.(daily_report,daily_report_manual)"
            f"&title=eq.{quote(daily_notification_title(report_date, slot))}"
            "&status=eq.success"
            "&limit=1",
        )
    except RuntimeError as error:
        print(f"Supabase completion check unavailable: {error}")
        return None
    report_complete = bool(report_rows) or bool(job_rows)
    notification_sent = bool(notification_rows)
    if notification_sent and not report_complete:
        print(f"Telegram delivery is confirmed but report completion rows are missing for {report_date} {slot}.")
    if report_complete and not notification_sent:
        print(f"Report exists but Telegram delivery is not confirmed for {report_date} {slot}.")
    return notification_sent


HELD_MESSAGE = ("Telegram delivery for {date} {slot} is held: the last attempt has no confirmed receipt, "
                "so it is not resent automatically. Check the group; if the report is missing, run "
                "Telegram Daily Report with edition {date}-{slot} and confirmed_missing.")


def daily_delivery_held(report_date: str, slot: str, stale_minutes: int = 10) -> bool:
    """An unconfirmed send (or a reservation left pending by a crashed run) waits for an operator."""
    try:
        rows = supabase_select(
            "notification_sends",
            "select=status,sent_at&channel=eq.telegram"
            "&message_type=in.(daily_report,daily_report_manual)"
            f"&title=eq.{quote(daily_notification_title(report_date, slot))}"
            "&status=in.(unknown,pending)&limit=5",
        )
    except RuntimeError as error:
        print(f"Supabase delivery hold check unavailable: {error}")
        return False
    stale = datetime.now(timezone.utc) - timedelta(minutes=stale_minutes)
    for row in rows:
        sent_at = parse_supabase_time(row.get("sent_at"))
        if row.get("status") == "unknown" or (sent_at and sent_at < stale):
            return True
    return False


def report_held(report_date: str, slot: str) -> None:
    """Skipping a held slot is not a success: fail this run with the operator's next step."""
    print("::error::" + HELD_MESSAGE.format(date=report_date, slot=slot))
    raise SystemExit(1)


def daily_notification_title(report_date: str, slot: str) -> str:
    return f"{DAILY_NOTIFICATION_TITLE_PREFIX} {report_date} {slot}"


def slot_recently_failed(report_date: str, slot: str, now: datetime) -> bool:
    cooldown = failure_cooldown_minutes()
    if cooldown <= 0 or slot not in DAILY_SLOTS:
        return False
    run_key = f"daily_report:{report_date}:{slot}"
    try:
        rows = supabase_select(
            "job_runs",
            "select=status,last_seen_at,finished_at,error"
            f"&run_key=eq.{quote(run_key)}"
            "&order=last_seen_at.desc"
            "&limit=1",
        )
    except RuntimeError as error:
        print(f"Supabase failure cooldown check unavailable: {error}")
        return False
    if not rows:
        return False
    row = rows[0]
    status = str(row.get("status", ""))
    last_seen = parse_supabase_time(row.get("last_seen_at") or row.get("finished_at"))
    if not last_seen:
        return False
    age_minutes = (now - last_seen.astimezone(KST)).total_seconds() / 60

    # A failed warm-up must not block the original on-the-hour dispatch.
    cutoff = now.astimezone(KST).replace(hour=int(slot), minute=0, second=0, microsecond=0)
    if last_seen < cutoff <= now and status in {"failed", "started"}:
        return False
    if status == "failed" and row.get("error") == "Report preparation failed before delivery":
        return False

    active_cooldown = in_progress_cooldown_minutes()
    if status in {"started", "dispatched"} and age_minutes <= active_cooldown:
        print(
            "Recent report run is still in progress: "
            f"{run_key}, status={status}, age={age_minutes:.1f}m, cooldown={active_cooldown}m"
        )
        return True

    # A cancelled run is usually an overlap cleanup in GitHub Actions, not a
    # failed delivery attempt. Do not let it block the next valid slot.
    if status != "failed":
        return False
    if age_minutes <= cooldown:
        print(
            "Recent report failure cooldown active: "
            f"{run_key}, status={status}, age={age_minutes:.1f}m, cooldown={cooldown}m"
        )
        return True
    return False


def failure_cooldown_minutes() -> int:
    value = os.getenv("REPORT_FAILURE_COOLDOWN_MINUTES", "30").strip()
    try:
        return max(0, int(value))
    except ValueError:
        return 30


def in_progress_cooldown_minutes() -> int:
    value = os.getenv("REPORT_IN_PROGRESS_COOLDOWN_MINUTES", "20").strip()
    try:
        return max(1, int(value))
    except ValueError:
        return 20


def parse_supabase_time(value: object) -> datetime | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=KST)
    except ValueError:
        return None


def supabase_select(table: str, query: str) -> list[dict]:
    url = (
        os.getenv("SUPABASE_URL")
        or os.getenv("PUBLIC_SUPABASE_URL")
        or "https://moszekksbhprhevxdynb.supabase.co"
    ).rstrip("/")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise RuntimeError("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is missing")

    request = Request(
        f"{url}/rest/v1/{table}?{query}",
        method="GET",
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            body = response.read().decode("utf-8")
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"{table} query failed: {error.code} {detail}") from error
    except URLError as error:
        raise RuntimeError(f"{table} query failed: {error}") from error

    parsed = json.loads(body or "[]")
    if not isinstance(parsed, list):
        raise RuntimeError(f"{table} query returned non-list response")
    return parsed


def scheduled_slot(cron: str) -> str:
    normalized = normalize_cron(cron)
    if normalized in SCHEDULE_SLOT_MAP:
        return SCHEDULE_SLOT_MAP[normalized]

    parts = normalized.split()
    if len(parts) != 5:
        return ""
    hour = parts[1].lstrip("0") or "0"
    return {
        "22": "07",
        "23": "08",
        "4": "13",
        "9": "18",
    }.get(hour, "")


def normalize_cron(cron: str) -> str:
    return " ".join((cron or "").strip().strip('"').strip("'").split())


def is_period_schedule(cron: str) -> bool:
    return scheduled_slot(cron) == PERIOD_SLOT


def mark(marker_arg: str | None) -> None:
    if not marker_arg:
        raise SystemExit("marker path is required")

    marker_path = Path(marker_arg)
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    marker_path.write_text(
        f"completed_at={datetime.now(KST).isoformat(timespec='seconds')}\n",
        encoding="utf-8",
    )
    print(f"Wrote schedule marker: {marker_path}")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "begin"
    if command == "begin":
        begin()
    elif command == "release":
        wait_for_release(os.environ["PREPARE_FOR"], os.environ["REPORT_SLOT"])
    elif command == "mark":
        mark(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        raise SystemExit(f"Unknown command: {command}")


if __name__ == "__main__":
    main()
