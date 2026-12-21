"""Публикация Reels по рубрикам в 12:00 МСК. Повторный запуск продолжает один слот."""
import json
import os
import hashlib
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reels.timing import DURATIONS, FPS, timing
from instagram_publish import BOT_CTA, git, graph_base, graph_error, http

MSK = timezone(timedelta(hours=3))
START = date(2026, 12, 11)
SUNDAY_ROTATION_START = date(2026, 12, 20)  # Рубрика china в опубликованном контент-плане.
WEEKDAYS = ("calculation", "china", "card", "calculation", "china", "card")
SUNDAYS = ("china", "calculation", "card")
SCRIPTS = Path("reels/scripts.json")
POSTED = Path("reels_posted.json")
PUBLICATIONS = Path("reels/publications.json")
PENDING = Path("reels/pending-publication.json")
TAGS = "#маркетплейсы #wildberries #ozon #селлеры #jupiteragency"


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def series_for(day):
    weekday = day.weekday()
    if weekday < 6:
        return WEEKDAYS[weekday]
    week = (day - SUNDAY_ROTATION_START).days // 7
    return SUNDAYS[week % len(SUNDAYS)]


def slot_for(now):
    moscow = now.astimezone(MSK)
    return moscow.date() if moscow.hour >= 12 else moscow.date() - timedelta(days=1)


def next_script(now):
    slot = slot_for(now)
    if slot < START:
        return None
    history = read_json(PUBLICATIONS, {})
    if any(slot_for(datetime.fromisoformat(row["published_at"])) == slot
           or row["publish_on"] == slot.isoformat() for row in history.values()):
        return None
    posted = set(read_json(POSTED, [])) | history.keys()
    series = series_for(slot)
    overdue_day = None
    overdue = None
    legacy = None
    for script in read_json(SCRIPTS, []):
        if script["id"] in posted:
            continue
        planned = script.get("publish_on")
        if not planned:
            if legacy is None and script.get("series", series) == series:
                legacy = script
            continue
        day = date.fromisoformat(planned)
        if day < START or series_for(day) != script["series"]:
            raise ValueError(f"{script['id']}: проверьте дату и рубрику")
        if day == slot:
            return script
        if day < slot and script["series"] == series and (overdue_day is None or day < overdue_day):
            overdue_day, overdue = day, script
    # Просроченный выпуск занимает только свободный слот своей рубрики.
    return overdue or legacy


def caption_for(script):
    # Новые подписи уже содержат тематический CTA. Старые сохраняют исходный формат.
    parts = [script["caption"]]
    if not script.get("series"):
        parts.append(BOT_CTA)
    footer = "\n\nОзвучка создана с помощью ИИ.\n\n" + TAGS
    return "\n\n".join(parts)[:2200 - len(footer)].rstrip() + footer


def commit_and_push(message, *paths):
    git("add", "-A", "--", *map(str, paths))
    if subprocess.run(["git", "diff", "--cached", "--quiet"], check=False).returncode == 0:
        return
    git("commit", "-m", message)
    for attempt in range(3):
        git("pull", "--rebase", "origin", "main")
        if subprocess.run(["git", "push", "origin", "HEAD:main"], check=False).returncode == 0:
            return
        if attempt < 2:
            time.sleep(5)
    raise RuntimeError("Не удалось записать изменения в GitHub")


def graph(method, node, token, **params):
    params["access_token"] = token
    url = graph_base() + node
    if method == "GET":
        status, body = http("GET", url + "?" + urlencode(params))
    else:
        status, body = http("POST", url, params)
    if status != 200:
        raise RuntimeError(f"Instagram {method} {node}: " + graph_error(body))
    return json.loads(body)


