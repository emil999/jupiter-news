"""One approved introduction, 14 December only. No news queues or send retries."""
import argparse
import base64
import hashlib
import json
import os
import re
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError

from jupiter_intro_access import MAX_API, MAX_URL, NoRedirect, Stop, check_max, check_telegram, max_get
from telegram_bot import Telegram

ROOT = Path(__file__).resolve().parents[1]
REPO = "emil999/jupiter-news"
DUE = datetime.fromisoformat("2026-12-14T21:00:00+03:00")
START = DUE.timestamp()
ARM = ROOT / ".github/jupiter-intro-20261214"
COVER = "https://raw.githubusercontent.com/emil999/jupiter-news/871288b27ef6b281aab7b1f2f41beda952f451bb/intro/cover.png"
PHOTO_HASH = "ddb5edbdab3553ca2c9f3db5bd7ad88fc6f3f95445f52433fca22163740607a1"
TEXT_HASH = "3b683e9a0214c41231e5b2fbfa8be5f8726432e4c80a138928d6a15147a800a5"


def materials():
    photo = (ROOT / "intro/cover.png").read_bytes()
    post = (ROOT / "intro/post.html").read_bytes()
    if hashlib.sha256(photo).hexdigest() != PHOTO_HASH or hashlib.sha256(post).hexdigest() != TEXT_HASH:
        raise Stop("Согласованные материалы изменены")
    return post.decode("utf-8").strip(), photo


def guard(early=0):
    if not START - early <= time.time() < START + 600:
        raise Stop("Вне разового окна 14 декабря 2026 года")


def wait_until(ts):
    while (remaining := ts - time.time()) > 0:
        time.sleep(min(60, remaining))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def request(label, url, method, payload, headers=None):
    """Never follow redirects or log the response, token, request URL or payload."""
    if not isinstance(payload, bytes):
        payload = encode(payload)
    h = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(url, method=method, data=payload, headers=h)
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=35) as res:
            answer = json.load(res)
            if isinstance(answer, dict):
                return answer
    except HTTPError as err:
        err.close()
        raise Stop(f"{label}, HTTP {err.code}") from None
    except Exception as err:
        raise Stop(f"{label}, {type(err).__name__}") from None
    raise Stop(f"{label}, ответ не подтверждён")


