"""Send at most one Instagram private reply to an explicit request on a Jupiter post."""
import argparse
import base64
import datetime as dt
import http.client
import json
import os
from pathlib import Path
import re
import sys
import time
import unicodedata
import urllib.parse

ROOT = Path(__file__).resolve().parents[1]
REPO = "emil999/jupiter-news"
STATE = "instagram/reply_windows.json"
REPLIES = ROOT / "instagram/private_replies.json"
META = "graph.instagram.com"
HANDLE = "jupiteragency.ru"
UTC = dt.timezone.utc
WORD = r"[А-ЯЁа-яё]{3,24}"
CTA = re.compile(r"(?<!\w)напишите\s+«(" + WORD + r")»\s+в\s+комментариях\b", re.I)
COMMENT_FIELDS = "id,text,timestamp,from,username,hidden,parent_id"
MEDIA_FIELDS = ("id,caption,username,timestamp,media_type,media_product_type,"
                "comments_count,comments.limit(5){" + COMMENT_FIELDS + "}")
FALLBACK = ("Здравствуйте! Это Jupiter Agency. Вы оставили слово «{}». "
            "Чтобы обсудить услугу из публикации, расскажите, пожалуйста, "
            "какой у вас товар и какую задачу хотите решить?")


class Stop(Exception):
    """Only fixed messages, numeric error codes and aggregate counts can go to public logs."""


class TemporaryReadError(Stop):
    """Only an idempotent read can be retried after a network or server error."""


def ident(value):
    return str(value) if re.fullmatch(r"[1-9][0-9]{0,30}", str(value)) else ""


def instant(value):
    try:
        t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if t.tzinfo:
            return t.astimezone(UTC)
    except (ValueError, AttributeError, TypeError):
        pass
    raise Stop("Missing or invalid timestamp")


def iso(t):
    return t.astimezone(UTC).isoformat(timespec="seconds")


def fold(text):
    return unicodedata.normalize("NFC", text).upper().replace("Ё", "Е")


def single_word(text):
    if not isinstance(text, str) or not text or len(text) > 160:
        return ""
    # Only surrounding punctuation/emoji/space. No substrings, tags or @mentions.
    text = unicodedata.normalize("NFC", text)
    def trim(c):
        return c not in "#@_" and (c.isspace() or c in "\ufe0f\u200d" or
                                   unicodedata.category(c)[0] in "PS")
    while text and trim(text[0]):
        text = text[1:]
    while text and trim(text[-1]):
        text = text[:-1]
    return fold(text) if re.fullmatch(WORD, text) else ""


def invitation_words(media, replies):
    """No private replies on editorial digests, even if an old CTA slips in."""
    caption = (media.get("caption") or "").strip()
    kind = media.get("media_product_type")
    if kind not in {"REELS", "FEED"} or "jupiter" not in caption.casefold():
        return {}
    if caption.casefold().startswith("дайджест jupiter"):
        # Historical posts can keep their existing single-keyword behavior.
        if (kind != "FEED" or not media.get("timestamp")
                or instant(media["timestamp"]) >= instant("2026-12-22T00:00:00+03:00")):
            return {}
        try:
            edition = dt.datetime.strptime(caption.splitlines()[0].strip(), "Дайджест Jupiter Agency · %d.%m.%Y")
        except ValueError:
            return {}
        if edition.date() >= dt.date(2026, 12, 22):
            return {}
    matches = CTA.findall(caption)
    if len(matches) != 1:
        return {}
    return {fold(matches[0]): matches[0].upper()}


def templates():
    raw = json.loads(REPLIES.read_text(encoding="utf-8"))
    result = {}
    for word, text in raw.items():
        key = single_word(word)
        if (not key or key in result or word != word.upper() or
                not re.fullmatch(WORD, word) or not isinstance(text, str) or
                not 35 <= len(text) <= 500 or len(text.encode()) > 950 or
                any(t in text.casefold() for t in ("://", "@", "\n"))):
            raise Stop("Invalid or conflicting private reply template")
        result[key] = text
    if not result:
        raise Stop("Empty reply library")
    return result


