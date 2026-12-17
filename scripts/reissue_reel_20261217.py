"""One corrected Reel. A verification push cannot publish. No daily state writes."""
import hashlib
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from instagram_digest import Graph, MSK, http, wait_ready
from instagram_reel import PENDING, PUBLICATIONS, SCRIPTS, caption_for, read_json

ROOT = Path("ig/reissue-20261217")
DAY = "2026-12-17"
REPO = "emil999/jupiter-news"
REF = "refs/heads/release/instagram-reel-2026-12-17-corrected"
ACCOUNT = "jupiteragency.ru"
SCRIPT = "wb-sverka-proverka-saldo"
ORIGINAL = "17870684187677866"
VIDEO = SCRIPT + ".mp4"
VIDEO_HASH = "171fe4380727719d3dad396d37a2efad80449068f59e9c3bdb6e66af47d29bdd"
CAPTION_HASH = "0749b0c4e6f3c1d28e7ae6dea0d9f1f4dd963f842fd5249922b4fe32a23dc7db"
FIELDS = "id,caption,media_type,media_product_type,permalink,timestamp"


def guard():
    if (os.getenv("GITHUB_REPOSITORY") != REPO or os.getenv("GITHUB_REF") != REF
            or os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("Only a first push to the dedicated release branch is allowed")
    if datetime.now(MSK).date().isoformat() != DAY:
        raise RuntimeError("Outside 17 December 2026 Moscow time")
    sha = os.environ["GITHUB_SHA"]
    if not re.fullmatch("[a-f0-9]{40}", sha) or git("rev-parse", "HEAD") != sha:
        raise RuntimeError("Wrong revision")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def select():
    guard()
    changed = git("diff", "--name-status", "HEAD^", "HEAD", "--").splitlines()
    markers = [row for row in changed if row.endswith(".ready")]
    for mode in ("verify", "reel"):
        marker = ROOT / (mode + ".ready")
        if markers != ["A\t" + str(marker)]:
            continue
        if mode != "verify" and (len(changed) != 1 or not (ROOT / "verify.ready").is_file()):
            raise RuntimeError("Publication commits can only add the selected marker")
        if marker.read_bytes() != (mode + " " + DAY + "\n").encode():
            raise RuntimeError("Unexpected marker contents")
        return mode
    raise RuntimeError("Only one newly added signal is valid")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inspect_files():
    row = read_json(PUBLICATIONS, {})[SCRIPT]
    if PENDING.exists() or row["media_id"] != ORIGINAL or row["publish_on"] != DAY:
        raise RuntimeError("Unexpected original or pending publication")
    script, = [s for s in read_json(SCRIPTS, []) if s["id"] == SCRIPT]
    caption = caption_for(script)
    if digest(caption.encode()) != CAPTION_HASH or digest((ROOT / VIDEO).read_bytes()) != VIDEO_HASH:
        raise RuntimeError("Video or caption changed")
    return caption


def validated_url(name):
    url = f"https://raw.githubusercontent.com/{REPO}/{os.environ['GITHUB_SHA']}/{ROOT}/{name}"
    for wait in (0, 3, 5, 10, 15, 20):
        if wait:
            time.sleep(wait)
        code, data = http("GET", url, timeout=30, raw=True)
        if code == 200 and isinstance(data, bytes) and digest(data) == VIDEO_HASH:
            return url
    raise RuntimeError(f"Media unavailable or changed: {name}")


def norm(value):
    return "".join(c for c in value.casefold() if c.isalnum())


def local_time(row):
    dt = datetime.fromisoformat(row["timestamp"])
    if not dt.tzinfo:
        raise RuntimeError("Timestamp without timezone")
    return dt.astimezone(MSK)


def similar(row, caption):
    body = norm(row.get("caption") or "")
    return norm(caption.splitlines()[0]) in body or "вактена4200" in body


def check_feed(graph, caption):
    feed = graph.request("GET", graph.user + "/media", {"fields": FIELDS, "limit": 40})["data"]
    if not feed or min(local_time(row) for row in feed).date().isoformat() >= DAY:
        raise RuntimeError("Insufficient Instagram history")
    ids = {str(row["id"]) for row in feed}
    if not ids.intersection({ORIGINAL, "18050677928827222", "18122812022002203"}):
        who = graph.request("GET", graph.user, {"fields": "username"})
        if who["username"].strip().lower() != ACCOUNT:
            raise RuntimeError("Cannot confirm jupiteragency.ru")
    for row in feed:
        when = local_time(row)
        if str(row["id"]) == ORIGINAL:
            if row["media_product_type"] != "REELS" or when.date().isoformat() != DAY or not similar(row, caption):
                raise RuntimeError("Original differs from expected")
            continue
        if similar(row, caption) or (row.get("media_product_type") == "REELS"
                                    and when.isoformat() >= DAY + "T12:46:30+03:00"):
            raise RuntimeError("Possible previous correction or new Reel, stopped. Check " + str(row["id"]))
    return ORIGINAL in ids


def confirm(graph, media_id, caption):
    for delay in (0, 5, 10, 20, 40):
        if delay:
            time.sleep(delay)
        try:
            if media_id:
                rows = [graph.request("GET", media_id, {"fields": FIELDS})]
            else:
                rows = graph.request("GET", graph.user + "/media", {"fields": FIELDS, "limit": 20})["data"]
            found = [r for r in rows if str(r["id"]) != ORIGINAL and similar(r, caption)]
            if len(found) != 1:
                continue
            row = found[0]
            link, when = row["permalink"], local_time(row)
            if ((not media_id or str(row["id"]) == media_id) and row["media_type"] == "VIDEO"
                    and row["media_product_type"] == "REELS" and when.date().isoformat() == DAY
                    and when.isoformat() >= DAY + "T15:21:00+03:00" and "DhC434gsgjS" not in link
                    and re.fullmatch(r"https://(www\.)?instagram\.com/(p|reels?)/[A-Za-z0-9_-]+/?", link)):
                print(f"::notice::CONFIRMED reel VIDEO REELS media_id={row['id']} MSK={when.isoformat()} {link}")
                return
        except (KeyError, TypeError, RuntimeError, ValueError):
            pass
    raise RuntimeError("Unconfirmed publication. Check Instagram and the creation ID. Never resend.")


def deliver(graph, mode, caption):
    if mode not in ("verify", "reel"):
        raise RuntimeError("Unexpected mode")
    url = validated_url(VIDEO)
    original = check_feed(graph, caption)
    if mode == "verify":
        print(f"::notice::READY reel account={ACCOUNT} original_present={original} sha256={VIDEO_HASH} read only")
        return
    guard()
    cid = graph.create({"media_type": "REELS", "video_url": url, "caption": caption,
                        "share_to_feed": "true", "thumb_offset": "2800"})
    print(f"::notice::reel creation_id={cid}", flush=True)
    wait_ready(graph, [cid])
    check_feed(graph, caption)
    guard()
    print("::notice::reel media_publish requested once", flush=True)
    try:
        media_id = str(graph.publish(cid))
    except Exception:
        print("::warning::Uncertain response. Checking recent media, reads only.", flush=True)
        media_id = None
    if media_id:
        print(f"::notice::reel media_id={media_id}", flush=True)
    confirm(graph, media_id, caption)


def main():
    mode = select()
    caption = inspect_files()
    if len(sys.argv) == 1:
        print("Checked release files and selected", mode)
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("mode=" + mode, file=out)
        return
    if sys.argv[1:] != [mode]:
        raise RuntimeError("Step and release marker mismatch")
    user, token = os.environ["IG_USER_ID"].strip(), os.environ["IG_ACCESS_TOKEN"].strip()
    if not user or not token:
        raise RuntimeError("Instagram publisher is not configured")
    deliver(Graph(user, token), mode, caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        secret = os.environ.get("IG_ACCESS_TOKEN") or "redacted"
        print("::error::" + type(exc).__name__ + " " + str(exc).replace(secret, "[redacted]")[:240])
        raise SystemExit(1)

