"""Локальная озвучка Supertonic 3 F2. Каждую реплику читаем в естественном темпе."""
import json
import math
import os
import re
import unicodedata
import wave
from functools import lru_cache
from pathlib import Path

import numpy as np


RATE = 44100
BETWEEN = 0.27
OUTRO_DURATION = 0.9
STEPS = 12

# Входы: видео, музыка, голос, опционально SRT. Не маскируем согласные музыкой.
MIX_FILTER = (
    "[1:a]volume=0.105[bed];"
    "[2:a]highpass=f=70,equalizer=f=2900:t=q:w=1:g=1.6,"
    "loudnorm=I=-16:LRA=8:TP=-2.3,aresample=44100,"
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
        if any(c.isdigit() or c in "₽%$€№×÷<>/" for c in cue["text"]):
            raise ValueError(f"{prefix}: произнесите числа и знаки словами, цифры оставьте в caption")
        for word in RUSSIAN_WORD.findall(unicodedata.normalize("NFC", cue["text"]).lower()):
            variants = REQUEST_STRESS.get(word.replace(ACUTE, ""))
            if variants and word not in variants:
                raise ValueError(f"{prefix}: уточните ударение в «{word}». "
                                 f"Для просьбы «{variants[0]}», для будущего времени «{variants[1]}»")
        if type(cue.get("seed", 23)) is not int or cue.get("seed", 23) < 0:
            raise ValueError(f"{prefix}: seed должен быть целым неотрицательным числом")
        previous = at
    return cues


# Только для F2. Меняем целые слова перед синтезом, в том числе внутри сумм.
# Для омографов с разными ударениями подсказку ставим в конкретной реплике.
ACUTE = "\u0301"
RUSSIAN_WORD = re.compile(r"(?<![\w\u0301])[а-яА-ЯёЁ][а-яА-ЯёЁ\u0301]*(?![\w\u0301])")
# Эти формы нельзя исправлять общей заменой. Выбор зависит от смысла реплики.
REQUEST_STRESS = {
    "попросите": ("попроси́те", "попро́сите"),
    "запросите": ("запроси́те", "запро́сите"),
}
STRESSED_WORDS = (
    "а́кта", "а́кту", "а́ктом", "а́кте", "а́кты", "а́ктов", "а́ктам", "а́ктами", "а́ктах",
    "оди́ннадцать", "двена́дцать", "трина́дцать", "четы́рнадцать", "пятна́дцать",
    "шестна́дцать", "семна́дцать", "восемна́дцать", "девятна́дцать",
    "две́сти", "три́ста", "четы́реста", "пятьсо́т", "шестьсо́т", "семьсо́т",
    "восемьсо́т", "девятьсо́т", "со́рок", "во́семьдесят",
    "скла́ды", "равны́", "неде́лям", "су́мок", "ноутбу́ка", "строка́",
    "ху́ди", "шо́перах", "со́тне", "съе́ст", "приме́ра", "вы́чета",
)
PRONUNCIATION = {
    **{word.replace(ACUTE, ""): word for word in STRESSED_WORDS},
    # У F2 встречается раздельное чтение десятков.
    "пятьдесят": "пидеся́т",
    "шестьдесят": "шесдеся́т",
}


def spoken_form(text):
    def hint(match):
        word = match.group()
        # Знак ударения не должен разрывать слово или получать второй акцент.
        key = word.replace(ACUTE, "").lower()
        value = PRONUNCIATION.get(key)
        # «Платить за места́», но «нет ме́ста».
        if key == "места" and re.search(r"\bза\s+$", text[:match.start()], re.I):
            value = "места́"
        if not value:
            return word
        return value.capitalize() if word[0].isupper() else value

    text = unicodedata.normalize("NFC", text)
    return RUSSIAN_WORD.sub(hint, text)


class RussianVoice:
    """Инференс фиксированного пресета F2 на CPU без передачи текста внешнему сервису."""

    def __init__(self, root):
        import onnxruntime as ort

        onnx = Path(root) / "onnx"
        config = json.loads((onnx / "tts.json").read_text(encoding="utf-8"))
        if config["ae"]["sample_rate"] != RATE:
            raise ValueError("Неподходящая частота Supertonic")
        factor = config["ttl"]["chunk_compress_factor"]
        self.chunk = config["ae"]["base_chunk_size"] * factor
        self.channels = config["ttl"]["latent_dim"] * factor
        self.index = json.loads((onnx / "unicode_indexer.json").read_text(encoding="utf-8"))
        style = json.loads((Path(root) / "voice_styles/F2.json").read_text(encoding="utf-8"))

        def tensor(name):
            item = style[name]
            return np.array(item["data"], np.float32).reshape(item["dims"])

        self.dp_style, self.style = tensor("style_dp"), tensor("style_ttl")
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 3
        opt.inter_op_num_threads = 1

        def session(name):
            return ort.InferenceSession(str(onnx / f"{name}.onnx"), sess_options=opt,
                                        providers=["CPUExecutionProvider"])

        self.duration = session("duration_predictor")
        self.encoder = session("text_encoder")
        self.estimator = session("vector_estimator")
        self.vocoder = session("vocoder")

    def speak(self, text, seed=23):
        plain = " ".join(spoken_form(text).split()).translate(str.maketrans({"—": "-", "–": "-", "…": "..."}))
        # В словаре й и ё представлены буквой и комбинируемым знаком.
        phrase = "<ru>" + unicodedata.normalize("NFKD", plain) + "</ru>"
        if len(phrase) > 320:
            raise ValueError("Слишком длинная реплика Supertonic")
        for char in phrase:
            if ord(char) >= len(self.index) or self.index[ord(char)] < 0:
                raise ValueError(f"Недопустимый символ для озвучки: {char!r}")
        ids = np.array([[self.index[ord(c)] for c in phrase]], np.int64)
        mask = np.ones((1, 1, len(phrase)), np.float32)
        inputs = {"text_ids": ids, "text_mask": mask}
        seconds = float(self.duration.run(None, dict(inputs, style_dp=self.dp_style))[0][0])
        if not 0 < seconds < 32:
            raise ValueError("Проверьте длительность реплики")
        emb = self.encoder.run(None, dict(inputs, style_ttl=self.style))[0]
        samples = round(RATE * seconds)
        frames = math.ceil(samples / self.chunk)
        latent = np.random.default_rng(seed).standard_normal((1, self.channels, frames)).astype(np.float32)
        args = dict(text_emb=emb, style_ttl=self.style, text_mask=mask,
                    latent_mask=np.ones((1, 1, frames), np.float32),
                    total_step=np.array([STEPS], np.float32))
        for step in range(STEPS):
            args.update(noisy_latent=latent, current_step=np.array([step], np.float32))
            latent = self.estimator.run(None, args)[0]
        return self.vocoder.run(None, {"latent": latent})[0].reshape(-1)[:samples]


@lru_cache(maxsize=1)
def load_voice(root):
    if not root:
        raise ValueError("Задайте SUPERTONIC_DIR с моделью Supertonic 3 и голосом F2")
    return RussianVoice(root)


def fit_phrase(sound, available, label):
    # Срезаем только внешнюю тишину, сохраняем тихие окончания слов и паузы.
    if not len(sound) or not np.isfinite(sound).all() or np.max(np.abs(sound)) < 0.001:
        raise ValueError(f"{label}: нет звука")
    sound = sound / np.max(np.abs(sound))
    active = np.flatnonzero(np.abs(sound) > 0.018)
    first = max(0, active[0] - round(0.09 * RATE))
    sound = sound[first:active[-1] + round(0.14 * RATE)].copy()
    if len(sound) > available:
        raise ValueError(f"{label}: сократите фразу или сдвиньте следующую "
                         f"(речь {len(sound)/RATE:.2f} с, доступно {available/RATE:.2f} с)")
    voiced = sound[np.abs(sound) > 0.014]
    sound *= min(0.95, 0.15 / np.sqrt(np.mean(voiced ** 2)))
    fade = min(round(0.014 * RATE), len(sound) // 2)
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
    voice = load_voice(os.environ.get("SUPERTONIC_DIR"))
    directory = Path(directory)
    buffer = np.zeros(round(duration * RATE), dtype=np.float32)
    captions = []
    for i, cue in enumerate(cues):
        start = round(cue["at"] * RATE)
        stop = round((cues[i+1]["at"] - BETWEEN if i+1 < len(cues) else duration - OUTRO_DURATION) * RATE)
        raw = voice.speak(cue["text"], cue.get("seed", 23))
        sound = fit_phrase(raw, stop - start, f"{script['id']}, фраза {i+1}")
        end = start + len(sound)
        buffer[start:end] = sound
        caption = " ".join(cue.get("caption", cue["text"]).replace(ACUTE, "").split())
        captions.append(f"{i+1}\n{srt_time(start)} --> {srt_time(end)}\n{caption}\n")
    output = directory / "voice.wav"
    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes((np.clip(buffer, -1, 1) * 32767).astype("<i2").tobytes())
    subtitles = directory / "captions.srt"
    subtitles.write_text("\n".join(captions), encoding="utf-8")
    return output, subtitles