def request(host, token, method, path, body=None):
    """Never replay a write, including a private reply with an unknown outcome."""
    try:
        return _request(host, token, method, path, body)
    except TemporaryReadError:
        if method != "GET":
            raise
        time.sleep(2)
        return _request(host, token, method, path, body)


def _request(host, token, method, path, body):
    """Use only the two fixed hosts. No redirects, raw URLs or API error bodies in logs."""
    if host not in {META, "api.github.com"} or not token or not path.startswith("/"):
        raise Stop("Missing connection settings")
    conn = http.client.HTTPSConnection(host, timeout=18)
    try:
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
        headers = {"Authorization": "Bearer " + token, "User-Agent": "Jupiter-Private-Replies",
                   "Content-Type": "application/json", "Accept": "application/json"}
        conn.request(method, path, data, headers)
        res = conn.getresponse()
        if method == "GET" and 500 <= res.status < 600:
            raise TemporaryReadError(f"{host} GET HTTP {res.status}")
        doc = json.loads(res.read(4000000))
        if not isinstance(doc, dict):
            raise Stop(f"{host} {method} unexpected response")
        if not 200 <= res.status < 300 or "error" in doc:
            err = doc.get("error")
            code = err.get("code") if isinstance(err, dict) else None
            detail = f" code {code}" if type(code) is int else ""
            raise Stop(f"{host} {method} HTTP {res.status}{detail}")
        return doc
    except (OSError, http.client.HTTPException):
        error = TemporaryReadError if method == "GET" else Stop
        raise error(f"{host} {method} result unconfirmed") from None
    except ValueError:
        raise Stop(f"{host} {method} unexpected response") from None
    finally:
        conn.close()


class Instagram:
    def __init__(self):
        self.account = ident(os.environ.get("IG_USER_ID", "").strip())
        self.token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
        self.version = os.environ.get("GRAPH_API_VERSION", "").strip() or "v25.0"
        if not self.account or not self.token or not re.fullmatch(r"v[0-9]+\.0", self.version):
            raise Stop("Check Instagram account configuration")

    def get(self, edge, fields, limit, after=None):
        opts = {"fields": fields, "limit": limit}
        if after:
            opts["after"] = after
        return request(META, self.token, "GET",
                       f"/{self.version}/{edge}?" + urllib.parse.urlencode(opts))

    @staticmethod
    def rows(page):
        items = page.get("data")
        if not isinstance(items, list) or not all(isinstance(m, dict) for m in items):
            raise Stop("Malformed list from Instagram")
        return items

    @staticmethod
    def after(page):
        # Never use the next URL, which may contain a token.
        paging = page.get("paging") or {}
        if not paging.get("next"):
            return None
        after = (paging.get("cursors") or {}).get("after")
        if not isinstance(after, str) or not after or len(after) > 4096:
            raise Stop("Incomplete Instagram pagination")
        return after

    def media(self, start, quick=False):
        cursor = None
        for _ in range(20):
            page = self.get(self.account + "/media", MEDIA_FIELDS, 4 if quick else 25, cursor)
            rows = self.rows(page)
            if not rows and not cursor:
                raise Stop("No account media available")
            for m in rows:
                if instant(m.get("timestamp")) >= start and ident(m.get("id")):
                    yield m
            cursor = self.after(page)
            if not cursor or any(instant(m["timestamp"]) < start for m in rows):
                return
        raise Stop("Media page limit reached. Review polling coverage")

    def comments(self, media, floor, boundary):
        nested = media.get("comments")
        if nested is None and media.get("comments_count") == 0:
            return
        edge = ident(media["id"]) + "/comments"
        if nested is not None:
            rows = self.rows(nested)
            # The edge is newest first. Only retrieve history for a new comment.
            if rows and all(instant(c.get("timestamp")) <= boundary for c in rows):
                return
            if (not (nested.get("paging") or {}).get("next")
                    and len(rows) >= media.get("comments_count", len(rows))):
                yield from rows
                return
            # Expanded lists may have a different cursor format. Read the edge from its start.
        cursor = None
        for _ in range(25):
            page = self.get(edge, COMMENT_FIELDS, 50, cursor)
            rows = self.rows(page)
            yield from rows
            cursor = self.after(page)
            if not cursor or any(instant(c.get("timestamp")) < floor for c in rows):
                return
        raise Stop("Comment page limit reached. No partial selection")

    def send(self, cid, text):
        if not ident(cid):
            raise Stop("Missing comment reference")
        result = request(META, self.token, "POST", f"/{self.version}/{self.account}/messages",
                         {"recipient": {"comment_id": cid}, "message": {"text": text}})
        if not result.get("message_id") or not result.get("recipient_id"):
            raise Stop("Instagram did not confirm the private reply")


