"""Telegram transport for @jupiteragency. Never include the bot URL in exceptions."""
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.request
from http.client import HTTPException

CHANNEL = "@jupiteragency"


class BotRejected(RuntimeError):
    """Telegram explicitly rejected a request."""


READ_METHODS = {"getMe", "getChat", "getChatMember"}
TRANSPORT_ERRORS = (OSError, EOFError, HTTPException, ValueError)


class TemporaryFailure(RuntimeError):
    def __init__(self, wait=None):
        self.wait = wait


def transient(code):
    return isinstance(code, int) and (code in (408, 429) or 500 <= code < 600)


def retry_read(label, fetch):
    """Bound retries to safe reads. Never print an exception containing a bot URL."""
    for delay in (2, 5, None):
        wait = None
        try:
            return fetch()
        except urllib.error.HTTPError as error:
            error.close()
            if not transient(error.code):
                raise RuntimeError(f"Telegram {label}, HTTP {error.code}") from None
            wait = error.headers.get("Retry-After") if error.headers else None
        except TemporaryFailure as error:
            wait = error.wait
        except TRANSPORT_ERRORS:
            pass
        if delay is None:
            break
        if wait is not None:
            # Leave long cooldowns to a later scheduled run. Never retry early.
            if not re.fullmatch(r"[0-9]{1,2}", str(wait)) or int(wait) > 15:
                break
            delay = max(delay, int(wait))
        print(f"::warning::Telegram {label} временно недоступен. Повтор через {delay} с.")
        time.sleep(delay)
    raise RuntimeError(f"Нет однозначного ответа Telegram на {label}")


def photo_form(*, chat_id, caption, parse_mode, photo):
    """Attach the JPEG itself so the Bot API needs no public image host."""
    boundary = secrets.token_hex(24)
    parts = []
    for field, value in (("chat_id", chat_id), ("caption", caption), ("parse_mode", parse_mode)):
        parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n'
                      f'{value}\r\n').encode("utf-8"))
    parts.extend([
        (f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="weekly.jpg"\r\n'
         'Content-Type: image/jpeg\r\n\r\n').encode("ascii"),
        photo, f"\r\n--{boundary}--\r\n".encode("ascii"),
    ])
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class Telegram:
    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not self.token:
            raise RuntimeError("Нужен секрет TELEGRAM_BOT_TOKEN")
        if not re.fullmatch(r"[0-9]+:[\w-]+", self.token, re.ASCII):
            raise RuntimeError("Проверьте формат TELEGRAM_BOT_TOKEN")

    def call(self, method, **params):
        if method == "sendPhoto" and isinstance(params.get("photo"), bytes):
            data, content_type = photo_form(**params)
        else:
            data, content_type = json.dumps(params, ensure_ascii=False).encode(), "application/json"
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}", data=data,
            headers={"Content-Type": content_type},
        )
        if method in READ_METHODS:
            return retry_read(method, lambda: self._request(request, method, reading=True))
        # Never retry a send here, including on 429, 5xx or malformed JSON.
        try:
            return self._request(request, method, reading=False)
        except TRANSPORT_ERRORS:
            raise RuntimeError(f"Нет однозначного ответа Telegram на {method}") from None

    @staticmethod
    def _request(request, method, *, reading):
        try:
            response = urllib.request.urlopen(request, timeout=10 if reading else 30)
        except urllib.error.HTTPError as error:
            if reading and error.code != 429:
                if transient(error.code):
                    raise
                error.close()
                raise BotRejected(f"Telegram отклонил {method}, код {error.code}") from None
            response = error
        with response:
            if reading and getattr(response, "code", None) == 429:
                wait = response.headers.get("Retry-After") if response.headers else None
                if wait is not None:
                    raise TemporaryFailure(wait)
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError("invalid API response")
        if result.get("ok") is False:
            code = result.get("error_code")
            if reading and transient(code):
                params = result.get("parameters")
                raise TemporaryFailure(params.get("retry_after") if isinstance(params, dict) else None)
            if isinstance(code, int) and 400 <= code < 500:
                raise BotRejected(f"Telegram отклонил {method}, код {code}")
            if reading:
                raise TemporaryFailure()
            raise RuntimeError(f"Нет подтверждения Telegram для {method}")
        if result.get("ok") is not True or not isinstance(result.get("result"), dict):
            raise ValueError("invalid API response")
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
