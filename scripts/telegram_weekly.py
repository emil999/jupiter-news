"""Weekly Telegram digest. Only --publish can send, only for the current Moscow slot."""
import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from telegram_bot import CHANNEL, BotRejected, Telegram, retry_read

MSK = ZoneInfo("Europe/Moscow")
DRAFT = Path("telegram/weekly.json")
COVER = Path(__file__).resolve().parents[1] / "telegram" / "weekly-cover.jpg"
COVER_SHA256 = "f25eee155d8f9c8f2805757b4cd126507a4d236d2d90eaae52031f8145b74b82"
STATE = Path("telegram/weekly_state.json")
FEED = "https://t.me/s/" + CHANNEL[1:]
BASE = "https://t.me/" + CHANNEL[1:] + "/"
HEADLINE = "Главное для селлеров за неделю"
NEWS = "https://jupiteragency.ru/novosti/"
CALC = "https://jupiteragency.ru/kalkulyator-yunit-ekonomiki/"
FORWARD = "Перешлите дайджест коллеге-селлеру, если было полезно."

# The approved issue keeps its original week key. Its dated title must not
# consume the next Sunday's slot when the publisher searches this week's feed.
CATCHUP_WEEK = date(2026, 12, 7)
CATCHUP_TIME = datetime(2026, 12, 15, 10, 30, tzinfo=MSK)
CATCHUP_TITLE = "7–13 декабря · " + HEADLINE
CATCHUP_MARKER = Path(".github/telegram-weekly-20261207")
CATCHUP_COMMIT = "Telegram weekly: 2026-12-07 catch-up 2026-12-15 10:30 MSK"
CATCHUP_SHA256 = "11dfe8def6e85b06a758d0421d3a156767dca569438d21a102bcb7c682aba18f"


def catchup_push():
    """Only the dedicated push on main can select the dated message."""
    if os.environ.get("GITHUB_EVENT_NAME") != "push":
        return False
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if (event.get("head_commit") or {}).get("message", "").strip() != CATCHUP_COMMIT:
        return False
    if (os.environ.get("GITHUB_REPOSITORY") != "emil999/jupiter-news"
            or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"
            or CATCHUP_MARKER.read_text(encoding="utf-8").strip() != CATCHUP_TIME.isoformat()):
        raise RuntimeError("Неверный или повторный сигнал переноса дайджеста")
    return True


def wait_until(target, clock):
    while (delay := (target - clock()).total_seconds()) > 0:
        time.sleep(min(delay, 30))


def monday(now):
    today = now.astimezone(MSK).date()
    return today - timedelta(days=today.weekday())


def due(start, now):
    local = now.astimezone(MSK)
    return local.date() == start + timedelta(days=6) and local.hour >= 21


def parse_feed(source):
    for part in source.split(f'data-post="{CHANNEL[1:]}/')[1:]:
        num = part.split('"', 1)[0]
        stamp = re.search(r'<time\b[^>]*datetime="([^"]+)"', part)
        body = re.search(r'<div class="tgme_widget_message_text\b[^"]*"[^>]*>(.*?)</div>', part, re.S)
        if not (num.isdigit() and stamp):
            continue
        posted = datetime.fromisoformat(stamp[1]).astimezone(MSK)
        text = html.unescape(re.sub(r"<[^>]*>", " ", body[1])) if body else ""
        yield int(num), posted, " ".join(text.split())


