"""One Instagram digest per Moscow evening, with durable recovery of the Graph container."""
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import uuid
import time
from datetime import date, datetime, time as wall_time, timedelta, timezone
from urllib.parse import quote, urlencode, urlparse

from channel_check import FEED, matches, public_feed, telegram
import instagram_card
from instagram_publish import COVER_URL, MAX_AGE, POSTED, QUEUES, caption as legacy_caption
from instagram_publish import CHINA_CTA, git, graph_base, graph_error, http, is_china, safe_id


MSK = timezone(timedelta(hours=3))
LAUNCH = date(2026, 12, 11)
FIRST_SOURCE_DAY = date(2026, 12, 10)
ARM_FROM = wall_time(19, 15)
PREPARE = wall_time(21, 15)
START = wall_time(21, 30)
RECOVER_BEFORE = wall_time(3)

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


def clock():
    return datetime.now(MSK)


def edition_at(now):
    """A late scheduler may still serve the preceding edition, never tomorrow's."""
    now = now.astimezone(MSK)
    if now.time() < RECOVER_BEFORE:
        day = now.date() - timedelta(days=1)
    elif now.time() >= ARM_FROM:
        day = now.date()
    else:
        return None
    return day if day >= LAUNCH else None


def wait_until(moment):
    while (remaining := (moment - clock()).total_seconds()) > 0:
        time.sleep(min(remaining, 300))
        if remaining > 300:
            print(f"Время по Москве {clock():%H:%M:%S}. Ждём {moment:%H:%M:%S}.", flush=True)


def arm():
    day = edition_at(clock())
    if not day:
        print("Вне окна подготовки и восстановления дайджеста.")
        return
    when = datetime.combine(day, PREPARE, MSK)
    print(f"Дайджест {day}. Подготовка с {when.isoformat()}, выпуск в 21:30 МСК.", flush=True)
    wait_until(when)
    if edition_at(clock()) != day:
        raise RuntimeError("Время резервного запуска истекло")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        print(f"day={day}", file=out)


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
        # Do not let a rebase silently merge a second claim, even when Git
        # could merge two edits to different lines of the same ledger.
        git("fetch", "--no-tags", "origin", "main")
        if subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", "FETCH_HEAD"]).returncode == 0:
            # Lost acknowledgement of a successful push.
            git("diff", "--quiet", "HEAD", "FETCH_HEAD", "--", STATE, POSTED)
            git("merge", "--ff-only", "FETCH_HEAD")
            return
        git("diff", "--quiet", "HEAD^", "FETCH_HEAD", "--", STATE, POSTED)
        git("rebase", "FETCH_HEAD")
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
        needs_offer = instagram_card.requires_offer(post)
        if needs_offer and not instagram_card.draft(post):
            print(f"::warning::{post['id']} — проверьте слайд, услугу и слово. Отложено.")
            yield post, None, True
            continue
        if "instagram" in post and not instagram_card.draft(post):
            print(f"::warning::{post['id']} — проверьте текст Instagram. Используем исходный материал.")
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
                    data = instagram_card.render(post)
                    if cover_format(data) != "4:5":
                        raise ValueError("Invalid generated JPEG")
                    print(f"{post['id']} — резервная обложка по подтверждённому посту Telegram")
                except (ImportError, ValueError, OSError, KeyError) as exc:
                    print(f"::warning::{post['id']} — не удалось собрать резервную обложку ({type(exc).__name__})")
                    invalid, data = True, None
            else:
                print(f"{post['id']} — нет подтверждения в Telegram, ждём")
        elif needs_offer or (cover_format(data) == "4:5" and instagram_card.draft(post)):
            try:
                rendered = instagram_card.render(post)
                if cover_format(rendered) != "4:5":
                    raise ValueError("Invalid generated JPEG")
                data = rendered
            except (ImportError, ValueError, OSError, KeyError) as exc:
                if needs_offer:
                    data, invalid = None, True
                    print(f"::warning::{post['id']} — не собран слайд с услугой ({type(exc).__name__})")
                else:
                    print(f"::warning::{post['id']} — оставляем обложку сайта ({type(exc).__name__})")
        yield post, data, invalid


