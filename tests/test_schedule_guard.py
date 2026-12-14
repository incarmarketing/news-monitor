from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import schedule_guard


def kst_datetime(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=schedule_guard.KST)


class ScheduleGuardTests(unittest.TestCase):
    def test_sunday_morning_daily_slot_is_due(self) -> None:
        self.assertEqual(schedule_guard.due_daily_slots(kst_datetime(2026, 5, 31, 8, 3)), ["08"])

    def test_missed_daily_slots_remain_due_until_done(self) -> None:
        self.assertEqual(schedule_guard.due_daily_slots(kst_datetime(2026, 5, 31, 13, 5)), ["08", "13"])
        self.assertEqual(schedule_guard.due_daily_slots(kst_datetime(2026, 5, 31, 18, 5)), ["08", "13", "18"])

    def test_daily_slots_never_include_period_report(self) -> None:
        self.assertEqual(schedule_guard.due_daily_slots(kst_datetime(2026, 6, 1, 8, 3)), ["08"])
        self.assertTrue(schedule_guard.period_report_due(kst_datetime(2026, 6, 1, 8, 3)))

    def test_period_schedule_is_distinct_from_daily_watchdog(self) -> None:
        self.assertTrue(schedule_guard.is_period_schedule("15 22 * * *"))
        self.assertFalse(schedule_guard.is_period_schedule("15 23 * * *"))

    def test_marker_is_ignored_when_supabase_send_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "2026-05-31-08.txt"
            marker.write_text("completed_at=2026-05-31T08:00:00+09:00\n", encoding="utf-8")
            with patch.object(schedule_guard, "daily_report_succeeded", return_value=False):
                self.assertFalse(schedule_guard.slot_is_complete("2026-05-31", "08", marker))

    def test_supabase_report_and_slack_success_complete_slot_even_without_marker(self) -> None:
        with patch.object(schedule_guard, "daily_report_succeeded", return_value=True):
            self.assertTrue(schedule_guard.slot_is_complete("2026-05-31", "08", Path("missing.txt")))

    def test_report_without_slack_success_does_not_complete_slot(self) -> None:
        rows = [
            [{"run_key": "daily_report:2026-06-22:13"}],
            [],
            [],
        ]
        with patch.object(schedule_guard, "supabase_select", side_effect=rows):
            self.assertFalse(schedule_guard.daily_report_succeeded("2026-06-22", "13"))

    def test_report_with_slack_success_completes_slot(self) -> None:
        rows = [
            [{"run_key": "daily_report:2026-06-22:13"}],
            [],
            [{"id": 1}],
        ]
        with patch.object(schedule_guard, "supabase_select", side_effect=rows):
            self.assertTrue(schedule_guard.daily_report_succeeded("2026-06-22", "13"))

    def test_generated_job_with_slack_success_completes_slot(self) -> None:
        rows = [
            [],
            [{"run_key": "daily_report:2026-06-22:13:generated"}],
            [{"id": 1}],
        ]
        with patch.object(schedule_guard, "supabase_select", side_effect=rows):
            self.assertTrue(schedule_guard.daily_report_succeeded("2026-06-22", "13"))

    def test_period_completion_is_scoped_to_current_kst_day(self) -> None:
        now = kst_datetime(2026, 6, 1, 8, 3)
        with patch.object(schedule_guard, "supabase_select", return_value=[{"id": 1}]) as select:
            self.assertTrue(schedule_guard.period_reports_succeeded(now))

        queries = [call.args[1] for call in select.call_args_list]
        self.assertTrue(any("message_type=eq.weekly_report" in query for query in queries))
        self.assertTrue(any("message_type=eq.monthly_report" in query for query in queries))
        for query in queries:
            self.assertIn("sent_at=gte.", query)
            self.assertIn("sent_at=lt.", query)
            self.assertNotIn("title=eq.", query)

    def test_old_period_success_does_not_complete_current_period(self) -> None:
        now = kst_datetime(2026, 6, 1, 8, 3)
        with patch.object(schedule_guard, "supabase_select", return_value=[]):
            self.assertFalse(schedule_guard.period_reports_succeeded(now))

    def test_cancelled_report_does_not_activate_failure_cooldown(self) -> None:
        rows = [[{
            "status": "cancelled",
            "last_seen_at": "2026-06-22T13:05:00+09:00",
            "finished_at": "2026-06-22T13:05:00+09:00",
        }]]
        with (
            patch.object(schedule_guard, "supabase_select", side_effect=rows),
            patch.dict("os.environ", {"REPORT_FAILURE_COOLDOWN_MINUTES": "30"}, clear=False),
        ):
            self.assertFalse(schedule_guard.slot_recently_failed("2026-06-22", "13", kst_datetime(2026, 6, 22, 13, 10)))

    def test_failed_report_activates_failure_cooldown(self) -> None:
        rows = [[{
            "status": "failed",
            "last_seen_at": "2026-06-22T13:05:00+09:00",
            "finished_at": "2026-06-22T13:05:00+09:00",
        }]]
        with (
            patch.object(schedule_guard, "supabase_select", side_effect=rows),
            patch.dict("os.environ", {"REPORT_FAILURE_COOLDOWN_MINUTES": "30"}, clear=False),
        ):
            self.assertTrue(schedule_guard.slot_recently_failed("2026-06-22", "13", kst_datetime(2026, 6, 22, 13, 10)))


