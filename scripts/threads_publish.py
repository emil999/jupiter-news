"""Публикует посты из плана threads_queue.json в Threads через Threads API.

Запускается GitHub Action'ом .github/workflows/threads.yml каждые 30 минут с 9 до 22 по Москве.
Публикуется пост, у которого наступило время publish_at (МСК) и который еще не вышел.
Посты, опоздавшие больше чем на MAX_LATE, пропускаются: GitHub иногда задерживает
запуски, и старый пост не должен выйти посреди ночи или пачкой.
Опубликованные id записываются в threads_posted.json.

Формат записи плана:
  {"id": "2026-11-18-vopros-ploshchadki",
   "publish_at": "2026-11-18 10:00",
   "text": "Текст до 500 символов",
   "image": "threads/img/keys-odezhda.jpg",   # по желанию, файл в этом репозитории
   "replies": ["Продолжение ветки", "..."]}    # по желанию, ответы под постом

Секрет репозитория: THREADS_ACCESS_TOKEN. THREADS_USER_ID по желанию
(без него id берется из /me). Ключи никогда не печатаются в лог.
"""
import hashlib
import json, os, subprocess, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from pathlib import Path
from datetime import datetime, timedelta, timezone

JOURNAL = "threads/delivery.json"
PLAN = "threads_queue.json"
POSTED = "threads_posted.json"
MSK = timezone(timedelta(hours=3))
MAX_LATE = timedelta(hours=2)
MAX_PER_RUN = 1
LIMIT = 500
RAW_URL = "https://raw.githubusercontent.com/{repo}/main/{path}"


def base():
    host = os.environ.get("THREADS_API_HOST", "").strip() or "graph.threads.net"
    return f"https://{host}/v1.0/"


def http(method, url, data=None, timeout=60):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": "JupiterThreadsPublisher/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"error": {"message": type(e).__name__}}


def err(code, body):
    # Never include the raw response or the URL, which may contain a token.
    error = body.get("error") if isinstance(body, dict) else None
    number = error.get("code") if isinstance(error, dict) else None
    http_status = f"HTTP {code}" if code else "нет ответа"
    return f"{http_status}, код API {number}" if type(number) is int else http_status


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def check_text(t, where):
    n = len(t.encode("utf-16-le")) // 2
    if n > LIMIT:
        raise SystemExit(f"{where}: {n} символов, лимит Threads {LIMIT}")


class PublishUnconfirmed(RuntimeError):
    """The publish request may have succeeded. Only reads are safe now."""


