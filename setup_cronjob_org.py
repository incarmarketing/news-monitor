"""Create or update cron-job.org jobs for the monitoring workflows.

Required environment variables:
  CRONJOB_API_KEY          cron-job.org API key
  CRON_DISPATCH_TOKEN      GitHub token with Actions read/write permission
  SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY  read/record the scheduler handover
  SUPABASE_PUBLISHABLE_KEY public key for the always-on scheduler health monitor

Optional:
  CRONJOB_ENABLED          true/false, default true
  CRONJOB_DISABLE_STALE    true/false, default true
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests
from dotenv import load_dotenv

OWNER = "incarmarketing"
REPO = "news-monitor"
CRON_ENDPOINT = "https://api.cron-job.org"
GITHUB_API_VERSION = "2022-11-28"
TIMEZONE = "Asia/Seoul"


@dataclass(frozen=True)
class CronSpec:
    title: str
    workflow: str
    body: dict
    minutes: list[int]
    hours: list[int]
    wdays: list[int]
    mdays: list[int]
    months: list[int]


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"{name} 환경변수가 필요합니다.")
    return value


def github_dispatch_url(workflow: str) -> str:
    return f"https://api.github.com/repos/{OWNER}/{REPO}/actions/workflows/{workflow}/dispatches"


def job_payload(spec: CronSpec, github_token: str, enabled: bool) -> dict:
    notify_success = spec.workflow != "negative-watch.yml"
    return {
        "job": {
            "enabled": enabled,
            "title": spec.title,
            "url": github_dispatch_url(spec.workflow),
            "saveResponses": True,
            "requestMethod": 1,  # POST
            "requestTimeout": 60,
            "redirectSuccess": False,
            "schedule": {
                "timezone": TIMEZONE,
                "expiresAt": 0,
                "hours": spec.hours,
                "mdays": spec.mdays,
                "minutes": spec.minutes,
                "months": spec.months,
                "wdays": spec.wdays,
            },
            "notification": {
                "onFailure": True,
                "onFailureCount": 1,
                "onSuccess": notify_success,
                "onDisable": True,
            },
            "extendedData": {
                "headers": {
                    "Accept": "application/vnd.github+json",
                    "Authorization": f"Bearer {github_token}",
                    "X-GitHub-Api-Version": GITHUB_API_VERSION,
                    "Content-Type": "application/json",
                },
                "body": json.dumps(spec.body, ensure_ascii=False),
            },
        }
    }


def specs() -> list[CronSpec]:
    all_months = [-1]
    every_day = [-1]
    # Three minutes past each ten: Google refuses many requests from shared GitHub runner
    # addresses on the hour and half hour (82% vs 8% failures, 2026-12-14~15).
    every_ten_minutes = list(range(3, 60, 10))
    primary_minute = [0]
    return [
        CronSpec(
            title="news-monitor negative watch",
            workflow="negative-watch.yml",
            body={"ref": "main", "inputs": {"mode": "single"}},
            minutes=every_ten_minutes,
            hours=list(range(24)),
            wdays=every_day,
            mdays=every_day,
            months=all_months,
        ),
        CronSpec(
            title="news-monitor daily 08",
            workflow="news-briefing.yml",
            body={
                "ref": "main",
                "inputs": {"period_reports": "none", "send_slack": "true", "report_slot": "08"},
            },
            minutes=primary_minute,
            hours=[8],
            wdays=every_day,
            mdays=every_day,
            months=all_months,
        ),
        CronSpec(
            title="news-monitor daily 13",
            workflow="news-briefing.yml",
            body={
                "ref": "main",
                "inputs": {"period_reports": "none", "send_slack": "true", "report_slot": "13"},
            },
            minutes=primary_minute,
            hours=[13],
            wdays=every_day,
            mdays=every_day,
            months=all_months,
        ),
        CronSpec(
            title="news-monitor daily 18",
            workflow="news-briefing.yml",
            body={
                "ref": "main",
                "inputs": {"period_reports": "none", "send_slack": "true", "report_slot": "18"},
            },
            minutes=primary_minute,
            hours=[18],
            wdays=every_day,
            mdays=every_day,
            months=all_months,
        ),
        CronSpec(
            title="news-monitor weekly report",
            workflow="news-briefing.yml",
            body={
                "ref": "main",
                "inputs": {"period_reports": "weekly", "send_slack": "true", "report_slot": "07"},
            },
            minutes=[0],
            hours=[7],
            wdays=[1],
            mdays=every_day,
            months=all_months,
        ),
        CronSpec(
            title="news-monitor monthly report",
            workflow="news-briefing.yml",
            body={
                "ref": "main",
                "inputs": {"period_reports": "monthly", "send_slack": "true", "report_slot": "07"},
            },
            minutes=[0],
            hours=[7],
            wdays=[-1],
            mdays=[1],
            months=all_months,
        ),
    ]


def cron_headers(api_key: str) -> dict:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def list_jobs(api_key: str) -> list[dict]:
    response = requests.get(f"{CRON_ENDPOINT}/jobs", headers=cron_headers(api_key), timeout=20)
    response.raise_for_status()
    return response.json().get("jobs", [])


def upsert_job(api_key: str, spec: CronSpec, github_token: str, enabled: bool, existing: dict[str, int]) -> int:
    return upsert_payload(api_key, spec.title, job_payload(spec, github_token, enabled), existing)


# Independent monitor. Pausing the external dispatchers must not also remove the failure
# e-mails they used to send, so this job stays enabled whoever owns dispatching.
HEALTH_TITLE = "news-monitor scheduler health"
HEALTH_MINUTES = [7, 17, 27, 37, 47, 57]  # after the :05 recovery window, before the next tick


def health_url() -> str:
    return require_env("SUPABASE_URL").rstrip("/") + "/functions/v1/trigger-news-collection"


def health_headers() -> dict:
    # Same header shape as the pg_cron watchdog (publishable key, no Authorization).
    return {"apikey": require_env("SUPABASE_PUBLISHABLE_KEY"), "Content-Type": "application/json"}


def health_payload() -> dict:
    return {
        "job": {
            "enabled": True,
            "title": HEALTH_TITLE,
            "url": health_url(),
            "saveResponses": True,
            "requestMethod": 1,  # POST
            "requestTimeout": 30,
            "redirectSuccess": False,
            "schedule": {
                "timezone": TIMEZONE,
                "expiresAt": 0,
                "hours": list(range(24)),
                "mdays": [-1],
                "minutes": HEALTH_MINUTES,
                "months": [-1],
                "wdays": [-1],
            },
            # Two consecutive failed checks (about 20 minutes) before e-mailing, so a single
            # recovered slot does not page anyone.
            "notification": {"onFailure": True, "onFailureCount": 2, "onSuccess": False, "onDisable": True},
            "extendedData": {"headers": health_headers(), "body": json.dumps({"action": "health"})},
        }
    }


def ensure_health_job(api_key: str, jobs: list[dict]) -> int:
    existing = {job.get("title", ""): int(job["jobId"]) for job in jobs}
    return upsert_payload(api_key, HEALTH_TITLE, health_payload(), existing)


def check_health() -> dict:
    response = requests.post(health_url(), headers=health_headers(), json={"action": "health"}, timeout=20)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200 or not isinstance(body, dict) or body.get("ok") is not True:
        problems = body.get("problems") if isinstance(body, dict) else None
        raise RuntimeError(f"Scheduler health is not passing ({response.status_code}, {problems}); refusing to hand over")
    return body


def require_health_monitor(api_key: str) -> None:
    monitors = [job for job in list_jobs(api_key) if job.get("title") == HEALTH_TITLE]
    if len(monitors) != 1 or monitors[0].get("enabled") is not True or monitors[0].get("url") != health_url():
        raise RuntimeError("The scheduler health monitor must be enabled before external dispatchers are paused")
    check_health()


def upsert_payload(api_key: str, title: str, payload: dict, existing: dict[str, int]) -> int:
    if title in existing:
        job_id = existing[title]
        response = requests.patch(
            f"{CRON_ENDPOINT}/jobs/{job_id}",
            headers=cron_headers(api_key),
            data=json.dumps(payload),
            timeout=20,
        )
        response.raise_for_status()
        print(f"updated: {title} ({job_id})")
        return job_id

    response = requests.put(
        f"{CRON_ENDPOINT}/jobs",
        headers=cron_headers(api_key),
        data=json.dumps(payload),
        timeout=20,
    )
    response.raise_for_status()
    job_id = int(response.json()["jobId"])
    print(f"created: {title} ({job_id})")
    time.sleep(1.1)  # cron-job.org create API limit: 1 request/sec
    return job_id


def disable_stale_jobs(api_key: str, jobs: list[dict], managed_job_ids: dict[str, int], expected_titles: set[str]) -> list[int]:
    """Disable old news-monitor cron jobs that are no longer in the managed spec.

    Repeated 08:00 dispatches usually mean an older cron-job.org entry is still
    alive. We disable unknown news-monitor jobs instead of deleting them so the
    history stays inspectable from cron-job.org.
    """
    enabled = os.getenv("CRONJOB_DISABLE_STALE", "true").lower() in {"1", "true", "yes", "y"}
    if not enabled:
        return []

    disabled: list[int] = []
    managed_urls = {github_dispatch_url(spec.workflow) for spec in specs()}
    for job in jobs:
        title = str(job.get("title", ""))
        normalized_title = title.strip().lower()
        job_url = str(job.get("url") or job.get("job", {}).get("url") or "").strip()
        targets_managed_workflow = job_url in managed_urls
        if not normalized_title.startswith("news-monitor") and not targets_managed_workflow:
            continue
        job_id = int(job["jobId"])
        is_duplicate_managed_title = title in expected_titles and job_id != managed_job_ids.get(title)
        is_unknown_title = title not in expected_titles
        if not is_duplicate_managed_title and not is_unknown_title:
            continue
        response = requests.patch(
            f"{CRON_ENDPOINT}/jobs/{job_id}",
            headers=cron_headers(api_key),
            data=json.dumps({"job": {"enabled": False}}),
            timeout=20,
        )
        if response.ok:
            reason = "duplicate" if is_duplicate_managed_title else "stale"
            print(f"disabled {reason} job: {title} ({job_id})")
            disabled.append(job_id)
            time.sleep(1.1)
        else:
            print(f"warning: stale job disable failed: {title} ({job_id}) {response.status_code} {response.text[:200]}")
    return disabled


def sync_external() -> None:
    cron_api_key = require_env("CRONJOB_API_KEY")
    github_token = require_env("CRON_DISPATCH_TOKEN")
    enabled = os.getenv("CRONJOB_ENABLED", "true").lower() in {"1", "true", "yes", "y"}

    job_specs = specs()
    jobs = list_jobs(cron_api_key)
    existing = {job.get("title", ""): int(job["jobId"]) for job in jobs}
    managed_job_ids: dict[str, int] = {}
    for spec in job_specs:
        managed_job_ids[spec.title] = upsert_job(cron_api_key, spec, github_token, enabled, existing)
    # Dispatchers first: a missing health-monitor secret must not stop the existing sync,
    # but it still fails the run below so the gap is visible.
    health_error = None
    try:
        managed_job_ids[HEALTH_TITLE] = ensure_health_job(cron_api_key, jobs)
    except (SystemExit, requests.RequestException) as error:
        health_error = error
        if HEALTH_TITLE in existing:
            managed_job_ids[HEALTH_TITLE] = existing[HEALTH_TITLE]  # never disable it as stale
    created_or_updated = list(managed_job_ids.values())
    refreshed_jobs = list_jobs(cron_api_key)
    stale_disabled = disable_stale_jobs(
        cron_api_key,
        refreshed_jobs,
        managed_job_ids,
        {spec.title for spec in job_specs} | {HEALTH_TITLE},
    )
    if health_error is not None:
        raise RuntimeError(f"Dispatchers synced, but the scheduler health monitor was not: {health_error}")
    print("done:", created_or_updated, "stale_disabled:", stale_disabled)


HANDOVER = "scheduler:external-paused"


def ledger(params: dict, row: dict | None = None) -> list[dict]:
    url = require_env("SUPABASE_URL").rstrip("/") + "/rest/v1/job_runs"
    key = require_env("SUPABASE_SERVICE_ROLE_KEY")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    if row is None:
        response = requests.get(url, params=params, headers=headers, timeout=10)
    else:
        headers["Prefer"] = "resolution=merge-duplicates,return=representation"
        response = requests.post(url, params=params, json=[row], headers=headers, timeout=10)
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, list):
        raise RuntimeError("Unexpected scheduler ledger response")
    return result


def supabase_primary() -> bool:
    state = ledger({"select": "status,provider,job_type", "run_key": f"eq.{HANDOVER}"})
    if not state:
        return False
    if (state[0]["provider"] != "cron_job_org" or state[0]["job_type"] != "watchdog"
            or state[0]["status"] not in {"cancelled", "success"}):
        raise RuntimeError("Unknown scheduler owner; refusing to change jobs")
    return state[0]["status"] == "success"


def verify_probes(now: datetime) -> None:
    ticks = ledger({"select": "expected_at,status,details", "provider": "eq.supabase_cron",
                    "run_key": "like.scheduler:tick:*", "order": "expected_at.desc", "limit": "2"})
    slot = now.replace(minute=now.minute // 10 * 10, second=0, microsecond=0)
    if len(ticks) != 2 or not all(
        tick["status"] == "success" and tick["details"].get("mode") == "observe"
        and datetime.fromisoformat(tick["expected_at"].replace("Z", "+00:00")) == slot - timedelta(minutes=i * 10)
        for i, tick in enumerate(ticks)
    ):
        raise RuntimeError("Two consecutive recent Supabase observation ticks are required")
    accepted = ledger({"select": "run_key", "provider": "eq.supabase_watchdog", "status": "eq.watchdog_dispatched",
                       "last_seen_at": "gte." + (now - timedelta(hours=24)).isoformat(), "limit": "1"})
    if not accepted:
        raise RuntimeError("No recent successful Supabase to GitHub dispatch")


def owned_jobs(api_key: str) -> dict[int, bool]:
    expected = {(spec.title, github_dispatch_url(spec.workflow)) for spec in specs()}
    urls = {url for _, url in expected}
    found = {}
    for job in list_jobs(api_key):
        if job.get("url") not in urls:
            continue
        key = job.get("title"), job["url"]
        if key not in expected and job.get("enabled") is False:
            # A retired job kept (disabled) for its history cannot dispatch; it never blocks a handover.
            continue
        if key not in expected or key in found or not isinstance(job.get("enabled"), bool):
            raise RuntimeError("Unexpected or duplicate external scheduler configuration")
        found[key] = (int(job["jobId"]), job["enabled"])
    if set(found) != expected or len(dict(found.values())) != len(expected):
        raise RuntimeError("Cannot verify all managed news-monitor schedules")
    return dict(found.values())


def set_enabled(api_key: str, job_id: int, enabled: bool) -> None:
    response = requests.patch(f"{CRON_ENDPOINT}/jobs/{job_id}", headers=cron_headers(api_key),
                              json={"job": {"enabled": enabled}}, timeout=10)
    response.raise_for_status()
    time.sleep(1.1)


def restore_external(api_key: str, changed: list[int], before: dict[int, bool]) -> None:
    for job_id in reversed(changed):
        try:
            set_enabled(api_key, job_id, before[job_id])
        except requests.RequestException:
            # Continue restoring the other jobs even if this one timed out.
            continue
    if owned_jobs(api_key) != before:
        raise RuntimeError("Could not restore all schedules; review cron-job.org before retrying")


def change_owner(primary: bool, now: datetime) -> None:
    # Never hand over on a dispatch boundary. The offset watchdog stays enabled.
    if not 2 <= now.minute % 10 <= 6:
        raise RuntimeError("For handover, run between minutes 2 and 6 of a ten-minute slot")
    if primary:
        verify_probes(now)
    api_key = require_env("CRONJOB_API_KEY")
    if primary:
        require_health_monitor(api_key)
    before = owned_jobs(api_key)
    changed = []
    try:
        for job_id, enabled in before.items():
            if enabled == primary:
                changed.append(job_id)
                set_enabled(api_key, job_id, not primary)
        if owned_jobs(api_key) != {job_id: not primary for job_id in before}:
            raise RuntimeError("External schedule change was not confirmed")
    except Exception:
        restore_external(api_key, changed, before)
        raise
    # A timed-out write may already be committed. Read back before compensating.
    try:
        ledger({"on_conflict": "run_key"}, {
            "run_key": HANDOVER, "job_type": "watchdog", "provider": "cron_job_org",
            "triggered_by": "sync-external-cron", "status": "success" if primary else "cancelled",
            "last_seen_at": now.isoformat(), "finished_at": now.isoformat(),
        })
    except (requests.RequestException, ValueError):
        pass
    try:
        confirmed = read_owner()
    except Exception:
        # Unknown receipt. Never leave both off: with the dispatchers paused and no receipt, ticks stay
        # in observation and only the +5 recovery would run. Duplicate requests are deduped downstream.
        if primary:
            restore_external(api_key, changed, before)
            raise RuntimeError("Handover receipt unreadable; external dispatchers restored. Check the receipt before retrying")
        raise RuntimeError("Handover receipt unreadable; external dispatchers left enabled. Check the receipt before retrying")
    if confirmed != primary:
        restore_external(api_key, changed, before)
        raise RuntimeError("Handover receipt not confirmed; restored previous schedules")


def read_owner(attempts: int = 3, pause: float = 3.0) -> bool:
    # Reads are idempotent, so a short retry is safe; writes are never retried blindly.
    for attempt in range(attempts):
        try:
            return supabase_primary()
        except (requests.RequestException, ValueError):
            if attempt == attempts - 1:
                raise
            time.sleep(pause)
    raise AssertionError("unreachable")


def main() -> None:
    load_dotenv()
    target = os.getenv("SCHEDULER_TARGET") or "keep"
    if target not in {"keep", "external", "supabase"}:
        raise RuntimeError("Invalid scheduler target")
    primary = supabase_primary()
    if target == "keep":
        if not primary:
            sync_external()
        else:
            api_key = require_env("CRONJOB_API_KEY")
            ensure_health_job(api_key, list_jobs(api_key))
            if any(owned_jobs(api_key).values()):
                # Fail the daily run loudly instead of silently letting both schedulers dispatch.
                raise RuntimeError("Supabase is primary but external dispatchers are enabled; re-run the handover")
            print("Supabase is primary; external dispatchers left paused, health monitor kept enabled.")
    elif primary != (target == "supabase"):
        change_owner(target == "supabase", datetime.now(timezone.utc))
        print("Verified scheduler owner:", target)


if __name__ == "__main__":
    main()
