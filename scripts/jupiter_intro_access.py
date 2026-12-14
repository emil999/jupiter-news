"""Read-only checks for the two public Jupiter Agency channels. No token logging."""
import json
import os
import urllib.request
from urllib.error import HTTPError

from telegram_bot import Telegram, CHANNEL

MAX_URL = "https://max.ru/id771780763415_biz"
MAX_API = "https://platform-api2.max.ru"
PUBLIC_CHANNEL_ID = 81598998607218


class Stop(RuntimeError):
    """Safe, fixed diagnostic with no API response or credential."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def max_get(path):
    token = os.environ.get("MAX_BOT_TOKEN", "").strip()
    if not token:
        raise Stop("MAX_BOT_TOKEN не настроен")
    req = urllib.request.Request(MAX_API + path, headers={"Authorization": token})
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=12) as res:
            data = json.load(res)
            if isinstance(data, dict):
                return data
    except HTTPError as exc:
        raise Stop(f"MAX GET, HTTP {exc.code}") from None
    except Exception as exc:
        raise Stop(f"MAX GET, {type(exc).__name__}") from None
    raise Stop("Не удалось прочитать ответ MAX")


def check_max():
    channel = int(os.environ.get("MAX_CHANNEL_ID", "").strip() or -PUBLIC_CHANNEL_ID)
    info = max_get(f"/chats/{channel}")
    if (info.get("chat_id") != channel or info.get("type") != "channel"
            or info.get("status") != "active"
            or str(info.get("link", "")).rstrip("/") != MAX_URL):
        raise Stop("MAX не подтвердил адрес канала Jupiter Agency")
    role = max_get(f"/chats/{channel}/members/me")
    rights = set(role.get("permissions") or [])
    owner = bool(role.get("is_owner"))
    if not owner and not (role.get("is_admin") and rights.intersection({"write", "post_edit_delete_message"})):
        raise Stop("MAX боту нужно право публиковать посты")
    return channel, owner or "pin_message" in rights


def check_telegram():
    if not os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
        raise Stop("TELEGRAM_BOT_TOKEN не настроен")
    bot = Telegram()
    chat = bot.call("getChat", chat_id=CHANNEL)
    if chat.get("type") != "channel" or "@" + chat.get("username", "").lower() != CHANNEL:
        raise Stop("Telegram не подтвердил адрес канала Jupiter Agency")
    me = bot.call("getMe")
    role = bot.call("getChatMember", chat_id=chat["id"], user_id=me["id"])
    if role.get("status") != "administrator" or not role.get("can_post_messages"):
        raise Stop("Боту нужно право публиковать посты в Telegram")
    return chat["id"], bool(role.get("can_edit_messages"))


def report():
    for name, check in [("Telegram", check_telegram), ("MAX", check_max)]:
        try:
            _, can_pin = check()
            pin = "да" if can_pin else "нет"
            print(f"::notice::{name} — канал подтверждён, публикация доступна, закрепление — {pin}.")
        except Stop as exc:
            print(f"::warning::{name} — {exc}")
        except Exception as exc:
            print(f"::warning::{name} — не удалось проверить доступ ({type(exc).__name__}).")
    print("Проверка без отправки завершена.")


if __name__ == "__main__":
    report()
