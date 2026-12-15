from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import setup_cronjob_org


ROOT = Path(__file__).resolve().parents[1]


class SchedulerHandoverTests(unittest.TestCase):
    now = datetime(2026, 12, 14, 7, 23, tzinfo=timezone.utc)

    def setUp(self):
        self.env = patch.dict(os.environ, {"CRONJOB_API_KEY": "test", "SCHEDULER_TARGET": "keep",
                                           "SUPABASE_URL": "https://db.invalid", "SUPABASE_PUBLISHABLE_KEY": "pk"})
        self.env.start()
        self.addCleanup(self.env.stop)
        healthy = patch.object(setup_cronjob_org, "check_health", return_value={"ok": True})
        healthy.start()  # tests never reach the network; one test overrides this below
        self.addCleanup(healthy.stop)
        self.schedules = [
            {"title": spec.title, "url": setup_cronjob_org.github_dispatch_url(spec.workflow),
             "jobId": i, "enabled": True} for i, spec in enumerate(setup_cronjob_org.specs())
        ]
        self.schedules.append({"title": "other", "url": "https://other.invalid", "jobId": 6, "enabled": True})
        self.schedules.append({"title": setup_cronjob_org.HEALTH_TITLE, "url": setup_cronjob_org.health_url(),
                               "jobId": 7, "enabled": True})
        self.receipt = []
        self.ticks = [{"expected_at": (self.now - timedelta(minutes=m)).isoformat(), "status": "success",
                       "details": {"mode": "observe"}} for m in (3, 13)]

    def ledger(self, params, row=None):
        if row:
            self.receipt = [row]
        if "order" in params:
            return self.ticks
        if "last_seen_at" in params:
            return [{"run_key": "previous-dispatch"}]
        return self.receipt

    def toggle(self, api_key, job_id, enabled):
        self.schedules[job_id]["enabled"] = enabled

    def test_switch_requires_two_fresh_ticks_before_touching_external_jobs(self):
        self.ticks[0]["status"] = "failed"
        with patch.object(setup_cronjob_org, "ledger", side_effect=self.ledger), \
                patch.object(setup_cronjob_org, "list_jobs") as read:
            with self.assertRaisesRegex(RuntimeError, "observation"):
                setup_cronjob_org.change_owner(True, self.now)
            with self.assertRaisesRegex(RuntimeError, "minutes"):
                setup_cronjob_org.change_owner(True, self.now.replace(minute=30))
            read.assert_not_called()

    def test_verified_pause_survives_daily_sync_and_can_be_reversed(self):
        with patch.object(setup_cronjob_org, "ledger", side_effect=self.ledger), \
                patch.object(setup_cronjob_org, "list_jobs", return_value=self.schedules), \
                patch.object(setup_cronjob_org, "load_dotenv"), \
                patch.object(setup_cronjob_org, "sync_external") as sync, \
                patch.object(setup_cronjob_org, "check_health") as health, \
                patch.object(setup_cronjob_org, "ensure_health_job") as monitor, \
                patch.object(setup_cronjob_org, "set_enabled", side_effect=self.toggle):
            setup_cronjob_org.change_owner(True, self.now)
            health.assert_called_once()
            self.assertTrue(setup_cronjob_org.supabase_primary())
            self.assertEqual([job["enabled"] for job in self.schedules], [False] * 6 + [True, True])
            setup_cronjob_org.main()
            sync.assert_not_called()
            monitor.assert_called_once()
            setup_cronjob_org.change_owner(False, self.now)
            self.assertFalse(setup_cronjob_org.supabase_primary())
            self.assertTrue(all(job["enabled"] for job in self.schedules))
            setup_cronjob_org.main()
            sync.assert_called_once()

    def test_partial_pause_is_rolled_back_without_recording_a_handover(self):
        def interrupt(api_key, job_id, enabled):
            self.toggle(api_key, job_id, enabled)
            if job_id == 2 and not enabled:
                raise setup_cronjob_org.requests.Timeout()
        with patch.object(setup_cronjob_org, "ledger", side_effect=self.ledger), \
                patch.object(setup_cronjob_org, "list_jobs", return_value=self.schedules), \
                patch.object(setup_cronjob_org, "set_enabled", side_effect=interrupt):
            with self.assertRaises(setup_cronjob_org.requests.Timeout):
                setup_cronjob_org.change_owner(True, self.now)
        self.assertTrue(all(job["enabled"] for job in self.schedules))
        self.assertFalse(self.receipt)

    def test_handover_needs_a_passing_independent_health_monitor(self):
        url = self.schedules[0]["url"]
        for monitor_enabled, healthy in ((False, True), (True, False)):
            self.schedules[7]["enabled"] = monitor_enabled
            check = patch.object(setup_cronjob_org, "check_health",
                                 side_effect=None if healthy else RuntimeError("Scheduler health is not passing"))
            with patch.object(setup_cronjob_org, "ledger", side_effect=self.ledger), \
                    patch.object(setup_cronjob_org, "list_jobs", return_value=self.schedules), \
                    patch.object(setup_cronjob_org, "set_enabled", side_effect=self.toggle) as toggle, check:
                with self.assertRaisesRegex(RuntimeError, "health"):
                    setup_cronjob_org.change_owner(True, self.now)
                toggle.assert_not_called()
        self.assertTrue(all(job["enabled"] for job in self.schedules[:6]))
        self.assertEqual(self.schedules[0]["url"], url)
        self.assertFalse(self.receipt)

    def test_unreadable_receipt_never_leaves_both_schedulers_off(self):
        def unreadable(params, row=None):
            if row is None and params.get("run_key") == f"eq.{setup_cronjob_org.HANDOVER}":
                raise setup_cronjob_org.requests.ConnectionError()
            return self.ledger(params, row)
        with patch.object(setup_cronjob_org, "ledger", side_effect=unreadable), \
                patch.object(setup_cronjob_org, "list_jobs", return_value=self.schedules), \
                patch.object(setup_cronjob_org, "check_health"), \
                patch.object(setup_cronjob_org.time, "sleep"), \
                patch.object(setup_cronjob_org, "set_enabled", side_effect=self.toggle):
            with self.assertRaisesRegex(RuntimeError, "restored"):
                setup_cronjob_org.change_owner(True, self.now)
            self.assertTrue(all(job["enabled"] for job in self.schedules[:6]))
            for job in self.schedules[:6]:
                job["enabled"] = False
            with self.assertRaisesRegex(RuntimeError, "left enabled"):
                setup_cronjob_org.change_owner(False, self.now)
            self.assertTrue(all(job["enabled"] for job in self.schedules[:6]))

    def test_daily_check_fails_loudly_when_both_schedulers_dispatch(self):
        self.receipt = [{"status": "success", "provider": "cron_job_org", "job_type": "watchdog"}]
        with patch.object(setup_cronjob_org, "ledger", side_effect=self.ledger), \
                patch.object(setup_cronjob_org, "list_jobs", return_value=self.schedules), \
                patch.object(setup_cronjob_org, "load_dotenv"), \
                patch.object(setup_cronjob_org, "ensure_health_job") as monitor, \
                patch.object(setup_cronjob_org, "set_enabled") as toggle:
            with self.assertRaisesRegex(RuntimeError, "both|enabled"):
                setup_cronjob_org.main()
            monitor.assert_called_once()
            toggle.assert_not_called()

    def test_retired_disabled_jobs_do_not_block_a_handover(self):
        retired = {"title": "Old Negative Watch", "url": self.schedules[0]["url"], "jobId": 99, "enabled": False}
        with patch.object(setup_cronjob_org, "list_jobs", return_value=[*self.schedules, retired]):
            self.assertEqual(setup_cronjob_org.owned_jobs("test"), {i: True for i in range(6)})
        with patch.object(setup_cronjob_org, "list_jobs", return_value=[*self.schedules, {**retired, "enabled": True}]):
            with self.assertRaisesRegex(RuntimeError, "Unexpected"):
                setup_cronjob_org.owned_jobs("test")

    def test_unknown_jobs_using_the_same_dispatch_url_prevent_automatic_pause(self):
        with patch.object(setup_cronjob_org, "list_jobs", return_value=[*self.schedules, self.schedules[0]]):
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                setup_cronjob_org.owned_jobs("test")


class HealthMonitorTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"SUPABASE_URL": "https://db.invalid/", "SUPABASE_PUBLISHABLE_KEY": "pk",
                                           "CRONJOB_API_KEY": "cron", "CRON_DISPATCH_TOKEN": "gh"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_monitor_calls_read_only_health_with_the_watchdog_header_shape(self):
        job = setup_cronjob_org.health_payload()["job"]
        self.assertTrue(job["enabled"])
        self.assertEqual(job["url"], "https://db.invalid/functions/v1/trigger-news-collection")
        self.assertEqual(json.loads(job["extendedData"]["body"]), {"action": "health"})
        self.assertEqual(set(job["extendedData"]["headers"]), {"apikey", "Content-Type"})
        self.assertEqual(job["notification"]["onFailure"], True)
        self.assertEqual(job["notification"]["onFailureCount"], 2)
        self.assertFalse(job["notification"]["onSuccess"])
        # Never on a dispatch minute or inside the :05-:06 recovery dispatch.
        self.assertTrue(all(m % 10 == 7 for m in job["schedule"]["minutes"]))

    def test_sync_keeps_the_monitor_and_reports_a_missing_key_after_syncing_dispatchers(self):
        jobs = [{"title": setup_cronjob_org.HEALTH_TITLE, "jobId": 70, "url": "x", "enabled": True}]
        with patch.object(setup_cronjob_org, "list_jobs", return_value=jobs), \
                patch.object(setup_cronjob_org, "upsert_job", side_effect=range(10, 16)) as upsert, \
                patch.object(setup_cronjob_org, "upsert_payload", return_value=70), \
                patch.object(setup_cronjob_org, "disable_stale_jobs", return_value=[]) as stale:
            setup_cronjob_org.sync_external()
            self.assertEqual(upsert.call_count, 6)
            self.assertIn(setup_cronjob_org.HEALTH_TITLE, stale.call_args.args[3])
            self.assertEqual(stale.call_args.args[2][setup_cronjob_org.HEALTH_TITLE], 70)
        del os.environ["SUPABASE_PUBLISHABLE_KEY"]
        with patch.object(setup_cronjob_org, "list_jobs", return_value=jobs), \
                patch.object(setup_cronjob_org, "upsert_job", side_effect=range(10, 16)) as upsert, \
                patch.object(setup_cronjob_org, "disable_stale_jobs", return_value=[]) as stale:
            with self.assertRaisesRegex(RuntimeError, "health monitor"):
                setup_cronjob_org.sync_external()
            self.assertEqual(upsert.call_count, 6)
            self.assertEqual(stale.call_args.args[2][setup_cronjob_org.HEALTH_TITLE], 70)

    def test_on_time_requests_match_the_supabase_primary_tick(self):
        bodies = {spec.title: spec.body for spec in setup_cronjob_org.specs()}
        source = (ROOT / "supabase/functions/trigger-news-collection/index.ts").read_text(encoding="utf-8")
        for slot in ("08", "13", "18"):
            self.assertEqual(bodies[f"news-monitor daily {slot}"]["inputs"],
                             {"period_reports": "none", "send_slack": "true", "report_slot": slot})
        for period in ("weekly", "monthly"):
            self.assertEqual(bodies[f"news-monitor {period} report"]["inputs"],
                             {"period_reports": period, "send_slack": "true", "report_slot": "07"})
        self.assertIn('{ period_reports: "none", send_slack: "true", report_slot: hour }', source)
        self.assertIn('{ period_reports: period, send_slack: "true", report_slot: "07" }', source)


