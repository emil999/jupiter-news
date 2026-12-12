"""Исходные схемы товаров и расчётов для вертикальных разборов Jupiter."""
from html import escape

# Границы 6 планов в секундах. С 29,1 c начинается общий логотип.
CUTS = (0, 4.2, 9.2, 14.5, 20, 25, 29.1)


def esc(value):
    return escape(str(value), quote=True)


def product(kind, key, marked=False):
    """Иллюстрации для учебных макетов. У каждой копии собственные градиенты."""
    if kind == "thermos":
        shape = """
<defs>
 <linearGradient id="body@"><stop stop-color="#134a4e"/><stop offset=".23" stop-color="#38948d"/><stop offset=".33" stop-color="#58b0a5"/><stop offset=".53" stop-color="#368b87"/><stop offset=".9" stop-color="#103f46"/><stop offset="1" stop-color="#21696a"/></linearGradient>
 <linearGradient id="metal@"><stop stop-color="#596268"/><stop offset=".24" stop-color="#fbf8eb"/><stop offset=".6" stop-color="#989f9c"/><stop offset=".8" stop-color="#40484a"/><stop offset="1" stop-color="#c1c8b7"/></linearGradient>
</defs>
<path d="M168 91 Q168 109 155 118 Q138 132 138 162 V408 Q138 437 164 440 Q245 452 336 440 Q362 438 362 408 V162 Q362 132 345 118 Q332 109 332 91Z" fill="url(#body@)"/>
<path d="M138 400 Q242 420 362 400 V416 Q362 436 341 440 Q250 455 159 440 Q138 436 138 416Z" fill="url(#metal@)"/>
<path d="M165 109 V60 H335 V109 Q250 118 165 109" fill="url(#metal@)"/>
<rect x="158" y="35" rx="14" width="184" height="62" fill="#192d31"/>
<path d="M163 48 H335 M164 86 H335" stroke="#698080" stroke-width="3" opacity=".55"/>
<path d="M175 57 H322 M175 62 H322 M175 67 H322 M175 72 H322 M175 77 H322" stroke="#0a1e23" stroke-width="2"/>
<path d="M219 63 V32 Q219 18 236 18 H269 Q286 18 286 32 V63" fill="none" stroke="#20393d" stroke-width="13"/>
<path d="M230 192 L249 168 L268 192 M231 201 H267" fill="none" stroke="#d2eee5" stroke-width="6"/>
<path d="M283 317 L303 305 L294 305 L329 273" fill="none" stroke="#073338" stroke-width="6" stroke-linecap="round"/>
<path d="M281 315 L301 303 L292 303 L327 271" fill="none" stroke="#eee9d9" stroke-width="4" stroke-linecap="round"/>"""
        mark = """<g class="trace"><circle cx="305" cy="295" r="44"/><path d="M342 270 L388 227 H439"/></g>"""
    elif kind == "hoodie":
        shape = """
<defs>
 <linearGradient id="body@" x2=".95" y2=".38"><stop stop-color="#18304d"/><stop offset=".24" stop-color="#38598b"/><stop offset=".57" stop-color="#5074b2"/><stop offset="1" stop-color="#203963"/></linearGradient>
 <linearGradient id="hood@" x2="0" y2="1"><stop stop-color="#617db6"/><stop offset="1" stop-color="#172f52"/></linearGradient>
</defs>
<path d="M147 112 L85 139 Q62 145 56 184 L17 382 L78 399 L119 259 L110 413 Q247 431 390 413 L381 259 L422 399 L483 382 L444 184 Q438 145 415 139 L353 112Z" fill="url(#body@)"/>
<path d="M18 380 L79 397 L70 427 L10 410Z M482 380 L421 397 L430 427 L490 410Z M110 413 Q250 428 390 413 V448 Q250 464 110 448Z" fill="#23416d"/>
<path d="M124 128 Q96 169 119 259 L138 369 L123 261 Q110 193 124 128 M376 128 Q404 169 381 259 L362 369 L377 261 Q390 193 376 128" fill="#0d294c" opacity=".7"/>
<path d="M188 298 H312 Q311 328 348 353 V395 H152 V353 Q189 328 188 298" fill="#345889" stroke="#7291be" stroke-width="3"/>
<path d="M143 118 Q156 18 250 22 Q344 18 357 118 Q331 157 250 165 Q169 157 143 118" fill="url(#hood@)"/>
<path d="M174 109 Q186 57 250 60 Q314 57 326 109 L250 150Z" fill="#122849"/>
<path d="M143 118 L241 168 L358 118 M200 311 H299 M160 385 H340" stroke="#8ba6d8" stroke-width="3" fill="none" opacity=".6"/>
<path d="M223 146 L218 208 M277 146 L285 217" stroke="#e9e9de" stroke-width="6" stroke-linecap="round"/>"""
        mark = """<g class="trace"><path d="M119 234 V287 M381 234 V287 M119 260 H381 M137 246 L119 260 L137 274 M363 246 L381 260 L363 274" stroke="#e5ff75"/></g>"""
    else:
        raise ValueError(f"Нет рисунка {kind}")
    return ('<svg class="object" viewBox="0 0 500 480" aria-hidden="true">'
            + shape.replace("@", key) + (mark if marked else "") + "</svg>")