def preview():
    posts = candidates(datetime.now(MSK), set(load_json(POSTED, [])))
    ready = 0
    checked = []
    for post, data, _ in prepared_covers(posts):
        if data:
            ready += 1
            if len(checked) < MAX_SLIDES:
                checked.append(post)
            print(f"{post['id']} — готово, {cover_format(data)}")
    if checked:
        caption = digest_caption(clock().date(), checked)
        print(f"Символов в подписи: {len(caption)}")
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
    checkpoint("Instagram: обложки ежедневного дайджеста", [str(STORAGE)])
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "emil999/jupiter-news")
    slides = [STORAGE / name for name in names]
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
            raise TemporaryPreparationError(f"GitHub пока не отдаёт слайд {url.rsplit('/', 1)[-1]}")
    return urls


class TemporaryPreparationError(RuntimeError):
    """Retryable failure before submission. Never wrap media_publish in this."""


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
            error_type = RuntimeError
            if transient(status) and node == self.user + "/media":
                error_type = TemporaryPreparationError
            raise error_type(f"Instagram {method} {node}: HTTP {status}, {reason}")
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


def service_invitation(posts):
    """Offer one relevant next step for the whole edition."""
    if not posts:
        return ""
    china = [bool(p.get("_china") or is_china(p)) for p in posts]
    if all(china):
        return ("Нужна закупка из Китая? Напишите «КИТАЙ» в комментариях. "
                "В Jupiter подберём фабрику и рассчитаем стоимость партии до вашего склада.")
    if any(china):
        return ("Сколько останется с товара после закупки, доставки и расходов площадки? "
                "Чтобы заказать расчёт в Jupiter, напишите «РАСЧЁТ» в комментариях.")
    return ("Хотите разобрать продажи своего магазина с Jupiter? "
            "Напишите «РАЗБОР» в комментариях. Проверим, какие расходы влияют на прибыль с выкупа.")


def digest_caption(day, posts, details=True):
    """Keep title, context and action together. Never lead with a detached calculation."""
    header = DIGEST_PREFIX + day.strftime("%d.%m.%Y")
    blocks, choices = [], []
    words = set()
    for index, post in enumerate(posts, 1):
        china = post.get("_china") or is_china(post)
        slide = instagram_card.copy_for(post)
        source = post.get("source") or urlparse(post.get("link", "")).hostname or "источник не указан"
        heading = f"{index}. " + ("Закупки в Китае · " if china else "") + slide.title
        # Reserve a complete line for every service before fitting optional detail.
        # The same minimum is used when counting which slides fit in an edition.
        line = ""
        if slide.keyword and slide.keyword not in words:
            words.add(slide.keyword)
            line = slide.invitation
        blocks.append([heading, "", "Источник · " + " ".join(source.split()), "", line])
        if not details:
            continue
        fact = slide.fact
        if slide.kind == "example" and fact and "условный пример" not in fact.lower():
            fact = "Условный пример. " + fact
        if len(posts) == 1 and not instagram_card.draft(post):
            paragraphs = list(instagram_card.paragraphs(post))
            if (day < date(2026, 12, 21) and china and
                    re.search(r"t\.me/|\bбот(?:а|е|у|ом)?\b", post["text"], re.I)):
                paragraphs.append(CHINA_CTA)
            full = "\n\n".join(paragraphs)
            if full and len("\n\n".join([header, heading, full, blocks[-1][2]])) <= 2200:
                fact = full
        choices.append((fact, slide.action, slide.offer))

    def formatted():
        return "\n\n".join([header] + ["\n".join(filter(None, b)) for b in blocks]) + invitation

    # An invitation must never displace a slide or its source. Preserve existing
    # captions for previous editions, including pending overnight recoveries.
    invitation = ""
    if details and not words and day >= date(2026, 12, 21) and posts:
        footer = "\n\n" + service_invitation(posts)
        if len(formatted()) + len(footer) <= 2200:
            invitation = footer

    # The offer and action remain visible in full on each slide, even if a
    # large carousel only has room for headlines, sources and keywords.
    for block, (_, _, offer) in zip(blocks, choices):
        if offer and len(formatted()) + len(offer) + 1 <= 2200:
            block[3] = offer
    for field in range(2):
        for block, pair in zip(blocks, choices):
            part = pair[field]
            if not part or (field == 1 and not block[1]):
                continue
            if len(formatted()) + len(part) + 1 <= 2200:
                block[1] += ("\n" if block[1] else "") + part
    return formatted()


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
    if not media_id:
        raise RuntimeError("Instagram не подтвердил идентификатор публикации")
    state.pop("pending", None)
    receipt = {"day": pending["day"], "ids": pending["ids"], "media_id": media_id,
               "creation_id": pending["creation_id"]}
    if "slide_count" in pending:
        receipt["expected_slide_count"] = pending["slide_count"]
    if pending.get("makeup") or pending["day"] != day.isoformat():
        receipt["published_on"] = day.isoformat()
    state["last_digest"] = receipt
    posted.extend(pid for pid in pending["ids"] if pid not in posted)
    # First save the publication ID. A metadata timeout must never cause a repost.
    persist(state, posted)


