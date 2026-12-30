from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import negative_watch as watch
import period_edition
import report_window
import report_link
import supabase_store as store
import telegram_notify as telegram


STAMP = "2026-12-10T09:03:00+09:00"
ARTICLE = {"title": "테스트 제목", "source": "테스트신문", "link": "https://example.org/story",
           "_alert_freshness": {"eligible": True}, "body": "internal text", "summary": "not sent"}
TITLE = watch.alert_title_for_article(ARTICLE)
KEY = store.notification_dedupe_key("negative_alert", TITLE, channel="telegram")
ENV = {"TELEGRAM_BOT_TOKEN": "123:mock_only", "TELEGRAM_CHAT_ID": "-123"}
KEY_DAILY = store.notification_dedupe_key("daily_report", "언론 동향 2026-12-10 08", channel="telegram")


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.enterContext(patch.object(store, "is_enabled", return_value=True))
        self.history = self.enterContext(patch.object(store, "recent_telegram_alerts", return_value=[]))
        self.coverage = self.enterContext(patch.object(store, "telegram_coverage_rows", return_value=[]))
        self.claim = self.enterContext(patch.object(store, "claim_telegram_alert", return_value=True))
        self.finish = self.enterContext(patch.object(store, "complete_telegram_alert"))
        self.post = self.enterContext(patch.object(telegram.requests, "post"))
        self.post.return_value.status_code = 200
        self.post.return_value.json.return_value = {
            "ok": True, "result": {"message_id": 45, "chat": {"id": -123}}}

    def test_publisher_copy_does_not_resend_a_pending_or_sent_portal_alert(self):
        portal = "https://news.google.com/rss/articles/previous"
        candidate = {TITLE: {**ARTICLE, "alias_links": [portal]}}
        for status in ("success", "pending", "unknown"):
            self.history.return_value = [{"dedupe_key": "old", "link_url": portal, "status": status}]
            if status == "success":
                telegram.notify(candidate, STAMP, required=True)
            else:
                with self.assertRaises(RuntimeError):
                    telegram.notify(candidate, STAMP, required=True)
        self.claim.assert_not_called()
        self.post.assert_not_called()

    def test_missing_or_incomplete_settings_do_not_touch_history_or_send(self):
        for env in ({}, {"TELEGRAM_BOT_TOKEN": "123:example"}, {**ENV, "TELEGRAM_CHAT_ID": "@public"}):
            with patch.dict(os.environ, env, clear=True):
                telegram.notify({TITLE: ARTICLE}, STAMP)
        self.history.assert_not_called()
        self.post.assert_not_called()

    def test_only_public_fields_and_article_button(self):
        telegram.notify({TITLE: ARTICLE}, STAMP)
        self.post.assert_called_once()
        kwargs = self.post.call_args.kwargs
        self.assertFalse(kwargs["allow_redirects"])
        payload = kwargs["json"]
        self.assertEqual(payload["chat_id"], "-123")
        self.assertIn("테스트신문", payload["text"])
        self.assertIn("09:03", payload["text"])
        self.assertIn(ARTICLE["title"], payload["text"])
        self.assertEqual(payload["reply_markup"]["inline_keyboard"][0][0]["url"], ARTICLE["link"])
        self.assertNotIn("internal text", str(payload))
        self.assertNotIn("not sent", str(payload))
        self.assertNotIn("parse_mode", payload)
        self.finish.assert_called_once_with(KEY, "success", "")

    def test_reposted_story_still_alerts_and_names_the_first_story(self):
        old = {"title": "국감 뭇매 맞은 인카금융서비스 대표 친인척 회사 차입", "source": "뉴스필드", "link": "https://newsfield.net/1", "pub_date": "2026-12-02T04:22:00+00:00"}
        copy = {**ARTICLE, "title": old["title"], "source": "브런치", "pub_date": "2026-12-09T23:00:00+00:00"}
        with tempfile.TemporaryDirectory() as folder, patch.object(store, "load_own_headlines", return_value=[old]):
            path = Path(folder) / "candidates.json"
            with patch.dict(os.environ, {"TELEGRAM_CANDIDATES_PATH": str(path)}):
                watch.stage_telegram_candidates([copy], STAMP)
            telegram.notify(json.loads(path.read_text(encoding="utf-8"))["candidates"], STAMP)
        sent = self.post.call_args.kwargs["json"]
        self.assertIn("재게시", sent["text"])
        self.assertEqual(sent["reply_markup"]["inline_keyboard"][1],
                         [{"text": "먼저 나온 기사 보기", "url": "https://newsfield.net/1"}])

    def test_only_verified_coverage_is_linked_and_no_extra_alert_is_sent(self):
        self.coverage.return_value = [{"title": "a"}, {"title": "b"}]
        selection = ".".join(["2026-12-08", "2026-12-09", "a" * 32, "b" * 32, "c" * 32])
        with patch.object(telegram.subprocess, "run", return_value=Mock(stdout=json.dumps([[TITLE, selection]]))) as run:
            telegram.notify({TITLE: ARTICLE}, STAMP)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", run.call_args.kwargs["env"])
        self.assertNotIn("internal text", run.call_args.kwargs["input"])
        self.post.assert_called_once()
        buttons = self.post.call_args.kwargs["json"]["reply_markup"]["inline_keyboard"][0]
        self.assertEqual([b["text"] for b in buttons], ["기사 원문 보기", "관련 보도 3건", "모니터링 열기"])
        self.assertTrue(buttons[1]["url"].endswith("&related=" + selection))
        self.assertNotIn("related=", buttons[2]["url"])

    def test_coverage_failure_or_unverified_count_does_not_interrupt_delivery(self):
        self.coverage.side_effect = requests.ReadTimeout()
        telegram.notify({TITLE: {**ARTICLE, "_cluster_size": 99}}, STAMP)
        buttons = self.post.call_args.kwargs["json"]["reply_markup"]["inline_keyboard"][0]
        self.assertEqual([b["text"] for b in buttons], ["기사 원문 보기", "모니터링 열기"])
        self.finish.assert_called_once_with(KEY, "success", "")

    def test_duplicate_does_not_lookup_coverage(self):
        self.claim.return_value = False
        telegram.notify({TITLE: ARTICLE}, STAMP)
        self.coverage.assert_not_called()
        self.post.assert_not_called()

    def test_one_group_test_is_labeled_and_does_not_touch_the_ledger(self):
        telegram.send_group_test()
        self.post.assert_called_once()
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["chat_id"], ENV["TELEGRAM_CHAT_ID"])
        self.assertTrue(payload["text"].startswith("[테스트]"))
        self.assertIn("실제 부정기사가 아닙니다", payload["text"])
        self.assertEqual(payload["reply_markup"]["inline_keyboard"][0][0]["text"], "모니터링 열기")
        self.history.assert_not_called()
        self.claim.assert_not_called()
        self.finish.assert_not_called()

    def test_group_test_rejects_private_id_and_never_retries_unknown_result(self):
        with patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "123"}), self.assertRaises(SystemExit):
            telegram.send_group_test()
        self.post.assert_not_called()
        self.post.side_effect = requests.ReadTimeout()
        with self.assertRaisesRegex(SystemExit, "delivery_unconfirmed"):
            telegram.send_group_test()
        self.post.assert_called_once()

    def test_group_card_is_one_photo_with_two_real_buttons(self):
        card = Mock()
        card.read_bytes.return_value = b"test image"
        self.post.return_value.json.return_value["result"]["photo"] = [{"width": 1152}]
        telegram.send_group_test(card=card)
        self.post.assert_called_once()
        self.assertTrue(self.post.call_args.args[0].endswith("/sendPhoto"))
        params = self.post.call_args.kwargs
        self.assertEqual(params["files"]["photo"][:2], ("incar-radar.png", b"test image"))
        self.assertTrue(params["data"]["caption"].startswith("[테스트]"))
        buttons, = json.loads(params["data"]["reply_markup"])["inline_keyboard"]
        self.assertEqual([b["text"] for b in buttons], ["기사 원문 보기", "모니터링 열기"])
        self.assertIn("fntimes.com", buttons[0]["url"])
        self.assertIn("section=monitoring", buttons[1]["url"])
        self.history.assert_not_called()
        self.finish.assert_not_called()

    def test_daily_preview_is_not_a_negative_alert_or_a_scheduled_send(self):
        self.post.return_value.json.return_value["result"]["photo"] = [{"width": 1152}]
        card = Mock()
        card.read_bytes.return_value = b"daily"
        telegram.send_daily_test(card, "2026-12-10-13")
        self.post.assert_called_once()
        params = self.post.call_args.kwargs
        self.assertTrue(self.post.call_args.args[0].endswith("/sendPhoto"))
        self.assertEqual(params["files"]["photo"][:2], ("incar-news.png", b"daily"))
        self.assertEqual(params["data"]["caption"], "[테스트] 일일 언론 동향 · 2026.12.10 13:00")
        report, monitor = json.loads(params["data"]["reply_markup"])["inline_keyboard"][0]
        self.assertEqual(report["text"], "보고서 열기")
        self.assertTrue(report["url"].endswith("/reports/daily/2026-12-10-13.html"))
        self.assertTrue(monitor["url"].endswith("/dashboard.html?section=monitoring"))
        self.history.assert_not_called()
        self.claim.assert_not_called()
        self.finish.assert_not_called()

    def test_daily_preview_invalid_or_unconfirmed_is_never_retried(self):
        card = Mock()
        for edition in ("2026-12-10-00", "../2026-12-10-08", "2026-02-31-13"):
            with self.assertRaises(ValueError):
                telegram.send_daily_test(card, edition)
        self.post.assert_not_called()
        with self.assertRaisesRegex(SystemExit, "delivery_unconfirmed"):
            telegram.send_daily_test(card, "2026-12-10-08")
        self.post.assert_called_once()

    def published_daily(self, stamp=STAMP):
        report = {"date": "2026-12-10", "timestamp": stamp,
                  "window": {"slot": "08", "end": "2026-12-10T08:00:00+09:00"}}
        clock = self.enterContext(patch.object(telegram, "datetime", wraps=datetime))
        clock.now.return_value = datetime.fromisoformat(stamp)
        self.enterContext(patch.object(Path, "read_text", return_value=json.dumps(report)))
        get = self.enterContext(patch.object(report_link.requests, "get"))
        get.return_value = Mock(status_code=200, text=report_window.edition_marker(report))
        self.enterContext(patch.object(telegram.time, "sleep"))
        return get

    def test_delivery_target_uses_scheduled_hour_and_only_logs_new_receipts(self):
        self.published_daily("2026-12-10T08:02:00+09:00")
        self.claim.side_effect = [True, True, False]
        with (patch.object(store, "notification_already_sent", return_value=True),
              patch("builtins.print") as logged):
            for second in (0, 1, 2):
                telegram.datetime.now.return_value = datetime.fromisoformat(f"2026-12-10T08:05:0{second}+09:00")
                telegram.send_daily("2026-12-10-08")
        timings = [c.args[0] for c in logged.call_args_list if "Daily delivery" in c.args[0]]
        self.assertEqual(len(timings), 2)
        self.assertIn("(on time): generated +120.0s, Telegram accepted +300.0s", timings[0])
        self.assertIn("(late): generated +120.0s, Telegram accepted +301.0s", timings[1])
        self.assertEqual(self.post.call_count, 2)

    def test_daily_group_uses_verified_edition_and_its_own_reservation(self):
        get = self.published_daily()
        card = Mock()
        card.read_bytes.return_value = b"\x89PNG\r\n\x1a\nexample"
        self.post.return_value.json.return_value["result"]["photo"] = [{}]
        self.enterContext(patch.object(store, "notification_already_sent", return_value=True))
        self.claim.side_effect = [True, False]
        telegram.send_daily("2026-12-10-08", card)
        telegram.send_daily("2026-12-10-08", card)
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs["files"]["photo"][0], "incar-news.png")
        data = self.post.call_args.kwargs["data"]
        self.assertNotIn("caption", data)
        buttons = json.loads(data["reply_markup"])["inline_keyboard"][0]
        self.assertTrue(buttons[0]["url"].endswith("2026-12-10-08.html"))
        self.assertTrue(get.call_args.args[0].startswith(buttons[0]["url"] + "?v="))
        self.assertTrue(buttons[1]["url"].endswith("dashboard.html?section=monitoring"))
        self.assertEqual(self.claim.call_args.kwargs["message_type"], "daily_report")
        self.finish.assert_called_once_with("telegram:daily_report:언론 동향 2026-12-10 08", "success", "")

    def test_unconfirmed_report_reservation_is_not_sent_again_or_counted(self):
        self.published_daily()
        self.claim.return_value = False
        with patch.object(store, "notification_already_sent", return_value=False) as receipt:
            with self.assertRaisesRegex(RuntimeError, "no confirmed receipt"):
                telegram.send_daily("2026-12-10-08")
        self.assertEqual(receipt.call_args.kwargs["channel"], "telegram")
        self.post.assert_not_called()

    def period_fixture(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(period_edition, "ARCHIVES", folder))
        self.enterContext(patch.object(period_edition, "CARDS", folder))
        clock = self.enterContext(patch.object(telegram, "datetime", wraps=datetime))
        clock.now.return_value = datetime.fromisoformat(STAMP)
        self.enterContext(patch.object(telegram.time, "sleep"))
        get = self.enterContext(patch.object(report_link.requests, "get"))
        self.post.return_value.json.return_value["result"]["photo"] = [{}]
        for kind, key, start, end in (("weekly", "2026-11-30", "2026-11-30", "2026-12-06"),
                                      ("monthly", "2026-11", "2026-11-01", "2026-11-30")):
            name = f"{kind}-{key}"
            meta = {"id": name, "label": period_edition.LABELS[kind], "start": start, "end": end,
                    "stats": [{"name": "당사 언급", "value": 9, "change": "이전 +3건"}],
                    "summary": "당사 언급 9건", "stories": [ARTICLE], "note": ""}
            html = period_edition.save_edition(folder / f"{name}.html", '<head></head><main class="sheet"></main>', meta)
            if kind == "weekly":
                _, stamp = period_edition.read_cover(html, name)
                (folder / f"{stamp}.png").write_bytes(b"\x89PNG\r\n\x1a\nexample")
        get.side_effect = lambda url, **kwargs: Mock(status_code=200, text=(
            folder / ("weekly-2026-11-30.html" if "/weekly/" in url else "monthly-2026-11.html")
        ).read_text(encoding="utf-8"))
        return get

    def test_weekly_and_monthly_use_separate_receipts(self):
        self.period_fixture()
        self.claim.side_effect = [True, False, True, False]
        with patch.object(store, "notification_already_sent", return_value=True):
            for period, month in (("weekly", ""), ("monthly", "2026-11")):
                telegram.send_period(period, month)
                telegram.send_period(period, month)
        self.assertEqual(self.post.call_count, 2)
        weekly, monthly = [call.kwargs for call in self.post.call_args_list]
        # 카드 그림에 기간·요약이 있으므로 사진 아래 글은 보내지 않는다. 그림이 없을 때만 글로 보낸다.
        self.assertFalse(weekly["data"].get("caption"))
        self.assertIn("photo", weekly["files"])
        buttons = json.loads(weekly["data"]["reply_markup"])["inline_keyboard"][0]
        self.assertTrue(buttons[0]["url"].endswith("/weekly/2026-11-30.html"))
        self.assertIn("테스트 제목", monthly["json"]["text"])
        self.assertTrue(monthly["json"]["reply_markup"]["inline_keyboard"][0][0]["url"].endswith("/monthly/2026-11.html"))
        self.assertEqual([c.args[0] for c in self.finish.call_args_list],
                         ["telegram:weekly_report:주간 언론 동향 2026-12-07",
                          "telegram:monthly_report:월간 언론 동향 2026-11"])

    def test_period_must_match_deployed_edition_before_reservation(self):
        get = self.period_fixture()
        get.side_effect = None
        get.return_value = Mock(status_code=200, text="previous edition")
        with self.assertRaisesRegex(RuntimeError, "stale or missing edition"):
            telegram.send_period("weekly")
        self.claim.assert_not_called()
        self.post.assert_not_called()

    def test_unconfirmed_alert_is_not_resent_or_reclassified_as_success(self):
        for status in ("pending", "unknown", "failed"):
            self.history.return_value = [{"dedupe_key": KEY, "status": status}]
            with self.assertRaisesRegex(RuntimeError, "not confirmed"):
                telegram.notify({TITLE: ARTICLE}, STAMP, required=True)
        self.post.assert_not_called()

    def test_retired_channels_have_no_sender(self):
        # Slack and Teams were retired for Telegram; no module may post to them again.
        import importlib.util
        root = Path(__file__).resolve().parents[1]
        self.assertIsNone(importlib.util.find_spec("slack_notify"))
        for path in root.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("hooks.slack.com", text, path.name)
            self.assertNotIn("webhook.office.com", text, path.name)
        self.post.assert_not_called()

    def test_daily_wrong_slot_stale_link_or_future_must_never_send(self):
        get = self.published_daily()
        for edition in ("2026-12-10-13", "2026-12-09-08", "2026-12-10-07", "../../08"):
            with self.assertRaises(ValueError):
                telegram.send_daily(edition)
        get.return_value.text = "stale public report"
        with self.assertRaises(RuntimeError):
            telegram.send_daily("2026-12-10-08")
        self.claim.assert_not_called()
        self.post.assert_not_called()

    def test_daily_no_photo_falls_back_before_delivery_not_on_ambiguous_response(self):
        self.published_daily()
        self.post.side_effect = requests.ReadTimeout("ambiguous")
        with self.assertRaisesRegex(RuntimeError, "delivery_unconfirmed"):
            telegram.send_daily("2026-12-10-08")
        self.post.assert_called_once()
        self.assertIn("reply_markup", self.post.call_args.kwargs["json"])
        self.assertEqual(self.finish.call_args.args[1:], ("unknown", "delivery_unconfirmed:read_timeout"))

    def test_clear_temporary_failures_are_retried_within_the_run_then_left_reclaimable(self):
        self.published_daily()
        busy = Mock(status_code=502, **{"json.return_value": {"ok": False, "error_code": 502}})
        self.post.side_effect = [busy, busy, busy]
        with patch.object(telegram.time, "sleep") as sleep, self.assertRaisesRegex(RuntimeError, "api_502"):
            telegram.send_daily("2026-12-10-08")
        self.assertEqual(self.post.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [10, 30])
        # Still reclaimable: the next scheduled recovery run may try again.
        self.assertEqual([call.args[2] for call in self.finish.call_args_list], ["retry:api_502"] * 3)

    def test_unconfirmed_delivery_is_held_and_never_resent_automatically(self):
        self.published_daily()
        self.claim.return_value = False
        with patch.object(store, "notification_already_sent", return_value=False), \
                self.assertRaisesRegex(RuntimeError, "held"):
            telegram.send_daily("2026-12-10-08")
        self.post.assert_not_called()

    def test_operator_confirmation_releases_one_held_delivery(self):
        self.published_daily()
        with patch.dict(os.environ, {"TELEGRAM_OPERATOR_CONFIRMED_MISSING": "true", "GITHUB_ACTOR": "jinwoo"}), \
                patch.object(store, "release_held_telegram_alert", return_value=True) as release:
            telegram.send_daily("2026-12-10-08")
        release.assert_called_once_with(KEY_DAILY, operator="jinwoo")
        self.assertEqual(self.post.call_count, 1)
        with patch.dict(os.environ, {"TELEGRAM_OPERATOR_CONFIRMED_MISSING": ""}), \
                patch.object(store, "release_held_telegram_alert") as release:
            telegram.send_daily("2026-12-10-08")
        release.assert_not_called()

    def test_daily_explicit_rejection_requires_reclaim_before_retry(self):
        self.published_daily()
        self.post.side_effect = [requests.ConnectTimeout(), self.post.return_value]
        telegram.send_daily("2026-12-10-08")
        self.assertEqual([c.kwargs["retry"] for c in self.claim.call_args_list], [False, True])
        self.assertEqual(self.finish.call_args_list[0].args[2], "retry:connect_timeout")
        self.assertEqual(self.finish.call_args.args[1], "success")

    def test_no_resend_on_known_success_or_uncertain_result_or_duplicate_claim(self):
        for status in ("success", "pending", "unknown", "failed"):
            self.history.return_value = [{"dedupe_key": KEY, "status": status, "error": "api_403"}]
            telegram.notify({TITLE: ARTICLE}, STAMP)
        self.history.return_value = [{"dedupe_key": "old", "link_url": ARTICLE["link"], "status": "success"}]
        telegram.notify({TITLE: ARTICLE}, STAMP)
        self.claim.assert_not_called()
        self.history.return_value = []
        self.claim.return_value = False
        telegram.notify({TITLE: ARTICLE}, STAMP)
        self.post.assert_not_called()

    def test_rate_limited_retries_once_with_new_eligibility_check(self):
        self.post.return_value.json.return_value = {"ok": False, "error_code": 429}
        telegram.notify({TITLE: ARTICLE}, STAMP)
        self.finish.assert_called_with(KEY, "failed", "retry:api_429")
        self.history.return_value = [{"dedupe_key": KEY, "status": "failed", "error": "retry:api_429"}]
        telegram.notify({}, STAMP)
        self.post.assert_called_once()
        telegram.notify({TITLE: ARTICLE}, STAMP)
        self.assertTrue(self.claim.call_args.kwargs["retry"])
        self.finish.assert_called_with(KEY, "failed", "api_429")

    def test_unknown_delivery_and_invalid_response_do_not_log_secrets(self):
        self.post.side_effect = [requests.ReadTimeout("https://api.telegram.org/bot123:mock_only/..."),
                                 Mock(status_code=200, **{"json.return_value": {"ok": True}})]
        with patch("builtins.print") as output:
            for kind in ("read_timeout", "http_200_unexpected_result"):
                telegram.notify({TITLE: ARTICLE}, STAMP)
                # The kind of uncertainty is recorded; the request URL (with the token) never is.
                self.finish.assert_called_with(KEY, "unknown", f"delivery_unconfirmed:{kind}")
            self.assertNotIn("mock_only", str(output.call_args_list) + str(self.finish.call_args_list))

    def test_each_uncertain_outcome_is_recorded_by_kind(self):
        reset = requests.ConnectionError("Connection aborted while reading")
        refused = requests.ConnectionError(
            requests.urllib3.exceptions.MaxRetryError(None, "/", requests.urllib3.exceptions.NewConnectionError(None, "refused")))
        html = Mock(status_code=502, **{"json.side_effect": ValueError("<html>")})
        rejected = Mock(status_code=200, **{"json.return_value": {"ok": False, "error_code": 400}})
        self.assertEqual(telegram.retryable("connect_failed"), True)
        for outcome, expected in ((reset, ("unknown", "delivery_unconfirmed:connection_lost")),
                                  (refused, ("failed", "connect_failed")),
                                  (html, ("unknown", "delivery_unconfirmed:http_502_not_json")),
                                  (rejected, ("failed", "api_400"))):
            self.post.side_effect = [outcome]
            self.assertEqual(telegram._deliver("1:t", "-1", "sendMessage", json={}), expected)

    def test_distinct_articles_and_repeated_url(self):
        second = {**ARTICLE, "link": "javascript:bad()", "title": "another"}
        with patch.object(telegram.time, "sleep"):
            telegram.notify({TITLE: ARTICLE, "corrected": ARTICLE, "another": second}, STAMP)
        self.assertEqual(self.post.call_count, 2)
        self.assertNotIn("reply_markup", self.post.call_args.kwargs["json"])


