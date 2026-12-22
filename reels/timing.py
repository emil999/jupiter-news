"""One timing contract for the editor, voice checks, export and publisher."""
from math import isfinite
import re
import unicodedata

FPS = 30
OUTRO = 0.9
LEGACY_CUTS = (0, 4.2, 9.2, 14.5, 20, 25, 29.1)
DURATIONS = (30, 55)


EDITORIAL_FROM = "2026-12-23"
# Catch the previous sales format, including stressed speech, a second-to-last
# pitch, and copy hidden inside a list of steps. A genuine question is allowed.
SALES = re.compile(
    r"(?:в|под|через|из) комментари\w*|кодово\w* слов\w*|в (?:личку|директ|личные сообщения)|"
    r"(?:пишите|напишите|пришлите|обратитесь)\s+(?:нам|к нам|«[а-яё]+»)|"
    r"остав\w* заявку|закажи(?:те)? (?:у нас|разбор|услуг\w*|аудит|подбор|расчёт)|"
    r"чтобы заказать (?:услуг\w*|разбор|аудит|подбор|расчёт)|"
    r"(?:в|через|у|от|с) (?:jupiter|юпитер)\b|"
    r"(?:jupiter|юпитер)(?: agency)? (?:проверит|подберёт|поможет|разберёт|рассчитает)|"
    r"подбер[её]м|поможем|мы (?:проверим|разбер[её]м|рассчитаем) (?:ваш|для вас)|наши услуги|ссылк\w* в (?:шапке|профиле)|"
    r"(?:[a-z]+://|t\.me/|jupiteragency\.ru|@jupiteragency)", re.I)


def check_editorial(script):
    """Apply to upcoming studio releases only. Keep the published archive readable."""
    if script.get("publish_on", "") < EDITORIAL_FROM:
        return
    name = script["id"]
    close = (script.get("scenes") or [{}])[-1]
    if (close.get("view") != "close" or any(k in close for k in ("price", "label"))
            or not all(isinstance(close.get(k), str) and close[k].strip()
                       for k in ("title", "accent", "foot"))):
        raise ValueError(f"{name}: завершите Reels практическим выводом без кнопки и кодового слова")
    if not script.get("caption", "").strip() or not (script.get("voiceover") or [{}])[-1].get("caption"):
        raise ValueError(f"{name}: проверьте подпись и субтитры финальной сцены")

    def inspect(value):
        if isinstance(value, dict):
            if {"keyword", "offer", "cta"} & value.keys():
                raise ValueError(f"{name}: удалите поля заказа из Instagram")
            for part in value.values():
                inspect(part)
        elif isinstance(value, (list, tuple)):
            for part in value:
                inspect(part)
        elif isinstance(value, str):
            plain = " ".join(unicodedata.normalize("NFC", value).replace("\u0301", "").split())
            if SALES.search(plain):
                raise ValueError(f"{name}: проверьте коммерческий призыв в Reels")

    # A primary-source URL is internal metadata, never part of the rendered copy.
    inspect({k: v for k, v in script.items() if k != "source"})


def timing(script):
    """Old study entries keep their exact cuts. New cuts follow the recorded voice."""
    check_editorial(script)
    length = script.get("duration", 30)
    if type(length) is not int or length not in DURATIONS:
        raise ValueError("Ожидается длительность 30 или 55 секунд")
    cues = script.get("voiceover")
    if not isinstance(cues, list) or not all(isinstance(c, dict) for c in cues):
        raise ValueError("Нужен список реплик")

    if "duration" not in script and "cuts" not in script:
        if len(cues) != 6 or ("scenes" in script and len(script["scenes"]) != 6):
            raise ValueError("Проверьте шесть реплик старого формата")
        return 30, LEGACY_CUTS

    scenes = script.get("scenes", [])
    cuts = script.get("cuts")
    if ("duration" not in script or not isinstance(scenes, list) or not 9 <= len(scenes) <= 12 or len(cues) != len(scenes)
            or not all(isinstance(scene, dict) for scene in scenes)
            or not isinstance(cuts, list) or len(cuts) != len(cues)+1
            or any(type(t) not in (int, float) or not isfinite(t) or round(t, 2) != t for t in cuts)
            or cuts[0] != 0 or cuts[-1] != length-OUTRO):
        raise ValueError("Нужны 9–12 сцен, по реплике на сцену и границы до логотипа")
    for step, (scene, cue, start, end) in enumerate(zip(scenes, cues, cuts[:-1], cuts[1:], strict=True), 1):
        at = cue.get("at")
        if (scene.get("type") != "study" or scene.get("step") != step or round(end-start, 2) < 2
                or type(at) not in (int, float) or not start <= at < end):
            raise ValueError(f"{script['id']}: проверьте границы и реплику сцены {step}")
    if scenes[0].get("view") != "cover" or scenes[-1].get("view") != "close":
        raise ValueError("Первая сцена cover, последняя close")
    return length, tuple(cuts)
