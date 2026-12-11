"""Проверка озвучки следующего Reels. Запуск из checkout без токенов Instagram."""
import json
import tempfile
import wave
from pathlib import Path

import numpy as np

from voiceover import RATE, render_voiceover


def main():
    directory = Path(__file__).resolve().parent
    scripts = json.loads((directory / "scripts.json").read_text(encoding="utf-8"))
    posted = set(json.loads((directory.parent / "reels_posted.json").read_text(encoding="utf-8")))
    # Если план исчерпан, проверяем последний сценарий из очереди.
    script = next((row for row in scripts if row["id"] not in posted), scripts[-1])
    with tempfile.TemporaryDirectory() as target:
        audio, subtitles = render_voiceover(script, 30, Path(target))
        with wave.open(str(audio), "rb") as wav:
            samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
            if wav.getframerate() != RATE or len(samples) != 30 * RATE or not samples.any():
                raise ValueError(f"{script['id']}: проверьте длительность и уровень речи")
        lines = subtitles.read_text(encoding="utf-8").splitlines()
        if sum(" --> " in line for line in lines) != len(script["voiceover"]):
            raise ValueError(f"{script['id']}: число субтитров не совпадает с числом реплик")
    print(f"{script['id']}: голос и субтитры проверены, длительность 30 секунд")


if __name__ == "__main__":
    main()