def save(name, record, sha=None):
    # GitHub rejects creation if the path exists. Never overwrite another attempt.
    body = {"message": f"Jupiter intro {name} {record['status']} 2026-12-14",
            "branch": "main", "content": base64.b64encode(encode(record) + b"\n").decode()}
    if sha:
        body["sha"] = sha
    reply = request("Журнал " + name,
                    f"https://api.github.com/repos/{REPO}/contents/intro/{name}.json", "PUT", body,
                    {"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                     "Accept": "application/vnd.github+json"})
    revision = reply["content"]["sha"]
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise Stop("Не подтверждена запись журнала")
    return revision


def telegram_payload(channel, post, photo):
    # A regular photo caption cannot contain the entire approved post.
    markup = '<img src="tg://photo?id=cover"/>' + "".join(
        "<p>" + para.replace("\n", "<br>") + "</p>" for para in post.split("\n\n"))
    rich = {"html": markup, "media": [{"id": "cover", "media": {
        "type": "photo", "media": "attach://cover"}}]}
    boundary = "JupiterIntro" + os.urandom(12).hex()
    part = f'--{boundary}\r\nContent-Disposition: form-data; name="'.encode()
    data = (part + b'chat_id"\r\n\r\n' + str(channel).encode() + b"\r\n" +
            part + b'rich_message"\r\n\r\n' + encode(rich) + b"\r\n" +
            part + b'cover"; filename="cover.png"\r\nContent-Type: image/png\r\n\r\n' +
            photo + f"\r\n--{boundary}--\r\n".encode())
    return data, {"Content-Type": "multipart/form-data; boundary=" + boundary}


def tg_call(method, data, headers=None):
    result = request("Telegram " + method, f"https://api.telegram.org/bot{Telegram().token}/{method}",
                     "POST", data, headers)
    if result.get("ok") is not True:
        raise Stop("Telegram не подтвердил " + method)
    return result["result"]


def send_telegram(channel, post, photo):
    data, headers = telegram_payload(channel, post, photo)
    guard()
    result = tg_call("sendRichMessage", data, headers)
    mid = result["message_id"]
    if result["chat"]["id"] != channel or type(mid) is not int or mid <= 0:
        raise Stop("Telegram не подтвердил адрес или номер поста")
    blocks = result.get("rich_message", {}).get("blocks", [])
    image = any(b.get("type") == "photo" for b in blocks)
    return mid, f"https://t.me/jupiteragency/{mid}", result["date"], image


def pin_telegram(channel, mid):
    if tg_call("pinChatMessage", {"chat_id": channel, "message_id": mid,
                                  "disable_notification": True}) is not True:
        return False
    for delay in (0, 2, 3):
        time.sleep(delay)
        chat = Telegram().call("getChat", chat_id=channel)
        if chat.get("id") == channel and (chat.get("pinned_message") or {}).get("message_id") == mid:
            return True
    return False


def max_call(method, path, data):
    return request("MAX " + method, MAX_API + path, method, data,
                   {"Authorization": os.environ["MAX_BOT_TOKEN"].strip()})


def send_max(channel, post, photo):
    data = {"text": post, "format": "html",
            "attachments": [{"type": "image", "payload": {"url": COVER}}]}
    guard()
    result = max_call("POST", f"/messages?chat_id={channel}&disable_link_preview=true", data)["message"]
    mid = result["body"]["mid"]
    if result["recipient"].get("chat_id") != channel or not re.fullmatch(r"[-a-zA-Z0-9_.:]+", mid):
        raise Stop("MAX не подтвердил адрес или номер поста")
    url = result.get("url") or result.get("link") or ""
    if not re.fullmatch(re.escape(MAX_URL) + r"/[\w-]+", url):
        url = ""
    image = any(a.get("type") == "image" for a in (result["body"].get("attachments") or []))
    return mid, url, result["timestamp"] / 1000, image


def pin_max(channel, mid):
    path = f"/chats/{channel}/pin"
    if max_call("PUT", path, {"message_id": mid, "notify": False}).get("success") is not True:
        return False
    for delay in (0, 2, 3):
        time.sleep(delay)
        result = max_get(path)
        msg = result.get("message") or result
        if (msg.get("body") or {}).get("mid") == mid:
            return True
    return False


def new_attempt(name, check):
    if (ROOT / "intro" / (name + ".json")).exists():
        raise Stop("Уже есть журнал попытки. Повтор заблокирован")
    channel, can_pin = check()
    if name == "max":
        with urllib.request.build_opener(NoRedirect).open(COVER, timeout=12) as handle:
            if hashlib.sha256(handle.read(2000000)).hexdigest() != PHOTO_HASH:
                raise Stop("Публичный файл обложки не совпадает с оригиналом")
    guard(120)
    record = {"status": "pending", "target": DUE.isoformat(), "run": os.environ["GITHUB_RUN_ID"]}
    return channel, can_pin, record, save(name, record)


def deliver(name, attempt, content, send, pin):
    channel, can_pin, record, sha = attempt
    guard()
    mid, url, timestamp, image = send(channel, *content)
    published = datetime.fromtimestamp(timestamp, DUE.tzinfo).isoformat()
    record.update(status="sent", message_id=mid, published_at=published, url=url, cover=image)
    print(f"::notice::{name} — публикация {mid} {url} {published}, обложка — {image}", flush=True)
    # If recording the receipt fails, the pending reservation still prevents resending.
    # Do not let a transient GitHub write failure prevent pinning a known message.
    try:
        if can_pin and pin(channel, mid):
            record["status"] = "pinned"
            print(f"::notice::{name} — закрепление подтверждено {mid}", flush=True)
    finally:
        save(name, record, sha)
    if record["status"] != "pinned":
        raise Stop("Пост опубликован, закрепление не подтверждено")
    if not image:
        raise Stop("Нужно сверить обложку опубликованного поста")


def problem(name, exc):
    reason = str(exc) if isinstance(exc, Stop) else type(exc).__name__
    print(f"::error::{name} — {reason}. Не повторять отправку без сверки.", flush=True)


def publish(content):
    # Each channel has its own access check and immutable first-write reservation.
    guard(180)
    wait_until(START - 100)
    ready = []
    failed = False
    for name, check, send, pin in [
            ("telegram", check_telegram, send_telegram, pin_telegram),
            ("max", check_max, send_max, pin_max)]:
        if name == "max" and not os.environ.get("MAX_BOT_TOKEN", "").strip():
            print("::warning::MAX — MAX_BOT_TOKEN не настроен, отправки в MAX не будет.")
            continue
        try:
            attempt = new_attempt(name, check)
            ready.append((name, attempt, send, pin))
        except Exception as exc:
            problem(name, exc)
            failed = True
    if not ready:
        raise Stop("Нет подтверждённого доступа к выпуску")
    print("Ожидаем 21:00 МСК 14.12.2026", flush=True)
    wait_until(START)
    for name, attempt, send, pin in ready:
        try:
            deliver(name, attempt, content, send, pin)
        except Exception as exc:
            problem(name, exc)
            failed = True
    return int(failed)


def main():
    args = argparse.ArgumentParser()
    mode = args.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--wait", action="store_true")
    mode.add_argument("--send", action="store_true")
    opt = args.parse_args()
    content = materials()
    if opt.check:
        print("Утверждённые текст и обложка совпадают. Проверка без отправки.")
        return 0
    if (os.environ.get("GITHUB_REPOSITORY") != REPO
            or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or ARM.read_text().strip() != DUE.isoformat()):
        raise Stop("Нет подтверждённого сигнала на 14 декабря")
    if opt.wait:
        guard(60 * 60)
        print("Разовый выпуск 14.12.2026 в 21:00 МСК. Ждём до 20:58:30 без отправки.", flush=True)
        # Start a fresh workflow near the slot so newly configured secrets are visible.
        wait_until(START - 90)
        guard(100)
        return 0
    return publish(content)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as err:
        problem("Выпуск", err)
        raise SystemExit(1) from None
