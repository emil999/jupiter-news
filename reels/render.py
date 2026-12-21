"""Рендер вертикального видео (1080×1920) для Reels из reels/scripts.json.

    python3 reels/render.py <id> <out.mp4> [--instagram]

Нужны Playwright (Chromium), FFmpeg, Supertonic 3 и каталог модели в SUPERTONIC_DIR.
Озвучка берётся из voiceover сценария, фоновая музыка генерируется локально.
"""
import argparse, asyncio, base64, html, json, os, subprocess, sys, tempfile
from pathlib import Path
from playwright.async_api import async_playwright
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from music import make_track
from timing import FPS, timing
from study import CUTS, study_html
from voiceover import MIX_FILTER, OUTRO_DURATION, render_voiceover

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
TOTAL = 30
CHANNEL = "@jupiteragency"
e = lambda s: html.escape(str(s))


def layout(scenes, cuts=CUTS):
    """Раскладывает сцены по времени: CTA и концовка фиксированы, остальное делится между сценами."""
    if any(s["type"] == "study" for s in scenes):
        if (len(scenes) != len(cuts) - 1
                or any(s["type"] != "study" for s in scenes)):
            raise ValueError("Проверьте число сцен study")
        return list(zip(scenes, cuts, cuts[1:])), cuts[-1]
    fixed = {"hook": 3.6, "bars": 5.6, "cta": 1.8}
    flex = [i for i, s in enumerate(scenes) if s["type"] in ("list", "visual")]
    if not flex:
        flex = [i for i, s in enumerate(scenes) if s["type"] in ("hook", "bars")][-1:]
    spare = TOTAL - OUTRO_DURATION - sum(fixed.get(s["type"], 0) for s in scenes)
    if not flex or spare < 0:
        raise ValueError("Сцены не помещаются в длительность ролика")
    out, t = [], 0.0
    for i, s in enumerate(scenes):
        d = fixed.get(s["type"], 0)
        if i in flex:
            d += spare / len(flex)
        out.append((s, t, t + d)); t += d
    return out, t


def visual_source(src):
    """Медиаданные из каталогов проекта, с проверкой реального пути после symlink."""
    relative = Path(src)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Недопустимый путь к иллюстрации: {src}")
    repo = Path(HERE).parent.resolve()
    path = (repo / relative).resolve()
    roots = (repo / "reels" / "assets", repo / "threads" / "img")
    if not any(path.is_relative_to(root) for root in roots):
        raise ValueError(f"Иллюстрация должна находиться в reels/assets или threads/img: {src}")
    mime_types = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                  ".webp": "image/webp", ".mp4": "video/mp4", ".webm": "video/webm"}
    mime = mime_types.get(path.suffix.lower())
    if not mime or not path.is_file():
        raise ValueError(f"Файл иллюстрации отсутствует или формат не поддерживается: {src}")
    # HTML кадра содержит медиаданные целиком, в том числе при просмотре без сети.
    if not 0 < path.stat().st_size <= 20 * 1024 * 1024:
        raise ValueError(f"Нужен непустой медиафайл размером до 20 МиБ: {src}")
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return mime, f"data:{mime};base64,{data}"


