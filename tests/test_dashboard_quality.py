from __future__ import annotations

import unittest
from unittest.mock import patch

import dashboard_builder


class DashboardQualityTests(unittest.TestCase):
    def test_cutover_requires_telegram_receipt_without_rewriting_slack_history(self) -> None:
        telegram = {"channel": "telegram", "status": "success", "message_type": "daily_report",
                    "title": "daily report 2026-12-11 08",
                    "link_url": "https://incarmarketing.github.io/news-monitor/reports/daily/2026-12-11-08.html"}
        slack = {**telegram, "channel": "slack"}
        reports = [{"report_date": "2026-12-11", "report_slot": "08"}]
        self.assertFalse(dashboard_builder.invalid_notification_report_history([telegram], reports))
        self.assertTrue(dashboard_builder.invalid_notification_report_history([slack], reports))
        for status in ("pending", "unknown", "failed"):
            self.assertTrue(dashboard_builder.invalid_notification_report_history(
                [{**telegram, "status": status}, slack], reports))
        archived = {**slack, "title": slack["title"].replace("12-11", "12-10"),
                    "link_url": slack["link_url"].replace("12-11", "12-10")}
        self.assertFalse(dashboard_builder.invalid_notification_report_history(
            [archived], [{"report_date": "2026-12-10", "report_slot": "08"}]))
        self.assertFalse(dashboard_builder.invalid_notification_report_history([telegram, slack], reports))
        self.assertFalse(dashboard_builder.invalid_duplicate_success_notifications([telegram, slack]))
        self.assertTrue(dashboard_builder.invalid_duplicate_success_notifications([telegram, telegram]))
        article = {**telegram, "message_type": "negative_alert", "link_url": "https://example.org/article"}
        self.assertFalse(dashboard_builder.invalid_notification_action_links([article]))
        self.assertTrue(dashboard_builder.invalid_notification_action_links([{**article, "channel": "slack"}]))

    def test_article_summary_falls_back_when_summary_is_only_title(self) -> None:
        article = {
            "title": "Insurance monitoring article title",
            "summary": "Insurance monitoring article title",
            "keyword": "insurance",
        }

        summary = dashboard_builder.article_summary(article, "industry", "neutral")

        self.assertNotEqual(summary, article["title"])
        self.assertTrue(dashboard_builder.is_usable_summary_line(summary, article["title"]))

    def test_ai_issue_summary_rejects_title_clone(self) -> None:
        title = "Agency recruiting competition becomes a market issue"
        group = {"members": [{"title": title, "summary": f"{title}."}]}

        self.assertEqual(dashboard_builder.clean_issue_summary(f"{title}.", group), "")

    def test_quality_checks_catch_report_window_and_notification_link_mismatch(self) -> None:
        articles = [
            {
                "date": "2026-06-06",
                "title": "AI diagnosis fraud expands in insurance claims",
                "source": "sample",
                "tone": "caution",
                "summary": "The article explains how AI-assisted insurance claim fraud is spreading.",
            }
        ]
        report_runs = [
            {
                "run_key": "2026-06-06-13",
                "report_date": "2026-06-06",
                "report_slot": "13",
                "window_label": "same day 07:00-13:00",
            }
        ]
        notifications = [
            {
                "id": 1,
                "message_type": "daily_report",
                "title": "daily report 2026-06-06 13",
                "link_url": "https://incarmarketing.github.io/news-monitor/reports/daily/2026-06-06-08.html",
                "status": "success",
            }
        ]

        quality = dashboard_builder.build_quality_checks(articles, report_runs, notifications)

        self.assertEqual(quality["status"], "fail")
        failed_names = {check["name"] for check in quality["checks"] if check["status"] != "ok"}
        self.assertIn("daily_report_windows", failed_names)
        self.assertIn("notification_report_links", failed_names)
        self.assertIn("notification_action_links", failed_names)
        self.assertIn("notification_report_history", failed_names)
        self.assertNotIn("current_day_summaries", failed_names)

    def test_quality_checks_pass_for_good_daily_records(self) -> None:
        articles = [
            {
                "date": "2026-06-06",
                "title": "Daily quality check sample article",
                "source": "sample",
                "tone": "neutral",
                "summary": "This sample has a distinct usable summary for the dashboard quality check.",
            }
        ]
        report_runs = [
            {
                "run_key": "2026-06-06-13",
                "report_date": "2026-06-06",
                "report_slot": "13",
                "window_label": dashboard_builder.EXPECTED_DAILY_WINDOWS["13"],
            }
        ]
        notifications = [
            {
                "id": 1,
                "message_type": "daily_report",
                "title": "daily report 2026-06-06 13",
                "link_url": "https://incarmarketing.github.io/news-monitor/reports/daily/2026-06-06-13.html?v=1",
                "status": "success",
            }
        ]

        quality = dashboard_builder.build_quality_checks(articles, report_runs, notifications)

        self.assertEqual(quality["status"], "ok")

    def test_quality_checks_catch_classification_guardrail_failures(self) -> None:
        articles = [
            {
                "date": "2026-06-06",
                "title": "Own company brand reputation leader article",
                "source": "sample",
                "category": "own",
                "tone": "caution",
                "summary": "The article says the company ranked first in brand reputation.",
            }
        ]

        with patch("dashboard_builder.analyzer.is_own_brand_reputation_leader_article", return_value=True), \
            patch("dashboard_builder.analyzer.is_non_insurance_financial_legal_noise_article", return_value=False), \
            patch("dashboard_builder.analyzer.is_own_article", return_value=True):
            quality = dashboard_builder.build_quality_checks(articles, [], [])

        failed_names = {check["name"] for check in quality["checks"] if check["status"] != "ok"}
        self.assertIn("classification_guardrails", failed_names)

    def test_classification_guardrails_accept_positive_own_brand_reputation(self) -> None:
        rows = [
            {
                "date": "2026-06-06",
                "title": "Own company brand reputation leader article",
                "source": "sample",
                "category": "own",
                "tone": "positive",
                "summary": "The article says the company ranked first in brand reputation.",
            }
        ]

        with patch("dashboard_builder.analyzer.is_own_brand_reputation_leader_article", return_value=True), \
            patch("dashboard_builder.analyzer.is_non_insurance_financial_legal_noise_article", return_value=False), \
            patch("dashboard_builder.analyzer.is_own_article", return_value=True):
            self.assertEqual(dashboard_builder.invalid_classification_guardrails(rows), [])

    def test_duplicate_success_notifications_only_flags_latest_daily_date(self) -> None:
        notifications = [
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-05 08",
                "status": "success",
                "sent_at": "2026-06-05T08:01:00+09:00",
            },
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-05 08",
                "status": "success",
                "sent_at": "2026-06-05T08:03:00+09:00",
            },
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-06 08",
                "status": "success",
                "sent_at": "2026-06-06T08:01:00+09:00",
            },
        ]

        self.assertEqual(dashboard_builder.invalid_duplicate_success_notifications(notifications), [])

    def test_duplicate_success_notifications_flags_current_daily_duplicates(self) -> None:
        notifications = [
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-06 08",
                "status": "success",
                "sent_at": "2026-06-06T08:01:00+09:00",
            },
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-06 08",
                "status": "success",
                "sent_at": "2026-06-06T08:03:00+09:00",
            },
        ]

        failures = dashboard_builder.invalid_duplicate_success_notifications(notifications)

        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["reason"], "duplicate_success_notification")

    def test_duplicate_success_notifications_ignores_forced_resend(self) -> None:
        notifications = [
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-06 08",
                "status": "success",
                "sent_at": "2026-06-06T08:01:00+09:00",
            },
            {
                "message_type": "daily_report",
                "title": "일일 언론 동향 2026-06-06 08 재발송 20260606080300",
                "dedupe_key": "daily_report:일일 언론 동향 2026-06-06 08:resend:20260606080300",
                "status": "success",
                "sent_at": "2026-06-06T08:03:00+09:00",
            },
        ]

        self.assertEqual(dashboard_builder.invalid_duplicate_success_notifications(notifications), [])


if __name__ == "__main__":
    unittest.main()
