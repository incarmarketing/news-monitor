import unittest
from unittest.mock import patch

from tools import telegram_setup


class TelegramSetupTests(unittest.TestCase):
    def test_only_exact_bot_command_in_supported_direct_chat_or_group(self):
        command = "/check_123@test_bot"
        message = {"text": command, "chat": {"id": -120, "type": "supergroup"}}
        updates = [
            {"message": message},
            {"message": {**message, "chat": {"id": 1, "type": "channel"}}},
            {"message": {**message, "chat": {"id": 2, "type": "private"}, "text": "/start"}},
            {"message": {**message, "chat": {"id": 3, "type": "group"}, "forward_origin": {"id": 1}}},
        ]
        self.assertEqual(list(telegram_setup.matching_chats(updates, command)), [-120])

    @patch("tools.telegram_setup.sys.stdin.isatty", return_value=True)
    @patch("tools.telegram_setup.getpass.getpass", return_value="123:mock_only")
    @patch("tools.telegram_setup.secrets.token_hex", return_value="abc")
    @patch("builtins.print")
    def test_consent_required_for_test_message(self, output, *_):
        for answer, sent in [("", False), ("y", True)]:
            chat = {"id": -123, "type": "group", "title": "Test"}
            replies = [{"username": "example_bot"}, {"url": ""},
                       [{"message": {"chat": chat, "text": "/check_abc@example_bot"}}],
                       {"message_id": 8, "chat": chat}]
            with patch.object(telegram_setup, "api", side_effect=replies) as api, \
                    patch("builtins.input", side_effect=["", answer]):
                telegram_setup.setup()
                self.assertEqual(api.call_count, 4 if sent else 3)
                if sent:
                    self.assertEqual(api.call_args.args[1], "sendMessage")
                    self.assertEqual(api.call_args.kwargs["chat_id"], -123)
                self.assertNotIn("123:mock_only", str(output.call_args_list))
                self.assertIn("TELEGRAM_CHAT_ID = -123", str(output.call_args_list))
