"""Jupiter Agency. Separate approved greeting, only for 31 December 2026."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import time
import urllib.request

from channel_check import FEED, normalized, public_feed, telegram
from instagram_digest import Graph, MSK, create_container, wait_ready
from instagram_publish import graph_base
from jupiter_intro import tg_call
from jupiter_intro_access import NoRedirect, Stop, check_telegram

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


ARM = "ig/new-year-20261231/send.ready"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def check_arm():
    """Only a single fast-forward push adding the marker, never a rerun."""
    require(os.environ.get("GITHUB_REPOSITORY") == REPO and os.environ.get("GITHUB_REF") == REF
            and os.environ.get("GITHUB_EVENT_NAME") == "push" and os.environ.get("GITHUB_RUN_ATTEMPT") == "1",
            "Wrong release event")
    parent = os.environ.get("BEFORE", "")
    require(re.fullmatch(r"[a-f0-9]{40}", parent) and git("rev-parse", "HEAD") == os.environ["GITHUB_SHA"]
            and git("show", "-s", "--format=%P", "HEAD") == parent, "Unexpected release parent")
    require(git("diff", "--name-status", parent, "HEAD") == "A\t" + ARM, "Only the new marker may change")
    require((ROOT / ARM).read_text() == f"2026-12-31T21:00:00+03:00\n{parent}\n{TEXT_HASH}\n",
            "Release marker mismatch")
    require(DUE - 3*3600 <= time.time() < DUE + 60, "Outside launch window")


def wait_until(stamp):
    while (left := stamp - time.time()) > 0:
        time.sleep(min(left, 60))


def gate():
    wait_until(DUE)
    require(DUE <= time.time() < DUE + 60, "Outside 21:00 MSK, no send")


def telegram_parts(channel, text, photo):
    boundary = "JA" + os.urandom(18).hex()
    prefix = f'--{boundary}\r\nContent-Disposition: form-data; name="'.encode()
    body = (prefix + b'chat_id"\r\n\r\n' + str(channel).encode() + b'\r\n' +
            prefix + b'caption"\r\n\r\n' + text.encode() + b'\r\n' +
            prefix + b'photo"; filename="Jupiter-2027.png"\r\nContent-Type: image/png\r\n\r\n' +
            photo + f'\r\n--{boundary}--\r\n'.encode())
    return body, {"Content-Type": "multipart/form-data; boundary=" + boundary}


def receipt(channel, mid, link, when):
    actual = datetime.fromtimestamp(when, MSK).isoformat()
    print(f"::notice::CONFIRMED {channel} photo=true id={mid} MSK={actual} {link}", flush=True)
    require(DUE <= when < DUE + 60, "Published outside the target minute, do not resend")


def send_telegram(text, photo):
    wait_until(DUE - 120)
    channel, _ = check_telegram()
    body, headers = telegram_parts(channel, text, photo)
    wait_until(DUE - 45)
    rows = public_feed(FEED, telegram)
    require(not any(normalized(text) in normalized(row[2]) for row in rows), "Already on Telegram")
    print("Telegram ready for 21:00 MSK", flush=True)
    gate()
    print("SUBMITTING Telegram once", flush=True)
    result = tg_call("sendPhoto", body, headers)
    mid = result["message_id"]
    require(type(mid) is int and mid > 0 and result["chat"]["id"] == channel, "Telegram receipt")
    link = f"https://t.me/jupiteragency/{mid}"
    print(f"Telegram returned {link}", flush=True)
    require(result.get("caption") == text and result.get("photo"), "Check Telegram caption/photo")
    receipt("Telegram", mid, link, result["date"])


def send_instagram(text, photo):
    graph = instagram(text)
    url = image_url()
    require(DUE - 360 <= time.time() < DUE, "Instagram preparation window")
    cid = create_container(graph, [url], text)
    require(re.fullmatch(r"\d+", cid), "Invalid Instagram container")
    wait_ready(graph, [cid])
    print("Instagram photo ready for 21:00 MSK", flush=True)
    wait_until(DUE - 40)
    instagram(text)  # Check the live account again before the only publish request.
    gate()
    print("SUBMITTING Instagram once", flush=True)
    mid = graph.publish(cid)
    require(re.fullmatch(r"\d+", mid), "Invalid Instagram receipt")
    print(f"Instagram returned media_id={mid}", flush=True)
    for delay in (0, 4, 12, 30):
        if delay:
            time.sleep(delay)
        try:
            row = graph.request("GET", mid, {"fields": "id,caption,media_type,timestamp,permalink"})
            dt = datetime.fromisoformat(row["timestamp"])
            link = row["permalink"]
            if (row["id"] == mid and row["media_type"] == "IMAGE" and row["caption"] == text and dt.tzinfo
                    and re.fullmatch(r"https://(?:www\.)?instagram\.com/p/[A-Za-z0-9_-]+/?", link)):
                receipt("Instagram", mid, link, dt.timestamp())
                return
        except (RuntimeError, ValueError, TypeError, KeyError) as exc:
            if isinstance(exc, Stop):
                raise
    raise Stop("Check the returned Instagram media ID before any action")


def run():
    text, photo = assets()
    mode = sys.argv[1:]
    if mode == ["assets"]:
        print("Approved caption and images OK")
    elif mode == ["verify"]:
        check_telegram()
        print("::notice::Telegram OK")
        instagram(text)
        image_url()
        print("::notice::Instagram and JPEG OK")
    elif mode == ["wait"]:
        check_arm()
        print("Waiting for 20:54 MSK, no posting before 21:00 MSK")
        wait_until(DUE - 360)
    elif mode == ["publish"]:
        check_arm()
        require(time.time() >= DUE - 360, "Too early")
        failed = []
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = {name: pool.submit(fn, text, photo) for name, fn in [
                ("Telegram", send_telegram), ("Instagram", send_instagram)]}
            for name, job in jobs.items():
                try:
                    job.result()
                except Exception as exc:
                    problem(name, exc)
                    failed.append(name)
        if failed:
            raise SystemExit(1)
    else:
        raise SystemExit(2)


def problem(name, exc):
    reason = str(exc) if isinstance(exc, Stop) else type(exc).__name__
    print(f"::error::{name} — {reason}. Check delivery manually. No automatic resend.", flush=True)


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        problem("Greeting", error)
        raise SystemExit(1) from None
