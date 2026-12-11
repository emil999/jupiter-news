"""Озвучка Reels голосом «Ирина» в Piper и русские субтитры с фактическим временем речи."""
import math
import os
import subprocess
import wave
from pathlib import Path

import numpy as np


RATE = 44100
BETWEEN = 0.23
OUTRO_DURATION = 0.9
MAX_TEMPO = 1.24

# Входы: 0 — видеокадры, 1 — музыка, 2 — речь, 3 — SRT.
MIX_FILTER = (
    "[1:a]volume=0.18[bed];"
    "[2:a]highpass=f=65,loudnorm=I=-16:LRA=7:TP=-2,aresample=44100,"
    "pan=stereo|c0=c0|c1=c0[vo];"
    "[bed][vo]amix=inputs=2:duration=first:normalize=0,"
    "alimiter=limit=0.89:level=false:latency=true[a]"
)


def validate_voiceover(script, duration):
    cues = script.get("voiceover")
    if not isinstance(cues, list) or not cues:
        raise ValueError(f"{script['id']}: нужен непустой массив voiceover")
    previous = None
    for i, cue in enumerate(cues, 1):
        prefix = f"{script['id']}, фраза {i}"
        if not isinstance(cue, dict):
            raise ValueError(f"{prefix}: ожидается объект с at и text")
        at = cue.get("at")
        if type(at) not in (int, float) or not math.isfinite(at) or not 0 <= at < duration - OUTRO_DURATION:
            raise ValueError(f"{prefix}: at должен быть временем начала внутри ролика")
        if previous is not None and at - previous <= BETWEEN:
            raise ValueError(f"{prefix}: недостаточный интервал после предыдущей фразы")
        for field in ("text", "caption") if "caption" in cue else ("text",):
            if not isinstance(cue.get(field), str) or not cue[field].strip():
                raise ValueError(f"{prefix}: требуется непустое поле {field}")
        previous = at
    return cues


def fit_phrase(wav_path, available, label):
    data = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(wav_path),
        "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"
    ])
    sound = np.frombuffer(data, dtype="<f4")
    indices = np.flatnonzero(np.abs(sound) > 0.003)
    if not len(indices):
        raise ValueError(f"{label}: Piper вернул пустую звуковую дорожку")
    first = max(0, indices[0] - round(0.05 * RATE))
    sound = sound[first:indices[-1] + round(0.10 * RATE)].copy()
    tempo = len(sound) / available
    if tempo >= MAX_TEMPO:
        raise ValueError(f"{label}: сократите текст или сдвиньте следующую фразу "
                         f"(речь {len(sound)/RATE:.2f} с, доступно {available/RATE:.2f} с)")
    if tempo > 1:
        data = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "1",
            "-i", "pipe:", "-af", f"atempo={min(MAX_TEMPO, tempo + 0.01):.4f}",
            "-f", "f32le", "-"
        ], input=sound.tobytes())
        sound = np.frombuffer(data, dtype="<f4").copy()
    if len(sound) > available:
        # atempo округляет длину по аудиофреймам. Убираем лишь конечную тишину.
        if np.any(np.abs(sound[available:]) > 0.003):
            raise ValueError(f"{label}: фраза не помещается после ускорения")
        sound = sound[:available]
    fade = min(round(0.01 * RATE), len(sound) // 2)
    if fade:
        sound[:fade] *= np.linspace(0, 1, fade)
        sound[-fade:] *= np.linspace(1, 0, fade)
    return sound


def srt_time(sample):
    milliseconds = round(1000 * sample / RATE)
    minutes, rest = divmod(milliseconds, 60000)
    seconds, fraction = divmod(rest, 1000)
    return f"00:{minutes:02d}:{seconds:02d},{fraction:03d}"


def render_voiceover(script, duration, directory):
    cues = validate_voiceover(script, duration)
    model = os.environ.get("PIPER_MODEL", "")
    if not model or not Path(model).is_file() or not Path(model + ".json").is_file():
        raise ValueError("PIPER_MODEL должен указывать на файл модели «Ирина» .onnx с .onnx.json рядом")
    from piper_tts import PiperVoice, SynthesisConfig

    voice = PiperVoice.load(model)
    settings = SynthesisConfig(length_scale=1.03, noise_scale=0.5, noise_w_scale=0.333,
                               sentence_silence=0.15)
    directory = Path(directory)
    buffer = np.zeros(round(duration * RATE), dtype=np.float32)
    captions = []
    phrase = directory / "phrase.wav"
    for i, cue in enumerate(cues):
        start = round(cue["at"] * RATE)
        stop = round((cues[i+1]["at"] - BETWEEN if i+1 < len(cues) else duration - OUTRO_DURATION) * RATE)
        if stop <= start:
            raise ValueError(f"{script['id']}, фраза {i+1}: недостаточно времени для озвучки")
        with wave.open(str(phrase), "wb") as wav:
            voice.synthesize_wav(cue["text"], wav, syn_config=settings)
        sound = fit_phrase(phrase, stop - start, f"{script['id']}, фраза {i+1}")
        end = start + len(sound)
        buffer[start:end] = sound
        caption = " ".join(cue.get("caption", cue["text"]).split())
        captions.append(f"{i+1}\n{srt_time(start)} --> {srt_time(end)}\n{caption}\n")
    output = directory / "voice.wav"
    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes((np.clip(buffer, -1, 1) * 32767).astype("<i2").tobytes())
    subtitles = directory / "captions.srt"
    subtitles.write_text("\n".join(captions), encoding="utf-8")
    return output, subtitles
