"""One Instagram digest per Moscow evening, with durable recovery of the Graph container."""
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time
from datetime import date, datetime, time as wall_time, timedelta, timezone
from urllib.parse import quote, urlencode, urlparse

from channel_check import FEED, matches, public_feed, telegram
from instagram_publish import COVER_URL, MAX_AGE, POSTED, QUEUES, caption as legacy_caption
from instagram_publish import CHINA_CTA, git, graph_base, graph_error, http, is_china, safe_id


MSK = timezone(timedelta(hours=3))
LAUNCH = date(2026, 12, 11)
FIRST_SOURCE_DAY = date(2026, 12, 10)
START = wall_time(21, 30)
MAX_SLIDES = 10
STATE = "instagram_digest_state.json"
DIGEST_PREFIX = "Дайджест Jupiter Agency · "
STORAGE = Path("ig/digest")


def load_json(name, default):
    path = Path(name)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def utc_timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError(f"Время без часового пояса: {value}")
    return dt


def checkpoint(message, paths):
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898333+github-actions[bot]@users.noreply.github.com")
    git("add", "--", *paths)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet", "--", *paths])
    if diff.returncode == 0:
        return
    if diff.returncode != 1:
        diff.check_returncode()
    git("commit", "-m", message, "--", *paths)
    for attempt in range(3):
        git("pull", "--rebase", "origin", "main")
        if subprocess.run(["git", "push", "origin", "HEAD:main"]).returncode == 0:
            return
        if attempt < 2:
            time.sleep(3)
    raise RuntimeError("Не удалось сохранить контрольную точку дайджеста в main")