def study_html(s, index, t0, t1):
    if s.get("step") != index + 1:
        raise ValueError("Нарушена нумерация кадров study")
    view = s["view"]
    txt = lambda key: esc(s[key])
    draw = lambda n: product(s["art"], f"p{index}{n}", bool(n))
    if view in ("cover", "detail"):
        body = f"""<div class="studio {esc(s['art'])}">{draw(view == 'detail' and s['art'] == 'thermos')}
            <div class="ticket"><div>{txt('label')}</div><b>{txt('price')}</b></div></div>"""
    elif view == "pair":
        body = '<div class="comparison">' + "".join(
            f"""<div class="tile"><span>{title}</span>{draw(i)}<strong>{txt(k)}</strong></div>"""
            for i, (k, title) in enumerate((("before", "До"), ("after", "После")))) + "</div>"
    elif view == "bill":
        lines = "".join(f'<div class="entry"><span>{esc(k)}</span><b>{esc(v)}</b></div>' for k, v in s["rows"])
        body = f"""<div class="receipt">{lines}<div class="sum"><span>{txt('label')}</span>
                 <b>{txt('price')}</b></div></div>"""
    elif view == "chart":
        high = max(v for _, v in s["rows"])
        if high <= 0 or any(v < 0 for _, v in s["rows"]):
            raise ValueError("Нужны неотрицательные величины для сравнения")
        lines = "".join(f'<div class="metric"><div>{esc(k)}<b>{format(v, ",").replace(",", " ")} ₽</b></div>'
                        f'<div class="rail"><i style="width:{v/high*100:.3f}%"></i></div></div>'
                        for k, v in s["rows"])
        body = '<div class="chart">' + lines + f'<strong>{txt("label")}</strong></div>'
    elif view in ("result", "close"):
        note = f'<span>{txt("label")}</span>' if view == "result" else ""
        body = f"""<div class="answer"><div>{txt('formula' if view == 'result' else 'label')}</div>
                <b>{txt('price')}</b>{note}</div>"""
    else:
        raise ValueError(f"Неподдерживаемый тип кадра {view}")
    return f"""<section class="study view-{esc(view)}" data-start="{t0:.2f}" data-end="{t1:.2f}">
        <div class="signature"><strong><i></i>JUPITER</strong><span>{txt('tag')}</span></div>
        <div class="headline"><div>{txt('title')}</div><b>{txt('accent')}</b></div>
        <div class="stage">{body}</div>
        <div class="take">{txt('foot')}</div>
        <div class="ruler"><span>УЧЕБНЫЙ ПРИМЕР</span><span>0{index+1} / 06</span></div>
        </section>"""
