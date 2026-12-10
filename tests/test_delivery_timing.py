"""Fault-injection tests: all reads, notifications and timers are local doubles."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import archiver
import negative_watch as watch
import news_collector
import publish_report
import report_recovery
import report_window
import run_once
import schedule_guard
import slack_notify
import supabase_store as store

KST = report_window.KST
RELEASE = datetime(2026, 12, 10, 13, tzinfo=KST)


class WatchRecoveryTests(unittest.TestCase):
    def test_missing_delivery_history_never_authorizes_a_repeat_slack_alert(self):
        with patch.dict(os.environ, {"NEGATIVE_WATCH_REQUIRE_DB_LOG": "true"}), \
                patch.object(watch, "notification_already_sent", side_effect=requests.Timeout()) as lookup:
            with self.assertRaises(requests.Timeout):
                watch.filter_unsent_negative_articles([{"title": "company", "link": "https://news.invalid/1"}], set())
            self.assertTrue(lookup.call_args.kwargs["strict"])

    def test_recovery_rechecks_after_waiting_and_uses_last_success(self):
        with (
            patch.object(watch, "now_kst", return_value=RELEASE + timedelta(minutes=6)),
            patch.object(store, "is_enabled", return_value=True),
            patch.object(store, "request") as request,
        ):
            request.return_value.json.return_value = [{"scanned_at": "2026-12-10T03:49:00Z"}]
            self.assertTrue(watch.recovery_needed("2026-12-10T04:00:00.000Z"))
            self.assertEqual(watch.effective_minutes_back(10), 18)
            self.assertIn("status=in.(success,alert_sent)", request.call_args.args[1])
            request.return_value.json.return_value = [{"scanned_at": "2026-12-10T13:02:00+09:00"}]
            self.assertFalse(watch.recovery_needed("2026-12-10T04:00:00.000Z"))
            with self.assertRaises(ValueError):
                watch.recovery_needed("2026-12-10T04:10:00.000Z")

    def test_slow_scan_does_not_shift_checkpoint_forward(self):
        article = {"pub_date": (RELEASE - timedelta(minutes=10)).isoformat()}
        self.assertTrue(watch.is_within_minutes(article, 10, started=RELEASE))
        self.assertFalse(watch.is_within_minutes(article, 9, started=RELEASE))
        with patch.object(watch, "load_latest_negative_watch_run", side_effect=requests.Timeout()), \
                patch.dict(os.environ, {"NEGATIVE_WATCH_MAX_CATCHUP_MINUTES": "1440"}):
            self.assertEqual(watch.effective_minutes_back(10, RELEASE), 1440)

    def test_timeout_after_commit_only_retries_unconfirmed_rows(self):
        rows = [{"article_hash": key, "report_slot": "watch", "window_end": RELEASE.isoformat(),
                 "category": "own", "tone": "negative", "alert_eligible": True} for key in "abc"]
        saved = [{**rows[0], "window_end": "2026-12-10T04:00:00Z"},
                 {**rows[1], "window_end": "2026-12-10T04:02:00Z"}]
        with (
            patch.object(store, "resolve_stored_article_aliases", return_value=rows),
            patch.object(store.time, "sleep"),
            patch.object(store, "request", side_effect=[
                requests.ReadTimeout(), Mock(json=Mock(return_value=saved)), Mock(),
            ]) as request,
        ):
            store.save_news_article_rows(rows)
        self.assertEqual([c.args[0] for c in request.call_args_list], ["POST", "GET", "POST"])
        self.assertEqual(json.loads(request.call_args.kwargs["data"]), [rows[-1]])

    def test_permanent_db_error_does_not_retry(self):
        rows = [{"article_hash": "a", "report_slot": "watch", "window_end": RELEASE.isoformat()}]
        with patch.object(store, "resolve_stored_article_aliases", return_value=rows), \
                patch.object(store, "request", side_effect=requests.HTTPError("permission denied")) as request:
            with self.assertRaises(requests.HTTPError):
                store.save_news_article_rows(rows)
        request.assert_called_once()


class ReportTimingTests(unittest.TestCase):
    def test_prepared_edition_always_checks_slack_before_posting(self):
        report = {"date": "2026-12-10", "timestamp": RELEASE.isoformat(), "window": {"slot": "13"}}
        with (
            patch.dict(os.environ, {"VERIFY_DAILY_EDITION": "true"}, clear=True),
            patch.object(slack_notify, "load_latest_daily", return_value=report),
            patch.object(slack_notify, "teams_enabled", return_value=False),
            patch.object(slack_notify, "maybe_send_ai_usage_alert"),
            patch.object(slack_notify, "notification_already_sent", return_value=True),
            patch.object(slack_notify, "post_to_slack") as post,
        ):
            slack_notify.send_daily()
            post.assert_not_called()

    def test_kst_boundaries_and_stale_inputs(self):
        for slot in ("08", "13", "18"):
            due = RELEASE.replace(hour=int(slot))
            for offset in (-15, -5, 0, 12):
                self.assertEqual(schedule_guard.preparation_cutoff(
                    "2026-12-10", slot, due + timedelta(minutes=offset)), due)
            self.assertIsNone(schedule_guard.preparation_cutoff("2026-12-10", slot, due - timedelta(minutes=16)))
            self.assertIsNone(schedule_guard.preparation_cutoff("2026-12-09", slot, due))
        self.assertIsNone(schedule_guard.preparation_cutoff("2026-12-10", "07", RELEASE.replace(hour=7)))

    def test_period_release_waits_until_seven_even_after_early_wakeup(self):
        cutoff = datetime(2027, 2, 1, 7, tzinfo=KST)
        start = cutoff - timedelta(minutes=3)
        with patch.object(schedule_guard, "datetime") as clock, patch.object(schedule_guard.time, "sleep") as sleep:
            clock.now.side_effect = [start, start, cutoff - timedelta(seconds=2), cutoff]
            schedule_guard.wait_for_release("2027-02-01", "07")
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [180, 2])

    def test_partial_or_early_archive_is_not_a_complete_issue(self):
        run = {"report_date": "2026-12-10", "report_slot": "13", "metrics": {"total_after_cluster": 2}}
        with (
            patch.dict(os.environ, {"RESUME_GENERATED_REPORT": "true", "REPORT_SLOT": "13"}, clear=True),
            patch.object(archiver, "today_kst", return_value=RELEASE.date()),
            patch.object(store, "load_report_run_archives", return_value=[run]),
            patch.object(publish_report, "supabase_run_to_archive", return_value={"articles": [{}]}) as convert,
        ):
            run["timestamp"] = "2026-12-10T12:59:00+09:00"
            self.assertFalse(report_recovery.restore_generated_daily_report())
            convert.assert_not_called()
            run["timestamp"] = "2026-12-10T13:00:01+09:00"
            self.assertFalse(report_recovery.restore_generated_daily_report())
            convert.assert_called_once()

    def test_missed_prewarm_does_not_block_primary(self):
        for status in ("failed", "started"):
            rows = [{"status": status, "last_seen_at": "2026-12-10T12:59:00+09:00"}]
            with patch.object(schedule_guard, "supabase_select", return_value=rows):
                self.assertFalse(schedule_guard.slot_recently_failed("2026-12-10", "13", RELEASE))

    def test_no_generation_before_cutoff_and_slow_archive_failure_is_optional(self):
        start = RELEASE - timedelta(minutes=10)
        events = []
        with (
            patch.dict(os.environ, {"REPORT_SLOT": "13", "PREPARE_FOR": "2026-12-10"}, clear=True),
            patch.object(run_once, "datetime") as clock,
            patch.object(run_once.time, "sleep", side_effect=lambda seconds: events.append(seconds)),
            patch.object(publish_report, "prepare_history", side_effect=OSError("offline")),
            patch.object(run_once, "prepare_press_cache", return_value={}) as warm,
            patch.object(run_once, "restore_generated_daily_report", return_value=False),
            patch.object(run_once, "collect_news", side_effect=lambda **kwargs: events.append("collect") or ["late"]),
            patch.object(run_once, "run_briefing", side_effect=lambda articles: events.extend(articles)),
            patch.object(schedule_guard, "github_output") as output,
        ):
            clock.now.side_effect = [start, start, RELEASE]
            run_once.main()
            self.assertEqual(warm.call_args.args[0]["end"], RELEASE)
        self.assertEqual(events, [600, "collect", "late"])
        output.assert_not_called()

    def test_final_pass_reloads_lists_current_articles_and_transient_failures(self):
        source = {"name": "press"}
        urls = ["old", "in-window", "failed"]

        def search(*, reader, sources=None):
            return [reader(source, url) for url in urls]

        window = {"start": RELEASE.replace(hour=8), "end": RELEASE}
        with (
            patch.object(news_collector, "datetime") as clock,
            patch.object(news_collector, "OWN_PRESS_SEARCH_SOURCES", [source]),
            patch.object(news_collector, "TRADE_PRESS_SOURCES", []),
            patch.object(news_collector, "parse_pub_date", side_effect=lambda value: value),
            patch.object(news_collector, "fetch_own_press_search_news", side_effect=search),
            patch.object(news_collector, "fetch_trade_press_news", return_value=[]),
            patch.object(news_collector, "fetch_trade_press_article") as fetch,
        ):
            clock.now.return_value = RELEASE - timedelta(minutes=10)
            fetch.side_effect = [{"pub_date": window["start"] - timedelta(minutes=1)},
                                 {"pub_date": window["start"]}, None]
            cache = news_collector.prepare_press_cache(window)
            self.assertEqual(list(cache), [("press", "old")])
            urls.append("late")
            fetch.reset_mock(side_effect=True)
            news_collector._read_press(cache)
            self.assertEqual([c.args[1] for c in fetch.call_args_list], ["in-window", "failed", "late"])

    def test_parallel_publishers_keep_both_original_orders(self):
        sources = [{"name": name} for name in ("one", "two", "three")]
        def fetch(*, reader, sources):
            return [sources[0]["name"]]
        with (
            patch.object(news_collector, "TRADE_PRESS_SOURCES", sources[:2]),
            patch.object(news_collector, "OWN_PRESS_SEARCH_SOURCES", sources[::-1]),
            patch.object(news_collector, "fetch_trade_press_news", side_effect=fetch),
            patch.object(news_collector, "fetch_own_press_search_news", side_effect=fetch),
        ):
            self.assertEqual(news_collector._read_press({}), (["one", "two"], ["three", "two", "one"]))

    def test_slot_files_take_precedence_over_legacy_files_without_loading_other_days(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(archiver, "ARCHIVE_DIR", Path(directory)):
            payload = {"date": "2026-12-10", "window": {"slot": "08"}}
            for suffix in ("", "-08"):
                Path(directory, f"2026-12-10{suffix}.json").write_text(json.dumps({**payload, "key": suffix}))
            Path(directory, "2026-12-09.json").write_text("{}")
            with patch.object(archiver, "load_archive", wraps=archiver.load_archive) as load:
                self.assertEqual(archiver.load_day(RELEASE.date())["key"], "-08")
                self.assertEqual(load.call_count, 2)

    def test_link_must_serve_the_fresh_edition_before_sending(self):
        report = {"date": "2026-12-10", "timestamp": RELEASE.isoformat(), "window": {"slot": "13"}}
        previous = {**report, "timestamp": "2026-12-10T12:00:00+09:00"}
        marker = report_window.edition_marker(report)
        with patch.object(archiver, "load_day", return_value=None):
            _, stable, html = publish_report.render_archive_report(report)
            self.assertEqual(stable, "daily/2026-12-10-13.html")
            self.assertIn(marker, html.split("</head>")[0])
        with (
            patch.dict(os.environ, {"REQUIRE_REPORT_LINK_OK": "true"}),
            patch.object(slack_notify.requests, "get", side_effect=[
                Mock(status_code=404), Mock(status_code=200, text=report_window.edition_marker(previous)),
                Mock(status_code=200, text=marker),
            ]) as get,
            patch.object(slack_notify.time, "sleep"),
        ):
            slack_notify.verify_public_report_link("https://reports.invalid/page", expected_marker=marker)
            self.assertEqual(get.call_count, 3)