def scene_html(s, t0, t1):
    a = lambda d, extra="", cls="": f'class="a {cls}" data-in="{t0 + d:.2f}" data-out="{t1 - 0.35:.2f}" {extra}'
    ty = s["type"]
    if ty == "hook":
        lines = "".join(f'<div {a(-0.55 if i == 0 and t0 == 0 else 0.3 + 0.35 * i, "", "h")}>{e(l)}</div>' for i, l in enumerate(s["lines"]))
        n = len(s["lines"])
        return f'''<div class="sc"><div {a(0.1, "", "k")}>{e(s["kicker"])}</div><div style="height:40px"></div>{lines}
<div {a(0.3 + 0.35 * n, "", "h")}><em>{e(s["accent"])}</em></div>
<div {a(1.0 + 0.35 * n, 'style="margin-top:50px"', "sub")}>{e(s.get("sub", ""))}</div></div>'''
    if ty == "bars":
        return f'''<div class="sc"><div {a(0.1, "", "m")}>{e(s["title"])}<em>{e(s["accent"])}</em></div>
<div {a(0.3, "", "bars")}><div class="bar x"><b>{e(s["from"])} {e(s["unit"])}</b><i style="height:12%"></i><small>{e(s["label_from"])}</small></div>
<div class="bar y"><b class="cnt" data-from="{s["from"]}" data-to="{s["to"]}" data-unit="{e(s["unit"])}" data-t0="{t0 + 0.9:.2f}">{e(s["from"])} {e(s["unit"])}</b><i class="grow" data-t0="{t0 + 0.9:.2f}" style="height:12%"></i><small>{e(s["label_to"])}</small></div></div></div>'''
    if ty == "list":
        n = len(s["items"]); step = min(2.4, (t1 - t0 - 2.2) / n)
        items = "".join(f'<div {a(0.7 + i * step, "", "it")}><b>{i + 1:02d}</b><span>{e(x)}</span></div>' for i, x in enumerate(s["items"]))
        mb = 'style="margin-bottom:24px"'
        return f'<div class="sc" style="justify-content:flex-start;top:330px"><div {a(0.1, mb, "m")}>{e(s["title"])}<em>{e(s["accent"])}</em></div>{items}</div>'
    if ty == "visual":
        for field in ("src", "title", "alt"):
            if not isinstance(s.get(field), str) or not s[field].strip():
                raise ValueError(f"Для сцены visual требуется {field}")
        mime, uri = visual_source(s["src"])
        alt = e(s["alt"])
        if mime.startswith("video/"):
            media = f'<video muted playsinline preload="auto" data-start="{t0}" data-end="{t1}" aria-label="{alt}" src="{uri}"></video>'
        else:
            media = f'<img alt="{alt}" src="{uri}">'
        return f'''<div class="sc visual"><div {a(0.05, "", "m")}>{e(s["title"])}</div>
<div {a(0.15, "", "picture")}>{media}</div><div {a(0.25, "", "sub")}>{e(s.get("note", ""))}</div></div>'''
    if ty == "cta":
        text = s.get("text") or f"Больше разборов в Telegram {CHANNEL}"
        return f'<div class="sc"><div {a(0, "", "m")} style="font-size:76px">{e(text)}</div></div>'
    raise ValueError(ty)


def build_html(script):
    total, cuts = timing(script) if script["scenes"][0]["type"] == "study" else (TOTAL, CUTS)
    timed, t_end = layout(script["scenes"], cuts)
    logo = "data:image/png;base64," + base64.b64encode(open(os.path.join(ASSETS, "cover-logo.png"), "rb").read()).decode()
    body = "".join(study_html(s, i, t0, t1, len(timed)) if s["type"] == "study" else scene_html(s, t0, t1)
                   for i, (s, t0, t1) in enumerate(timed))
    body += f'''<div class="sc" style="align-items:flex-start"><div class="a" data-in="{t_end:.2f}" data-out="99">
<img class="logo" src="{logo}" alt=""><div class="m" style="margin-top:24px;font-size:84px">Jupiter Agency</div></div></div>'''
    css = (Path(HERE) / "style.css").read_text(encoding="utf-8")
    if script["scenes"][0]["type"] == "study":
        css += (Path(HERE) / "study.css").read_text(encoding="utf-8")
    for filename in ("onest-medium.ttf", "onest-bold.ttf"):
        font = base64.b64encode((Path(ASSETS) / filename).read_bytes()).decode("ascii")
        css = css.replace(f"ASSETS/{filename}", f"data:font/ttf;base64,{font}")
    css += """.visual .m{font-size:66px}.visual .picture{margin:28px 0}
.visual .picture img,.visual .picture video{display:block;width:100%;height:720px;object-fit:contain}
.visual .sub{font-size:42px}"""
    js = open(os.path.join(HERE, "anim.js"), encoding="utf-8").read().replace("TOTAL", str(total))
    js += """
    window.renderFrame = async function(t) {
      render(t);
      for (const v of document.querySelectorAll('video[data-start]')) {
        if (t < Number(v.dataset.start) || t >= Number(v.dataset.end)) continue;
        const target = Math.min(t - Number(v.dataset.start), Math.max(0, v.duration - 1/30));
        if (Math.abs(v.currentTime - target) < 0.0001 && !v.seeking) continue;
        await new Promise((resolve, reject) => {
          const timer = setTimeout(() => reject(new Error('Таймаут декодирования видеокадра')), 10000);
          v.addEventListener('seeked', () => {clearTimeout(timer); resolve();}, {once:true});
          v.currentTime = target;
        });
      }
    };
    """
    return f'<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head><body><div id="glow"></div><div id="prog"><i></i></div>{body}<script>{js}</script></body></html>'