def check_upload(path, duration=30):
    if type(duration) is not int or duration not in DURATIONS:
        raise ValueError("Неверная длительность Reels")
    info = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,channels,sample_rate,bit_rate,width,height,duration,nb_frames,r_frame_rate,pix_fmt", "-of", "json", str(path),
    ])
    streams = json.loads(info)["streams"]
    audio = next((s for s in streams if s["codec_type"] == "audio"), {})
    video = next((s for s in streams if s["codec_type"] == "video"), {})
    # ffprobe may call 8-bit 4:2:0 yuvj420p for full-range sources.
    if ((video.get("width"), video.get("height")) != (1080, 1920)
            or video.get("pix_fmt") not in {"yuv420p", "yuvj420p"}
            or video.get("r_frame_rate") != "30/1" or video.get("nb_frames") != str(duration * FPS)
            or not duration - .1 <= float(video.get("duration", 0)) <= duration + .1
            or not duration - .1 <= float(audio.get("duration", 0)) <= duration + .15):
        raise ValueError(f"Нужен ролик 1080×1920, {duration * FPS} кадров и {duration} секунд звука")
    if (len(streams) != 2 or video.get("codec_name") != "h264"
            or audio.get("codec_name") != "aac" or audio.get("channels") != 2
            or audio.get("sample_rate") != "44100" or not 96000 <= int(audio.get("bit_rate", 0)) <= 144000):
        raise ValueError("Для Instagram нужен H.264 + stereo AAC 128k/44.1 kHz, два потока")
    # Читаем заголовки боксов MP4, не загружаем видеоданные в память.
    with path.open("rb") as source:
        while len(header := source.read(8)) == 8:
            size, kind = int.from_bytes(header[:4], "big"), header[4:]
            if kind == b"moov":
                return
            if kind == b"mdat" or size == 0:
                break
            extra = 8 if size == 1 else 0
            if extra:
                size = int.from_bytes(source.read(extra), "big")
            if size < 8 + extra:
                break
            source.seek(size - 8 - extra, 1)
    raise ValueError("Для Instagram нужен MP4 с moov перед mdat (faststart)")


APPROVED = Path("reels/approved.json")
VIDEO_DIR = Path("ig/approved")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def script_digest(script):
    return digest(json.dumps(script, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def video_file(script):
    if not re.fullmatch(r"[a-z0-9-]+", script["id"]):
        raise ValueError("Недопустимый ID ролика")
    path = VIDEO_DIR / (script["id"] + ".mp4")
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= 100*1024*1024:
        raise ValueError(f"{path}: нет подготовленного файла или неверный размер")
    return path


def check_cover(path):
    if (path.is_symlink() or not path.is_file()
            or not 0 < path.stat().st_size <= 8 * 1024 * 1024):
        raise ValueError(f"{path}: нужна обложка JPEG до 8 МБ")
    data = path.read_bytes()
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError(f"{path}: повреждён JPEG")
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height",
        "-of", "json", str(path),
    ]))["streams"]
    if (len(streams) != 1 or streams[0].get("codec_name") != "mjpeg"
            or (streams[0].get("width"), streams[0].get("height")) != (1080, 1920)):
        raise ValueError(f"{path}: нужна вертикальная обложка JPEG 1080×1920")
    return digest(data)


def approved_file(script):
    path = video_file(script)
    row = read_json(APPROVED, {}).get(script["id"], {})
    duration, _ = timing(script)
    if (row.get("script_sha256") != script_digest(script)
            or row.get("publish_on") != script["publish_on"]
            or row.get("reviewed_lines") != len(script["voiceover"]) or row.get("duration", 30) != duration
            or row.get("sha256") != digest(path.read_bytes())):
        raise ValueError(f"{path}: файл или сценарий не прошёл проверку, публикация остановлена")
    check_upload(path, duration)
    if "studio" in script:
        cover = path.with_suffix(".jpg")
        if not row.get("cover_sha256") or check_cover(cover) != row["cover_sha256"]:
            raise ValueError(f"{cover}: обложка не прошла проверку")
    return path, row["sha256"]


def verified_url(path, checksum, revision):
    repo = os.environ.get("GITHUB_REPOSITORY", "emil999/jupiter-news")
    url = f"https://raw.githubusercontent.com/{repo}/{revision}/{path.as_posix()}"
    for attempt in range(4):
        code, data = http("GET", url, raw=True, timeout=40)
        if code == 200:
            if digest(data) != checksum:
                raise RuntimeError(f"По ссылке GitHub другой файл {path}. Отправка остановлена")
            print(f"Проверен {path.name}, SHA-256 {checksum}")
            return url
        if attempt < 3:
            time.sleep(5)
    raise RuntimeError(f"GitHub не вернул {path}, HTTP {code}")


def approved_assets(script):
    """Use one immutable repository revision for video and optional cover."""
    path, checksum = approved_file(script)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    video = verified_url(path, checksum, revision)
    if "studio" not in script:
        return video, checksum, {"thumb_offset": "2800"}
    cover_sha = read_json(APPROVED, {})[script["id"]]["cover_sha256"]
    cover = verified_url(path.with_suffix(".jpg"), cover_sha, revision)
    return video, checksum, {"cover_url": cover}


def approved_url(script):
    return approved_assets(script)[:2]


def prepare(script, slot, ig_user, token):
    caption = caption_for(script)
    url, checksum, poster = approved_assets(script)
    container = graph("POST", ig_user + "/media", token, media_type="REELS",
                      video_url=url, caption=caption, share_to_feed="true", **poster)
    pending = {"id": script["id"], "duration": timing(script)[0], "video_sha256": checksum, "container": container["id"], "caption": caption,
               "series": script.get("series", series_for(slot)), "slot": slot.isoformat(),
               "publish_on": script.get("publish_on", slot.isoformat()),
               "created_at": datetime.now(timezone.utc).isoformat()}
    # Сохраняем ID перед media_publish: при сбое повтор продолжит тот же контейнер.
    write_json(PENDING, pending)
    commit_and_push("Reels: подготовлен контейнер " + script["id"], PENDING)
    return pending


