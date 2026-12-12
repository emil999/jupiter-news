"""Telegram transport for @jupiteragency. Never include the bot URL in exceptions."""
import json
import os
import re
import sys
import urllib.error
import urllib.request

CHANNEL = "@jupiteragency"


class BotRejected(RuntimeError):
    """Telegram explicitly rejected a request."""


class Telegram:
    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not self.token:
            raise RuntimeError("Нужен секрет TELEGRAM_BOT_TOKEN")
        if not re.fullmatch(r"[0-9]+:[\w-]+", self.token, re.ASCII):
            raise RuntimeError("Проверьте формат TELEGRAM_BOT_TOKEN")

    def call(self, method, **params):
        data = json.dumps(params, ensure_ascii=False).encode()
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}", data=data,
            headers={"Content-Type": "application/json"},
        )
        try:
            try:
                response = urllib.request.urlopen(request, timeout=30)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                result = json.load(response)
        except (OSError, ValueError, EOFError):
            raise RuntimeError(f"Нет однозначного ответа Telegram на {method}") from None
        if result.get("ok") is False:
            code = result.get("error_code", "?")
            if isinstance(code, int) and 400 <= code < 500:
                raise BotRejected(f"Telegram отклонил {method}, код {code}")
            raise RuntimeError(f"Нет подтверждения Telegram для {method}, код {code}")
        if result.get("ok") is not True or "result" not in result:
            raise RuntimeError(f"Неожиданный ответ Telegram на {method}")
        return result["result"]

    def verify(self):
        me = self.call("getMe")
        chat = self.call("getChat", chat_id=CHANNEL)
        if chat.get("type") != "channel" or "@" + chat.get("username", "").lower() != CHANNEL:
            raise RuntimeError(f"Не удалось подтвердить канал {CHANNEL}")
        user = self.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
        if user.get("status") != "administrator" or not user.get("can_post_messages"):
            raise RuntimeError(f"Боту нужно право публиковать сообщения в {CHANNEL}")
        return chat["id"]


if __name__ == "__main__":
    if not os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
        print("::notice::TELEGRAM_BOT_TOKEN не настроен. Проверка без публикации.")
    else:
        try:
            Telegram().verify()
            print(f"::notice::Бот может публиковать в {CHANNEL}. Сообщения не отправлялись.")
        except (RuntimeError, ValueError, KeyError) as exc:
            print(f"::error::{exc}")
            sys.exit(1)