if __name__ == "__main__":
    unittest.main()


class HeldDeliveryTests(unittest.TestCase):
    """2026-12-14 18:00: three recovery runs skipped a held slot and all showed success."""

    def test_unconfirmed_or_stale_pending_delivery_is_held(self) -> None:
        old = "2026-12-14T09:02:40+00:00"
        with patch.object(schedule_guard, "supabase_select", return_value=[{"status": "unknown", "sent_at": old}]):
            self.assertTrue(schedule_guard.daily_delivery_held("2026-12-14", "18"))
        with patch.object(schedule_guard, "supabase_select", return_value=[{"status": "pending", "sent_at": old}]):
            self.assertTrue(schedule_guard.daily_delivery_held("2026-12-14", "18"))
        fresh = datetime.now(schedule_guard.timezone.utc).isoformat()
        with patch.object(schedule_guard, "supabase_select", return_value=[{"status": "pending", "sent_at": fresh}]):
            self.assertFalse(schedule_guard.daily_delivery_held("2026-12-14", "18"))
        with patch.object(schedule_guard, "supabase_select", side_effect=RuntimeError("db down")):
            self.assertFalse(schedule_guard.daily_delivery_held("2026-12-14", "18"))

    def test_a_held_slot_fails_the_recovery_run_instead_of_reporting_success(self) -> None:
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "MANUAL_REPORT_SLOT": "18", "MANUAL_PERIOD_REPORTS": "none"}
        with (
            patch.dict(schedule_guard.os.environ, env, clear=True),
            patch.object(schedule_guard, "slot_is_complete", return_value=False),
            patch.object(schedule_guard, "daily_delivery_held", return_value=True),
            patch.object(schedule_guard, "slot_recently_failed", return_value=True) as cooldown,
            patch.object(schedule_guard, "github_output") as output,
            patch("builtins.print") as printed,
            self.assertRaises(SystemExit) as stopped,
        ):
            schedule_guard.begin()
        self.assertEqual(stopped.exception.code, 1)
        self.assertIn(("should_run", "false"), [call.args for call in output.call_args_list])
        self.assertIn("confirmed_missing", str(printed.call_args_list))
        cooldown.assert_not_called()

    def test_a_delivered_or_open_slot_is_unchanged(self) -> None:
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "MANUAL_REPORT_SLOT": "18", "MANUAL_PERIOD_REPORTS": "none"}
        for complete, held, expected in ((True, False, "false"), (False, False, "true")):
            with (
                patch.dict(schedule_guard.os.environ, env, clear=True),
                patch.object(schedule_guard, "slot_is_complete", return_value=complete),
                patch.object(schedule_guard, "daily_delivery_held", return_value=held),
                patch.object(schedule_guard, "slot_recently_failed", return_value=False),
                patch.object(schedule_guard, "github_output") as output,
            ):
                schedule_guard.begin()
            self.assertIn(("should_run", expected), [call.args for call in output.call_args_list])

    def test_scheduled_fallback_still_runs_another_open_slot_before_reporting_a_hold(self) -> None:
        now = kst_datetime(2026, 12, 14, 18, 15)
        with (
            patch.object(schedule_guard, "slot_is_complete", return_value=False),
            patch.object(schedule_guard, "daily_delivery_held", side_effect=lambda day, slot: slot == "18"),
            patch.object(schedule_guard, "slot_recently_failed", return_value=False),
            patch.object(schedule_guard, "github_output") as output,
        ):
            schedule_guard.begin_daily_schedule(now, "15 9 * * *")
        self.assertIn(("kst_hour", "08"), [call.args for call in output.call_args_list])
        with (
            patch.object(schedule_guard, "slot_is_complete", side_effect=lambda day, slot, marker: slot != "18"),
            patch.object(schedule_guard, "daily_delivery_held", return_value=True),
            patch.object(schedule_guard, "github_output"),
            self.assertRaises(SystemExit),
        ):
            schedule_guard.begin_daily_schedule(now, "15 9 * * *")
