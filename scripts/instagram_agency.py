"""Jupiter Agency's two one-off profile posts. No daily state, no automatic retries."""
import hashlib
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from instagram_digest import Graph, MSK, cover_format, create_container, http, wait_ready

ROOT = Path("ig/agency-20261215")
DAY = "2026-12-15"
REPO = "emil999/jupiter-news"
REF = "refs/heads/release/instagram-agency-2026-12-15"
ACCOUNT = "jupiteragency.ru"
KNOWN_MEDIA = {"18009943916793118", "18007084322808738"}
HASHES = {
    "01.jpg": "49e42cdaf26160dab9ae257501071724ebf50588b71da28697eb552a637eea68",
    "02.jpg": "7d079e648ce7b9e7d838c540f7d15aa308aaea7d586227c6fb07c7119e60c1ca",
    "03.jpg": "f318dd4bcab54040a96d35f5df7d06dc1780e62b259a8998aef64856f9e85771",
    "04.jpg": "d0593cc61049e5d7c941b058efe8f6bc722f82e78fd892a2e0ebdaed1a86e985",
    "05.jpg": "380d8a1173f9468fa943078b5f7b71e3a73afa1fed3db7ae75efc0868f03aa4b",
    "06.jpg": "72127636e20e285912235c3285b879aa0b1f73042e986159c6566cb28c2cd924",
    "07.jpg": "6f92f625b9a661d9ba73a49f9ab7ea29dfefa2957c4c7d9de9df271066a4a650",
    "agency.mp4": "9041cfe7d1aeebd44fc362eac3756757a1f7a09be20d37931fbf988b7d723661",
    "carousel.txt": "22488359e3249521c5fe3f5c0fbea882fc03f38f0ddae751644e3d3de20da1f0",
    "reel.txt": "f0bf86663f1925b19f3f0bebe5d9ee8508a5745cd4814c025db592073c410f60"
}
SLIDES = [f"{i:02}.jpg" for i in range(1, 8)]
RELEASE = {"reel": ["agency.mp4"], "carousel": SLIDES}