class Windows:
    """One public post ID and a time boundary per active post. Never write personal data."""
    url = f"/repos/{REPO}/contents/{STATE}"

    def __init__(self, value, sha):
        self.sha = sha
        self.value = value
        self.start = instant(value["active_from"])
        if type(value["enabled"]) is not bool or not isinstance(value["through"], dict):
            raise Stop("Invalid reply settings")
        for mid, end in value["through"].items():
            if not ident(mid) or instant(end) < self.start:
                raise Stop("Invalid reply window")

    @classmethod
    def load(cls):
        doc = request("api.github.com", os.environ["GH_TOKEN"], "GET", cls.url + "?ref=main")
        return cls(json.loads(base64.b64decode(doc["content"])), doc["sha"])

    def boundary(self, mid):
        return instant(self.value["through"].get(mid, self.value["active_from"]))

    def reserve(self, mid, end):
        if not self.value["enabled"] or not self.sha or not ident(mid) or self.boundary(mid) >= end:
            raise Stop("Cannot reserve reply window")
        new = {**self.value, "through": {**self.value["through"], mid: iso(end)}}
        payload = (json.dumps(new, ensure_ascii=False, indent=2) + "\n").encode()
        # GitHub requires the current blob SHA. A race or timeout stops before any DM.
        result = request("api.github.com", os.environ["GH_TOKEN"], "PUT", self.url, {
            "message": "Instagram: reserve private reply window", "branch": "main",
            "sha": self.sha, "content": base64.b64encode(payload).decode()})
        saved = result.get("content") or {}
        if (saved.get("path") != STATE or not saved.get("sha") or saved["sha"] == self.sha
                or not (result.get("commit") or {}).get("sha")):
            raise Stop("Reply window not confirmed")
        self.sha, self.value = saved["sha"], new


def choose(ig, media, words, start, boundary, end):
    owner = (media.get("username") or "").casefold()
    if not owner:
        raise Stop("Cannot identify the media owner")
    first = {}
    seen = set()
    for c in ig.comments(media, start, boundary):
        word = single_word(c.get("text"))
        if c.get("hidden") or c.get("parent_id") or word not in words:
            continue
        created = instant(c.get("timestamp"))
        if created <= start or created > end or created < instant(media["timestamp"]):
            continue
        cid = ident(c.get("id"))
        author = c.get("from") or {}
        uid = ident(author.get("id"))
        name = (author.get("username") or c.get("username") or "").casefold()
        if not cid or not uid or not name:
            print("::warning::Incomplete author or comment details. Skipped.")
            continue
        if cid in seen or name == owner or uid == ig.account:
            continue
        seen.add(cid)
        # Compare with previous qualifying comments on this post in memory only.
        candidate = (created, cid, word)
        first[uid] = min(first.get(uid, candidate), candidate)
    # Meta allows seven days. Leave a safety margin for the API calls.
    floor = max(boundary, end - dt.timedelta(days=7) + dt.timedelta(minutes=10))
    return [(cid, word) for created, cid, word in sorted(first.values()) if created > floor]