class TelegramStoreTests(unittest.TestCase):
    @patch.object(store, "request")
    def test_a_later_success_keeps_the_earlier_failure_in_history(self, request):
        earlier = {"at": "2026-12-14T09:02:44Z", "status": "unknown", "error": "delivery_unconfirmed:http_502_not_json"}
        request.return_value.json.side_effect = [[{"provider_response": {"attempts": [earlier]}}], [{"dedupe_key": KEY}]]
        store.complete_telegram_alert(KEY, "success", "")
        patch_call = request.call_args_list[-1]
        self.assertEqual(patch_call.args[0], "PATCH")
        self.assertIn("status=eq.pending", patch_call.args[1])
        attempts = json.loads(patch_call.kwargs["data"])["provider_response"]["attempts"]
        self.assertEqual([item["status"] for item in attempts], ["unknown", "success"])
        self.assertEqual(attempts[0]["error"], "delivery_unconfirmed:http_502_not_json")

    @patch.object(store, "request")
    def test_history_lookup_failure_never_blocks_recording_the_result(self, request):
        request.side_effect = [RuntimeError("read failed"), Mock(**{"json.return_value": [{"dedupe_key": KEY}]})]
        store.complete_telegram_alert(KEY, "failed", "retry:api_502")
        self.assertEqual(request.call_args.args[0], "PATCH")

    @patch.object(store, "request")
    def test_operator_release_only_touches_unconfirmed_or_stale_reservations(self, request):
        request.return_value.json.side_effect = [[], [{"dedupe_key": KEY}], [], []]
        self.assertTrue(store.release_held_telegram_alert(KEY, operator="jinwoo"))
        patches = [call for call in request.call_args_list if call.args[0] == "PATCH"]
        self.assertEqual(len(patches), 2)
        self.assertIn("status=eq.unknown", patches[0].args[1])
        self.assertIn("status=eq.pending&sent_at=lt.", patches[1].args[1])
        for call in patches:
            self.assertNotIn("success", call.args[1])
            body = json.loads(call.kwargs["data"])
            self.assertEqual((body["status"], body["error"]), ("failed", "retry:operator_confirmed_missing"))
            self.assertEqual(body["provider_response"]["attempts"][-1]["operator"], "jinwoo")
        request.return_value.json.side_effect = [[], [], [], []]
        self.assertFalse(store.release_held_telegram_alert(KEY, operator="jinwoo"))

    @patch.object(store, "request")
    def test_isolated_claim_and_guarded_updates(self, request):
        request.return_value.json.return_value = []
        store.recent_telegram_alerts()
        self.assertIn("channel=eq.telegram", request.call_args.args[1])
        self.assertNotEqual(KEY, store.notification_dedupe_key("negative_alert", TITLE, channel="slack"))
        self.assertFalse(store.claim_telegram_alert(KEY, TITLE, "text", "link", retry=False))
        self.assertIn("ignore-duplicates", request.call_args.kwargs["headers"]["Prefer"])
        self.assertEqual(json.loads(request.call_args.kwargs["data"])["channel"], "telegram")
        request.return_value.json.return_value = [{"dedupe_key": KEY}]
        self.assertTrue(store.claim_telegram_alert(KEY, TITLE, "text", "link", retry=True))
        self.assertIn("channel=eq.telegram&status=eq.failed", request.call_args.args[1])
        store.complete_telegram_alert(KEY, "success")
        self.assertIn("channel=eq.telegram&status=eq.pending", request.call_args.args[1])


class TelegramHandoffTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / "handoff.json"
        self.output = directory / "output"
        self.enterContext(patch.dict(os.environ, {"TELEGRAM_CANDIDATES_PATH": str(self.path),
                                                 "GITHUB_OUTPUT": str(self.output)}, clear=True))

    def test_no_stale_or_recovered_slack_articles_in_handoff(self):
        watch.stage_telegram_candidates([{"_watch_source": "alert_state"},
                                         {"_alert_freshness": {"eligible": False}}], STAMP)
        self.assertFalse(self.path.exists())
        self.assertFalse(self.output.exists())

    def run_watch(self, *, already_sent=False):
        lookup = Mock(return_value=already_sent)
        with patch.object(watch.news_collector, "configure_context_rules_from_supabase"), \
                patch.multiple(watch, load_dotenv=Mock(), effective_minutes_back=Mock(return_value=10),
                    is_active_time=Mock(return_value=True), collect_recent_company_news=Mock(return_value=[]),
                    analyze_watch_articles=Mock(return_value=([], {})), load_article_observation_index=Mock(return_value={}),
                    collect_recent_db_negatives=Mock(return_value=[]), apply_classification_feedback_to_articles=Mock(),
                    persist_watch_articles=Mock(), persist_negative_articles=Mock(), persist_risk_response_drafts=Mock(),
                    merge_negative_candidates=Mock(return_value=[ARTICLE]), notification_already_sent=lookup,
                    negative_alert_link_already_sent=Mock(return_value=False),
                    finish_watch_run=Mock()):
            watch.main()
        for call in lookup.call_args_list:
            self.assertEqual(call.kwargs["channel"], "telegram")

    def test_only_unsent_eligible_articles_reach_the_telegram_worker(self):
        self.run_watch(already_sent=True)
        self.assertFalse(self.path.exists())
        self.run_watch()
        self.assertIn("telegram_ready=true", self.output.read_text())
        with patch.object(telegram, "notify") as notify:
            telegram.main()
            candidates = notify.call_args.args[0]
            self.assertEqual(list(candidates), [TITLE])
            self.assertNotIn("body", candidates[TITLE])
            self.assertTrue(notify.call_args.kwargs["required"])

    def test_handoff_failure_is_visible(self):
        with patch.object(Path, "write_text", side_effect=OSError("write failure")):
            with self.assertRaisesRegex(RuntimeError, "handoff failed"):
                self.run_watch()
        self.assertFalse(self.output.exists())

    def test_dry_run_does_not_stage_delivery(self):
        os.environ["NEGATIVE_WATCH_DRY_RUN"] = "true"
        self.run_watch()
        self.assertFalse(self.path.exists())

    def test_telegram_secrets_only_available_to_dedicated_steps(self):
        root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
        for path in root.glob("*.y*ml"):
            content = path.read_text(encoding="utf-8")
            if path.name in {"telegram-chat-id.yml", "telegram-sample.yml", "telegram-daily-test.yml"}:
                self.assertIn("github.ref == 'refs/heads/main'", content)
                self.assertIn("workflow_dispatch", content)
                self.assertIn(f"[{path.stem}]", content)
                self.assertIn("secrets.TELEGRAM_BOT_TOKEN", content)
                if path.name != "telegram-chat-id.yml":
                    self.assertIn("secrets.TELEGRAM_CHAT_ID", content)
                    self.assertIn("github.run_attempt == '1'", content)
                    self.assertNotIn("negative_watch.py", content)
                    if path.name == "telegram-daily-test.yml":
                        self.assertIn("send_daily_test(", content)
                        self.assertNotIn("send_group_test", content)
                        self.assertNotIn("schedule:", content)
                else:
                    self.assertNotIn("TELEGRAM_CHAT_ID", content)
                self.assertNotIn("SLACK_", content)
                self.assertNotIn("SUPABASE_", content)
                continue
            if path.name == "telegram-daily.yml":
                content, step = content.split("- name: Verify public edition and deliver to Telegram once")
                self.assertIn("github.ref == 'refs/heads/main'", content)
                self.assertIn("name: briefing-state", content)
                self.assertIn("workflow_call:", content)
                self.assertNotIn("  push:", content)
                self.assertIn("briefing-state/data/daily/$EDITION.json", content)
                self.assertIn("--published", content)
                self.assertNotIn("SLACK_", step)
                self.assertIn("secrets.TELEGRAM_BOT_TOKEN", step)
                self.assertIn("secrets.TELEGRAM_CHAT_ID", step)
            if path.name == "news-briefing.yml":
                build, rest = content.split("\n  telegram-daily:\n")
                handoff, delivery = rest.split("\n  deliver:\n")
                self.assertIn("uses: ./.github/workflows/telegram-daily.yml", handoff)
                self.assertIn("needs: build-and-send", handoff)
                self.assertIn('["08","13","18"]', handoff)
                self.assertIn("needs.build-and-send.outputs.notify == 'true'", handoff)
                self.assertIn("inputs.backfill_only != true", build)
                self.assertNotIn("SLACK_", handoff)
                before, period = delivery.split("- name: Deliver period report via Telegram")
                step, after = period.split("- name: Record report finish after notification")
                self.assertIn("secrets.TELEGRAM_BOT_TOKEN", step)
                content = build + before + after
            if path.name == "reviewed-alert-recovery.yml":
                content, step = content.split("- name: Recover reviewed unsent alerts")
                self.assertIn("secrets.TELEGRAM_BOT_TOKEN", step)
            if path.name == "negative-watch.yml":
                content, ops = content.split("- name: Alert operators when Supabase is unreachable")
                self.assertIn("if: failure()", ops)
                self.assertIn("python ops_alert.py github-fallback", ops)
                self.assertIn("secrets.TELEGRAM_OPS_CHAT_ID", ops)
                self.assertNotIn("TELEGRAM_CHAT_ID", ops.replace("TELEGRAM_OPS_CHAT_ID", ""))
                content, step = content.split("- name: Deliver Telegram negative alerts")
                self.assertIn("!cancelled() && steps.watch.outputs.telegram_ready", step)
                self.assertNotIn("continue-on-error: true", step)
                self.assertIn("secrets.TELEGRAM_BOT_TOKEN", step)
                self.assertIn("secrets.TELEGRAM_CHAT_ID", step)
                self.assertNotIn("SLACK_", step)
            self.assertNotIn("secrets.TELEGRAM_", content)
