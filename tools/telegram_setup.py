"""Telegram setup: interactive on a PC, or reply in the requesting chat from Actions."""

import getpass
import http.client
import json
import os
import re
import secrets
import sys
import time


class TelegramError(ValueError):
    pass


def api(token, method, **params):
    connection = http.client.HTTPSConnection("api.telegram.org", timeout=12)
    try:
        connection.request("POST", f"/bot{token}/{method}", json.dumps(params),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = json.loads(response.read())
        if response.status != 200 or data.get("ok") is not True:
            raise TelegramError(response.status)
        return data["result"]
    finally:
        connection.close()


def matching_chats(updates, command):
    matches = {}
    for update in updates:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if (message.get("text") == command and not message.get("forward_origin")
                and chat.get("type") in {"private", "group", "supergroup"}
                and type(chat.get("id")) is int):
            matches[chat["id"]] = chat
    return matches


def requested_messages(updates, username, destination, now):
    """Only accept a direct, recent request. Never infer a recipient from /start or a join."""
    kinds = {"group", "supergroup"} if destination == "group" else {"private"}
    commands = {"/chatid", f"/chatid@{username.lower()}"}
    matches = {}
    for update in updates:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        if (chat.get("type") not in kinds or type(chat.get("id")) is not int
                or (message.get("from") or {}).get("is_bot") is not False
                or message.get("forward_origin") or message.get("via_bot")
                or not 0 <= now - message.get("date", 0) <= 1800
                or str(message.get("text", "")).strip().lower() not in commands):
            continue
        matches[chat["id"]] = message
    return matches


def reply_with_chat_id(destination):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing or invalid.")
    if destination not in {"private", "group"}:
        raise SystemExit("Choose group or private.")
    bot = api(token, "getMe")
    if api(token, "getWebhookInfo").get("url"):
        raise SystemExit("The bot has an active webhook. No settings changed.")
    # Omit offset: this lookup must not consume updates or reset a webhook.
    updates = api(token, "getUpdates", limit=100, timeout=0)
    now = int(time.time())
    matches = requested_messages(updates, bot["username"], destination, now)
    if not matches:
        if len(updates) == 100:
            raise SystemExit("The pending update queue is full. No reply sent.")
        joined = any(
            item.get("date", 0) >= now - 1800
            and item.get("chat", {}).get("type") in {"group", "supergroup"}
            and item.get("new_chat_member", {}).get("status") in {"member", "administrator"}
            for item in (update.get("my_chat_member", {}) for update in updates)
        )
        if destination == "group" and joined:
            raise SystemExit("Recent group membership detected. Send /chatid@BotUsername after adding the bot.")
        raise SystemExit("Bot connected but no matching recent /chatid request was found.")
    if len(matches) != 1:
        raise SystemExit("Multiple chats requested an ID. No reply sent.")
    chat_id, message = next(iter(matches.items()))
    reply = api(
        token, "sendMessage", chat_id=chat_id, disable_notification=True,
        reply_parameters={"message_id": message["message_id"], "allow_sending_without_reply": False},
        text=f"이 대화방의 TELEGRAM_CHAT_ID입니다.\n<code>{chat_id}</code>\n\nGitHub 시크릿에 숫자와 앞의 - 기호를 그대로 등록하세요.",
        parse_mode="HTML",
        reply_markup={"inline_keyboard": [[{"text": "대화방 ID 복사", "copy_text": {"text": str(chat_id)}}]]},
    )
    if reply.get("chat", {}).get("id") != chat_id or not reply.get("message_id"):
        raise SystemExit("ID reply not confirmed. Check the chat before retrying.")
    print("Chat ID reply accepted by Telegram in the requesting chat.")


def setup():
    if not sys.stdin.isatty():
        print("이 도구는 PC의 터미널에서 직접 실행하세요.")
        return
    token = getpass.getpass("BotFather가 발급한 봇 토큰을 붙여넣고 Enter (화면에 표시되지 않음): ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        print("토큰 형식을 확인하세요.")
        return
    bot = api(token, "getMe")["username"]
    if api(token, "getWebhookInfo").get("url"):
        print("다른 서비스와 이미 연결된 봇입니다. 새 전용 봇을 만들어 주세요.")
        return
    command = f"/check_{secrets.token_hex(5)}@{bot}"
    print(f"\n@{bot} 봇과 대화를 시작하거나 이 봇을 수신할 그룹에 초대하세요.")
    print(f"수신할 대화방 한 곳에만 아래 한 줄을 그대로 보내세요.\n\n{command}\n")
    input("전송 후 여기서 Enter를 누르세요: ")
    chats = matching_chats(api(token, "getUpdates", timeout=3, limit=100), command)
    if len(chats) != 1:
        print("대화방을 하나로 확인하지 못했습니다. 전용 봇과 명령을 확인하고 다시 실행하세요.")
        return
    chat_id, chat = next(iter(chats.items()))
    name = chat.get("title") or chat.get("first_name") or "개인 대화"
    print(f"\n수신처: {name!r}\nTELEGRAM_CHAT_ID = {chat_id}")
    if input("이 대화방에 연결 확인 메시지 1건을 보낼까요? (y/N): ").strip().lower() == "y":
        result = api(token, "sendMessage", chat_id=chat_id,
                     text="[연결 테스트] 텔레그램 부정기사 알림 수신처입니다. 실제 경보가 아닙니다.")
        if result["chat"]["id"] != chat_id or not result.get("message_id"):
            raise ValueError("Unexpected Telegram response")
        print("테스트 메시지 전송 완료. 해당 대화방에서 수신을 확인하세요.")
    print("수신처가 맞으면 GitHub Actions Secrets에 TELEGRAM_CHAT_ID와 TELEGRAM_BOT_TOKEN을 등록하세요.")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--reply":
            reply_with_chat_id(sys.argv[2])
        else:
            setup()
    except (KeyboardInterrupt, EOFError):
        print("\n설정을 중단했습니다.")
    except TelegramError as error:
        raise SystemExit(f"Telegram API request rejected (HTTP {error.args[0]}).") from None
    except Exception:
        print("연결 실패: 토큰, 인터넷 연결, 봇의 대화방 참여 여부와 메시지 발송 권한을 확인하세요.")
        raise SystemExit(1) from None
