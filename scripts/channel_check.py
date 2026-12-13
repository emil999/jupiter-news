"""Read-only delivery audit of public posts. A missing match is not proof of failure."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from telegram_weekly import HEADLINE, BASE, FEED, MSK, get_page, parse_feed

MAX_URL = "https://max.ru/id771780763415_biz"
MAX_POST = re.compile(
    r'\{id:\d+,link:"(https://max\.ru/id771780763415_biz/[\w-]+)",'
    r'createdAt:"([^"]+)",(?:updatedAt:"[^"]+",)?text:("(?:[^"\\]|\\.)*")'
)


def normalized(text):
    return "".join(char for char in text.casefold().replace("ё", "е") if char.isalnum())


def telegram(page):
    return [(BASE+str(num), dt, text) for num, dt, text in parse_feed(page)]


def max_posts(page):
    return [(url, datetime.fromisoformat(dt).astimezone(MSK), json.loads(body))
            for url, dt, body in MAX_POST.findall(page)]


def matches(post, rows):
    needle = normalized(post["text"])
    if len(needle) < 70:
        return []
    created = datetime.fromisoformat(post["created_at"])
    found = {}
    for url, dt, body in rows:
        if created <= dt < created + timedelta(days=4) and normalized(HEADLINE) not in normalized(body):
            if needle in normalized(body):
                found[url] = {"url": url, "time": dt.isoformat()}
    return sorted(found.values(), key=lambda x: x["time"])


def public_feed(url, parse, fetch=get_page):
    try:
        rows = parse(fetch(url))
        if not rows:
            raise ValueError("Нет данных")
        return rows
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"::warning::{url} временно не удалось сверить ({type(exc).__name__})")
        return []


def audit(now, fetch=get_page):
    tg = public_feed(FEED, telegram, fetch)
    mx = public_feed(MAX_URL, max_posts, fetch)
    result = {}
    for filename in ("queue.json", "queue_china.json"):
        for post in json.loads(Path(filename).read_text()):
            if not timedelta(0) <= now - datetime.fromisoformat(post["created_at"]) <= timedelta(hours=72):
                continue
            hits = [matches(post, rows) for rows in (tg, mx)]
            hours = [{r["time"][:13] for r in channel} for channel in hits]
            if any(len(channel) > 1 for channel in hits):
                status = "duplicate"
            elif not all(hits):
                status = "unconfirmed"
            else:
                status = "matched" if hours[0] == hours[1] else "different_slot"
            result[post["id"]] = dict(status=status, telegram=hits[0], max=hits[1])
    return result


if __name__ == "__main__":
    print(json.dumps(audit(datetime.now(MSK)), ensure_ascii=False, indent=2))