def metadata(graph, state, posted):
    receipt = state["last_digest"]
    media_id = receipt["media_id"]
    fields = "id,media_type,permalink,timestamp"
    expected = receipt.get("expected_slide_count", receipt.get("slide_count"))
    if expected != 1:
        fields += ",children{id}"
    info = graph.request("GET", media_id, {"fields": fields})
    if info.get("id") != media_id or not info.get("permalink"):
        raise RuntimeError(f"Instagram подтвердил {media_id}, проверьте ссылку и ID")
    published = utc_timestamp(info["timestamp"]).astimezone(MSK)
    count = len(info.get("children", {}).get("data", [])) if info["media_type"] == "CAROUSEL_ALBUM" else 1
    if not count:
        raise RuntimeError(f"Instagram пока не вернул слайды публикации {media_id}")
    receipt.update(published_at=published.isoformat(), permalink=info["permalink"], slide_count=count)
    if published.date().isoformat() != receipt["day"]:
        receipt["published_on"] = published.date().isoformat()
    persist(state, posted)
    print(f"::notice::Instagram {info['media_type']}, слайдов: {count}, "
          f"{published.isoformat()} {info['permalink']}")
    if expected is not None and count != expected:
        raise RuntimeError(f"Публикация {media_id} подтверждена, но слайдов {count} вместо {expected}")


def record(graph, state, posted, pending, published_day, media_id):
    confirm(state, posted, pending, published_day, media_id)
    print(f"Дайджест за {pending['day']} опубликован: {media_id}, материалов: {len(pending['ids'])}")
    metadata(graph, state, posted)


class NoMaterials(TemporaryPreparationError):
    """The input is not ready yet. Nothing was sent to Instagram."""


def reconcile(graph, state, posted, recent, day, now):
    """Resolve receipts first. Only a known, unsent container may reach publish."""
    pending = state.get("pending")
    if not pending:
        return None
    edition = date.fromisoformat(pending["day"])
    if edition > day:
        raise RuntimeError("В журнале уже есть более поздний выпуск. Отправка остановлена")
    matches = [row for row in recent if (row.get("caption") or "").strip() == pending["caption"].strip()]
    if len(matches) > 1:
        raise RuntimeError("В Instagram найдено несколько совпадений, требуется сверка")
    if matches:
        row = matches[0]
        record(graph, state, posted, pending, utc_timestamp(row["timestamp"]).astimezone(MSK).date(), row["id"])
        return None

    cid = pending["creation_id"]
    if pending.get("confirmed_at"):
        if edition == day:
            raise RuntimeError(f"Контейнер {cid} уже опубликован. Ожидается ID в ленте, без повтора")
        # A previous edition must not consume this evening's slot.
        state["last_undated_confirmation"] = state.pop("pending")
        persist(state, posted)
        return None

    # Legacy pending records contain no proof that media_publish was never called.
    prepared = pending.get("phase") == "prepared" and not pending.get("submission_id")
    try:
        code = graph.status(cid)
    except MissingContainer:
        if prepared and edition == day:
            raise
        code = "UNKNOWN"
    if code == "PUBLISHED":
        pending["confirmed_at"] = now.isoformat()
        posted.extend(pid for pid in pending["ids"] if pid not in posted)
        persist(state, posted)
        raise RuntimeError(f"Instagram подтвердил контейнер {cid}, ожидаем ID и время в ленте. Без повтора")
    if not prepared:
        if edition == day:
            raise RuntimeError(f"Есть попытка отправки {cid} ({code}). Проверьте Instagram, повтор запрещён")
        # Keep the older attempt and its candidate IDs isolated. Absence from the
        # feed is not proof of failure, but it should not block unrelated days.
        state.setdefault("unresolved", {})[pending["day"]] = state.pop("pending")
        persist(state, posted)
        print(f"::warning::Старый контейнер {cid} требует сверки. Его материалы исключены.")
        return None
    if code in ("ERROR", "EXPIRED") or edition != day:
        state.pop("pending")
        persist(state, posted)
        return None
    if code not in ("IN_PROGRESS", "FINISHED"):
        raise RuntimeError(f"Неизвестный статус контейнера {cid} ({code})")
    return pending


