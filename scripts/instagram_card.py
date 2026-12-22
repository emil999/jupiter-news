"""Copy shared by the Instagram slide and its caption. No cross-channel comparisons."""
import io
import re
from dataclasses import dataclass

LABELS = {"news": "Новость", "tip": "Практика", "example": "Условный пример"}
LIMITS = {"title": 78, "fact": 210, "action": 135}
UNSUITABLE = re.compile(r"https?://|t\.me/|<[^>]+>|#\w|\bбот(?:а|е|у|ом)?\b", re.I)

EXAMPLE = re.compile(r"\b(?:допустим|предположим|(?:учебный|условный|расчётный) пример|"
                     r"для примера|в примере|пример расчёта)\b", re.I)


@dataclass(frozen=True)
class Slide:
    title: str
    fact: str
    action: str = ""
    kind: str = "news"


# Current digests must use only the editorial version, even on a delayed release.
EDITORIAL_FROM = "2026-12-22"
PROMOTION = re.compile(
    r"комментари|@[^\s]+|директ|кодов\w* слов|личн\w* сообщен|"
    r"закажите (?:у нас|в |аудит|подбор|разбор|услуг)|остав\w* заявку|заказать (?:у нас|в |аудит|подбор|разбор|услуг)|"
    r"напишите (?:нам|в лич|в директ|«)|обратитесь (?:к нам|в Jupiter)|"
    r"наш[аиу]\w* услуг|ссылк[аеу] в профиле|подписывайтесь|"
    r"подбер[её]м|рассчитаем|проверим|составим|поможем|пришл[её]м|организуем|сверим", re.I)


def editorial_only(post):
    dated_id = re.match(r"^(\d{4}-\d\d-\d\d)-", str(post.get("id") or ""))
    return (bool(post.get("_editorial")) or str(post.get("created_at") or "")[:10] >= EDITORIAL_FROM
            or bool(dated_id and dated_id.group(1) >= EDITORIAL_FROM))


def editorial_source(post):
    source = " ".join((post.get("source") or "Источник не указан").split())
    if UNSUITABLE.search(source) or PROMOTION.search(source):
        raise ValueError("Проверьте название источника для Instagram")
    return source


def numbers(s):
    # Keep percentages distinct from monetary amounts. Ignore thousands separators.
    pattern = r"\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?(?:\s*%)?"
    return {re.sub(r"\s+", "", n).replace(",", ".") for n in re.findall(pattern, s)}


def draft(post):
    """Only a complete, channel-specific unit is eligible to replace a hosted cover."""
    raw = post.get("instagram")
    if not isinstance(raw, dict):
        return None
    kind = raw.get("kind")
    if not isinstance(kind, str) or kind not in LABELS:
        return None
    fields = {}
    for key, limit in LIMITS.items():
        value = raw.get(key)
        if not isinstance(value, str) or UNSUITABLE.search(value):
            return None
        value = " ".join(value.split())
        if not 0 < len(value) <= limit:
            return None
        fields[key] = value
    claim = fields["title"] + " " + fields["fact"]
    # A numerical illustration in the article is not a reported market figure.
    base = post.get("text", "").splitlines()
    if kind != "example":
        if EXAMPLE.search(claim + " " + fields["action"]):
            return None
        base = [p for p in base if not EXAMPLE.search(p)]
    if not numbers(claim) <= numbers("\n".join([post.get("title", ""), *base])):
        return None
    if not numbers(fields["action"]) <= numbers(claim):
        return None
    if editorial_only(post):
        if set(raw) != {"kind", "title", "fact", "action"}:
            return None
        if any(PROMOTION.search(s) or re.search(r"jupiter|юпитер", s, re.I) for s in fields.values()):
            return None
        try:
            editorial_source(post)
        except ValueError:
            return None
    return Slide(**fields, kind=kind)


def paragraphs(post):
    # Retain entire paragraphs. Do not detach a result from its premises or combine
    # a later example with the first sentence of the article.
    for paragraph in post["text"].splitlines():
        p = " ".join(paragraph.split())
        if p and not UNSUITABLE.search(p):
            yield p


def copy_for(post):
    ready = draft(post)
    if ready:
        return ready
    if editorial_only(post):
        raise ValueError("Для дайджеста нужен проверенный редакционный слайд")
    title = post.get("title") or post["text"].splitlines()[0]
    title = " ".join(title.split())
    parts = list(paragraphs(post))
    # For older items prefer the paragraph containing the actual announcement or
    # the figures in the headline. Never use VK rows or an isolated takeaway.
    possible = [p for p in parts if len(p) <= 420 and p.rstrip(".!?") != title.rstrip(".!?")]
    quoted = [s.casefold() for s in re.findall("«([^»]+)»", title)]
    figures = numbers(title)
    words = set(re.findall(r"\w{4,}", title.casefold()))

    def relevance(p):
        return (sum(q in p.casefold() for q in quoted), len(figures & numbers(p)),
                len(words.intersection(re.findall(r"\w{4,}", p.casefold()))))

    fact = max(possible, key=relevance, default="")
    kind = "example" if EXAMPLE.search(fact) else "news"
    # The first paragraph can set up a question that the next one answers.
    if kind == "example" and fact == parts[0] and len(parts) > 1:
        combined = fact + " " + parts[1]
        if len(combined) <= 520:
            fact = combined
    return Slide(title, fact, kind=kind)


