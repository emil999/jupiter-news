"""Vertical studio edition. Each product atlas contains 17 original Blender views."""
import bisect
import math
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from check_export import check_export
from music import make_track
from timing import FPS, timing
from voiceover import MIX_FILTER

ASSETS = Path(__file__).parent / "assets"
INK = "#10121e"
WHITE = "#fffaf0"
GREY = "#c8c5dc"
GOLD = "#ffb562"
ORANGE = "#ff9148"
VIOLET = "#b7aaff"
MINT = "#63f7bf"
CORAL = "#ff8976"
SERIES = {
    "china": ("ЗАКУПКИ В КИТАЕ", GOLD, (47, 28, 89)),
    "calculation": ("ЭКОНОМИКА ТОВАРА", VIOLET, (74, 30, 25)),
    "card": ("РАЗБОР КАРТОЧКИ", MINT, (5, 58, 57)),
}
CX = 508  # Leave room for the interaction rail.
WIDTH, HEIGHT = 1080, 1920
CELL = (768, 664)


@lru_cache(maxsize=256)
def font(size, weight):
    return ImageFont.truetype(str(ASSETS / f"onest-{weight}.ttf"), size)


@lru_cache(maxsize=2048)
def typeset(s, size, width, weight):
    f = font(size, weight)
    if f.getlength(s) > width:
        f = font(int(size * width / f.getlength(s)), weight)
    if f.size < 30 and size >= 35:
        raise ValueError(f"Сократите строку «{s}»")
    return f


def label(d, x, y, s, size, color=WHITE, align="m", width=866, weight="bold"):
    f = typeset(str(s), size, width, weight)
    top, bottom = f.getbbox("Н")[1::2]
    d.text((round(x), round(y - (top + bottom) / 2)), str(s), font=f,
           fill=color, anchor=align+"a", stroke_width=int(f.size >= 74))


@lru_cache(maxsize=256)
def subtitle(s):
    # Keep prices, quantities and their units on the same line.
    s = re.sub(r"(?<=\d) (?=\d{3}\b|₽|%|см\b|м³)", "\u00a0", s)
    words = s.split(" ")
    for sz in (54, 51, 48, 46, 44, 42):
        f = font(sz, "medium")
        lines = [""]
        for word in words:
            line = (lines[-1]+" "+word).strip()
            if f.getlength(line) > 864:
                lines.append(word)
            else:
                lines[-1] = line
        if len(lines) <= 3 and "" not in lines and all(f.getlength(x) <= 864 for x in lines):
            # Balance the bottom line of a two-line sentence.
            if len(lines) == 2:
                alternatives = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1,len(words))]
                lines = min(alternatives, key=lambda a: max(f.getlength(t) for t in a))
            return lines, sz
    raise ValueError(f"Слишком длинные субтитры «{s}»")


def ease(x):
    return 1 - (1 - min(1., max(0., x))) ** 3


@lru_cache(maxsize=3)
def backdrop(series):
    y, x = np.ogrid[0:HEIGHT, 0:WIDTH]
    arr = np.zeros((HEIGHT, WIDTH, 3), np.float32) + [12, 12, 19]
    for cx, cy, w, h, color in [(635, 1020, 540, 562, SERIES[series][2]),
                                  (192, 780, 472, 534, (26, 19, 51)),
                                  (99, 69, 574, 431, (18, 12, 24))]:
        arr += np.exp(-((x-cx)/w)**2-((y-cy)/h)**2)[:, :, None]*np.float32(color)
    arr += np.random.default_rng(108).normal(0, .8, (HEIGHT, WIDTH, 1))
    im = Image.fromarray(arr.clip(0, 255).astype("uint8"))
    d = ImageDraw.Draw(im, "RGBA")
    for x in range(24, WIDTH, 81):
        d.line((x, 0, x, HEIGHT), (210, 201, 255, 7))
    for y in range(46, HEIGHT, 81):
        d.line((0, y, WIDTH, y), (210, 201, 255, 7))
        for x in range(24, WIDTH, 81):
            d.ellipse((x-1, y-1, x+1, y+1), (234, 235, 255, 30))
    return im


def ellipse(cx, cy, rx, ry, angle):
    u, v = rx*math.cos(angle), ry*math.sin(angle)
    return round(cx + u*.946 + v*.324), round(cy - u*.324 + v*.946)


def rings(d, cx, cy, rx, ry, t):
    for k, alpha in ((1., 59), (.93, 30)):
        points = [ellipse(cx, cy, rx*k, ry*k, i*math.tau/140) for i in range(141)]
        d.line(points, fill=(197, 169, 255, alpha), width=2)
    x, y = ellipse(cx, cy, rx, ry, t*.55+1.96)
    for i in range(4, 0, -1):
        d.ellipse((x-i*4, y-i*4, x+i*4, y+i*4), (255, 186, 128, round(255/i**2)))


