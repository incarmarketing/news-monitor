import os
import unittest
from unittest.mock import patch

from tools import telegram_setup


class TelegramReplyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:mock_only"}, clear=True))
        self.enterContext(patch.object(telegram_setup.time, "time", return_value=2000))
        self.api = self.enterContext(patch.object(telegram_setup, "api"))
        self.chat = {"id": -432101, "type": "group"}
        self.message = {"text": "/chatid@Example_Bot", "date": 1999, "message_id": 12,
                        "chat": self.chat, "from": {"is_bot": False}}

    def test_replies_once_to_latest_request_in_same_group_no_logging(self):
        self.api.side_effect = [
            {"username": "example_bot"}, {"url": ""},
            [{"message": {**self.message, "text": "/chatid", "message_id": 11}},
             {"message": self.message}],
            {"chat": self.chat, "message_id": 13},
        ]
        with patch("builtins.print") as output:
            telegram_setup.reply_with_chat_id("group")
        self.assertNotIn("mock_only", str(output.call_args_list))
        self.assertNotIn(str(self.chat["id"]), str(output.call_args_list))
        self.assertEqual(self.api.call_count, 4)
        self.assertNotIn("offset", self.api.call_args_list[2].kwargs)
        params = self.api.call_args.kwargs
        self.assertEqual(params["chat_id"], self.chat["id"])
        self.assertEqual(params["reply_parameters"]["message_id"], 12)
        self.assertIn(str(self.chat["id"]), params["text"])

    def test_ignores_unrelated_commands_old_posts_and_other_chats(self):
        updates = [{"message": {**self.message, **change}} for change in [
            {"text": "/start"}, {"text": "/chatid@wrong_bot"}, {"date": 100},
            {"forward_origin": {"type": "user"}}, {"from": {"is_bot": True}},
            {"chat": {"id": 42, "type": "private"}},
        ]]
        self.assertFalse(telegram_setup.requested_messages(updates, "example_bot", "group", 2000))

    def test_abstains_on_ambiguous_request_or_membership_only(self):
        for updates in [[{"message": self.message}, {"message": {**self.message, "chat": {**self.chat, "id": -5}}}],
                        [{"my_chat_member": {"date": 1998, "chat": self.chat,
                                             "new_chat_member": {"status": "member"}}}]]:
            self.api.reset_mock()
            self.api.side_effect = [{"username": "example_bot"}, {"url": ""}, updates]
            with self.assertRaises(SystemExit):
                telegram_setup.reply_with_chat_id("group")
            self.assertEqual(self.api.call_count, 3)

    def test_leaves_webhook_alone(self):
        self.api.side_effect = [{"username": "example_bot"}, {"url": "https://example.org/bot"}]
        with self.assertRaisesRegex(SystemExit, "webhook"):
            telegram_setup.reply_with_chat_id("group")
        self.assertEqual(self.api.call_count, 2)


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
