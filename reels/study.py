"""Исходные схемы товаров и расчётов для вертикальных разборов Jupiter."""
from html import escape

from timing import LEGACY_CUTS as CUTS


def esc(value):
    return escape(str(value), quote=True)


def product(kind, key, marked=False):
    """Иллюстрации для учебных макетов. У каждой копии собственные градиенты."""
    if kind in ("thermos", "thermos-logo", "thermos-plain"):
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

"""
        if kind == "thermos":
            shape += """<path d="M283 317 L303 305 L294 305 L329 273" fill="none" stroke="#073338" stroke-width="6" stroke-linecap="round"/>
<path d="M281 315 L301 303 L292 303 L327 271" fill="none" stroke="#eee9d9" stroke-width="4" stroke-linecap="round"/>"""
        mark = """<g class="trace"><circle cx="305" cy="295" r="44"/><path d="M342 270 L388 227 H439"/></g>"""
        if kind == "thermos-logo":
            shape += """<g fill="none" stroke="#fff3c6" stroke-width="9" stroke-linejoin="round">
                <path d="M182 287 L224 227 L249 262 L275 209 L321 287Z M194 309H306"/>
                <circle cx="205" cy="205" r="13" fill="#fff3c6"/></g>"""
            mark = '<g class="trace"><circle cx="250" cy="255" r="98"/><path d="M347 240 L391 199 H439"/></g>'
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
    elif kind == "sofa":
        shape = """
<defs>
 <linearGradient id="fabric@" x2=".2" y2="1"><stop stop-color="#f6a05d"/><stop offset="1" stop-color="#b54f2e"/></linearGradient>
</defs>
<path d="M56 293 V380 H76 L88 305 M444 293 V380 H424 L412 305" fill="#573e32"/>
<rect fill="#883628" x="48" y="130" width="404" height="210" rx="38"/>
<rect fill="url(#fabric@)" x="56" y="116" width="191" height="139" rx="22"/>
<rect fill="url(#fabric@)" x="253" y="116" width="191" height="139" rx="22"/>
<path d="M75 143 H223 M278 143 H424" stroke="#fbbf8b" stroke-width="4" fill="none"/>
<rect x="24" y="202" width="60" height="153" rx="23" fill="url(#fabric@)"/>
<rect x="416" y="202" width="60" height="153" rx="23" fill="url(#fabric@)"/>
<rect x="79" y="263" width="342" height="88" rx="10" fill="#ac4329"/>
<rect x="79" y="237" width="169" height="59" rx="17" fill="#f1a365"/>
<rect x="252" y="237" width="169" height="59" rx="17" fill="#f1a365"/>
<rect x="80" y="150" width="90" height="88" rx="14" transform="rotate(-13 126 197)" fill="#1b6869"/>
<path d="M90 208 L124 178 L157 196" stroke="#60a29a" stroke-width="8" fill="none"/>"""
        mark = """<g class="trace"><path d="M24 158 V67 H476 V158 M50 48 L24 67 L50 86 M450 48 L476 67 L450 86"/></g>"""
    elif kind in ("box", "box-flat"):
        shape = """
<path d="M45 138 L257 45 L455 138 L248 238Z" fill="#efc087"/>
<path d="M45 138 L248 238 V441 L45 332Z" fill="#cc8750"/>
<path d="M455 138 L248 238 V441 L455 332Z" fill="#9d5a31"/>
<path d="M133 100 L173 82 L375 178 V266 L334 285 V197Z" fill="#fce2b2"/>
<path d="M73 221 L199 282 V357 L73 292Z" fill="#fff5df"/>
<path d="M88 245 L149 273 M88 259 L170 301 M88 275 L130 296" stroke="#222627" stroke-width="7"/>
<path d="M301 355 V314 M328 342 V301 M287 331 L301 314 L313 320 M315 318 L328 301 L341 308" fill="none" stroke="#3b241b" stroke-width="8"/>"""
        mark = """<g class="trace"><path d="M477 139 V331 M461 158 L477 139 L491 158 M461 312 L477 331 L491 312 M226 455 L31 351 M259 464 L476 354"/></g>"""
        if kind == "box-flat":
            shape = '<g transform="translate(0 85) scale(1 .8)">' + shape + '</g>'
            mark = '<g transform="translate(0 85) scale(1 .8)">' + mark + '</g>'
    elif kind in ("mug", "mugs"):
        shape = """
