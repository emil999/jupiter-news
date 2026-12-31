"""Jupiter Agency. Separate approved greeting, only for 31 December 2026."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.request

from instagram_digest import Graph, MSK
from instagram_publish import graph_base
from jupiter_intro_access import NoRedirect, Stop, check_max, check_telegram

ROOT = Path(__file__).resolve().parents[1]
ITEM = "2026-12-31-21-s-novym-godom"
REPO = "emil999/jupiter-news"
REF = "refs/heads/release/jupiter-ny-20261231"
JPG = "ig/new-year-20261231/card.jpg"
PNG = "threads/img/" + ITEM + ".png"
TEXT_HASH = "0fa547968fb55a7e058ffd0f354e545d7784a815c69bc766c6a2a57644649b81"
PNG_HASH = "d72a8e0a1c251a6380424e6b893a5018ea61ba46638e35f4a79f888c9c869ec3"
JPG_HASH = "8678729bb4441b2f1c23ac947fbf27a63e5c2ad5550e9f949edf243d9a25e629"
DUE = datetime.fromisoformat("2026-12-31T21:00:00+03:00").timestamp()


def require(ok, why):
    if not ok:
        raise Stop(why)


def assets():
    items = json.loads((ROOT / "threads_queue.json").read_bytes())
    [post] = [p for p in items if p["id"] == ITEM or p["publish_at"] == "2026-12-31 21:00"]
    require(post["id"] == ITEM and post["publish_at"] == "2026-12-31 21:00"
            and post["image"] == PNG and not post.get("replies"), "Unexpected post")
    text = post["text"]
    photo = (ROOT / PNG).read_bytes()
    for data, digest in [(text.encode(), TEXT_HASH), (photo, PNG_HASH), ((ROOT / JPG).read_bytes(), JPG_HASH)]:
        require(hashlib.sha256(data).hexdigest() == digest, "Changed caption or image")
    return text, photo


def image_url():
    revision = os.environ["GITHUB_SHA"]
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "Revision")
    url = f"https://raw.githubusercontent.com/{REPO}/{revision}/{JPG}"
    for delay in (0, 4, 10, 15):
        if delay:
            time.sleep(delay)
        try:
            with urllib.request.build_opener(NoRedirect).open(url, timeout=15) as result:
                if hashlib.sha256(result.read(2000000)).hexdigest() == JPG_HASH:
                    return url
        except OSError:
            pass
    raise Stop("Instagram JPEG not verified")


def instagram(text):
    user = os.environ["IG_USER_ID"].strip()
    token = os.environ["IG_ACCESS_TOKEN"].strip()
    require(re.fullmatch(r"\d+", user) and token, "Instagram account unavailable")
    require(re.fullmatch(r"https://graph\.(?:instagram|facebook)\.com/v\d+\.\d+/", graph_base()),
            "Unexpected Graph host")
    graph = Graph(user, token)
    feed = graph.request("GET", user + "/media", {"fields": "id,caption", "limit": 25})["data"]
    if not any(str(row["id"]) == "18154419910565207" for row in feed):
        account = graph.request("GET", user, {"fields": "username"})
        require(account["username"].lower() == "jupiteragency.ru", "Unexpected Instagram account")
    require(not any((row.get("caption") or "").strip().startswith(text.splitlines()[0]) for row in feed),
            "Instagram greeting already present")
    return graph


def verify():
    text, _ = assets()
    print("Approved caption and images OK")
    print("VK publisher configured:", os.environ["VK_CONFIGURED"])
    failed = []
    for name, check in [("Telegram", check_telegram), ("MAX", check_max),
                        ("Instagram", lambda: instagram(text)), ("Instagram JPEG", image_url)]:
        try:
            check()
            print(f"::notice::{name} OK")
        except Exception as exc:
            detail = str(exc) if isinstance(exc, Stop) else type(exc).__name__
            print(f"::warning::{name} unavailable: {detail}")
            if name != "MAX":
                failed.append(name)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        verify()
    else:
        raise SystemExit(2)