def guard():
    if (os.getenv("GITHUB_REPOSITORY") != REPO or os.getenv("GITHUB_REF") != REF
            or os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        raise RuntimeError("Only a first push to the dedicated release branch is allowed")
    if datetime.now(MSK).date().isoformat() != DAY:
        raise RuntimeError("Outside 15 December 2026 Moscow time")
    sha = os.environ["GITHUB_SHA"]
    if not re.fullmatch("[a-f0-9]{40}", sha) or git("rev-parse", "HEAD") != sha:
        raise RuntimeError("Wrong revision")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def select():
    guard()
    changed = git("diff", "--name-status", "HEAD^", "HEAD", "--").splitlines()
    markers = [row for row in changed if row.endswith(".ready")]
    for mode in ("verify", "carousel", "reel"):
        marker = ROOT / (mode + ".ready")
        if markers != ["A\t" + str(marker)]:
            continue
        if mode != "verify" and (len(changed) != 1 or not (ROOT / "verify.ready").is_file()):
            raise RuntimeError("Publication commits can only add the selected marker")
        if marker.read_text(encoding="utf-8").strip() != mode + " " + DAY:
            raise RuntimeError("Unexpected marker contents")
        return mode
    raise RuntimeError("Only one newly added signal is valid")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inspect_files():
    for name, sha in HASHES.items():
        data = (ROOT / name).read_bytes()
        if digest(data) != sha:
            raise RuntimeError("Changed file " + name)
        if name in SLIDES and cover_format(data) != "4:5":
            raise RuntimeError("Invalid slide " + name)
        if name.endswith(".txt") and not 1 <= len(data.decode().strip()) <= 2200:
            raise RuntimeError("Invalid caption length")
    if len(set(HASHES[x] for x in SLIDES)) != 7:
        raise RuntimeError("Duplicate slides")


def validated_url(name):
    url = f"https://raw.githubusercontent.com/{REPO}/{os.environ['GITHUB_SHA']}/{ROOT}/{name}"
    for wait in (0, 3, 5, 10, 15, 20):
        if wait:
            time.sleep(wait)
        code, data = http("GET", url, timeout=30, raw=True)
        if code == 200 and isinstance(data, bytes) and digest(data) == HASHES[name]:
            return url
    raise RuntimeError(f"Media unavailable or changed: {name}")


def find(graph, caption):
    feed = graph.recent(datetime(2026, 12, 14, tzinfo=MSK))
    if not feed:
        raise RuntimeError("Could not verify Instagram feed")
    if not KNOWN_MEDIA.intersection(str(m["id"]) for m in feed):
        who = graph.request("GET", graph.user, {"fields": "username"})
        if who.get("username", "").strip().lower() != ACCOUNT:
            raise RuntimeError("Cannot confirm jupiteragency.ru")
    header = caption.splitlines()[0].casefold()
    found = [m["id"] for m in feed if (m.get("caption") or "").strip().casefold().startswith(header)]
    if len(found) > 1:
        raise RuntimeError("Multiple similar posts, no new publication")
    return found[0] if found else None


def receipt(graph, kind, media_id):
    print(f"::notice::{kind} media_id={media_id}", flush=True)
    fields = "id,media_type,media_product_type,permalink,timestamp"
    if kind == "carousel":
        fields += ",children{id}"
    for delay in (0, 4, 12, 30):
        if delay:
            time.sleep(delay)
        try:
            row = graph.request("GET", str(media_id), {"fields": fields})
            ids = {x["id"] for x in row.get("children", {}).get("data", [])}
            if kind == "carousel":
                valid = row["media_type"] == "CAROUSEL_ALBUM" and len(ids) == len(SLIDES)
            else:
                valid = row["media_type"] == "VIDEO" and row["media_product_type"] == "REELS"
            link = row["permalink"]
            dt = datetime.fromisoformat(row["timestamp"])
            if (valid and str(row["id"]) == str(media_id) and dt.tzinfo
                    and re.match(r"^https://(www\.)?instagram\.com/(p|reels?)/[A-Za-z0-9_-]+", link)):
                print(f"::notice::CONFIRMED {kind} {row['media_type']} {row.get('media_product_type', '')} "
                      f"media_id={media_id} slides={len(ids)} MSK={dt.astimezone(MSK).isoformat()} {link}")
                return
        except (RuntimeError, ValueError, KeyError, TypeError):
            pass
    raise RuntimeError("Confirmation incomplete. Check media_id before any action, do not resend.")


def deliver(graph, mode):
    if mode not in ("verify", "reel", "carousel"):
        raise RuntimeError("Unrecognised release")
    for kind in (RELEASE if mode == "verify" else [mode]):
        caption = (ROOT / (kind + ".txt")).read_text(encoding="utf-8").strip()
        existing = find(graph, caption)
        if existing:
            receipt(graph, kind, existing)
            continue
        urls = [validated_url(n) for n in RELEASE[kind]]
        if mode == "verify":
            print(f"::notice::READY {kind} files={len(urls)} account={ACCOUNT} no match, read only")
            continue
        guard()
        if kind == "reel":
            cid = graph.create({"media_type": "REELS", "video_url": urls[0], "caption": caption,
                                "share_to_feed": "true", "thumb_offset": "3100"})
        else:
            cid = create_container(graph, urls, caption)
        print(f"::notice::{kind} creation_id={cid}", flush=True)
        wait_ready(graph, [cid])
        existing = find(graph, caption)
        if existing:
            receipt(graph, kind, existing)
            return
        guard()
        print(f"::notice::{kind} media_publish requested once", flush=True)
        try:
            result = graph.publish(cid)
        except Exception:
            # Lost response. Only reads are safe after this point.
            for delay in (8, 20, 45):
                time.sleep(delay)
                result = find(graph, caption)
                if result:
                    break
            else:
                raise RuntimeError("Unconfirmed publication. Reconcile creation_id, never resend.") from None
        receipt(graph, kind, result)


def main():
    mode = select()
    inspect_files()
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
    deliver(Graph(user, token), mode)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        secret = os.environ.get("IG_ACCESS_TOKEN") or "redacted"
        print("::error::" + type(exc).__name__ + " " + str(exc).replace(secret, "[redacted]")[:240])
        raise SystemExit(1)