<defs>
 <linearGradient id="cup@" x2="1" y2="0"><stop stop-color="#c47827"/><stop offset=".25" stop-color="#ffce69"/><stop offset=".7" stop-color="#eb9c30"/><stop offset="1" stop-color="#a44a15"/></linearGradient>
 <g id="handle@">
  <path d="M317 175 Q468 127 448 251 Q429 340 311 308" fill="none" stroke="#bd671b" stroke-width="32"/>
  <path d="M62 121 Q61 364 106 388 Q196 432 303 388 Q347 365 345 121Z" fill="url(#cup@)"/>
  <ellipse cx="204" cy="121" rx="142" ry="43" fill="#ffe4a3"/>
  <ellipse cx="204" cy="122" rx="126" ry="31" fill="#995021"/>
  <path d="M135 285 Q195 204 265 285 M147 304 Q195 248 251 304" stroke="#fff4d6" fill="none" stroke-width="11"/>
 </g>
</defs>"""
        if kind == "mugs":
            shape += '<use href="#handle@" transform="translate(-28 46) scale(.67)"/><use href="#handle@" transform="translate(145 130) scale(.72)"/>'
        else:
            shape += '<use href="#handle@"/>'
        mark = ""
    elif kind == "book":
        shape = """
<g transform="rotate(-9 250 240)">
 <rect x="96" y="52" height="392" width="306" rx="24" fill="#143e40"/>
 <rect x="102" y="45" height="389" width="293" rx="17" fill="#fff9d6"/>
 <path d="M107 411 H395 M107 422 H395" stroke="#edd8a3" stroke-width="4"/>
 <rect x="87" y="28" height="381" width="314" rx="21" fill="#186d68"/>
 <rect x="147" y="91" height="118" width="171" rx="7" fill="#eee7d6"/>
 <path d="M175 126 H291 M175 153 H265 M175 177 H234" stroke="#907757" stroke-width="7"/>
 <path d="M116 29 V405" stroke="#104b49" stroke-width="9"/>
 <path d="M355 28 V412" stroke="#0a393e" stroke-width="21"/>
 <path d="M268 412 V458 L282 448 L296 458 V412" fill="#ef8544"/>
</g>"""
        mark = """<g class="trace"><path d="M398 44 L474 44 V417 H436 M456 67 L474 44 L492 67 M456 394 L474 417 L492 394"/></g>"""
    elif kind == "case":
        shape = """
<defs><linearGradient id="shell@" x2="1" y2="1"><stop stop-color="#544785"/><stop offset="1" stop-color="#221f46"/></linearGradient></defs>
<rect x="86" y="15" rx="45" width="324" height="444" fill="#14132b"/>
<rect x="92" y="20" rx="45" width="311" height="430" fill="url(#shell@)"/>
<rect x="107" y="39" rx="22" width="98" height="98" fill="#dfd5d6" stroke="#8e81b6" stroke-width="7"/>
<circle cx="142" cy="73" r="23" fill="#1d192b"/><circle cx="174" cy="105" r="21" fill="#1d192b"/>
<circle cx="135" cy="68" r="9" fill="#5571a6"/><circle cx="167" cy="100" r="8" fill="#5571a6"/>
<circle cx="248" cy="250" r="75" stroke="#78699d" stroke-width="14" fill="none"/>
<path d="M248 350 V380" stroke="#78699d" stroke-width="14" stroke-linecap="round"/>"""
        mark = """<g class="trace"><circle cx="154" cy="88" r="79"/><path d="M236 87 H355"/></g>"""
    elif kind in ("tote", "tote-wide"):
        shape = """
