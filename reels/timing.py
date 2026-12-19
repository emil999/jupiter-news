"""One timing contract for the editor, voice checks, export and publisher."""
from math import isfinite

FPS = 30
OUTRO = 0.9
LEGACY_CUTS = (0, 4.2, 9.2, 14.5, 20, 25, 29.1)
DURATIONS = (30, 55)


def timing(script):
    """Old study entries keep their exact cuts. New cuts follow the recorded voice."""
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
