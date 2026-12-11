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
START = date(2026, 12, 14)
SERIES = {0: "calculation", 2: "card", 4: "china"}
SCRIPTS = Path("reels/scripts.json")
POSTED = Path("reels_posted.json")
PUBLICATIONS = Path("reels/publications.json")
PENDING = Path("reels/pending-publication.json")
TAGS = "#маркетплейсы #wildberries #ozon #селлеры #jupiteragency"


def read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slot_for(now):
    day = now.date() if now.hour >= 12 else now.date() - timedelta(days=1)
    while day.weekday() not in SERIES:
        day -= timedelta(days=1)
    return day


def next_script(now):
    slot = slot_for(now)
    if slot < START:
        return None
    opened = datetime(slot.year, slot.month, slot.day, 12, tzinfo=MSK)
    history = read_json(PUBLICATIONS, {})
    if any(datetime.fromisoformat(row["published_at"]) >= opened for row in history.values()):
        return None
    posted = set(read_json(POSTED, [])) | history.keys()
    for script in read_json(SCRIPTS, []):
        if script["id"] in posted:
            continue
        planned = script.get("publish_on")
        if planned:
            day = date.fromisoformat(planned)
            if day < START or SERIES.get(day.weekday()) != script["series"]:
                raise ValueError(f"{script['id']}: проверьте дату и рубрику")
            if day > slot or script["series"] != SERIES[slot.weekday()]:
                continue
        return script
    return None


def caption_for(script):
    # Новые подписи уже содержат тематический CTA. Старые сохраняют исходный формат.
    parts = [script["caption"]]
    if not script.get("series"):
        parts.append(BOT_CTA)
    parts.append(TAGS)
    return "\n\n".join(parts)[:2200]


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


def render_video(script):
    name = script["id"] + ".mp4"
    out = Path("/tmp") / name
    subprocess.run([sys.executable, "reels/render.py", script["id"], str(out)], check=True)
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
    container = graph("POST", ig_user + "/media", token, media_type="REELS",
                      video_url=render_video(script), caption=caption,
                      share_to_feed="true", thumb_offset="2800")
    pending = {"id": script["id"], "container": container["id"], "caption": caption,
               "series": script.get("series", SERIES[slot.weekday()]),
               "publish_on": script.get("publish_on", slot.isoformat()),
               "created_at": datetime.now(timezone.utc).isoformat()}
    # Сохраняем ID перед media_publish: при сбое повтор продолжит тот же контейнер.
    write_json(PENDING, pending)
    commit_and_push("Reels: подготовлен контейнер " + script["id"], PENDING)
    return pending


def published_media(pending, ig_user, token):
    """После потери ответа media_publish находим уже опубликованный ролик."""
    since = datetime.fromisoformat(pending["created_at"]) - timedelta(minutes=2)
    params = {"fields": "id,caption,timestamp,media_product_type", "limit": 50}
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


def publish(pending, slot, ig_user, token):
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
        if state in ("EXPIRED", "ERROR") or (state == "FINISHED" and pending["series"] != SERIES[slot.weekday()]):
            # Проверим ленту даже при истёкшем контейнере. Не выпускаем старую рубрику в чужой слот.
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
            return graph("GET", result["id"], token, fields="id,timestamp")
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
    slot = slot_for(now)
    if not pending:
        pending = prepare(script, slot, ig_user, token)
    media = publish(pending, slot, ig_user, token)
    if media is None:
        return
    scenario_id = pending["id"]
    posted = read_json(POSTED, [])
    history = read_json(PUBLICATIONS, {})
    if scenario_id not in posted:
        posted.append(scenario_id)
    history[scenario_id] = {"media_id": media["id"], "published_at": media["timestamp"],
                            "series": pending["series"], "publish_on": pending["publish_on"]}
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