def get_page(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; JupiterAgency/1.0; +https://jupiteragency.ru/)"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return response.read(4_000_000).decode("utf-8")


def sources(start, fetch=get_page, *, until=None):
    """Use actual message timestamps. Stop at Monday or when Telegram runs out of history."""
    end = until or start + timedelta(days=7)
    posts = {}
    before = None
    for _ in range(6):
        url = FEED if before is None else f"{FEED}?before={before}"
        page = list(parse_feed(retry_read("t.me", lambda: fetch(url))))
        if not page or (before is not None and min(p[0] for p in page) >= before):
            raise RuntimeError("Не удалось прочитать историю канала " + FEED)
        for num, stamp, body in page:
            if start <= stamp.date() < end and body:
                posts[num] = {"time": stamp.isoformat(), "text": body}
        before = min(p[0] for p in page)
        if before == 1 or min(p[1].date() for p in page) < start:
            break
    return posts


def field(value):
    if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
        raise ValueError("Нужна непустая строка без переносов")
    value = value.strip()
    if re.search(r"https?://|\bt\.me/|www\.", value, re.I):
        raise ValueError("Ссылки на посты формируются только по post_id")
    return html.escape(value, quote=False)


def render(doc, posts=None):
    start = date.fromisoformat(doc["week_start"])
    items = doc["items"]
    if start.weekday() or start.isoformat() != doc["week_start"]:
        raise ValueError("week_start должен быть понедельником в формате ГГГГ-ММ-ДД")
    if not isinstance(items, list) or len(items) != 8:
        raise ValueError("Нужно восемь новостей")
    lines = []
    seen, titles = set(), set()
    for item in items:
        num = item["post_id"]
        title = field(item["title"])
        if type(num) is not int or num <= 0 or num in seen or title.casefold() in titles:
            raise ValueError("Повтор темы или неверный post_id")
        if posts is not None:
            if num not in posts or posts[num]["text"].startswith((HEADLINE, CATCHUP_TITLE)):
                raise ValueError(f"Нет исходного поста {num} в канале за неделю {start}")
        if seen and num >= min(seen):
            raise ValueError("Разместите посты от новых к старым")
        seen.add(num)
        titles.add(title.casefold())
        lines.append(f'• <a href="{BASE}{num}">{title}</a>')
    def destination(url, placement):
        query = urlencode(dict(utm_source="telegram", utm_medium="social",
                               utm_campaign="weekly_" + start.isoformat(), utm_content=placement))
        return html.escape(url + "?" + query, quote=True)

    footer = (f'Все новости: <a href="{destination(NEWS, "news")}">jupiteragency.ru/novosti</a>\n'
              f'Посчитать прибыль с продажи: <a href="{destination(CALC, "profit")}">калькулятор юнит-экономики</a>')
    message = "\n\n".join([f"<b>{HEADLINE}</b>", "\n".join(lines), footer, FORWARD])
    plain = html.unescape(re.sub(r"<[^>]*>", "", message))
    if len(plain.encode("utf-16-le")) // 2 > 1024:
        raise ValueError("Подпись к фото длиннее 1024 знаков после разбора HTML")
    return message


def cover():
    """Use only the reviewed 1280 × 720 image. Fail before reserving a send."""
    photo = COVER.read_bytes()
    if hashlib.sha256(photo).hexdigest() != COVER_SHA256:
        raise ValueError("Проверьте файл обложки дайджеста Telegram")
    return photo


def git(*args):
    subprocess.run(["git", *args], check=True)


def save(state, key, record):
    """Push a pending reservation before contacting Telegram. Never force-push."""
    state[key] = record
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    git("add", "--", str(STATE))
    git("commit", "-m", f"Telegram weekly {key} {record['status']}", "--", str(STATE))
    for attempt in range(3):
        try:
            git("push", "origin", "HEAD:main")
            return
        except subprocess.CalledProcessError:
            if record["status"] == "pending" or attempt == 2:
                raise
            time.sleep(2)
            git("pull", "--rebase", "origin", "main")


def sent(key, message_id, state):
    if type(message_id) is not int or message_id <= 0:
        raise RuntimeError("Нужно проверить канал вручную, Telegram не вернул ID")
    print(f"::notice::Ссылка на дайджест {BASE}{message_id}", flush=True)
    save(state, key, {"status": "sent", "message_id": message_id})


def catchup_content(doc, clock):
    start = date.fromisoformat(doc["week_start"])
    if (start != CATCHUP_WEEK or
            not CATCHUP_TIME - timedelta(minutes=4) <= clock() < CATCHUP_TIME + timedelta(minutes=1)):
        raise RuntimeError("Вне согласованного окна переноса дайджеста за 7–13 декабря")
    message = render(doc).replace(f"<b>{HEADLINE}</b>", f"<b>{CATCHUP_TITLE}</b>", 1)
    if hashlib.sha256(message.encode("utf-8")).hexdigest() != CATCHUP_SHA256:
        raise RuntimeError("Подборка отличается от согласованной версии")

    # Read the channel near send time. Include Monday and Tuesday only for
    # duplicate detection, never to qualify new posts for the old edition.
    wait_until(CATCHUP_TIME - timedelta(seconds=20), clock)
    feed = sources(start, until=CATCHUP_TIME.date() + timedelta(days=1))
    original = {num: post for num, post in feed.items()
                if date.fromisoformat(post["time"][:10]) < start + timedelta(days=7)}
    if not feed.keys() - original.keys():
        raise RuntimeError("Лента не содержит свежих сообщений после закрытия недели")
    render(doc, original)
    titles = [" ".join(item["title"].split()) for item in doc["items"]]
    for num, post in feed.items():
        text = " ".join(post["text"].split())
        if all(title in text for title in titles):
            return message, num
        if HEADLINE.casefold() in text[:90].casefold():
            raise RuntimeError(f"Возможный дубль {BASE}{num}. Сначала сверьте выпуск.")
    return message, None


def publish(doc, state, clock=lambda: datetime.now(MSK), *, catchup=False):
    now = clock()
    key = doc["week_start"]
    start = date.fromisoformat(key)
    if not catchup and not due(start, now):
        if due(monday(now), now):
            raise RuntimeError("В очереди нет подборки за текущую неделю")
        print("::notice::Сейчас нет выпуска на отправку.")
        return
    status = state.get(key, {}).get("status")
    if status == "sent":
        print(f"Выпуск уже отправлен {BASE}{state[key]['message_id']}")
        return
    if catchup:
        message, existing = catchup_content(doc, clock)
        if existing:
            sent(key, existing, state)
            return
    else:
        posts = sources(start)
        for num, post in posts.items():
            if post["text"].startswith(HEADLINE):
                sent(key, num, state)
                return
    if key in state and (catchup or status != "rejected"):
        raise RuntimeError("Выпуск уже зарезервирован, проверьте историю канала. Повтор заблокирован.")
    if not catchup:
        message = render(doc, posts)
        photo = cover()
    bot = Telegram()
    chat_id = bot.verify()
    if catchup and clock() >= CATCHUP_TIME + timedelta(minutes=1):
        raise RuntimeError("Истекло время переноса до резервирования")
    save(state, key, {"status": "pending", "at": clock().isoformat()})
    if catchup:
        wait_until(CATCHUP_TIME, clock)
        if not CATCHUP_TIME <= clock() < CATCHUP_TIME + timedelta(minutes=1):
            raise RuntimeError("Окно переноса уже закрыто")
    elif not due(start, clock()):
        raise RuntimeError("Окно публикации уже закрыто")
    try:
        if catchup:
            # Preserve the one previously approved, dated text-only recovery.
            result = bot.call("sendMessage", chat_id=chat_id, text=message, parse_mode="HTML",
                              link_preview_options={"is_disabled": True})
        else:
            result = bot.call("sendPhoto", chat_id=chat_id, photo=photo,
                              caption=message, parse_mode="HTML")
    except BotRejected:
        save(state, key, {"status": "rejected", "at": now.isoformat()})
        raise
    if result["chat"]["id"] != chat_id:
        raise RuntimeError("Проверьте канал вручную, неожиданный chat_id")
    sent(key, result["message_id"], state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("sources", "preview", "check", "publish"):
        mode.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    now = datetime.now(MSK)
    if args.sources:
        for num, post in sorted(sources(monday(now)).items()):
            print(BASE + str(num), post["time"], post["text"][:150])
        return
    doc = json.loads(DRAFT.read_text(encoding="utf-8"))
    start = date.fromisoformat(doc["week_start"])
    if args.publish:
        state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.is_file() else {}
        publish(doc, state, catchup=catchup_push())
    elif args.preview:
        cover()
        print(render(doc))
    else:
        cover()
        render(doc, sources(start))
        print(f"::notice::Подтверждены восемь ссылок на публикации {CHANNEL} за неделю {start}.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        print(f"::error::{error}")
        sys.exit(1)
