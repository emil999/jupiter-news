"""Original Jupiter Agency diagrams. Local fonts, no remote images or user data."""
import io
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parents[1] / "reels" / "assets"
INK, WHITE, PEACH, DIM = "#121216", "#FFF8F3", "#FF9F64", "#D1C9C4"


def font(size, bold=True):
    return ImageFont.truetype(str(FONTS / ("onest-bold.ttf" if bold else "onest-medium.ttf")), size)


def block(draw, text, box, size, color, *, bold=True, center=False):
    x, y, w, h = box
    for px in range(size, 23, -2):
        f = font(px, bold)
        lines = []
        for word in text.split():
            if lines and draw.textlength(lines[-1] + " " + word, font=f) <= w:
                lines[-1] += " " + word
            else:
                lines.append(word)
        step = round(px * 1.18)
        if lines and all(draw.textlength(line, font=f) <= w for line in lines) and step * len(lines) <= h:
            if center:
                y += (h - step * len(lines)) // 2
            for line in lines:
                draw.text((x, y + px), line, font=f, fill=color, anchor="ls")
                y += step
            return
    raise ValueError("Text does not fit on the card")


def card(label, title, note, rows=(), *, portrait=False):
    height = 1350 if portrait else 1080
    im = Image.new("RGB", (1080, height), INK)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((62, 65, 75, 102), 6, PEACH)
    d.text((93, 82), "Jupiter Agency", font=font(36), fill=WHITE, anchor="lm")
    d.text((1015, 82), label, font=font(29, False), fill=PEACH, anchor="rm")
    d.line((62, 141, 1018, 141), fill="#494244", width=2)
    if rows:
        block(d, title, (62, 172, 956, 253), 74, WHITE, center=True)
        for i, row in enumerate(rows):
            top = 470 + i * 172
            caption, value, *amount = row
            d.rounded_rectangle((62, top, 1018, top+146), 23, fill="#2A2526")
            block(d, caption, (96, top+8, 502, 112), 40, WHITE, bold=False, center=True)
            block(d, value, (649, top+8, 338, 112), 54, PEACH, center=True)
            if amount:
                maximum = max(r[2] for r in rows)
                d.rounded_rectangle((97, top+118, 979, top+127), 4, "#4C3D35")
                if amount[0] > 0:
                    d.rounded_rectangle((97, top+118, 97 + int(882 * amount[0] / maximum), top+127), 4, PEACH)
    else:
        block(d, title, (62, 192, 956, height-686), 89, WHITE, center=True)
    y = (height-211 if not portrait else 890) if rows else height-440
    d.rounded_rectangle((62, y-18, 200, y-10), 4, PEACH)
    block(d, note, (62, y+5, 956, height-y-70), 43 if rows else 51, DIM, bold=False, center=True)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=91, optimize=True, subsampling=0)
    return buf.getvalue()


def social_card(post):
    data = post.get("vk") or {}
    rows = ()
    if data.get("before") and data.get("after"):
        rows = (("Было", data["before"]), ("Стало", data["after"]))
    note = post.get("takeaway") or data.get("action") or post["text"].split("\n")[0]
    label = "Закупки в Китае" if "-china-" in post["id"] else "Маркетплейсы"
    return card(label, post["title"], note, rows, portrait=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Собрать учебную схему по JSON")
    parser.add_argument("spec", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_bytes(card(**json.loads(args.spec.read_text(encoding="utf-8"))))
