"""Offline release checks. No credentials, uploads or publishing."""
import argparse
import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import instagram_reel as reel
from reels.timing import check_editorial


def review(directory, ids, scripts, posted):
    rows = reel.read_json(reel.APPROVED, {})
    reel.VIDEO_DIR.mkdir(exist_ok=True, parents=True)
    for key in ids:
        if key in posted or key in rows or not re.fullmatch("[a-z0-9-]+", key):
            raise ValueError(f"{key}: повторное утверждение запрещено")
        script = scripts[key]
        check_editorial(script)
        path = directory / (key+".mp4")
        duration, _ = reel.timing(script)
        reel.check_upload(path, duration)
        cover = path.with_suffix(".jpg") if "studio" in script else None
        cover_sha = reel.check_cover(cover) if cover else None
        # Bind the reviewed export to the full script. Never overwrite another release.
        target = reel.VIDEO_DIR / path.name
        if target.exists() and target.read_bytes() != path.read_bytes():
            raise ValueError(f"{target}: уже есть другой файл")
        if cover:
            poster = target.with_suffix(".jpg")
            if poster.is_symlink() or (poster.exists() and poster.read_bytes() != cover.read_bytes()):
                raise ValueError(f"{poster}: уже есть другая обложка")
            if not poster.exists():
                shutil.copyfile(cover, poster)
        if not target.exists():
            shutil.copyfile(path, target)
        rows[key] = dict(publish_on=script["publish_on"], script_sha256=reel.script_digest(script),
                         sha256=reel.digest(path.read_bytes()), duration=duration, reviewed_lines=len(script["voiceover"]))
        if cover:
            rows[key]["cover_sha256"] = cover_sha
    with tempfile.TemporaryDirectory(dir=reel.APPROVED.parent) as tmp:
        name = Path(tmp) / "approved.json"
        reel.write_json(name, rows)
        os.replace(name, reel.APPROVED)


def verify(scripts, posted, days):
    today = datetime.now(reel.MSK).date()
    ready = set()
    for script in scripts.values():
        day = script.get("publish_on", "")
        if day < today.isoformat() or script["id"] in posted:
            continue
        if day in ready or reel.series_for(reel.date.fromisoformat(day)) != script["series"]:
            raise ValueError(f"{day}: проверьте дату и рубрику")
        check_editorial(script)
        reel.approved_file(script)
        ready.add(day)
        print(day, script["id"], "OK")
    missing = [(today+timedelta(days=i)).isoformat() for i in range(days)]
    missing = [d for d in missing if d not in ready and
               not any(s.get("publish_on")==d and s["id"] in posted for s in scripts.values())]
    if missing:
        raise ValueError(f"Нет готового ролика на {missing}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed", nargs="+", help="только ID после прослушивания и просмотра")
    parser.add_argument("--exports", type=Path)
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    plan = reel.read_json(reel.SCRIPTS, [])
    scripts = {s["id"]: s for s in plan}
    if not plan or len(plan) != len(scripts):
        raise ValueError("Пустая очередь или повтор ID")
    posted = set(reel.read_json(reel.POSTED, [])) | set(reel.read_json(reel.PUBLICATIONS, {}))
    if args.reviewed:
        if not args.exports:
            parser.error("--reviewed requires --exports")
        review(args.exports, args.reviewed, scripts, posted)
    verify(scripts, posted, args.days)
