import os
import unittest
from datetime import datetime
from unittest import mock

import requests

import ops_alert

ENV = {
    "SUPABASE_URL": "https://db.invalid",
    "SUPABASE_SERVICE_ROLE_KEY": "service",
    "TELEGRAM_BOT_TOKEN": "123:secret",
    "TELEGRAM_OPS_CHAT_ID": "-100ops",
    "RUN_URL": "https://github.com/incarmarketing/news-monitor/actions/runs/1",
}


def at(minute):
    return datetime(2026, 12, 15, 9, minute, tzinfo=ops_alert.KST)


class Response:
    def __init__(self, ok=True, status_code=200, body=None):
        self.ok, self.status_code, self._body = ok, status_code, body or {"ok": True}

    def json(self):
        return self._body


@mock.patch.dict(os.environ, ENV, clear=False)
class GithubFallbackTests(unittest.TestCase):
    def test_reachable_supabase_leaves_the_alert_to_the_health_check(self):
        with mock.patch.object(requests, "get", return_value=Response()), \
                mock.patch.object(requests, "post") as post:
            self.assertEqual(ops_alert.github_fallback(at(2)), "supabase_reachable")
        post.assert_not_called()

    def test_unreachable_supabase_sends_one_message_to_the_operator_chat(self):
        with mock.patch.object(requests, "get", side_effect=requests.ConnectionError("down")), \
                mock.patch.object(requests, "post", return_value=Response()) as post:
            self.assertEqual(ops_alert.github_fallback(at(2)), "sent")
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["chat_id"], "-100ops")
        self.assertIn("Supabase 응답 없음", body["text"])
        self.assertIn("/actions/runs/1", body["text"])

    def test_later_failures_in_the_hour_are_throttled(self):
        with mock.patch.object(requests, "get") as get, mock.patch.object(requests, "post") as post:
            self.assertEqual(ops_alert.github_fallback(at(10)), "hourly_throttle")
        get.assert_not_called()
        post.assert_not_called()

    def test_a_refused_send_raises_without_the_token(self):
        with mock.patch.object(requests, "get", return_value=Response(ok=False, status_code=503)), \
                mock.patch.object(requests, "post", side_effect=requests.ConnectionError(ENV["TELEGRAM_BOT_TOKEN"])):
            with self.assertRaises(RuntimeError) as raised:
                ops_alert.github_fallback(at(2))
        self.assertNotIn("secret", str(raised.exception))
        self.assertIsNone(raised.exception.__cause__)


if __name__ == "__main__":
    unittest.main()
