"""Публикация Reels по рубрикам в 12:00 МСК. Повторный запуск продолжает один слот."""
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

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


# Разовая замена озвучки по запросу 12 декабря. Привязка к исходному
# ID Instagram и к конкретной метке исключает повтор при ретрае или кроне.
REISSUE_ID = "wb-otkazy-hudi-zamery"
REISSUE_MEDIA = "17920338282555451"
REISSUE_DAY = "2026-12-12"
REISSUE_MARK = "2026-12-12T14:30:07Z"


def voice_reissue(now, history):
    if (slot_for(now) != date(2026, 12, 12) or now.astimezone(MSK).date() != date(2026, 12, 12)
            or os.environ.get("GITHUB_EVENT_NAME") != "push"
            or os.environ.get("GITHUB_REF") != "refs/heads/main"):
        return None
    old = history.get(REISSUE_ID, {})
    if old.get("media_id") != REISSUE_MEDIA or old.get("publish_on") != REISSUE_DAY:
        return None
    marker = Path(".github/instagram-reel-run")
    if marker.read_text().strip() != REISSUE_MARK:
        return None
    trigger = subprocess.check_output(["git", "show", os.environ["GITHUB_SHA"] + ":" + str(marker)], text=True)
    if trigger.strip() != REISSUE_MARK:
        return None
    return next(s for s in read_json(SCRIPTS, []) if s["id"] == REISSUE_ID
                and s["publish_on"] == REISSUE_DAY and s["series"] == old["series"])


def verify_reissue(ig_user, token, caption):
    # Не выводим чужие публикации, тексты и данные доступа.
    rows = graph("GET", ig_user + "/media", token,
                 fields="id,caption,media_product_type", limit=50)["data"]
    reels = {m["id"]: m.get("caption", "") for m in rows if m.get("media_product_type") == "REELS"}
    for sid, mid in (("wb-utsenka-termos-porog", "18112628354215638"),
                     ("wb-otkazy-hudi-zamery", "17920338282555451")):
        print("::notice::Original", sid, "listed" if mid in reels else "not listed", flush=True)
    if any(c.strip() == caption.strip() for c in reels.values()):
        raise RuntimeError("Новая версия уже есть в ленте, сверьте журнал перед повтором")


def next_script(now):
    slot = slot_for(now)
    if slot < START:
        return None
    history = read_json(PUBLICATIONS, {})
    replacement = voice_reissue(now, history)
    if replacement:
        return replacement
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


def check_upload(path):
    info = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,codec_name,channels,sample_rate,bit_rate", "-of", "json", str(path),
    ])
    streams = json.loads(info)["streams"]
    audio = next((s for s in streams if s["codec_type"] == "audio"), {})
    if (len(streams) != 2 or not any(s["codec_name"] == "h264" for s in streams)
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


def render_video(script):
    name = script["id"] + ".mp4"
    out = Path("/tmp") / name
    subprocess.run([sys.executable, "reels/render.py", script["id"], str(out), "--instagram"], check=True)
    check_upload(out)
    directory = Path("ig/reels")
    directory.mkdir(parents=True, exist_ok=True)
    shutil.move(str(out), directory / name)
    for old in directory.glob("*.mp4"):
        if old.name != name:
            old.unlink()
    commit_and_push("Reels: видео " + script["id"], directory)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "emil999/jupiter-news")
    url = f"https://raw.githubusercontent.com/{repo}/{sha}/ig/reels/{name}"
    for _ in range(12):
        if http("HEAD", url, timeout=30)[0] == 200:
            return url
        time.sleep(5)
    raise RuntimeError("Видео не появилось по ссылке GitHub")


def prepare(script, slot, ig_user, token):
    caption = caption_for(script)
    if script["id"] == REISSUE_ID:
        verify_reissue(ig_user, token, caption)
    container = graph("POST", ig_user + "/media", token, media_type="REELS",
                      video_url=render_video(script), caption=caption,
                      share_to_feed="true", thumb_offset="2800")
    pending = {"id": script["id"], "container": container["id"], "caption": caption,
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
    previous = history.get(scenario_id)
    history[scenario_id] = {"media_id": media["id"], "published_at": media["timestamp"],
                            "series": pending["series"], "publish_on": pending["publish_on"]}
    if media.get("permalink"):
        history[scenario_id]["permalink"] = media["permalink"]
    if scenario_id == REISSUE_ID and previous and previous.get("media_id") == REISSUE_MEDIA:
        versions = previous.pop("previous_publications", [])
        history[scenario_id]["previous_publications"] = [*versions, previous]
    write_json(POSTED, posted)
    write_json(PUBLICATIONS, history)
    PENDING.unlink()
    commit_and_push("Reels: опубликован " + scenario_id, POSTED, PUBLICATIONS, PENDING)
    print("::notice::Reels опубликован: " + scenario_id)
    if scenario_id == REISSUE_ID:
        # После фиксации результата сверяем только два выпуска. Сбой чтения
        # не меняет статус публикации и не приводит к новой отправке.
        try:
            for attempt in range(3):
                recent = graph("GET", ig_user + "/media", token, fields="id", limit=50)["data"]
                visible = {m["id"] for m in recent}
                if media["id"] in visible:
                    break
                time.sleep(6)
            for key, old in (("wb-utsenka-termos-porog", "18112628354215638"),
                             ("wb-otkazy-hudi-zamery", "17920338282555451")):
                print("::notice::Pair check", key, "new", history[key]["media_id"] in visible, "prior", old in visible)
        except Exception:
            print("::warning::Не удалось сверить видимость двух версий после публикации.")



if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("::error::" + type(exc).__name__ + ": " + str(exc)[:300])
        sys.exit(1)
