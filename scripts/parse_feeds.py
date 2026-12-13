"""Refresh known RSS sources. Never treat a checked-in XML file as a new download."""
import html
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

FEEDS = {"Oborot.ru": ("oborot.xml", "https://oborot.ru/rss/"),
         "Retail.ru": ("retail.xml", "https://www.retail.ru/rss/news/")}


def local(tag):
    return tag.rsplit("}", 1)[-1]

def clean(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def parse(data):
    root = ET.fromstring(data)
    items = []
    for it in (e for e in root.iter() if local(e.tag) == "item"):
        f = {}
        for c in it:
            f.setdefault(local(c.tag), c.text or "")
        full = f.get("encoded") or f.get("full-text")
        if not clean(f.get("title")) or urlparse(f.get("link", "")).scheme not in {"https", "http"}:
            continue
        items.append({
            "title": clean(f.get("title")),
            "link": (f.get("link") or "").strip(),
            "date": (f.get("pubDate") or "").strip(),
            "description": clean(f.get("description"))[:1500],
            "full_text": clean(full)[:6000] if full else "",
        })
        if len(items) >= 20:
            break
    if not items:
        raise ValueError("Нет записей с заголовком и ссылкой")
    return items


def download(url):
    return subprocess.check_output(["curl", "-fsSL", "--proto", "=https", "--max-time", "35",
        "--retry", "2", "--retry-max-time", "65", "--max-filesize", "5000000",
        "-A", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36", url])


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def refresh(directory=Path("feeds"), fetch=download):
    directory.mkdir(exist_ok=True)
    target = directory / "latest.json"
    old = json.loads(target.read_text())["feeds"] if target.is_file() else {}
    feeds = {}
    for name, (filename, url) in FEEDS.items():
        try:
            data = fetch(url)
            items = parse(data)
        except (ET.ParseError, subprocess.CalledProcessError, ValueError, OSError) as exc:
            feeds[name] = dict(ok=False, items=[], error=type(exc).__name__,
                               last_success_at=old.get(name, {}).get("last_success_at"))
            print(f"::warning::{name} загрузка или проверка RSS не удалась ({type(exc).__name__})")
        else:
            (directory / filename).write_bytes(data)
            feeds[name] = dict(ok=True, last_success_at=stamp(), items=items)
            print(f"{name} — {len(items)} материалов")
    doc = dict(updated_at=stamp(), feeds=feeds)
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False, encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    Path(f.name).replace(target)
    return any(row["ok"] for row in feeds.values())


if __name__ == "__main__":
    if not refresh():
        print("::error::Нет ни одной свежей ленты")
        raise SystemExit(1)