async def frames(page_html, d, total=TOTAL):
    async with async_playwright() as p:
        b = await p.chromium.launch(); pg = await b.new_page(viewport={"width": 1080, "height": 1920})
        await pg.set_content(page_html)
        await pg.evaluate("async () => {await document.fonts.load('700 50px Onest'); await document.fonts.load('500 50px Onest'); await document.fonts.ready; sizeStudies(); await Promise.all(Array.from(document.images, i => i.decode()));}")
        await pg.wait_for_function("() => Array.from(document.querySelectorAll('video')).every(v => v.error || v.readyState >= 2)", timeout=30000)
        if await pg.evaluate("() => Array.from(document.querySelectorAll('video')).some(v => v.error || !Number.isFinite(v.duration) || v.duration <= 0)"):
            raise ValueError("Не удалось декодировать видеозапись для сцены visual")
        for n in range(int(FPS * total)):
            await pg.evaluate("t => renderFrame(t)", n / FPS)
            await pg.screenshot(path=os.path.join(d, f"{n:04d}.jpg"), type="jpeg", quality=90)
        await b.close()


def render(script_id, out, instagram=False):
    script = next(s for s in json.load(open(os.path.join(HERE, "scripts.json"), encoding="utf-8")) if s["id"] == script_id)
    total = timing(script)[0] if script["scenes"][0]["type"] == "study" else TOTAL
    destination = Path(out)
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory(dir=destination.parent) as stage:
        voice, subtitles = render_voiceover(script, total, d)
        if "studio" in script:
            from prepare import checked_captions
            from studio import render_edition
            subtitles.replace(voice.with_suffix(".srt"))
            _, timings = checked_captions(script, voice)
            render_edition(script, voice, timings, destination)
            return
        asyncio.run(frames(build_html(script), d, total))
        wav = os.path.join(d, "music.wav")
        make_track(script_id, wav, total)
        subtitle_input = [] if instagram else ["-i", str(subtitles)]
        subtitle_output = [] if instagram else [
            "-map", "3:s:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=rus", "-disposition:s:0", "0"
        ]
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(d, "%04d.jpg"),
                        "-i", wav, "-i", str(voice), *subtitle_input, "-filter_complex", MIX_FILTER,
                        "-map", "0:v:0", "-map", "[a]", *subtitle_output, "-t", str(total),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
                        "-c:a", "aac", "-b:a", "128k" if instagram else "160k", "-ar", "44100", "-ac", "2",
                        "-metadata:s:a:0", "language=rus", *(["-use_editlist", "0"] if instagram else []),
                        "-movflags", "+faststart", str(Path(stage) / destination.name)], check=True)
        os.replace(Path(stage) / destination.name, destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Собрать вертикальный Reels с озвучкой.")
    parser.add_argument("id", help="Идентификатор сценария из reels/scripts.json")
    parser.add_argument("out", help="Путь к выходному MP4")
    parser.add_argument("--instagram", action="store_true", help="Контейнер для Instagram: H.264 + AAC 128k без дополнительных дорожек")
    args = parser.parse_args()
    render(args.id, args.out, instagram=args.instagram)