def poll(ig, state, now, live=False, recent_since=None):
    replies = templates()
    end = now.astimezone(UTC).replace(microsecond=0) - dt.timedelta(seconds=3)
    if live and not state.value["enabled"]:
        print("Private replies paused")
        return
    if live and end <= state.start:
        print("Waiting for activation")
        return
    matched = sent = invitations = 0
    failed = []
    latest = None
    visited = set()
    since = state.start if recent_since is None else max(recent_since, state.start)
    for media in ig.media(since, quick=recent_since is not None):
        mid = ident(media.get("id"))
        words = invitation_words(media, replies)
        if not mid or not words or mid in visited:
            continue
        if (media.get("username") or "").casefold() != HANDLE:
            raise Stop("Unexpected profile on a keyword post. Check the linked Instagram account")
        published = instant(media["timestamp"])
        if not since <= published <= now:
            continue
        visited.add(mid)
        invitations += 1
        latest = max(latest, published) if latest is not None else published
        through = state.boundary(mid)
        if through >= end:
            continue
        try:
            ids = choose(ig, media, words, state.start, through, end)
        except Stop as exc:
            failed.append(str(exc))
            continue
        if not ids:
            continue
        matched += len(ids)
        if not live:
            continue
        if len(ids) > 100 or sent + len(ids) > 100:
            raise Stop("Unusual volume. Check before replying")
        state.reserve(mid, end)
        for cid, word in ids:
            reply = replies.get(word, FALLBACK.format(words[word]))
            try:
                ig.send(cid, reply)
                sent += 1
            except Stop as exc:
                # The window is already reserved. Never repeat an uncertain POST.
                failed.append(str(exc) + ". Check Direct manually. No automatic resend")
    print(f"IG replies: mode={'live' if live else 'check'} templates={len(replies)} "
          f"posts={invitations} eligible={matched} confirmed={sent}")
    if failed:
        raise Stop(" | ".join(sorted(set(failed))))
    return latest


def utc_now():
    return dt.datetime.now(UTC)


def interval(published, now):
    """Seconds between reads, anchored to Instagram's timestamp, not job start."""
    if published is None:
        return 0
    age = (now - published).total_seconds()
    if not 0 <= age < 3600:
        return 0
    if age < 600:
        return 15
    if age < 1800:
        return 30
    return 60


def run(live, event):
    ig = Instagram()
    state = Windows.load()
    started = utc_now()
    published = poll(ig, state, started, live)
    if not live or not state.value["enabled"]:
        return

    # Publisher completion may precede visibility in the media edge. One
    # additional read is also useful for manually requested checks.
    if not interval(published, started) and event in {"workflow_run", "workflow_dispatch"}:
        time.sleep(15)
        state = Windows.load()
        if not state.value["enabled"]:
            return
        started = utc_now()
        published = poll(ig, state, started, live)

    if not interval(published, started):
        return
    deadline = published + dt.timedelta(hours=1)
    next_full = started + dt.timedelta(minutes=5)
    tick = started
    # One writer. A delayed or repeated job can use only the remaining time.
    # Limit scans to the recent window between periodic full checks.
    for _ in range(112):
        period = interval(published, tick)
        if not period:
            break
        due = min(deadline, next_full, tick + dt.timedelta(seconds=period))
        lag = (due - utc_now()).total_seconds()
        if lag > 0:
            time.sleep(lag)
        state = Windows.load()
        if not state.value["enabled"]:
            print("Private replies paused")
            break
        tick = utc_now()
        full = tick >= next_full or tick >= deadline
        if full:
            next_full = tick + dt.timedelta(minutes=5)
        recent_since = None if full else tick - dt.timedelta(hours=1)
        poll(ig, state, tick, live, recent_since=recent_since)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--poll", action="store_true", help="Respond to current opt-ins on main")
    args = parser.parse_args()
    if args.poll:
        if (os.getenv("GITHUB_REPOSITORY") != REPO or os.getenv("GITHUB_REF") != "refs/heads/main"
                or os.getenv("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch", "workflow_run"}
                or os.getenv("IG_REPLY_MODE") != "live"):
            raise Stop("Live responses require the authorized workflow")
    run(args.poll, os.getenv("GITHUB_EVENT_NAME"))


if __name__ == "__main__":
    try:
        main()
    except Stop as exc:
        sys.exit("::error::" + str(exc))
    except Exception as exc:
        sys.exit(f"::error::Private reply check stopped ({type(exc).__name__}). Check state and Direct.")