class OperationalScheduleTests(unittest.TestCase):
    def test_external_negative_watch_uses_ten_minute_cadence(self) -> None:
        watch = next(
            spec for spec in setup_cronjob_org.specs() if spec.workflow == "negative-watch.yml"
        )
        self.assertEqual(watch.minutes, [3, 13, 23, 33, 43, 53])
        self.assertEqual(watch.hours, list(range(24)))

    def test_negative_watch_does_not_email_every_success(self) -> None:
        watch = next(
            spec for spec in setup_cronjob_org.specs() if spec.workflow == "negative-watch.yml"
        )
        payload = setup_cronjob_org.job_payload(watch, "token", True)
        self.assertFalse(payload["job"]["notification"]["onSuccess"])

    def test_stale_cleanup_matches_managed_workflow_url_even_with_renamed_title(self) -> None:
        watch = next(
            spec for spec in setup_cronjob_org.specs() if spec.workflow == "negative-watch.yml"
        )
        jobs = [{
            "jobId": 99,
            "title": "Old Negative Watch",
            "url": setup_cronjob_org.github_dispatch_url(watch.workflow),
        }]
        with patch.object(setup_cronjob_org.requests, "patch") as patch_request:
            patch_request.return_value.ok = True
            disabled = setup_cronjob_org.disable_stale_jobs(
                "cron-key",
                jobs,
                {watch.title: 100},
                {watch.title},
            )
        self.assertEqual(disabled, [99])

    def test_negative_watch_has_one_primary_scheduler(self) -> None:
        workflow = (ROOT / ".github/workflows/negative-watch.yml").read_text(encoding="utf-8")
        self.assertNotIn('cron: "*/10 * * * *"', workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("repository_dispatch:", workflow)

    def test_supabase_watchdog_claims_each_missed_slot_once(self) -> None:
        source = (
            ROOT / "supabase/functions/trigger-news-collection/index.ts"
        ).read_text(encoding="utf-8")
        schedule_migration = (
            ROOT
            / "supabase/migrations/20260720082300_watchdog_ten_minute_schedule.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("status=in.(success,alert_sent,partial)", source)
        self.assertIn("resolution=ignore-duplicates,return=representation", source)
        self.assertIn("recover_slot: slot", source)
        workflow = (ROOT / ".github/workflows/negative-watch.yml").read_text(encoding="utf-8")
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("recovery_needed", workflow)
        self.assertIn("schedule := '*/10 * * * *'", schedule_migration)

    def test_supabase_watchdog_is_offset_from_primary_scheduler(self) -> None:
        offset_migration = (
            ROOT
            / "supabase/migrations/20260824083154_offset_watchdog_schedule.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("schedule := '5,15,25,35,45,55 * * * *'", offset_migration)
        self.assertIn("'apikey', publishable_key", offset_migration)
        self.assertNotIn("'Authorization', 'Bearer ' || publishable_key", offset_migration)

    def test_negative_watchdog_considers_primary_github_activity(self) -> None:
        source = (
            ROOT / "supabase/functions/trigger-news-collection/index.ts"
        ).read_text(encoding="utf-8")
        self.assertIn("provider=eq.github_actions", source)
        self.assertIn("status=eq.started&started_at=gte.", source)
        self.assertIn("status=in.(success,alert_sent,partial)&scanned_at=gte.", source)
        # A partial scan only counts as done when Google alone failed (tools/test_delivery_watchdog.mjs).
        self.assertIn('reason: "google_only_partial"', source)

    def test_watchdog_dispatch_acceptance_is_not_reported_as_completion(self) -> None:
        source = (
            ROOT / "supabase/functions/trigger-news-collection/index.ts"
        ).read_text(encoding="utf-8")
        daily_start = source.index("async function ensureDailyReport")
        period_start = source.index("async function ensurePeriodReport")
        negative_start = source.index("async function ensureNegativeWatch")
        daily_section = source[daily_start:period_start]
        period_section = source[period_start:negative_start]

        for section in (daily_section, period_section):
            self.assertIn('status: "watchdog_dispatched"', section)
            self.assertIn("finished_at: null", section)
            self.assertNotIn('status: "success"', section)

        self.assertIn('WATCHDOG_REPORT_GRACE_MINUTES", 40, 30', source)
        self.assertIn('WATCHDOG_REPORT_RETRY_MINUTES", 30, 20', source)

    def test_report_archive_does_not_trigger_duplicate_pages_deploy(self) -> None:
        pages = (ROOT / ".github/workflows/pages-dashboard.yml").read_text(encoding="utf-8")
        briefing = (ROOT / ".github/workflows/news-briefing.yml").read_text(encoding="utf-8")
        self.assertNotIn('      - "data/daily/**"', pages)
        self.assertNotIn('      - "period_reports/**"', pages)
        self.assertNotIn("gh workflow run pages-dashboard.yml", briefing)

    def test_pages_deploy_waits_for_the_artifact_upload_job(self) -> None:
        workflow = (ROOT / ".github/workflows/pages-dashboard.yml").read_text(encoding="utf-8")
        build, deploy = workflow.split("\n  deploy:\n", 1)
        self.assertIn("uses: actions/upload-pages-artifact@v5", build)
        self.assertNotIn("uses: actions/deploy-pages", build)
        self.assertIn("    needs: publish\n", deploy)
        self.assertIn("    timeout-minutes: 15\n", deploy)
        self.assertIn("uses: actions/deploy-pages@v5", deploy)
        self.assertIn("url: ${{ steps.deployment.outputs.page_url }}", deploy)
        self.assertNotIn("upload-pages-artifact", deploy)
        self.assertNotIn("continue-on-error", deploy)

    def test_pages_build_preserves_environment_scoped_configuration(self) -> None:
        workflow = (ROOT / ".github/workflows/pages-dashboard.yml").read_text(encoding="utf-8")
        build = workflow.split("\n  deploy:\n", 1)[0]
        self.assertIn("    environment:\n      name: github-pages\n", build)
        self.assertIn("  group: news-monitor-pages\n  cancel-in-progress: false", build)

    def test_briefing_hands_prepared_report_to_a_dependent_delivery_job(self) -> None:
        workflow = (ROOT / ".github/workflows/news-briefing.yml").read_text(encoding="utf-8")
        prepare, deliver = workflow.split("\n  deliver:\n", 1)
        self.assertIn("uses: actions/upload-pages-artifact@v5", prepare)
        self.assertIn("name: briefing-state", prepare)
        self.assertIn("include-hidden-files: true", prepare)
        self.assertIn("Record failed report preparation", prepare)
        self.assertNotIn("uses: actions/deploy-pages", prepare)
        self.assertIn("    needs: build-and-send\n", deliver)
        self.assertIn("Restore prepared report state", deliver)
        self.assertIn("needs.build-and-send.outputs.revision", deliver)
        self.assertNotIn("steps.guard.outputs", deliver)
        self.assertIn("needs: [build-and-send, deliver, telegram-daily]", deliver)
        self.assertLess(deliver.index("uses: actions/deploy-pages@v5"), deliver.index("Record report finish after notification"))
        self.assertNotIn("python slack_notify.py", workflow)
        self.assertIn("Record report finish after notification", deliver)
        self.assertIn("git push origin HEAD:main", deliver)

    def test_briefing_retries_reuse_generated_reports_without_forcing_resends(self) -> None:
        workflow = (ROOT / ".github/workflows/news-briefing.yml").read_text(encoding="utf-8")
        self.assertIn('RESUME_GENERATED_REPORT: "true"', workflow)
        self.assertIn("github.event.inputs.force_slack_send == 'true'", workflow)
        self.assertIn("github.event.inputs.backfill_only != 'true'", workflow)

    def test_manual_dashboard_refresh_skips_report_and_pages_pipeline(self) -> None:
        workflow = (ROOT / ".github/workflows/dashboard-refresh.yml").read_text(encoding="utf-8")
        self.assertIn("python refresh_dashboard_news.py", workflow)
        self.assertIn("REPORT_SLOT: live", workflow)
        self.assertIn('      - "refresh_dashboard_news.py"', workflow)
        self.assertNotIn("npm run build", workflow)
        self.assertNotIn("send_slack", workflow)
        self.assertNotIn("pages", workflow.lower())

    def test_public_dashboard_refresh_is_narrow_and_rate_limited(self) -> None:
        edge = (
            ROOT / "supabase/functions/dashboard-api/index.ts"
        ).read_text(encoding="utf-8")
        frontend = (ROOT / "frontend/src/liveData.js").read_text(encoding="utf-8")
        app = (ROOT / "frontend/src/main.jsx").read_text(encoding="utf-8")

        self.assertIn("isPublicDashboardRefreshRequest", edge)
        self.assertIn('workflow === "dashboard-refresh.yml"', edge)
        self.assertIn('periodReports === "none"', edge)
        self.assertIn("!booleanInput(payload.send_slack)", edge)
        self.assertIn("DASHBOARD_PUBLIC_REFRESH_COOLDOWN_MINUTES", edge)
        self.assertIn('"https://incarmarketing.github.io"', edge)
        self.assertIn("{ allowAnonymous }", frontend)
        self.assertIn('workflows[0] === "dashboard-refresh.yml"', app)

    def test_public_dashboard_snapshot_is_read_only_and_live_first(self) -> None:
        edge = (
            ROOT / "supabase/functions/dashboard-api/index.ts"
        ).read_text(encoding="utf-8")
        frontend = (ROOT / "frontend/src/liveData.js").read_text(encoding="utf-8")

        self.assertIn("isPublicDashboardSnapshotRequest", edge)
        self.assertIn('action === "snapshot" && isAllowedPublicRefreshOrigin(origin)', edge)
        self.assertNotIn('action === "rest" && isAllowedPublicRefreshOrigin(origin)', edge)
        self.assertIn('dashboardApi(config, null, "snapshot"', frontend)
        self.assertIn('{ allowAnonymous: true }', frontend)
        self.assertIn("await loadStaticOperationalStatus()", frontend)
        self.assertIn('dataLoadWarnings: ["database_unavailable"]', frontend)
        self.assertIn('Deno.env.get("SUPABASE_PUBLISHABLE_KEYS")', edge)
        self.assertIn('Deno.env.get("SUPABASE_PUBLISHABLE_KEY")', edge)

    def test_all_browser_edge_functions_accept_publishable_keys(self) -> None:
        for function_name in (
            "dashboard-api",
            "trigger-news-collection",
            "analyze-scraps",
            "generate-risk-response",
            "generate-press-release",
        ):
            source = (
                ROOT / "supabase/functions" / function_name / "index.ts"
            ).read_text(encoding="utf-8")
            self.assertIn("SUPABASE_PUBLISHABLE_KEYS", source, function_name)

        deploy = (
            ROOT / ".github/workflows/deploy-supabase-functions.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("analyze-scraps", deploy)
        self.assertIn("generate-risk-response", deploy)
        self.assertIn("generate-press-release", deploy)
        self.assertIn("refresh-market-data", deploy)
        self.assertIn("--no-verify-jwt", deploy)
        self.assertIn("supabase@3", deploy)
        self.assertIn('--remote="$SUPABASE_PROJECT_REF"', deploy)
        self.assertIn("--yes", deploy)

    def test_public_key_cannot_dispatch_arbitrary_workflows(self) -> None:
        source = (
            ROOT / "supabase/functions/trigger-news-collection/index.ts"
        ).read_text(encoding="utf-8")
        auth_start = source.index("function isAllowedRequest")
        auth_end = source.index("function isAllowedApiKey")
        auth_section = source[auth_start:auth_end]
        # A public key may only run the deduplicated watchdog or the read-only health check.
        self.assertIn('if (action !== "watchdog" && action !== "health") return false;', auth_section)
        self.assertIn('req.headers.get("x-scheduler-secret")', auth_section)

    def test_operational_edge_calls_have_timeouts_and_bounded_retries(self) -> None:
        for function_name in ("dashboard-api", "trigger-news-collection"):
            source = (
                ROOT / "supabase/functions" / function_name / "index.ts"
            ).read_text(encoding="utf-8")
            self.assertIn("githubRequestTimeoutMs = 10000", source, function_name)
            self.assertIn("supabaseRequestTimeoutMs = 8000", source, function_name)
            self.assertIn("githubDispatchAttempts = 2", source, function_name)
            self.assertIn("new AbortController()", source, function_name)
            self.assertIn("isTransientStatus", source, function_name)

    def test_market_refresh_is_bounded_and_closes_stale_runs(self) -> None:
        source = (
            ROOT / "supabase/functions/refresh-market-data/index.ts"
        ).read_text(encoding="utf-8")
        self.assertIn("const PROVIDER_TIMEOUT_MS = 8000", source)
        self.assertIn("const REQUEST_INTERVAL_MS = 1100", source)
        self.assertIn("const PEER_CHUNK_COUNT = 3", source)
        self.assertIn("function selectWatchlist", source)
        self.assertIn("async function closeStaleRuns", source)
        self.assertIn("async function claimMinuteRun", source)
        self.assertIn('error.code === "23505"', source)
        self.assertIn('reason: "minute_already_handled"', source)
        self.assertIn('status: "failed"', source)

    def test_dashboard_snapshot_isolates_optional_query_failures(self) -> None:
        source = (
            ROOT / "supabase/functions/dashboard-api/index.ts"
        ).read_text(encoding="utf-8")
        self.assertIn("Promise.allSettled", source)
        self.assertIn("request_failed", source)
        self.assertIn('!Array.isArray(data.articles)', source)
        self.assertIn('warnings.some((warning) => warning.startsWith("articles_"))', source)
        self.assertIn('error: "snapshot_articles_failed", warnings }, 502', source)

        migration = (
            ROOT / "supabase/migrations/20260824100000_track_market_refresh_cron.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("private.refresh_hantu_market_data_cron", migration)
        self.assertIn("'x-market-refresh-secret', refresh_secret", migration)
        self.assertIn("timeout_milliseconds := 45000", migration)
        self.assertIn("news-monitor-market-refresh-regular", migration)

    def test_all_operational_workflows_have_a_bounded_runtime(self) -> None:
        for workflow in (ROOT / ".github/workflows").glob("*.yml"):
            text = workflow.read_text(encoding="utf-8")
            if "runs-on:" not in text:
                continue
            self.assertIn("timeout-minutes:", text, workflow.name)

    def test_edge_deploy_fails_loudly_when_credentials_are_missing(self) -> None:
        deploy = (
            ROOT / ".github/workflows/deploy-supabase-functions.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("Validate Edge Function deploy secrets", deploy)
        self.assertIn("exit 1", deploy)
        self.assertNotIn("deploy skipped", deploy)

    def test_browser_requests_have_a_bounded_wait_time(self) -> None:
        live_data = (ROOT / "frontend/src/liveData.js").read_text(encoding="utf-8")
        app = (ROOT / "frontend/src/main.jsx").read_text(encoding="utf-8")
        self.assertIn("REQUEST_TIMEOUT_MS", live_data)
        self.assertIn("fetchWithTimeout", live_data)
        self.assertIn('new Error("request_timeout")', live_data)
        self.assertIn("supabaseApiHeaders", live_data)
        self.assertNotIn('Authorization: `Bearer ${config.anon_key}`', live_data)
        api = (ROOT / "supabase/functions/dashboard-api/index.ts").read_text(encoding="utf-8")
        self.assertNotIn("https://api.github.com", app)
        self.assertIn("loadGithubWorkflowHealth", live_data)
        self.assertIn('"workflow_health"', live_data)
        self.assertIn("githubRequestTimeoutMs = 10000", api)
        self.assertIn("}, githubRequestTimeoutMs)", api)

    def test_every_static_report_publish_receives_dart_credentials(self) -> None:
        for workflow_name in ("pages-dashboard.yml", "news-briefing.yml"):
            workflow = (ROOT / ".github/workflows" / workflow_name).read_text(encoding="utf-8")
            publish_steps = workflow.split("run: python publish_report.py")
            self.assertGreaterEqual(len(publish_steps), 2, workflow_name)
            publish_env = publish_steps[1][:5000]
            self.assertIn("DART_API_KEY:", publish_env, workflow_name)
            self.assertIn("DART_CORP_CODE:", publish_env, workflow_name)

if __name__ == "__main__":
    unittest.main()


class WatchDependencyTests(unittest.TestCase):
    """The watch installs a short package list; it must stay enough and in step."""

    @staticmethod
    def pins(name: str) -> dict[str, str]:
        rows = (ROOT / name).read_text(encoding="utf-8").splitlines()
        return dict(row.split("==", 1) for row in rows if row.strip() and not row.startswith("#"))

    def test_watch_packages_are_a_pinned_subset_of_the_full_list(self) -> None:
        full, watch = self.pins("requirements.txt"), self.pins("requirements-watch.txt")
        self.assertNotIn("google-generativeai", watch)
        for package, version in watch.items():
            self.assertEqual(full.get(package), version, package)

    def test_watch_workflow_installs_and_caches_the_watch_list(self) -> None:
        source = (ROOT / ".github/workflows/negative-watch.yml").read_text(encoding="utf-8")
        self.assertIn("pip install -r requirements-watch.txt", source)
        self.assertIn("cache-dependency-path: requirements-watch.txt", source)
        self.assertNotIn("-r requirements.txt", source)

    @unittest.skipUnless(importlib.util.find_spec("feedparser"), "the watch packages are not installed here")
    def test_watch_modules_import_without_the_gemini_sdk(self) -> None:
        # Sync External Cron runs this file with only its own packages; the watch import check
        # needs the watch packages and runs in the full test environment.
        code = ("import sys; sys.modules['google'] = None; sys.modules['google.generativeai'] = None; "
                "import negative_watch, telegram_notify, job_ledger, ops_alert")
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])

