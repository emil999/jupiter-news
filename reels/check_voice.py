"""Проверка озвучки следующего Reels. Запуск из checkout без токенов Instagram."""
import argparse
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from study import CUTS
import tempfile
import wave
from pathlib import Path

import numpy as np

from voiceover import RATE, render_voiceover


def check(script):
    with tempfile.TemporaryDirectory() as target:
        audio, subtitles = render_voiceover(script, 30, Path(target))
        with wave.open(str(audio), "rb") as wav:
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            if wav.getframerate() != RATE or len(samples) != 30 * RATE or not samples.any():
                raise ValueError(f"{script['id']}: проверьте длительность и уровень речи")
        lines = subtitles.read_text(encoding="utf-8").splitlines()
        if sum(" --> " in line for line in lines) != len(script["voiceover"]):
            raise ValueError(f"{script['id']}: число субтитров не совпадает с числом реплик")
        if script["scenes"][0].get("type") == "study":
            def seconds(t):
                h, m, sec = t.replace(",", ".").split(":")
                return int(h)*3600 + int(m)*60 + float(sec)
            for line in lines:
                if " --> " in line:
                    start, end = map(seconds, line.split(" --> "))
                    if not any(a <= start < end <= b for a, b in zip(CUTS, CUTS[1:])):
                        raise ValueError(f"{script['id']}: проверьте границы сцены {line}")
    print(f"{script['id']}: голос и субтитры проверены, длительность 30 секунд")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="проверить всю будущую очередь")
    opts = parser.parse_args()
    directory = Path(__file__).resolve().parent
    scripts = json.loads((directory / "scripts.json").read_text(encoding="utf-8"))
    posted = set(json.loads((directory.parent / "reels_posted.json").read_text(encoding="utf-8")))
    today = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
    future = sorted((s for s in scripts if s.get("publish_on", "") >= today and s["id"] not in posted),
                    key=lambda s: s["publish_on"])
    if not future:
        print("Очередь будущих Reels пуста")
        return
    for script in future if opts.all else future[:1]:
        check(script)


if __name__ == "__main__":
    main()