def prepare_edition(now, day, graph, recent, state, posted):
    excluded = set(posted)
    for row in state.get("unresolved", {}).values():
        excluded.update(row["ids"])
    posts = candidates(max(now, datetime.combine(day, START, MSK)), excluded)
    # Never include material from tomorrow in a late recovery after midnight.
    posts = [post for post in posts if not post.get("created_at")
             or utc_timestamp(post["created_at"]) <= min(now, datetime.combine(day, wall_time.max, MSK))]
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
            raise NoMaterials(f"Дайджест не опубликован. Отклонено материалов: {invalid}")
        raise NoMaterials("Нет новых материалов с готовыми обложками")
    ratio, items = max(groups.items(), key=lambda pair: len(pair[1]))
    articles = [post for post, _ in items]
    print(f"Обложек в выпуске: {len(articles)}, формат {ratio}")
    caption = digest_caption(day, articles)
    urls = host_images(items)
    # Committing the images can rebase onto a newer main. Never overwrite another
    # publisher's status with the snapshot taken before the download.
    if load_json(STATE, {}) != state or load_json(POSTED, []) != posted:
        raise RuntimeError("Журнал изменился во время подготовки обложек. Требуется сверка с main")
    cid = create_container(graph, urls, caption)
    pending = {"day": day.isoformat(), "ids": [p["id"] for p in articles], "caption": caption, "creation_id": cid,
               "phase": "prepared", "prepared_at": now.isoformat(), "slide_count": len(urls)}
    state["pending"] = pending
    # The parent ID must be durably on origin/main before any media_publish attempt.
    persist(state, posted)
    return pending