<path d="M159 198 V123 Q159 26 250 26 Q341 26 341 123 V198" stroke="#975934" fill="none" stroke-width="28"/>
<path d="M82 142 L422 142 L452 435 Q252 470 48 435Z" fill="#c98649"/>
<path d="M84 142 L113 389 L50 434Z M421 142 L391 389 L449 434Z" fill="#a95e36"/>
<path d="M160 144 L159 186 M341 144 L341 186" stroke="#995632" stroke-width="25"/>
<rect x="157" y="231" width="186" height="146" rx="10" fill="#d69655" stroke="#713e2b" stroke-width="3" stroke-dasharray="12 7"/>
<circle cx="250" cy="262" r="12" fill="#76442c"/>"""
        mark = """<g class="trace" stroke="#452521"><path d="M91 120 H411 M110 102 L91 120 L110 138 M392 102 L411 120 L392 138" stroke="#143965"/></g>"""
        if kind == "tote-wide":
            mark = """<g class="trace"><path d="M48 427 H451 M68 405 L48 427 L68 449 M431 405 L451 427 L431 449" stroke="#143965"/></g>"""
    else:
        raise ValueError(f"Нет рисунка {kind}")
    return ('<svg class="object" viewBox="0 0 500 480" aria-hidden="true">'
            + shape.replace("@", key) + (mark if marked else "") + "</svg>")


def study_html(s, index, t0, t1, count=6):
    if s.get("step") != index + 1:
        raise ValueError("Нарушена нумерация кадров study")
    view = s["view"]
    txt = lambda key: esc(s[key])
    def draw(n):
        art = s.get("before_art", s["art"]) if not n and view == "pair" else s["art"]
        return product(art, f"p{index}{int(n)}", bool(n) and s.get("mark", True))
    if view in ("cover", "detail"):
        body = f"""<div class="studio {esc(s['art'])}">{draw(view == 'detail' and s['art'] == 'thermos')}
            <div class="ticket"><div>{txt('label')}</div><b>{txt('price')}</b></div></div>"""
    elif view == "pair":
        body = '<div class="comparison">' + "".join(
            f"""<div class="tile"><span>{esc(title)}</span>{draw(i)}<strong>{txt(k)}</strong></div>"""
            for i, (k, title) in enumerate((("before", s.get("left", "До")), ("after", s.get("right", "После"))))) + "</div>"
    elif view == "steps":
        if len(s["items"]) != 3:
            raise ValueError("Для памятки укажите три шага")
        rows = "".join(f'<div class="task"><b>{i}</b><span>{esc(item)}</span></div>'
                       for i, item in enumerate(s["items"], 1))
        body = f'<div class="tasks">{rows}</div>'
    elif view == "bill":
        lines = "".join(f'<div class="entry"><span>{esc(k)}</span><b>{esc(v)}</b></div>' for k, v in s["rows"])
        body = f"""<div class="receipt">{lines}<div class="sum"><span>{txt('label')}</span>
                 <b>{txt('price')}</b></div></div>"""
    elif view == "chart":
        if len(s["rows"]) != 2 or any(type(v) is not int for _, v in s["rows"]):
            raise ValueError("Для сравнения нужны две суммы в целых рублях")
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
    disclosure = "ГРАФИК ПЛОЩАДКИ" if s.get("official_schedule") is True else "УЧЕБНЫЙ ПРИМЕР"
    return f"""<section class="study view-{esc(view)}" data-start="{t0:.2f}" data-end="{t1:.2f}">
        <div class="signature"><strong><i></i>JUPITER</strong><span>{txt('tag')}</span></div>
        <div class="headline"><div>{txt('title')}</div><b>{txt('accent')}</b></div>
        <div class="stage">{body}</div>
        <div class="take">{txt('foot')}</div>
        <div class="ruler"><span>{disclosure} · ОЗВУЧКА ИИ</span><span>{index+1:02d} / {count:02d}</span></div>
        </section>"""