def header(d, series, y=176, cover=False):
    heading, accent, _ = SERIES[series]
    x = 98
    d.ellipse((x-19, y-19, x+19, y+19), ORANGE)
    pts = [ellipse(x, y, 34, 9, math.pi*(-.18 + 1.38*i/59)) for i in range(60)]
    for color, w in ((INK, 10), (WHITE, 4)):
        d.line(pts, fill=color, width=w, joint="curve")
    label(d, 147, y, "JUPITER", 47 if cover else 41, WHITE, "l")
    label(d, 1002 if cover else 940, y, heading, 35 if cover else 28,
          accent if cover else GREY, "r", 540, "bold" if cover else "medium")


@lru_cache(maxsize=3)
def atlas(key):
    if not re.fullmatch("[a-z]+", key):
        raise ValueError("Недопустимый ключ 3D-модели")
    with Image.open(ASSETS / "orbit" / (key+".webp")) as src:
        if src.size != (5*CELL[0], 4*CELL[1]):
            raise ValueError(f"Повреждён файл модели {key}")
        return src.convert("RGBA")


@lru_cache(maxsize=100)
def product(key, i, width):
    w, h = CELL
    x, y = (i%5)*w, (i//5)*h
    im = atlas(key).crop((x, y, x+w, y+h))
    return im.resize((width, round(h*width/w)), Image.Resampling.BICUBIC)


def model(im, key, cx, cy, width, turn=8):
    pic = product(key, turn, width)
    im.paste(pic, (round(cx-pic.width/2), round(cy-pic.height/2)), pic)


def cover(script):
    series = script["series"]
    accent = SERIES[series][1]
    sc = script["scenes"][0]
    im = backdrop(series).copy()
    d = ImageDraw.Draw(im, "RGBA")
    header(d, series, 342, True)
    d.line((67,407,1009,407), fill=(223,226,255,86), width=2)
    d.line((67,407,204,407), fill=accent, width=6)
    label(d, 63, 521, sc["title"], 119, WHITE, "l", 942)
    label(d, 63, 656, sc["accent"], 130, accent, "l", 955)
    rings(d, 540, 1111, 657, 257, 2.1)
    model(im, script["studio"]["product"], 540, 1112, 884)
    d.line((67,1493,1009,1493), fill=(223,226,255,63), width=2)
    label(d, 69, 1568, script["studio"]["deck"], 53, WHITE, "l", 907, "medium")
    return im


def ruler(d, x, y, span, color):
    x0 = x - span//2
    for j in range(21):
        pos = x0+round(j*span/20)
        d.line((pos, y, pos, y+(24 if j%5 == 0 else 10)), fill=color, width=3)
    d.line((x0, y, x0+span, y), fill=color, width=4)


def two_options(im, d, scene, key, turn, sec):
    d.line((507,574,507,1193), (188,183,236,64), 2)
    details = scene.get("columns")
    for j, (cx, color) in enumerate(((272, VIOLET), (738, MINT))):
        offset = round(32*(1-ease((sec-.11*j)/.39)))
        if details:
            head, val1, val2, total = details[j]
            label(d, cx, 620, head, 49, color, width=407)
            label(d, cx, 804+offset, val1, 56, width=407)
            label(d, cx, 914+offset, val2, 52, GREY, width=407)
            d.line((cx-184,1019,cx+184,1019), color, 3)
            label(d, cx, 1128+offset, total, 76, CORAL if total.startswith("−") else color, width=410)
        else:
            label(d, cx, 623, scene["right" if j else "left"], 51, color, width=407)
            prod = key if j else scene.get("before_product", key)
            model(im, prod, cx, 879+offset, 417, turn)
            measure = scene.get("ruler")
            if measure=="both" or (j and measure=="after"):
                ruler(d, cx, 1050 if not j else 836, 295 if not j else 246, color)
            if j and measure=="height":
                d.line((cx+158,735,cx+158,1026),color,4)
                for yy in (735,1026):
                    d.line((cx+134,yy,cx+179,yy),color,4)
            label(d, cx, 1143, scene["after" if j else "before"], 63, color, width=410)


def chart(d, s, sec):
    # The number is the full cost. Bar heights use a common zero baseline.
    maximum = max(v for _, v in s["rows"])
    if len(s["rows"]) != 2 or maximum <= 0 or any(v < 0 for _,v in s["rows"]):
        raise ValueError("Для диаграммы нужны две неотрицательные суммы")
    for y in range(695,1051,70):
        d.line((88,y,928,y), (180,180,212,66), 1)
    for j, (key,val) in enumerate(s["rows"]):
        cx = (274,735)[j]
        color, face = ((VIOLET,"#7052d0"),(MINT,"#15946c"))[j]
        label(d, cx, 614, key, 51, color, width=408)
        top = 1045-round(302*val/maximum*ease((sec-.16*j)/.85))
        if top<1044:
            d.polygon([(cx-149,top),(cx,top+42),(cx,1087),(cx-149,1045)],fill=face)
            d.polygon([(cx,top+42),(cx+149,top),(cx+149,1045),(cx,1087)],
                      fill=("#44358c","#0b665a")[j])
            d.polygon([(cx-149,top),(cx,top-42),(cx+149,top),(cx,top+42)],fill=color)
            for y in range(1036,top+4,-28):
                d.line([(cx-149,y),(cx,y+42),(cx+149,y)],(255,255,255,112),width=2)
        label(d, cx, 1152, f"{val:,} ₽".replace(",", " "), 73, color, width=408)
    label(d, CX, 1252, s["label"], 54, GOLD)


def draw_scene(im, d, script, s, t, sec, span, accent):
    view = s["view"]
    key = s.get("product", script["studio"]["product"])
    turn = round(8 - 8*math.cos(math.pi*min(sec/span, 1)))
    if s["step"]%2 == 0:
        turn = 16-turn
    drift = round(9*math.sin(3*t))
    rise = round(34*(1-ease(sec/.35)))
    label(d, 67, 349+rise, s["title"], 96, WHITE, "l", 870)
    label(d, 67, 469+rise, s["accent"], 103, accent, "l", 870)
    if view == "cover":
        rings(d, CX, 928, 577, 252, t)
        model(im, key, CX, 930+rise+drift, 905, turn)
    elif view == "close" and "price" not in s:
        # Keep the product and Jupiter masthead. The conclusion and the spoken
        # subtitle have separate areas, clear of the right-hand controls.
        rings(d, CX, 819, 465, 190, t)
        model(im, key, CX, 818+rise+drift, 635, turn)
        d.rounded_rectangle((76, 1150, 940, 1272), 25, fill=(220, 220, 255, 22))
        d.rounded_rectangle((83, 1174, 91, 1248), 4, fill=accent)
        label(d, CX, 1211, s["foot"], 52, accent, width=795)
    elif view == "close":
        # Legacy archive only.
        word = s["price"]
        if not re.fullmatch("«[А-ЯЁ]{3,24}»", word):
            raise ValueError(f"Проверьте слово для заказа {word}")
        rings(d, CX, 802, 477, 190, t)
        model(im, key, CX, 799+rise+drift, 617, turn)
        label(d, CX, 1136, s["foot"], 47, accent)
        label(d, CX, 1255, s["label"], 55, WHITE, width=837, weight="medium")
        half = round(319+48*ease(sec/.45)+7*math.sin(3*t))
        y = 1422+rise
        d.rounded_rectangle((CX-half,y-98,CX+half,y+98),42,GOLD)
        d.polygon([(CX-half+56,y+68),(CX-half+49,y+129),(CX-half+149,y+73)], GOLD)
        label(d, CX, y, word, 112, INK, width=2*half-62)
    elif "columns" in s or view == "pair":
        two_options(im, d, s, key, turn, sec)
    elif view == "detail":
        rings(d, CX, 837, 488, 198, t)
        model(im, key, CX, 827+rise+drift, 660, turn)
        if s.get("ruler") == "bottom":
            ruler(d, CX, 1082, 464, MINT)
        label(d, CX, 1159, s["label"], 47, GREY)
        label(d, CX, 1253, s["price"], 85, accent)
    elif view == "result":
        rings(d, CX, 750, 422, 124, t)
        model(im, key, CX, 742+drift, 455, turn)
        label(d, CX, 1009, s["formula"], 71)
        label(d, CX, 1133+round(39*(1-ease((sec-.19)/.51))), s["price"], 102, MINT)
        label(d, CX, 1252, s["label"], 48, GREY)
    elif view == "chart":
        chart(d, s, sec)
    elif view in ("bill","steps"):
        rows = s["rows"] if view == "bill" else s["items"]
        if s.get("badge"):
            label(d, 936, 650, s["badge"], 48, accent, "r", 256)
        else:
            model(im, key, 805, 662, 261, turn)
        label(d, 80, 650, s["tag"], 39, GREY, "l", 560)
        for j, row in enumerate(rows):
            y = 806 + j*(110 if len(rows)>2 and view=="bill" else 140)
            x = round(35*(1-ease((sec-.14*j)/.39)))
            if view=="steps":
                d.ellipse((87, y-35,157,y+35), accent)
                label(d,122,y,str(j+1),42,INK)
                label(d,195+x,y,row,52,WHITE,"l",710)
            else:
                label(d,80+x,y,row[0],51,WHITE,"l",458,"medium")
                label(d,937,y,row[1],59,WHITE,"r",332)
            d.line((82,y+63,937,y+63), (185,185,225,96), width=2)
        if view=="bill":
            label(d,80,1204,s["label"],52,GREY,"l",370)
            label(d,937,1204,s["price"],78,CORAL if s["price"].startswith("−") else MINT,"r",466)
    else:
        raise ValueError(view)
    if "columns" in s or view in ("steps","bill","pair"):
        label(d,CX,1280,s["foot"],43,GREY)


def frame(script, t):
    cuts = script["cuts"]
    idx = min(len(cuts)-2, bisect.bisect_right(cuts,t)-1)
    s = script["scenes"][idx]
    series = script["series"]
    accent = SERIES[series][1]
    im = backdrop(series).copy()
    d = ImageDraw.Draw(im,"RGBA")
    draw_scene(im, d, script, s, t, t-cuts[idx], cuts[idx+1]-cuts[idx], accent)
    if s["view"] != "close" or "price" not in s:
        lines, size = subtitle(script["voiceover"][idx]["caption"].replace("\u0301",""))
        for j, line in enumerate(lines):
            label(d, CX, 1445+round((j-(len(lines)-1)/2)*67), line, size, WHITE, weight="medium")
    header(d, series)
    d.rounded_rectangle((70,230,940,235),3,fill="#494560")
    end = 70+max(6,round(870*t/script["duration"]))
    d.rounded_rectangle((70,230,end,235),3,fill=ORANGE)
    d.ellipse((end-5,227,end+5,237),fill=GOLD)
    d.line((72,1590,940,1590),fill=(255,255,255,49),width=2)
    foot = "ГРАФИК ОТПРАВКИ OZON" if s.get("official_schedule") else "УСЛОВНЫЙ ПРИМЕР"
    label(d,72,1636,foot,27,GREY,"l",565,"medium")
    label(d,940,1636,"ОЗВУЧКА ИИ",27,GREY,"r",300,"medium")
    return im


def validate(script):
    timing(script)
    if any(s.get("official_schedule") for s in script["scenes"]) and not script.get("source"):
        raise ValueError("Для официальных дат нужен источник")


def render_edition(script, wav, timings, dest, inspect=False, *, master=None):
    """Build the JPEG and H.264 together. A revised edition may retain its approved audio."""
    validate(script)
    total = script["duration"]
    targets = {round((a+b)*FPS/2) for a,b in timings}
    if inspect:
        dest.mkdir(exist_ok=True,parents=True)
        cover(script).save(dest/"cover.jpg",quality=94,subsampling=0)
        for n in sorted(targets):
            frame(script,n/FPS).save(dest/f"{n:04}.jpg",quality=94,subsampling=0)
        return
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        tmp = Path(tmp)
        stage = tmp/dest.name
        cover(script).save(stage.with_suffix(".jpg"),quality=94,subsampling=0)
        if master is None:
            music = tmp/"music.wav"
            make_track(script["id"],str(music),total)
            audio = ["-i", str(music), "-i", str(wav), "-filter_complex", MIX_FILTER,
                     "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "128k",
                     "-ar","44100","-ac","2","-t",str(total)]
        else:
            audio = ["-i", str(master), "-map", "0:v", "-map","1:a:0","-c:a","copy"]
        cmd = ["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s:v","1080x1920",
               "-r",str(FPS),"-i","pipe:0",*audio,"-map_metadata","-1","-c:v","libx264",
               "-preset","veryfast","-threads","3","-crf","20","-vf",
               "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
               "-color_primaries","bt709","-color_trc","bt709","-colorspace","bt709",
               "-metadata:s:a:0","language=rus","-movflags","+faststart",str(stage)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as encoder:
            for n in range(total*FPS):
                image = frame(script,n/FPS)
                if n in targets:
                    image.save(tmp/f"{n:04}.jpg",quality=96,subsampling=0)
                encoder.stdin.write(image.tobytes())
        if encoder.returncode:
            raise subprocess.CalledProcessError(encoder.returncode,cmd)
        check_export(stage, wav, timings, tmp, FPS, studio=True)
        os.replace(stage.with_suffix(".jpg"),dest.with_suffix(".jpg"))
        os.replace(stage,dest)