def run(now, graph, edition=None):
    """Run one edition. A fixed clock is only used for offline tests."""
    live = now is None
    now = clock() if live else now.astimezone(MSK)
    day = edition or now.date()
    target = datetime.combine(day, START, MSK)
    if (edition_at(now) != day or now < datetime.combine(day, PREPARE, MSK)
            or (not edition and now < target)):
        if edition:
            raise RuntimeError(f"Дайджест {day} вне окна отправки")
        return

    state = load_json(STATE, {})
    posted = load_json(POSTED, [])
    last = state.get("last_digest", {})
    if last.get("day", "") >= day.isoformat():
        if not last.get("media_id") or state.get("pending"):
            raise RuntimeError("Противоречие в журнале дайджеста. Сверьте Instagram, повтор запрещён")
        if last["day"] == day.isoformat() and not (last.get("permalink") and last.get("published_at")
                                                  and last.get("slide_count")):
            metadata(graph, state, posted)
        print(f"Дайджест уже подтверждён: {last['day']}, {last['media_id']}. Повтор не нужен.")
        return

    since = now - MAX_AGE
    if state.get("pending"):
        since = min(since, datetime.combine(date.fromisoformat(state["pending"]["day"]), wall_time.min, MSK))
    recent = graph.recent(since)
    pending = reconcile(graph, state, posted, recent, day, now)
    last = state.get("last_digest", {})
    if last.get("day") == day.isoformat() and last.get("media_id"):
        return
    if digest_in_feed(recent, day, last):
        raise RuntimeError("В Instagram найден дайджест без совпадающей квитанции. Сверьте ID, повтор запрещён")
    if pending and set(pending["ids"]).intersection(posted):
        raise RuntimeError("В контейнере есть уже опубликованные материалы. Требуется сверка")
    if not pending:
        pending = prepare_edition(now, day, graph, recent, state, posted)

    cid = pending["creation_id"]
    wait_ready(graph, [cid])
    print(f"Контейнер {cid} готов к выпуску {day} в 21:30 МСК.", flush=True)
    if live:
        wait_until(target - timedelta(seconds=16))
    elif now < target:
        return

    # Recheck Instagram after the hold. A manual publication or a competing
    # publisher must be detected before committing the one-way submission claim.
    recent = graph.recent(since)
    if digest_in_feed(recent, day, last):
        raise RuntimeError("Во время ожидания в Instagram появился дайджест. Повтор запрещён")
    if graph.status(cid) != "FINISHED":
        raise RuntimeError(f"Контейнер {cid} не готов к отправке. Требуется сверка")
    if live:
        wait_until(target - timedelta(seconds=6))
    before = clock() if live else now
    if edition_at(before) != day:
        raise RuntimeError("Окно отправки истекло до подтверждения")
    # The unique claim also forces a Git conflict for two otherwise identical runs.
    pending.update(phase="submitting", submission_id=uuid.uuid4().hex, claimed_at=before.isoformat())
    persist(state, posted)
    if live:
        wait_until(target)
    sent = clock() if live else now
    if sent < target or edition_at(sent) != day:
        raise RuntimeError("Контрольное время отправки вне окна. Проверьте часы")
    print(f"Запрос media_publish для {day}, {sent.isoformat()}", flush=True)
    try:
        media_id = graph.publish(cid)
        if not media_id:
            raise RuntimeError("Instagram не вернул идентификатор публикации")
    except (OSError, RuntimeError, ValueError, KeyError):
        # The HTTP response can be lost after a successful publication.
        # Only read the feed here. Never retry this POST, even on a timeout.
        for delay in (0, 8, 20) if live else (0,):
            if delay:
                time.sleep(delay)
            rows = graph.recent(since)
            found = [row for row in rows if (row.get("caption") or "").strip() == pending["caption"].strip()]
            if len(found) == 1 and found[0].get("id"):
                row = found[0]
                record(graph, state, posted, pending, utc_timestamp(row["timestamp"]).astimezone(MSK).date(), row["id"])
                return
        raise RuntimeError(f"Нет однозначного ответа на media_publish для {cid}. Повтор заблокирован") from None
    record(graph, state, posted, pending, sent.date(), media_id)


def scheduled(day, graph):
    # Prepare again only for temporary input failures before release.
    # After an attempt, any recovery must go through reconciliation.
    retry_at = [datetime.combine(day, wall_time(21, m), MSK) for m in (21, 26, 29)]
    while True:
        try:
            run(None, graph, day)
            return
        except TemporaryPreparationError as error:
            now = clock()
            if now >= datetime.combine(day, START, MSK):
                raise
            next_try = next((t for t in retry_at if t > now), None)
            if not next_try:
                raise
            print(f"::warning::{error}. Повторная подготовка в {next_try:%H:%M} МСК.")
            wait_until(next_try)
            if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("DIGEST_DAY"):
                git("fetch", "--no-tags", "origin", "main")
                git("merge", "--ff-only", "FETCH_HEAD")


def main():
    if sys.argv[1:] == ["--preview"]:
        preview()
        return 0
    if sys.argv[1:] == ["--arm"]:
        arm()
        return 0
    timed = len(sys.argv) == 3 and sys.argv[1] == "--scheduled"
    if not timed and len(sys.argv) != 1:
        return 2
    user, token = (os.environ.get(k, "").strip() for k in ("IG_USER_ID", "IG_ACCESS_TOKEN"))
    if not user or not token:
        print("::error::Отсутствуют IG_USER_ID или IG_ACCESS_TOKEN")
        return 1
    try:
        graph = Graph(user, token)
        if timed:
            if not all(Path(p).is_file() for p in (STATE, POSTED, *QUEUES)):
                raise RuntimeError("Не удалось прочитать очередь или журнал. Отправка остановлена")
            scheduled(date.fromisoformat(sys.argv[2]), graph)
        else:
            run(None, graph)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"::error::{str(error).replace(token, '[redacted]')}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