def published_media(pending, ig_user, token):
    """После потери ответа media_publish находим уже опубликованный ролик."""
    since = datetime.fromisoformat(pending["created_at"]) - timedelta(minutes=2)
    params = {"fields": "id,caption,timestamp,media_product_type,permalink", "limit": 50}
    while True:
        page = graph("GET", ig_user + "/media", token, **params)
        for media in page["data"]:
            if datetime.fromisoformat(media["timestamp"]) < since:
                return None
            if media.get("media_product_type") == "REELS" and media.get("caption") == pending["caption"]:
                return media
        paging = page.get("paging", {})
        if not paging.get("next"):
            return None
        params["after"] = paging["cursors"]["after"]


def publish(pending, ig_user, token):
    cid = pending["container"]
    for _ in range(30):
        try:
            state = graph("GET", cid, token, fields="status_code")["status_code"]
        except RuntimeError:
            # Meta может перестать отдавать статус старого контейнера раньше, чем Git восстановится.
            media = published_media(pending, ig_user, token)
            if media is not None:
                return media
            raise
        if state == "PUBLISHED":
            media = published_media(pending, ig_user, token)
            if media is None:
                raise RuntimeError("Контейнер опубликован, ID ролика пока не найден в Instagram")
            return media
        stale = False
        if state == "FINISHED":
            now = datetime.now(MSK)
            candidate = next_script(now)
            active_slot = slot_for(now).isoformat()
            stale = (pending.get("slot", pending["publish_on"]) != active_slot
                     or candidate is None or candidate["id"] != pending["id"])
        if state in ("EXPIRED", "ERROR") or stale:
            # Перед снятием контейнера сверяемся с лентой: POST мог успеть до потери ответа.
            media = published_media(pending, ig_user, token)
            if media is not None:
                return media
            PENDING.unlink()
            commit_and_push(f"Reels: снят контейнер {cid} ({state})", PENDING)
            if state == "ERROR":
                raise RuntimeError("Instagram не обработал видео")
            return None
        if state == "FINISHED":
            result = graph("POST", ig_user + "/media_publish", token, creation_id=cid)
            return graph("GET", result["id"], token, fields="id,timestamp,permalink")
        time.sleep(20)
    raise RuntimeError("Instagram продолжает обработку видео, повторим с тем же контейнером")


def main():
    now = datetime.now(MSK)
    pending = read_json(PENDING, None)
    script = None if pending else next_script(now)
    if "--check" in sys.argv:
        print("true" if pending or script else "false")
        return
    if not pending and not script:
        print("Нет сценария на текущий слот.")
        return
    ig_user, token = os.environ.get("IG_USER_ID"), os.environ.get("IG_ACCESS_TOKEN")
    if not ig_user or not token:
        raise RuntimeError("Не заданы IG_USER_ID / IG_ACCESS_TOKEN")
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898333+github-actions[bot]@users.noreply.github.com")
    media = None
    if pending:
        media = publish(pending, ig_user, token)
    if media is None:
        # После разбора старого контейнера берём актуальный слот, даже если за время
        # восстановления наступил полдень. За запуск возможна максимум одна отправка.
        now = datetime.now(MSK)
        script = next_script(now)
        if script is None:
            return
        pending = prepare(script, slot_for(now), ig_user, token)
        media = publish(pending, ig_user, token)
        if media is None:
            return
    scenario_id = pending["id"]
    posted = read_json(POSTED, [])
    history = read_json(PUBLICATIONS, {})
    if scenario_id not in posted:
        posted.append(scenario_id)
    history[scenario_id] = {"media_id": media["id"], "published_at": media["timestamp"],
                            "series": pending["series"], "publish_on": pending["publish_on"]}
    if "duration" in pending:
        history[scenario_id]["duration"] = pending["duration"]
    if pending.get("video_sha256"):
        history[scenario_id]["video_sha256"] = pending["video_sha256"]
    if media.get("permalink"):
        history[scenario_id]["permalink"] = media["permalink"]
    write_json(POSTED, posted)
    write_json(PUBLICATIONS, history)
    PENDING.unlink()
    commit_and_push("Reels: опубликован " + scenario_id, POSTED, PUBLICATIONS, PENDING)
    print("::notice::Reels опубликован: " + scenario_id)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("::error::" + type(exc).__name__ + ": " + str(exc)[:300])
        sys.exit(1)