def persist(state, posted):
    for name, value in ((STATE, state), (POSTED, posted)):
        Path(name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    checkpoint("Instagram: состояние ежедневного дайджеста", [STATE, POSTED])


def cover_format(data):
    """Return a compatible ratio for a square or portrait JPEG, regardless of its filename."""
    if (not isinstance(data, bytes) or len(data) > 8_000_000
            or not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9")):
        return None
    offset = 2
    while offset + 4 < len(data) and data[offset] == 0xff:
        while offset < len(data) and data[offset] == 0xff:
            offset += 1
        if offset + 3 > len(data):
            return None
        marker = data[offset]
        size = int.from_bytes(data[offset + 1:offset + 3], "big")
        if size < 2 or offset + 1 + size > len(data) or marker in (0xd9, 0xda):
            return None
        if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
            if size < 8:
                return None
            h = int.from_bytes(data[offset + 4:offset + 6], "big")
            w = int.from_bytes(data[offset + 6:offset + 8], "big")
            if w > 0 and w == h:
                return "1:1"
            if w > 0 and 5 * w == 4 * h:
                return "4:5"
            return None
        offset += 1 + size
    return None


def transient(status):
    return status in (0, 429) or 500 <= status < 600


def cover(post):
    url = COVER_URL.format(id=safe_id(post["id"]))
    status, data = http("GET", url, raw=True, timeout=12)
    if transient(status):
        time.sleep(1)
        status, data = http("GET", url, raw=True, timeout=12)
    if status == 404:
        print(f"{post['id']}: хостинг ещё не подготовил обложку (HTTP 404)")
        return None
    if status != 200:
        raise ValueError(f"{post['id']}: обложка недоступна (HTTP {status})")
    if not cover_format(data):
        raise ValueError(f"{post['id']}: нужен JPEG 4:5 или 1:1 до 8 МБ, проверьте обложку")
    return data


def prepared_covers(posts):
    """For missing covers only, require independent full-text evidence from Telegram."""
    rows = None
    for post in posts:
        invalid = False
        try:
            data = cover(post)
        except ValueError as exc:
            print(f"::warning::{exc}")
            invalid, data = True, None
        if data is None:
            if rows is None:
                rows = public_feed(FEED, telegram)
            if matches(post, rows):
                try:
                    from seller_cards import social_card
                    data = social_card(post)
                    post["_generated"] = True
                    if cover_format(data) != "4:5":
                        raise ValueError("Invalid generated JPEG")
                    print(f"{post['id']} — резервная обложка по подтверждённому посту Telegram")
                except (ImportError, ValueError, OSError, KeyError) as exc:
                    print(f"::warning::{post['id']} — не удалось собрать резервную обложку ({type(exc).__name__})")
                    invalid, data = True, None
            else:
                print(f"{post['id']} — нет подтверждения в Telegram, ждём")
        elif cover_format(data) == "4:5" and post.get("takeaway"):
            values = post.get("vk", {})
            if values.get("before") and values.get("after"):
                try:
                    from seller_cards import social_card
                    data = social_card(post)
                    post["_generated"] = True
                except (ImportError, ValueError, OSError, KeyError) as exc:
                    print(f"::warning::{post['id']} — оставляем обложку сайта ({type(exc).__name__})")
        yield post, data, invalid


def preview():
    posts = candidates(datetime.now(MSK), set(load_json(POSTED, [])))
    ready = 0
    for post, data, _ in prepared_covers(posts):
        if data:
            ready += 1
            print(f"{post['id']} — готово, {cover_format(data)}")
    print(f"Предварительно готово {ready} из {len(posts)}. Отправки нет.")


def detail_for(items):
    """Use a prepared explainer only when its matching cover is the sole story."""
    if len(items) != 1:
        return None
    post, data = items[0]
    detail = Path("ig/digest-details") / (safe_id(post["id"]) + ".jpg")
    if detail.is_file():
        ratio = cover_format(detail.read_bytes())
        if ratio and ratio == cover_format(data):
            return detail
        print(f"::warning::Пропущен дополнительный слайд {detail.name} с неподходящим форматом")
    return None


def host_images(items):
    STORAGE.mkdir(parents=True, exist_ok=True)
    names = []
    for post, content in items:
        digest = hashlib.sha256(post["id"].encode()).hexdigest()[:12]
        name = f"{safe_id(post['id'])[:110]}-{digest}.jpg"
        (STORAGE / name).write_bytes(content)
        names.append(name)
    # Pin URLs to the actual commit, so later cleanups cannot change slides in flight.
    old = sorted((p for p in STORAGE.glob("*.jpg") if p.name not in names), reverse=True)
    for path in old[20 - len(names):]:
        path.unlink()
    detail = detail_for(items)
    extra = None
    if (detail is None and len(items) == 1 and items[0][0].get("takeaway")
            and not items[0][0].get("_generated") and cover_format(items[0][1]) == "4:5"):
        post, first = items[0]
        try:
            from seller_cards import card
            data = card("Практика", "Что проверить", post["takeaway"], portrait=True)
            if data != first:
                extra = STORAGE / ("action-" + names[0])
                extra.write_bytes(data)
        except (ImportError, ValueError, OSError, KeyError):
            extra = None
    checkpoint("Instagram: обложки ежедневного дайджеста", [str(STORAGE)])
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "emil999/jupiter-news")
    slides = [STORAGE / name for name in names]
    detail = detail or extra
    if detail is not None:
        slides.append(detail)
    urls = [f"https://raw.githubusercontent.com/{repo}/{revision}/{quote(path.as_posix())}" for path in slides]
    # The newly pushed revision may take a few seconds to reach the CDN.
    for url in urls:
        for attempt in range(6):
            if http("HEAD", url, timeout=10)[0] == 200:
                break
            if attempt < 5:
                time.sleep(3)
        else:
            raise RuntimeError(f"GitHub пока не отдаёт слайд {url.rsplit('/', 1)[-1]}")
    return urls


class MissingContainer(RuntimeError):
    """Graph explicitly reported an inaccessible/nonexistent container."""


class Graph:
    def __init__(self, user, token):
        self.user, self.token = user, token

    def request(self, method, node, params):
        params = dict(params, access_token=self.token)
        url = graph_base() + node
        args = (url + "?" + urlencode(params), None) if method == "GET" else (url, params)
        status, body = http(method, *args, timeout=30)
        if method == "GET" and transient(status):
            time.sleep(2)
            status, body = http(method, *args, timeout=30)
        if status != 200:
            try:
                error = json.loads(body).get("error") or {}
            except (TypeError, ValueError):
                error = {}
            if method == "GET" and params.get("fields") == "status_code" and (
                status == 404 or (error.get("code") == 100 and error.get("error_subcode") == 33)
            ):
                raise MissingContainer(f"Instagram: контейнер {node} больше недоступен")
            reason = graph_error(body).replace(self.token, "[redacted]")
            raise RuntimeError(f"Instagram {method} {node}: HTTP {status}, {reason}")
        return json.loads(body)

    def recent(self, since):
        params = {"fields": "id,caption,timestamp", "limit": 100}
        rows = []
        for _ in range(10):
            page = self.request("GET", self.user + "/media", params)
            batch = page["data"]
            rows.extend(batch)
            if not batch or not page.get("paging", {}).get("next"):
                break
            if min(utc_timestamp(m["timestamp"]) for m in batch) < since:
                break
            params["after"] = page["paging"]["cursors"]["after"]
        else:
            raise RuntimeError("Не удалось дочитать ленту Instagram до начала проверяемого периода")
        return rows

    def create(self, params):
        return self.request("POST", self.user + "/media", params)["id"]

    def status(self, creation_id):
        return self.request("GET", creation_id, {"fields": "status_code"})["status_code"]

    def publish(self, creation_id):
        return self.request("POST", self.user + "/media_publish", {"creation_id": creation_id})["id"]


def wait_ready(graph, container_ids):
    left = set(container_ids)
    for delay in (0, 15, 30, 60, 60, 60):
        if delay:
            time.sleep(delay)
        for cid in list(left):
            status = graph.status(cid)
            if status == "FINISHED":
                left.remove(cid)
            elif status in ("ERROR", "EXPIRED", "PUBLISHED"):
                raise RuntimeError(f"Контейнер {cid}: {status}")
        if not left:
            return
    raise RuntimeError("Истекло время ожидания готовности контейнера Instagram")


def create_container(graph, urls, caption):
    if len(urls) == 1:
        return graph.create({"image_url": urls[0], "caption": caption})
    children = [graph.create({"image_url": url, "is_carousel_item": "true"}) for url in urls]
    wait_ready(graph, children)
    return graph.create({"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})


def candidates(now, posted):
    by_id = {}
    for queue in QUEUES:
        for post in load_json(queue, []):
            if not post.get("id") or not post.get("text") or post["id"] in posted:
                continue
            try:
                created = utc_timestamp(post["created_at"])
            except (KeyError, TypeError, ValueError):
                continue
            if created.astimezone(MSK).date() >= FIRST_SOURCE_DAY and timedelta(0) <= now-created <= MAX_AGE:
                by_id[post["id"]] = (created, dict(post, _china=queue == QUEUES[1] or is_china(post)))
    return [p for _, p in sorted(by_id.values(), key=lambda entry: (entry[0], entry[1]["id"]))]


def digest_caption(day, posts, details=True):
    header = DIGEST_PREFIX + day.strftime("%d.%m.%Y")
    blocks, sentences = [], []
    for index, post in enumerate(posts, 1):
        china = post.get("_china") or is_china(post)
        title = post.get("title") or post["text"].split("\n", 1)[0]
        source = post.get("source") or urlparse(post.get("link", "")).hostname or "источник не указан"
        heading = f"{index}. " + ("Закупки в Китае · " if china else "") + " ".join(title.split())
        blocks.append([heading, "", "Источник: " + " ".join(source.split())])
        if not details:
            continue
        paragraphs, complete = [], []
        removed_bot_cta = False
        for paragraph in post["text"].splitlines():
            keep = []
            for part in re.split(r"(?<=[.!?…])\s+(?=[А-ЯЁA-Z0-9«])", paragraph.strip()):
                if not part:
                    continue
                if re.search(r"t\.me/|(?:заявк\w*|напишите|оставьте).{0,80}\bбот", part, re.I):
                    removed_bot_cta = True
                    continue
                keep.append(part)
                if re.search(r"[.!?…][»”)]?$", part) and part.rstrip(".!?…").casefold() != title.rstrip(".!?…").casefold():
                    complete.append(part)
            if keep:
                paragraphs.append(" ".join(keep))
        if len(posts) == 1:
            if removed_bot_cta and china:
                paragraphs.append(CHINA_CTA)
            body = "\n\n".join(paragraphs)
            # Normal queue entries are <=600 characters. Preserve their full paragraphs.
            if body and len("\n\n".join([header, heading, body, blocks[-1][2]])) <= 2200:
                blocks[-1][1] = body
        takeaway = post.get("takeaway", "").strip()
        if takeaway and len(takeaway) <= 105 and not re.search(r"https?://|t\.me/|\bбот", takeaway, re.I):
            complete = [takeaway] + [s for s in complete if s != takeaway]
        sentences.append(complete)

    def format_caption():
        return "\n\n".join([header] + ["\n".join(part for part in block if part) for block in blocks])

    if details and not (len(posts) == 1 and blocks[0][1]):
        # Start with every title and source. Distribute the spare space in rounds
        # without dropping a slide or chopping off the end of a statement.
        rounds = len(sentences[0]) if len(posts) == 1 else (2 if len(posts) <= 4 else 1)
        for sentence_no in range(rounds):
            for block, choices in zip(blocks, sentences):
                if sentence_no >= len(choices):
                    continue
                addition = choices[sentence_no]
                if len(format_caption()) + len(addition) + 1 <= 2200:
                    block[1] += (" " if block[1] else "") + addition
    return format_caption()


def digest_in_feed(recent, day, last):
    header = DIGEST_PREFIX + day.strftime("%d.%m.%Y")
    for row in recent:
        caption = (row.get("caption") or "").strip()
        if not caption.startswith(DIGEST_PREFIX):
            continue
        if caption.splitlines()[0].strip() == header:
            return True
        # A confirmed makeup for yesterday must not consume this evening's slot.
        # Only exempt that exact media ID. Unrecognized digests still block a repeat.
        if (row.get("id") and row["id"] == last.get("media_id")
                and last.get("day") != day.isoformat() and last.get("published_on") == day.isoformat()):
            continue
        if utc_timestamp(row["timestamp"]).astimezone(MSK).date() == day:
            return True
    return False


def confirm(state, posted, pending, day, media_id=None):
    state.pop("pending", None)
    state["last_digest"] = {"day": day.isoformat(), "ids": pending["ids"],
                            "media_id": media_id, "creation_id": pending["creation_id"]}
    if "slide_count" in pending:
        state["last_digest"]["slide_count"] = pending["slide_count"]
    if pending.get("makeup"):
        state["last_digest"].update(day=pending["day"], published_on=day.isoformat())
    posted.extend(pid for pid in pending["ids"] if pid not in posted)
    persist(state, posted)


def run(now, graph):
    # Recheck the real clock just before submission if a late backup spans midnight.
    live = now is None
    now = datetime.now(MSK) if live else now.astimezone(MSK)
    day = now.date()
    state = load_json(STATE, {})
    posted = load_json(POSTED, [])
    pending = state.get("pending")
    in_window = day >= LAUNCH and now.time() >= START
    if not pending and (not in_window or state.get("last_digest", {}).get("day") == day.isoformat()):
        return

    since = now - MAX_AGE
    if pending:
        since = min(since, datetime.combine(date.fromisoformat(pending["day"]), wall_time.min, MSK))
    recent = graph.recent(since)
    if pending:
        match = next((row for row in recent if row.get("caption") == pending["caption"]), None)
        if match:
            actual_day = utc_timestamp(match["timestamp"]).astimezone(MSK).date()
            confirm(state, posted, pending, actual_day, match["id"])
            pending = None
        elif pending.get("confirmed_at"):
            # Even if the caption was subsequently edited or the post deleted, Meta
            # already confirmed these IDs. Once that observation is from a previous
            # day, it cannot consume today's slot. Preserve the known time as such.
            confirmed_day = utc_timestamp(pending["confirmed_at"]).astimezone(MSK).date()
            if day <= confirmed_day:
                return
            state["last_undated_confirmation"] = state.pop("pending")
            persist(state, posted)
            pending = None
        else:
            cid = pending["creation_id"]
            # Graph expires an unpublished container after 24 hours. Some expired nodes
            # disappear instead of reporting EXPIRED. Reconcile against media first.
            born = utc_timestamp(pending["prepared_at"]) if "prepared_at" in pending else datetime.combine(
                date.fromisoformat(pending["day"]), wall_time.max, MSK)
            old_container = now - born > timedelta(hours=26)
            try:
                code = graph.status(cid)
            except MissingContainer:
                if not old_container:
                    raise
                code = "EXPIRED"
            if old_container and code == "IN_PROGRESS":
                code = "EXPIRED"
            if code == "PUBLISHED":
                # The media exists, but its actual Moscow date is unknown. A delayed
                # result may belong to yesterday. Keep the durable pending record
                # and only reconcile from a dated feed row; never submit it again.
                pending["confirmed_at"] = now.isoformat()
                posted.extend(pid for pid in pending["ids"] if pid not in posted)
                persist(state, posted)
                print("Instagram подтвердил публикацию, ожидаем идентификатор и время в ленте")
                return
            if code in ("ERROR", "EXPIRED") or (pending["day"] != day.isoformat() and code == "FINISHED" and in_window):
                # Before replacing a previous day's finished container we have checked both its
                # status and the complete relevant feed. It will never be submitted by this job again.
                state.pop("pending")
                persist(state, posted)
                pending = None
            elif pending["day"] != day.isoformat() or not in_window:
                print(f"Ожидание результата предыдущего дайджеста ({code})")
                return

    last = state.get("last_digest", {})
    if not in_window or last.get("day") == day.isoformat() or digest_in_feed(recent, day, last):
        return
    if not pending:
        posts = candidates(now, set(posted))
        legacy_heads = {(row.get("caption") or "")[:120] for row in recent}
        recovered = [post["id"] for post in posts if legacy_caption(post)[:120] in legacy_heads]
        if recovered:
            posted.extend(recovered)
            persist(state, posted)
        groups = {}
        invalid = 0
        eligible = [p for p in posts if p["id"] not in recovered]
        for post, data, rejected in prepared_covers(eligible):
            if data is None:
                invalid += int(rejected)
                continue
            # Keep one aspect ratio so Instagram won't crop text, logos or sources.
            items = groups.setdefault(cover_format(data), [])
            if len(digest_caption(day, [p for p, _ in items] + [post], details=False)) > 2200:
                print(f"::warning::{post['id']}: заголовок и источник не помещаются в подпись")
                invalid += 1
                continue
            items.append((post, data))
            if len(items) == MAX_SLIDES:
                break
        if not groups or not any(groups.values()):
            if invalid:
                raise RuntimeError(f"Дайджест не опубликован. Отклонено материалов: {invalid}")
            print("Нет новых материалов с готовыми обложками")
            return
        ratio, items = max(groups.items(), key=lambda pair: len(pair[1]))
        articles = [post for post, _ in items]
        print(f"Обложек в выпуске: {len(articles)}, формат {ratio}")
        caption = digest_caption(day, articles)
        urls = host_images(items)
        # Committing the images can rebase onto a newer main. Never overwrite another
        # publisher's status with the snapshot taken before the download.
        if load_json(STATE, {}) != state or load_json(POSTED, []) != posted:
            print("Журнал изменился во время подготовки обложек. Повторим со свежими данными.")
            return
        cid = create_container(graph, urls, caption)
        pending = {"day": day.isoformat(), "ids": [p["id"] for p in articles], "caption": caption, "creation_id": cid,
                   "prepared_at": now.isoformat(), "slide_count": len(urls)}
        state["pending"] = pending
        # The parent ID must be durably on origin/main before any media_publish attempt.
        persist(state, posted)

    cid = pending["creation_id"]
    wait_ready(graph, [cid])
    if live and datetime.now(MSK).date() != day:
        print("Наступил следующий московский день, дайджест отложен")
        return
    media_id = graph.publish(cid)
    if not media_id:
        raise RuntimeError("Instagram не подтвердил идентификатор публикации")
    confirm(state, posted, pending, day, media_id)
    print(f"Дайджест за {day} опубликован: {media_id}, материалов: {len(pending['ids'])}")
    try:
        # The receipt is already committed. A delayed metadata lookup is never a reason to repost.
        fields = "id,media_type,permalink,timestamp"
        expected = pending.get("slide_count", len(pending["ids"]))
        if expected > 1:
            fields += ",children{id}"
        result = graph.request("GET", media_id, {"fields": fields})
        slides = len(result.get("children", {}).get("data", [])) or 1
        print(f"::notice::Instagram {result['media_type']}, слайдов: {slides}, "
              f"{result['timestamp']} {result['permalink']}")
        if slides != expected:
            print("::warning::Проверьте количество слайдов в опубликованном дайджесте")
    except (RuntimeError, ValueError, KeyError):
        print("::warning::Публикация подтверждена, но ссылка пока не получена")


def main():
    if sys.argv[1:] == ["--preview"]:
        preview()
        return 0
    if len(sys.argv) != 1:
        return 2
    user, token = (os.environ.get(k, "").strip() for k in ("IG_USER_ID", "IG_ACCESS_TOKEN"))
    if not user or not token:
        print("::error::Отсутствуют IG_USER_ID или IG_ACCESS_TOKEN")
        return 1
    try:
        run(None, Graph(user, token))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"::error::{str(error).replace(token, '[redacted]')}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