def comparable(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def fingerprint(post):
    values = [post["publish_at"], post["text"], post.get("image"), post.get("replies", [])]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def read_graph(path, token, **params):
    query = urllib.parse.urlencode(dict(params, access_token=token))
    code, body = http("GET", base() + path + "?" + query, timeout=12)
    if code != 200 or not isinstance(body, dict) or "error" in body:
        target = "лента" if "/" in path else "статус контейнера"
        print(f"::warning::Threads, не удалось получить данные ({target}, {err(code, body)}).")
        return None
    return body


def find_publication(uid, token, post, part, parent, reserved, now, *, minutes=10):
    """None means incomplete evidence, {} means no match, one item means confirmed."""
    start = reserved - timedelta(seconds=30)
    end = min(now + timedelta(seconds=30), reserved + timedelta(minutes=minutes))
    if end <= start:
        return None
    fields = "id,text,timestamp,media_type"
    fields += ",replied_to,is_reply,is_reply_owned_by_me" if parent else ",owner"
    path = f"{uid}/replies" if parent else f"{uid}/threads"
    page = read_graph(path, token, fields=fields, limit=50,
                      since=int(start.timestamp()), until=int(end.timestamp()))
    if not page or not isinstance(page.get("data"), list) or (page.get("paging") or {}).get("next"):
        return None  # Do not infer uniqueness (or absence) from a truncated page.
    expected = comparable(([post["text"]] + post.get("replies", []))[part])
    wanted_type = "IMAGE" if not part and post.get("image") else "TEXT_POST"
    hits = {}
    for item in page["data"]:
        if not isinstance(item, dict):
            return None
        if not isinstance(item.get("text"), str):
            return None
        if comparable(item["text"]) != expected:
            continue
        stamp = datetime.fromisoformat(item["timestamp"])
        if not start <= stamp <= end:
            continue
        if parent:
            if not (item.get("replied_to") or {}).get("id"):
                return None
            if (str(item["replied_to"]["id"]) != str(parent) or
                    item.get("is_reply") is False or item.get("is_reply_owned_by_me") is False):
                continue
        elif str((item.get("owner") or {}).get("id", uid)) != str(uid):
            continue
        if item.get("media_type") != wanted_type or not item.get("id"):
            return None
        hits[str(item["id"])] = (item, stamp)
    if len(hits) > 1:
        return None
    return next(iter(hits.values()), {})


def confirmed(post, record, posted, journal, media_id, published, now):
    ids = record["media_ids"]
    if not ids:
        record["published_at"] = published.astimezone(MSK).isoformat()
        if post["id"] not in posted:
            posted.append(post["id"])
    ids.append(media_id)
    status = "sent" if len(ids) == 1 + len(post.get("replies", [])) else "replies_due"
    record.update(status=status, updated_at=now.isoformat())
    checkpoint(posted, journal, status)


def reconcile(post, record, posted, journal, now, uid, token):
    """No publishing here. A missing post is never permission to resend."""
    key = post["id"]
    ids, part = record.get("media_ids"), record.get("part")
    if (not isinstance(ids, list) or type(part) is not int or part != len(ids)
            or part > len(post.get("replies", [])) or not record.get("container_id")
            or record.get("publish_at") != post["publish_at"]
            or record.get("fingerprint", fingerprint(post)) != fingerprint(post)):
        print(f"::warning::{key} план или резерв изменён. Требуется ручная сверка.")
        return False
    try:
        reserved = datetime.fromisoformat(record["updated_at"])
        state = read_graph(str(record["container_id"]), token, fields="status")
        status = (state or {}).get("status")
        hit = find_publication(uid, token, post, part, ids[-1] if ids else None, reserved, now)
        # FINISHED only describes a prepared container. Two complete reads,
        # including a wider window, can retire an old reservation without
        # ever asserting the post was sent or authorizing another attempt.
        if (hit == {} and status == "FINISHED" and now - reserved >= timedelta(hours=48)
                and not ids and key not in posted):
            wide = find_publication(uid, token, post, part, None, reserved, now, minutes=120)
            if wide == {}:
                record.update(status="closed_unconfirmed", reason="finished_no_match_10m_120m",
                              reserved_at=record["updated_at"], updated_at=now.isoformat(),
                              fingerprint=fingerprint(post))
                checkpoint(posted, journal, "closed_unconfirmed")
                print(f"::warning::{key} отправка не подтверждена за 48 ч. Закрыто без повтора.")
                return False
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        print(f"::warning::{key} неполный ответ Threads. Автоповтор заблокирован.")
        return False
    if status not in ("PUBLISHED", "FINISHED", "ERROR", "EXPIRED", "IN_PROGRESS"):
        status = "UNKNOWN"
    if hit and status in ("PUBLISHED", "UNKNOWN"):
        item, stamp = hit
        media_id = str(item["id"])
        if any(media_id in other.get("media_ids", []) for other in journal.values()):
            print(f"::warning::{key} ID уже учтён. Требуется сверка.")
            return False
        confirmed(post, record, posted, journal, media_id, stamp, now)
        print(f"::notice::{key} подтверждён в Threads, часть {part}, ID {media_id}")
        return True
    if hit == {} and status in ("EXPIRED", "ERROR"):
        final = "partial" if ids else "skipped"
        record.update(status=final, reason="container_" + status.lower(), updated_at=now.isoformat())
        checkpoint(posted, journal, final)
        print(f"::warning::{key} контейнер {status}, совпадений нет. Статус {final}.")
        return False
    reason = "нет совпадений" if hit == {} else "неоднозначные данные"
    print(f"::warning::{key} ожидает сверки Threads ({status}, {reason}). Автоповтор заблокирован.")
    return False


def create_and_publish(uid, token, text, image_url=None, reply_to=None, *, reserve):
    data = {"text": text, "access_token": token}
    if image_url:
        data.update(media_type="IMAGE", image_url=image_url)
    else:
        data["media_type"] = "TEXT"
    if reply_to:
        data["reply_to_id"] = reply_to
    code, d = http("POST", base() + f"{uid}/threads", data)
    if code != 200 or not isinstance(d, dict) or not d.get("id"):
        raise RuntimeError("контейнер не создан: " + err(code, d))
    cid = d["id"]
    # Meta просит подождать около 30 секунд, пока контейнер обработается
    for attempt in range(12):
        time.sleep(30 if attempt == 0 else (10 if image_url else 5))
        s = read_graph(str(cid), token, fields="status") or {}
        st = s.get("status")
        if st == "FINISHED":
            break
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError("контейнер не обработан: " + st)
    else:
        raise RuntimeError("Контейнер не готов, повторим позже")
    reserve(cid)
    code, d = http("POST", base() + f"{uid}/threads_publish", {"creation_id": cid, "access_token": token})
    if code != 200 or not isinstance(d, dict) or not d.get("id"):
        raise PublishUnconfirmed(f"Threads ({err(code, d)}), нет подтверждения отправки")
    return d["id"]


def main():
    plan = load(PLAN, [])
    if len({p["id"] for p in plan}) != len(plan) or len({p["publish_at"] for p in plan}) != len(plan):
        raise ValueError("Повтор id или времени в плане")
    for p in plan:
        check_text(p["text"], p["id"])
        for i, r in enumerate(p.get("replies", []), 1):
            check_text(r, f'{p["id"]}, ответ {i}')
        datetime.strptime(p["publish_at"], "%Y-%m-%d %H:%M")
        if p.get("image") and not os.path.isfile(p["image"]):
            raise SystemExit(f'{p["id"]}: нет файла {p["image"]}')
    if os.environ.get("CHECK_ONLY"):
        print(f"План в порядке: {len(plan)} постов."); return

    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    if not token:
        print("Нет секрета THREADS_ACCESS_TOKEN, пропускаю."); return
    uid = os.environ.get("THREADS_USER_ID", "").strip()
    if not uid:
        code, d = http("GET", base() + "me?" + urllib.parse.urlencode({"fields": "id", "access_token": token}))
        if code != 200 or not isinstance(d, dict) or not d.get("id"):
            raise SystemExit("Threads не подтвердил аккаунт: " + err(code, d))
        uid = d["id"]

    now = datetime.now(MSK)
    repo = os.environ.get("GITHUB_REPOSITORY", "emil999/jupiter-news")
    deliver(plan, load(POSTED, []), load(JOURNAL, {}), now, uid, token, repo,
            reconcile_only=os.environ.get("RECONCILE_ONLY") == "1")


def checkpoint(posted, journal, status):
    for name, payload in ((POSTED, posted), (JOURNAL, journal)):
        path = Path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    # Persist the reservation before the irreversible publish request.
    def git(*args):
        subprocess.run(["git", *args], check=True)
    git("add", "--", POSTED, JOURNAL)
    git("commit", "-m", "Threads: " + status, "--", POSTED, JOURNAL)
    for attempt in range(3):
        try:
            git("push", "origin", "HEAD:main")
            return
        except subprocess.CalledProcessError:
            if status == "pending" or attempt == 2:
                raise
            time.sleep(2)
            git("pull", "--rebase", "origin", "main")


def deliver(plan, posted, journal, now, uid, token, repo, *, reconcile_only=False):
    dirty = False
    for p in sorted(plan, key=lambda x: x["publish_at"]):
        key = p["id"]
        record = journal.get(key, {})
        if record.get("status") in {"sent", "skipped", "partial", "closed_unconfirmed"} or (key in posted and not record):
            continue  # Old entries have unknown status. Never try to publish them again.
        if record.get("status") == "pending":
            reconcile(p, record, posted, journal, now, uid, token)
            if record["status"] != "pending":
                dirty = False  # The reconciliation checkpoint included earlier skipped slots.
            if record["status"] != "replies_due":
                continue
        if reconcile_only:
            continue
        at = datetime.strptime(p["publish_at"], "%Y-%m-%d %H:%M").replace(tzinfo=MSK)
        if at > now:
            break
        ids = record.get("media_ids", [])
        record.update(publish_at=p["publish_at"], media_ids=ids)
        journal[key] = record
        if now - at > MAX_LATE:
            record.update(status="partial" if ids else "skipped", reason="expired", updated_at=now.isoformat())
            print(f'{key} — {record["status"]}')
            dirty = True
            continue
        if ids and record.get("fingerprint", fingerprint(p)) != fingerprint(p):
            print(f"::warning::{key} план изменён, продолжение заблокировано.")
            continue
        parts = [p["text"], *p.get("replies", [])]
        for i in range(len(ids), len(parts)):
            if i:
                time.sleep(5)
            img = RAW_URL.format(repo=repo, path=p["image"]) if not i and p.get("image") else None
            def reserve(cid):
                record.update(status="pending", part=i, container_id=cid, fingerprint=fingerprint(p),
                              updated_at=datetime.now(MSK).isoformat())
                checkpoint(posted, journal, "pending")

            try:
                pid = create_and_publish(uid, token, parts[i], img,
                                         reply_to=ids[-1] if ids else None, reserve=reserve)
            except PublishUnconfirmed:
                time.sleep(5)
                if not reconcile(p, record, posted, journal, datetime.now(MSK), uid, token):
                    raise  # Keep the original error visible. Never repeat a publish call here.
            else:
                stamp = datetime.now(MSK)
                confirmed(p, record, posted, journal, pid, stamp, stamp)
                if not i:
                    print(f"Опубликован {key}")
        if len(parts) > 1:
            print(f"Подтверждено ответов — {len(ids)-1}")
        return
    if dirty:
        checkpoint(posted, journal, "пропущенные слоты")
    if reconcile_only:
        print("Сверка Threads завершена без отправки.")
    else:
        print("Нет постов, время которых наступило.")


if __name__ == "__main__":
    main()
