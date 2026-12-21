"""Проверка озвучки следующего Reels. Запуск из checkout без токенов Instagram."""
import argparse
import json
import shutil
import tempfile
import wave
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from check_export import check_mix
from timing import timing
from voiceover import RATE, render_voiceover, spoken_form


# Прослушанные реплики F2, seed 23. Позиция окна в мс от начала реплики
# и относительная громкость (RMS) каждые 20 мс около нужного слова.
# Это проверка воспроизводимости конкретных фраз, а не распознавание ударений.
VOICE_SAMPLES = (
    ("Попроси́те фабрику распаковать пробную коробку.", "Попроси́те", 0,
     [1, 1, 2, 1, 8, 100, 98, 19, 4, 4, 55, 20, 96, 92, 59, 15, 19, 18, 15, 15, 56, 40, 16, 3, 11, 6, 38, 37, 6, 4, 3, 2, 80, 91, 87, 88]),
    ("До оплаты попроси́те счёт на ваш тираж с отдельной строкой вы́чета.", "попроси́те", 540,
     [1, 1, 6, 81, 72, 64, 20, 3, 2, 3, 83, 100, 71, 14, 2, 1, 48, 40, 92, 81, 75, 72, 38, 13, 14, 15, 16, 13, 7, 19, 55, 58, 54, 35, 8, 5, 10, 13, 45, 43, 34, 17]),
    ("В акте не хватает денег. Где искать?", "а́кте", 0,
     [0, 1, 2, 1, 15, 32, 34, 74, 100, 87, 93, 96, 62, 26, 2, 2, 7, 2, 3, 12, 24, 59, 82, 92, 89, 94, 70, 13, 9]),
    ("Смотрим акт. Там на четыре тысячи двести рублей меньше.", "две́сти", 2120,
     [13, 16, 6, 48, 76, 28, 23, 18, 16, 22, 17, 23, 57, 96, 100, 86, 56, 15, 18, 5, 1, 2, 6, 5, 38, 51, 39, 7, 43, 53, 26, 12]),
    ("Нашли пропуск у себя. Проверить осталось тысячу двести.", "две́сти", 2800,
     [65, 47, 32, 31, 30, 27, 53, 100, 82, 62, 83, 58, 23, 17, 26, 18, 4, 2, 1, 8, 6, 30, 39, 33, 19, 12, 9, 4, 2, 1]),
)


def voice_similarity(samples, offset_ms, reference):
    start = round(offset_ms * RATE / 1000)
    frame = RATE // 50
    clip = samples[start:start + frame * len(reference)].astype(float)
    if len(clip) != frame * len(reference):
        return 0.0
    rms = np.sqrt(np.mean(clip.reshape(-1, frame) ** 2, axis=1))
    if not np.isfinite(rms).all() or not rms.std():
        return 0.0
    return float(np.corrcoef(rms, reference)[0, 1])


def check_pronunciation():
    cues = []
    for i, (text, word, _, _) in enumerate(VOICE_SAMPLES):
        if word not in spoken_form(text):
            raise ValueError(f"F2 потерял подсказку «{word}» в реплике «{text}»")
        cues.append({"at": 5 * i, "text": text, "seed": 23})
    with tempfile.TemporaryDirectory() as target:
        audio, _ = render_voiceover({"id": "stress-check", "voiceover": cues}, 5 * len(cues), target)
        with wave.open(str(audio), "rb") as wav:
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    for cue, (text, word, offset, reference) in zip(cues, VOICE_SAMPLES):
        score = voice_similarity(samples[cue["at"] * RATE:], offset, reference)
        # У прослушанных образцов оценка близка к 1.
        if score < 0.90:
            raise ValueError(f"Изменилась озвучка «{word}» ({score:.2f}). Прослушайте «{text}»")
    print("Контрольные реплики F2 совпадают с прослушанными образцами")


def check(script, preview_dir=None, *, approved_movie=None):
    total, cuts = timing(script)
    with tempfile.TemporaryDirectory() as target:
        audio, subtitles = render_voiceover(script, total, Path(target))
        with wave.open(str(audio), "rb") as wav:
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            if wav.getframerate() != RATE or len(samples) != total * RATE or not samples.any():
                raise ValueError(f"{script['id']}: проверьте длительность и уровень речи")
        lines = subtitles.read_text(encoding="utf-8").splitlines()
        if sum(" --> " in line for line in lines) != len(script["voiceover"]):
            raise ValueError(f"{script['id']}: число субтитров не совпадает с числом реплик")
        if script["scenes"][0].get("type") == "study":
            def seconds(t):
                h, m, sec = t.replace(",", ".").split(":")
                return int(h)*3600 + int(m)*60 + float(sec)
            timings = []
            for line in lines:
                if " --> " in line:
                    start, end = map(seconds, line.split(" --> "))
                    timings.append((start, end))
                    if not any(a <= start < end <= b for a, b in zip(cuts, cuts[1:])):
                        raise ValueError(f"{script['id']}: проверьте границы сцены {line}")
            if approved_movie is not None:
                try:
                    check_mix(approved_movie, audio, timings)
                except ValueError as exc:
                    raise ValueError(f"{script['id']}: звук утверждённого MP4 отличается. {exc}") from exc
                print(f"{script['id']}: с MP4 сверены все реплики ({len(timings)})")
        if preview_dir is not None:
            preview_dir.mkdir(parents=True, exist_ok=True)
            # Сохраняем ровно проверенную дорожку без музыки и повторного синтеза.
            stem = Path(script["id"]).name
            for path in (audio, subtitles):
                shutil.copyfile(path, preview_dir / (stem + path.suffix))
    print(f"{script['id']}: звук, тайминг и субтитры проверены, длительность {total} секунд")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="проверить всю будущую очередь")
    parser.add_argument("--preview-dir", type=Path, help="сохранить WAV и SRT для прослушивания до публикации")
    opts = parser.parse_args()
    check_pronunciation()
    directory = Path(__file__).resolve().parent
    scripts = json.loads((directory / "scripts.json").read_text(encoding="utf-8"))
    posted = set(json.loads((directory.parent / "reels_posted.json").read_text(encoding="utf-8")))
    today = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
    future = sorted((s for s in scripts if s.get("publish_on", "") >= today and s["id"] not in posted),
                    key=lambda s: s["publish_on"])
    if not future:
        print("Очередь будущих Reels пуста")
        return
    registry = directory / "approved.json"
    approved = json.loads(registry.read_text(encoding="utf-8")) if registry.exists() else {}
    for script in future if opts.all else future[:1]:
        movie = None
        if "studio" in script and script["id"] in approved:
            name = script["id"]
            if Path(name).name != name or not name:
                raise ValueError("Недопустимый ID ролика")
            movie = directory.parent / "ig" / "approved" / (name + ".mp4")
            if not movie.is_file() or movie.is_symlink():
                raise ValueError(f"Нет утверждённого видео {movie}")
        check(script, opts.preview_dir, approved_movie=movie)


if __name__ == "__main__":
    main()
