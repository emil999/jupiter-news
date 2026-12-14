"""One explicitly requested reissue. This entry point belongs only to its release branch."""
import hashlib
import os
import re
import time
from datetime import datetime
from pathlib import Path

from instagram_digest import Graph, MSK, cover_format, create_container, http, wait_ready

ROOT = Path("ig/reissue-2026-12-14")
REF = "refs/heads/release/instagram-2026-12-14-corrected"
REPO = "emil999/jupiter-news"
ORIGINAL_ID = "17959587375337349"
REEL_ID = "18009943916793118"
ACCOUNT = "jupiteragency.ru"
HEADER = "Обновлённый дайджест Jupiter Agency · 14.12.2026"
FILES = {
    "01.jpg": "1930ee4e2e845c4b9577f70dc734477f48321e859d1f33239e628401cab95356",
    "02.jpg": "f3d5cc0c4b0b05b69153840278a3aabb4728f21fc70cedb4d6d4623411511299",
    "03.jpg": "5b3ac13f3cd5a3cc321cd371d7d79191e321d1d32c7eeecc5ab09712d90b7a7b",
    "04.jpg": "f06b91bb2fdb8c8e3ffaf6a4fc7bc97bcfb985996b64e336c5b9a64463f75726",
    "caption.txt": "d21ff8b2c8b90cb04f07885895257f59dcc4716eaf32e7f064c1f1228f2bec45",
}


def check_release():
    if os.environ.get("GITHUB_REF") != REF or os.environ.get("GITHUB_REPOSITORY") != REPO:
        raise RuntimeError("Неверная ветка или репозиторий")
    revision = os.environ["GITHUB_SHA"]
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise RuntimeError("Не задана ревизия слайдов")
    for name, digest in FILES.items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise RuntimeError("Изменён файл " + name)
    caption = (ROOT / "caption.txt").read_text(encoding="utf-8").strip()
    if caption.splitlines()[0] != HEADER or len(caption) > 2200:
        raise RuntimeError("Неверная подпись")
    urls = []
    for name in sorted(n for n in FILES if n.endswith(".jpg")):
        path = ROOT / name
        url = f"https://raw.githubusercontent.com/{REPO}/{revision}/{path.as_posix()}"
        for attempt in range(8):
            status, data = http("GET", url, timeout=15, raw=True)
            if status == 200 and hashlib.sha256(data).hexdigest() == FILES[name] and cover_format(data) == "4:5":
                break
            if attempt < 7:
                time.sleep(4)
        else:
            raise RuntimeError("Слайд недоступен или отличается от проверенного файла " + name)
        urls.append(url)
    return urls, caption


def find_existing(graph, caption):
    recent = graph.recent(datetime(2026, 12, 14, tzinfo=MSK))
    ids = {str(item["id"]) for item in recent}
    if not ids.intersection({REEL_ID, ORIGINAL_ID}):
        profile = graph.request("GET", graph.user, {"fields": "username"})
        if not recent or profile.get("username", "").strip().casefold() != ACCOUNT:
            raise RuntimeError("Не удалось подтвердить аккаунт или прочитать ленту публикаций.")
        print("Проверено имя аккаунта Instagram.")
    elif REEL_ID in ids:
        print("Аккаунт подтверждён по опубликованному Reels.")
    for item in recent:
        text = (item.get("caption") or "").strip()
        if text == caption or text.startswith(HEADER) or (
            "Оборот на WB и Ozon вырос. А прибыль?" in text
            and "Когда WB переведёт деньги за карточку?" in text
        ):
            return item["id"]
    return None


def receipt(graph, media_id):
    print(f"::notice::Instagram media_id={media_id}", flush=True)
    for delay in (0, 5, 15, 30):
        if delay:
            time.sleep(delay)
        try:
            row = graph.request("GET", media_id, {"fields": "id,media_type,permalink,timestamp,children{id}"})
            count = len(row.get("children", {}).get("data", []))
            if (str(row["id"]) == str(media_id) and row["media_type"] == "CAROUSEL_ALBUM" and
                    count == 4 and row.get("permalink") and row.get("timestamp")):
                print(f"::notice::Instagram CAROUSEL_ALBUM, слайдов {count}, {row['timestamp']} {row['permalink']}")
                return
        except (RuntimeError, ValueError, KeyError):
            pass
    raise RuntimeError("Уточните статус по media_id. Повторно не отправлять.")


def deliver(graph, urls, caption):
    if len(urls) != 4 or len(set(urls)) != 4:
        raise RuntimeError("Нужны ровно четыре разных слайда")
    existing = find_existing(graph, caption)
    if existing:
        return receipt(graph, existing)
    marker = Path(".github/instagram-carousel").read_text(encoding="utf-8").strip()
    if marker != "reissue-2026-12-14-" + FILES["caption.txt"][:12] + "-verified" or os.environ.get("GITHUB_RUN_ATTEMPT") != "1":
        raise RuntimeError("Нет сигнала на однократный выпуск. Повторная отправка запрещена.")
    cid = create_container(graph, urls, caption)
    print(f"::notice::Instagram creation_id={cid}", flush=True)
    wait_ready(graph, [cid])
    existing = find_existing(graph, caption)
    if existing:
        return receipt(graph, existing)
    media_id = graph.publish(cid)
    receipt(graph, media_id)


if __name__ == "__main__":
    try:
        urls, caption = check_release()
        graph = Graph(os.environ["IG_USER_ID"].strip(), os.environ["IG_ACCESS_TOKEN"].strip())
        deliver(graph, urls, caption)
    except Exception as exc:
        print("::error::" + type(exc).__name__ + " — " + str(exc)[:240])
        raise SystemExit(1)
