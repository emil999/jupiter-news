"""Пакетная сборка из уже прослушанных WAV. Не обращается к Instagram или синтезатору."""
import argparse
import asyncio
import base64
import html
import json
import bisect
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from playwright.async_api import async_playwright
from check_export import check_export
from render import FPS, build_html, make_track
from timing import timing
from voiceover import MIX_FILTER, RATE, validate_voiceover

ROOT = Path(__file__).resolve().parent


def seconds(text):
    h, m, s = text.replace(",", ".").split(":")
    return int(h)*3600 + int(m)*60 + float(s)


def checked_captions(script, wav):
    total, cuts = timing(script)
    validate_voiceover(script, total)
    with wave.open(str(wav), "rb") as src:
        if (src.getnchannels(), src.getsampwidth(), src.getframerate(), src.getnframes()) != (1, 2, RATE, RATE*total):
            raise ValueError("Проверьте длительность WAV mono PCM 16 bit 44,1 кГц")
        signal = np.frombuffer(src.readframes(src.getnframes()), dtype="<i2")
    blocks = wav.with_suffix(".srt").read_text(encoding="utf-8").strip().split("\n\n")
    lines, timings = [], []
    for n, (block, cue, a, b) in enumerate(zip(blocks, script["voiceover"], cuts[:-1], cuts[1:], strict=True)):
        number, interval, caption = block.splitlines()
        start, stop = map(seconds, interval.split(" --> "))
        expected = " ".join(cue.get("caption", cue["text"]).replace("\u0301", "").split())
        if (number != str(n + 1) or not a <= start < stop <= b or abs(start-cue["at"]) > .001
                or (timings and start - timings[-1][1] < .269)
                or caption != expected or not signal[round(start*RATE):round(stop*RATE)].any()):
            raise ValueError(f"{script['id']}, реплика {n+1}: проверьте SRT, WAV и сценарий")
        caption = re.sub(r"(?<=\d) (?=\d{3}\b|₽|%|см\b)", "\u00a0", caption)
        timings.append((start, stop))
        lines.append(f'<div class="subtitle" data-on="{start}" data-off="{min(stop+.24,b)}">{html.escape(caption)}</div>')
    return lines, timings


def page_html(script, wav):
    lines, timings = checked_captions(script, wav)
    captions = iter(lines)
    if script["series"] not in {"calculation", "china", "card"}:
        raise ValueError("Неизвестный дизайн")
    page = build_html(script)
    if page.count("</section>") != len(timings):
        raise ValueError("Число сцен и субтитров не совпадает")
    page = re.sub("</section>", lambda _: next(captions)+"</section>", page)
    css = (ROOT / "editions.css").read_text(encoding="utf-8")
    js = (ROOT / "frame_check.js").read_text(encoding="utf-8")
    js += """
    const baseFrame = window.renderFrame;
    window.renderFrame = async t => {
      await baseFrame(t);
      for(const node of document.querySelectorAll('.subtitle'))
        node.style.visibility = t >= +node.dataset.on && t < +node.dataset.off ? 'visible' : 'hidden';
    };"""
    return (page.replace("</style>", css+"</style>").replace("<body>", f'<body class="{script["series"]}">')
            .replace("</script>", js+"</script>")), timings


async def capture(browser, page, folder, inspect, timings, total, cuts):
    pg = await browser.new_page(viewport={"width": 1080, "height": 1920}, offline=True)
    try:
        await pg.set_content(page)
        errors = await pg.evaluate("checkFrames()")
        session = await pg.context.new_cdp_session(pg)
        indices = [round((a+b)*FPS/2) for a,b in timings] if inspect else range(int(FPS*total))
        if not errors or inspect:
            for n in indices:
                t = n/FPS
                # Once the illustration, underline and traces settle, only
                # subtitle visibility and the exit fade can change the pixels.
                i = bisect.bisect_right(cuts, t)-1
                if not inspect and 0 <= i < len(timings) and cuts[i]+2.1 <= t < cuts[i+1]-.14:
                    on, off = timings[i]
                    if not any(t-1/FPS <= event <= t for event in (on, off+.24)):
                        os.link(folder / f"{n-1:04d}.jpg", folder / f"{n:04d}.jpg")
                        continue
                await pg.evaluate("t=>renderFrame(t)", t)
                shot = await session.send("Page.captureScreenshot", {"format": "jpeg", "quality": 91,
                                                                     "optimizeForSpeed": True})
                (folder / f"{n:04d}.jpg").write_bytes(base64.b64decode(shot["data"]))
        return errors
    finally:
        await pg.close()


def mux(directory, name, wav, dest, timings, total):
    music = directory / "music.wav"
    make_track(name, str(music), total)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        out = Path(stage) / dest.name
        subprocess.run(["ffmpeg", "-v", "error", "-framerate", str(FPS), "-i", str(directory / "%04d.jpg"),
                        "-i", str(music), "-i", str(wav), "-filter_complex", MIX_FILTER, "-map", "0:v:0",
                        "-map", "[a]", "-t", str(total), "-c:v", "libx264", "-threads", "3", "-pix_fmt", "yuv420p",
                        "-crf", "20", "-preset", "veryfast", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                        "-ac", "2", "-metadata:s:a:0", "language=rus", "-use_editlist", "0", "-movflags",
                        "+faststart", str(out)], check=True)
        check_export(out, wav, timings, directory, FPS)
        os.replace(out, dest)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("voice", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("ids", nargs="+")
    parser.add_argument("--inspect", action="store_true", help="только контрольные кадры")
    parser.add_argument("--scripts", type=Path, default=ROOT / "scripts.json", help="локальная подборка сценариев")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    scripts = {s["id"]: s for s in json.loads(args.scripts.read_text(encoding="utf-8"))}
    legacy = []
    for key in args.ids:
        if not re.fullmatch("[a-z0-9-]+", key):
            raise ValueError(key)
        script = scripts[key]
        if "studio" not in script:
            legacy.append(key)
            continue
        from studio import render_edition
        wav = args.voice / (key+".wav")
        _, timings = checked_captions(script, wav)
        dest = args.output / (key if args.inspect else key+".mp4")
        render_edition(script, wav, timings, dest, args.inspect)
        print(key, "OK", flush=True)
    if not legacy:
        return
    failures = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
        for key in legacy:
            wav = args.voice / (key+".wav")
            total, cuts = timing(scripts[key])
            page, timings = page_html(scripts[key], wav)
            with tempfile.TemporaryDirectory() as tmp:
                folder = args.output / key if args.inspect else Path(tmp)
                folder.mkdir(exist_ok=True)
                errors = await capture(browser, page, folder, args.inspect, timings, total, cuts)
                if errors:
                    failures.append((key, errors))
                    print(key, errors, flush=True)
                    continue
                if not args.inspect:
                    mux(folder, key, wav, args.output / (key+".mp4"), timings, total)
                print(key, "OK", flush=True)
        await browser.close()
    if failures:
        raise SystemExit("Исправьте кадры до экспорта")


if __name__ == "__main__":
    asyncio.run(main())