def _editorial_card(slide, post):
    """Use only the dedicated question, evidence, check and source."""
    import math
    from PIL import Image, ImageDraw
    from seller_cards import WHITE, font, block
    china = post.get("_china") or "-china-" in post["id"]
    ink, muted = "#11131F", "#C7C5D8"
    accent = "#FFBB7D" if china else "#C6B4FF"
    image = Image.new("RGB", (1080, 1350), ink)
    d = ImageDraw.Draw(image)

    d.ellipse((77, 54, 117, 94), "#FF9048")
    ring = [(97 + 36*math.cos(a) + 3*math.sin(a), 74 - 12*math.cos(a) + 9*math.sin(a))
            for a in (math.pi*(-.18 + 1.38*i/59) for i in range(60))]
    for color, w in ((ink, 10), (WHITE, 4)):
        d.line(ring, fill=color, width=w, joint="curve")
    d.text((149, 73), "JUPITER", font=font(39), fill=WHITE, anchor="lm")
    section = "ЗАКУПКИ В КИТАЕ" if china else "МАРКЕТПЛЕЙСЫ"
    d.text((840, 74), section, font=font(27), fill=muted, anchor="rm")
    d.line((62, 128, 1018, 128), fill="#494859", width=2)
    block(d, slide.title, (62, 159, 956, 285), 74, WHITE, center=True)
    d.rounded_rectangle((62, 471, 1018, 866), 28, fill="#242539")
    d.text((99, 529), LABELS[slide.kind].upper(), font=font(30), fill=accent, anchor="lm")
    block(d, slide.fact, (98, 565, 884, 259), 48, WHITE, bold=False, center=True)
    d.text((64, 949), "ЧТО ПРОВЕРИТЬ", font=font(30), fill=accent, anchor="lm")
    block(d, slide.action, (63, 988, 954, 215), 46, WHITE, bold=False, center=True)
    d.line((62, 1253, 1018, 1253), fill="#494859", width=2)
    block(d, editorial_source(post), (62, 1277, 954, 58), 28, muted, bold=False, center=True)
    data = io.BytesIO()
    image.save(data, format="JPEG", quality=94, optimize=True, subsampling=0)
    return data.getvalue()


def render(post):
    """Original vertical artwork. Import Pillow only when actually rendering."""
    from PIL import Image, ImageDraw
    from seller_cards import INK, WHITE, PEACH, DIM, font, block
    slide = copy_for(post)
    if editorial_only(post):
        return _editorial_card(slide, post)
    if not slide.fact:
        raise ValueError("Нет связного абзаца для слайда")
    image = Image.new("RGB", (1080, 1350), INK)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((62, 67, 75, 104), 6, PEACH)
    draw.text((94, 84), "Jupiter Agency", font=font(36), fill=WHITE, anchor="lm")
    # Leave space for Instagram's carousel counter.
    category = "Закупки в Китае" if post.get("_china") or "-china-" in post["id"] else "Маркетплейсы"
    draw.text((837, 84), category, font=font(29, False), fill=PEACH, anchor="rm")
    draw.line((62, 143, 1018, 143), fill="#494244", width=2)
    block(draw, slide.title, (62, 167, 954, 300), 76, WHITE, center=True)
    label = LABELS[slide.kind] if draft(post) else ("Условный пример" if slide.kind == "example" else "Подробнее")
    bottom = 893 if slide.action else 1157
    draw.rounded_rectangle((62, 502, 1018, bottom), 26, fill="#252327")
    draw.text((103, 556), label.upper(), font=font(29), fill=PEACH, anchor="lm")
    block(draw, slide.fact, (102, 598, 876, bottom-630), 52, WHITE, bold=False, center=True)
    if slide.action:
        draw.text((62, 970), "ЧТО ПРОВЕРИТЬ", font=font(29), fill=PEACH, anchor="lm")
        block(draw, slide.action, (62, 1010, 952, 187), 45, WHITE, bold=False)
    draw.line((62, 1230, 1018, 1230), fill="#494244", width=2)
    source = post.get("source") or "Jupiter Agency"
    block(draw, source, (62, 1253, 954, 56), 30, DIM, bold=False, center=True)
    data = io.BytesIO()
    image.save(data, format="JPEG", quality=93, optimize=True, subsampling=0)
    return data.getvalue()
