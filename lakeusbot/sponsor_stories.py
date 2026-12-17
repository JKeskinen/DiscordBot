"""Yhteistyökumppanien (väyläisäntien) mainostarinat: 1080×1920-video ja pysäytyskuva.

Ulkoasu seuraa seuran omia väyläisäntäkuvia: tumma kuva radalta, otsikko "VÄYLÄ" valkoisella ja
"ISÄNTÄ" seuran värillä, isännän logo keskellä, "#6 VÄYLÄ" sen alla ja alareunassa seuran ja
radan logot.

    feature_story()   yksi isäntä: "VÄYLÄISÄNTÄ 2025–2027", logo, "#6 VÄYLÄ"
    weekly_story()    viikkariraportin yhteyteen: "TÄMÄN VIIKKOKISAN ISÄNTÄNÄ", logo, nimi, väylä
    annual_story()    vuosikooste: "KIITOS VÄYLÄISÄNNÄT", isännät väylän mukaan: nimet tiiviisti, listana, paneelilla tai logot

Video (15 s): kuva radalta näkyy ensin kirkkaana ja tummuu, otsikko nousee esiin, logo
ponnahtaa esiin ja sen yli kulkee valon välähdys, väylä ja alareunan logot tulevat perään.
Vuosikoosteessa logot tulevat esiin yksi kerrallaan väylän mukaan. Ilman kuvia tausta on tumma.
Tiedot (isännät ja logot): sponsors.py.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .sponsors import LOGO_SEP, Sponsor, annual_caption, feature_caption, period_text, recruit_caption, weekly_caption
from .stories import (
    DARKEN_SECONDS,
    HEIGHT,
    MARGIN,
    SAFE_BOTTOM,
    SAFE_TOP,
    TEXT,
    VIDEO_CRF,
    VIDEO_FPS,
    VIDEO_SECONDS,
    WIDTH,
    ZOOM,
    Brand,
    Story,
    _background,
    _darken,
    _font,
    _photo,
    _png,
    _smooth,
    _story_photo,
    _trimmed,
    encode_video,
)

log = logging.getLogger(__name__)

SHADOW_ALPHA = 170
LOGO_MAX = (820, 430)          # isännän logo yhden isännän tarinassa (leveys, korkeus)
FOOTER_LOGO_H = 112            # seuran ja radan logo alareunassa
TEXT_START = 0.35              # s tummennuksen alusta, kun otsikko alkaa tulla esiin
STEP = 0.45                    # s elementtien välillä
RISE = 0.6                     # s yhden elementin esiin tulo
POP = 0.75                     # s logon ponnahdus
SHINE_AFTER = 0.9              # s logon esiin tulosta valon välähdykseen
SHINE_FOR = 1.1                # s välähdyksen kesto
GRID_STAGGER = 0.2             # s vuosikoosteen nimirivien välillä


# ------------------------------------------------------------------ #
# Elementit
# ------------------------------------------------------------------ #
@dataclass
class Item:
    """Tarinan osa: kuva, paikka (vasen yläkulma), alkuhetki ja tapa tulla esiin ("rise" tai "pop")."""

    img: Image.Image
    x: int
    y: int
    start: float
    effect: str = "rise"
    shine: bool = False


def _shadowed(img: Image.Image, blur: int = 6, offset: int = 4) -> Image.Image:
    """Kuva tai teksti pehmeällä varjolla (erottuu myös vaaleasta taustasta)."""
    pad = blur * 3 + offset
    out = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow.putalpha(img.getchannel("A").point(lambda a: a * SHADOW_ALPHA // 255))
    out.alpha_composite(shadow, (pad + offset, pad + offset))
    out = out.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(img, (pad, pad))
    return out


def _words(parts: list[tuple[str, tuple]], size: int, max_width: int = WIDTH - 2 * MARGIN) -> Image.Image:
    """Yksi rivi tekstiä, jonka osilla on eri värit: [("VÄYLÄ", valkoinen), ("ISÄNTÄ", kulta)].

    Liian pitkä rivi pienennetään mahtumaan.
    """
    font = _font(size, True)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    width = sum(probe.textlength(t, font=font) for t, _ in parts)
    while width > max_width and size > 24:
        size = int(size * 0.92)
        font = _font(size, True)
        width = sum(probe.textlength(t, font=font) for t, _ in parts)
    asc, desc = font.getmetrics()
    img = Image.new("RGBA", (math.ceil(width) + 4, asc + desc + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x = 0.0
    for text, color in parts:
        d.text((x, 0), text, font=font, fill=tuple(color) + (255,) if len(color) == 3 else color)
        x += d.textlength(text, font=font)
    return _shadowed(img, blur=5, offset=3)


def _rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=radius, fill=255)
    out = img.copy()
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
    return out


VECTOR_SUFFIXES = {".svg", ".pdf"}
VECTOR_WIDTH = 1600              # vektorilogo piirretään tämän levyiseksi


def _open_vector(path: str) -> Image.Image | None:
    """SVG tai PDF (ensimmäinen sivu) kuvaksi sellaisenaan. Tyhjä sivupohja jää läpinäkyväksi,
    mutta logon oma tausta (esim. valkoinen laatikko) säilyy. PyMuPDF puuttuu = None."""
    try:
        import pymupdf
    except ImportError:
        log.warning("PyMuPDF puuttuu, SVG/PDF-logoa ei voi lukea: pip install -r requirements.txt")
        return None
    try:
        with pymupdf.open(path) as doc:
            page = doc[0]
            zoom = VECTOR_WIDTH / max(1.0, page.rect.width)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=True)
            return Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
    except Exception:  # noqa: BLE001 - MuPDF heittää omia virheitään rikkinäisestä tiedostosta
        log.warning("Logoa ei voitu lukea: %s", path, exc_info=True)
        return None


@lru_cache(maxsize=32)
def _load_logo(path: str) -> Image.Image | None:
    """Isännän logo RGBA-kuvana sellaisenaan: värejä tai taustaa ei muuteta, vain läpinäkyvät
    reunat rajataan pois. PNG, JPG, WEBP, SVG tai PDF. Rikkinäinen tiedosto = None.
    Saman väylän useampi isäntä (polut rivinvaihdolla, sponsors.by_hole): logot vierekkäin."""
    if LOGO_SEP in path:
        return _logo_group([lg for lg in (_load_logo(p) for p in path.split(LOGO_SEP)) if lg is not None])
    if Path(path).suffix.lower() in VECTOR_SUFFIXES:
        img = _open_vector(path)
        if img is None:
            return None
    else:
        try:
            img = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
        except (OSError, ValueError):
            return None
    box = img.getchannel("A").getbbox()
    return img.crop(box) if box else img


def _logo_group(logos: list[Image.Image], aspect: float = 2.2) -> Image.Image | None:
    """Usean isännän logot yhdeksi kuvaksi sellaisinaan: samankokoisiksi (pinta-ala) ja vierekkäin
    tai päällekkäin sen mukaan, kumpi on lähempänä tarinan logotilan muotoa."""
    if not logos:
        return None
    if len(logos) == 1:
        return logos[0]
    area = 400 * 400
    scaled = []
    for lg in logos:
        k = math.sqrt(area / (lg.width * lg.height))
        scaled.append(lg.resize((max(1, round(lg.width * k)), max(1, round(lg.height * k))), Image.Resampling.LANCZOS))
    gap = 90
    side = (sum(im.width for im in scaled) + gap * (len(scaled) - 1), max(im.height for im in scaled))
    stack = (max(im.width for im in scaled), sum(im.height for im in scaled) + gap * (len(scaled) - 1))
    horizontal = abs(math.log(side[0] / side[1] / aspect)) <= abs(math.log(stack[0] / stack[1] / aspect))
    out = Image.new("RGBA", side if horizontal else stack, (0, 0, 0, 0))
    pos = 0
    for im in scaled:
        if horizontal:
            out.alpha_composite(im, (pos, (out.height - im.height) // 2))
            pos += im.width + gap
        else:
            out.alpha_composite(im, ((out.width - im.width) // 2, pos))
            pos += im.height + gap
    return out


def sponsor_logo(path: str, max_w: int, max_h: int) -> Image.Image:
    """Logo valmiina tarinaan sellaisenaan, pienennetty laatikkoon, pehmeä varjo. Puuttuva = tyhjä."""
    logo = _load_logo(path)
    if logo is None:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    if logo.height > 0.8 * logo.width:                  # pystylogo: korkeutta enemmän, ettei jää pieneksi
        max_h = round(max_h * 1.3)
    logo = logo.copy()
    scale = min(max_w / logo.width, max_h / logo.height)
    logo = logo.resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))),
                       Image.Resampling.LANCZOS)
    if logo.getchannel("A").getextrema()[0] >= 250:      # oma tausta (esim. valkoinen laatikko): säilyy
        return _shadowed(logo, blur=10, offset=6)
    if _is_dark(logo):                                   # tumma logo ei erotu tummasta kuvasta: vaalea kortti taakse
        return _shadowed(_light_card(logo), blur=10, offset=6)
    return _shadowed(logo, blur=6, offset=3)


def _is_dark(logo: Image.Image, share: float = 0.25) -> bool:
    """Onko logon näkyvistä pikseleistä merkittävä osa tummia (musta teksti läpinäkyvällä pohjalla)."""
    opaque = logo.getchannel("A").point(lambda v: 255 if v > 128 else 0)
    n = opaque.histogram()[255]
    if n == 0:
        return False
    dark = ImageChops.multiply(opaque, logo.convert("L").point(lambda v: 255 if v < 90 else 0))
    return dark.histogram()[255] / n >= share


def _light_card(logo: Image.Image) -> Image.Image:
    """Logo sellaisenaan vaalean pyöristetyn kortin päällä (logoa itseään ei muuteta)."""
    pad = round(0.12 * min(logo.width, logo.height)) + 24
    card = _rounded(Image.new("RGBA", (logo.width + 2 * pad, logo.height + 2 * pad), (250, 250, 246, 255)), 28)
    card.alpha_composite(logo, (pad, pad))
    return card


def _footer_logos(brand: Brand) -> Image.Image | None:
    """Seuran ja radan logot vierekkäin alareunaan (kuten seuran omissa väyläisäntäkuvissa)."""
    logos = []
    for path in (brand.logo_path, brand.course_logo):
        logo = _trimmed(path, 420) if path else None
        if logo is not None:
            h = FOOTER_LOGO_H
            logos.append(logo.resize((max(1, round(logo.width * h / logo.height)), h), Image.Resampling.LANCZOS))
    if not logos:
        return None
    gap = 70
    w = sum(im.width for im in logos) + gap * (len(logos) - 1)
    if w > WIDTH - 2 * MARGIN:                          # liian leveä: pienennetään molempia
        k = (WIDTH - 2 * MARGIN) / w
        logos = [im.resize((max(1, round(im.width * k)), max(1, round(im.height * k)))) for im in logos]
        gap = round(gap * k)
        w = sum(im.width for im in logos) + gap * (len(logos) - 1)
    out = Image.new("RGBA", (w, max(im.height for im in logos)), (0, 0, 0, 0))
    x = 0
    for im in logos:
        out.alpha_composite(im, (x, (out.height - im.height) // 2))
        x += im.width + gap
    return _shadowed(out, blur=5, offset=3)


def _stack(blocks: list[tuple[Image.Image, int, str, bool]], brand: Brand, top: int = SAFE_TOP + 30
           ) -> list[Item]:
    """Asettelee osat allekkain keskelle: [(kuva, väli ennen, tapa, välähdys)], alareunaan logot.

    Osat jaetaan tasaisesti otsikon ja alareunan logojen väliin, jotta tarina näyttää täydeltä
    oli otsikkorivejä yksi tai kolme.
    """
    footer = _footer_logos(brand)
    bottom = SAFE_BOTTOM - (footer.height if footer is not None else 0) - 40
    total = sum(img.height + gap for img, gap, _, _ in blocks)
    room = bottom - top
    if total > room:                                    # ei mahdu: pienennetään logoa (ponnahtava osa)
        big = max((i for i, b in enumerate(blocks) if b[2] == "pop"), key=lambda i: blocks[i][0].height, default=None)
        if big is not None:
            img, gap, effect, shine = blocks[big]
            h = max(80, img.height - (total - room))
            img = img.resize((max(1, round(img.width * h / img.height)), h), Image.Resampling.LANCZOS)
            blocks = blocks[:big] + [(img, gap, effect, shine)] + blocks[big + 1:]
            total = sum(im.height + g for im, g, _, _ in blocks)
    y = top + max(0, (bottom - top - total) // 3)      # hieman yläpuolelle, kuten seuran kuvissa
    items: list[Item] = []
    t = 0.0
    for img, gap, effect, shine in blocks:
        y += gap
        items.append(Item(img, (WIDTH - img.width) // 2, y, t, effect, shine))
        y += img.height
        if effect != "now":
            t += STEP if effect == "rise" else STEP + 0.3
    if footer is not None:
        items.append(Item(footer, (WIDTH - footer.width) // 2, SAFE_BOTTOM - footer.height, t + 0.2))
    return items


def _title(brand: Brand, first: str, second: str, size: int = 118) -> Image.Image:
    return _words([(first, TEXT), (second, brand.accent)], size)


def _hole(brand: Brand, hole: int, size: int = 84) -> Image.Image:
    return _words([(f"#{hole} ", brand.accent), ("VÄYLÄ", TEXT)], size)


def _period(brand: Brand, period: str, size: int = 70) -> Image.Image:
    """"2025–2027": vuosiluvun kaksi viimeistä numeroa seuran värillä, kuten seuran kuvissa."""
    parts: list[tuple[str, tuple]] = []
    for i, year in enumerate(period_text(period).split("–")):
        if i:
            parts.append(("–", TEXT))
        if len(year) == 4 and year.isdigit():
            parts += [(year[:2], TEXT), (year[2:], brand.accent)]
        else:
            parts.append((year, TEXT))
    return _words(parts, size)


# ------------------------------------------------------------------ #
# Tarinat
# ------------------------------------------------------------------ #
def feature_items(brand: Brand, s: Sponsor, period: str = "") -> list[Item]:
    # Otsikko näkyy heti, jotta katsoja tietää ensimmäisestä hetkestä, että kyse on mainoksesta.
    blocks = [(_title(brand, "VÄYLÄ", "ISÄNNÄT" if s.many else "ISÄNTÄ"), 0, "now", False)]
    if period:
        blocks.append((_period(brand, period), 6, "now", False))
    blocks += [(sponsor_logo(s.logo, *LOGO_MAX), 70, "pop", True), (_hole(brand, s.hole), 60, "rise", False)]
    return _stack(blocks, brand)


def weekly_items(brand: Brand, s: Sponsor, competition: str = "") -> list[Item]:
    blocks = [(_words([("TÄMÄN VIIKKOKISAN", TEXT)], 74), 0, "now", False),
              (_words([("ISÄNTINÄ" if s.many else "ISÄNTÄNÄ", brand.accent)], 112), 0, "now", False),
              (sponsor_logo(s.logo, *LOGO_MAX), 60, "pop", True)]
    blocks.append((_hole(brand, s.hole, 76), 50, "rise", False))
    if competition:
        blocks.append((_words([(competition, TEXT)], 40), 30, "rise", False))
    return _stack(blocks, brand)


NAME_SEP = " • "


def name_lines(names: list[str], size: int, max_width: int = WIDTH - 2 * MARGIN) -> list[list[str]]:
    """Nimet riveiksi niin, että rivi katkeaa vain nimien välistä (nimi ei koskaan katkea)."""
    font = _font(size, True)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    lines: list[list[str]] = []
    for name in names:
        if lines and probe.textlength(NAME_SEP.join(lines[-1] + [name]), font=font) <= max_width:
            lines[-1].append(name)
        else:
            lines.append([name])
    return lines


def _name_row(names: list[str], size: int, accent) -> Image.Image:
    parts: list[tuple[str, tuple]] = []
    for i, name in enumerate(names):
        if i:
            parts.append((NAME_SEP, accent))
        parts.append((name, TEXT))
    return _words(parts, size)


PANEL_ALPHA = 225                # vuosikoosteen logopaneelin vaaleus (0–255): kuva näkyy läpi hieman


def _logo_panel(sponsors: list[Sponsor], top: int, bottom: int, start: float) -> list[Item]:
    """Vaalea, hieman läpikuultava paneeli ja sen päällä logot alkuperäisissä väreissä (ilman väylänumeroita)."""
    logos = [lg for lg in (_load_logo(sp.logo) for sp in sponsors) if lg is not None]
    if not logos:
        return []
    margin, pad, gap = 60, 40, 30
    n = len(logos)
    cols = 1 if n <= 1 else 2 if n <= 6 else 3
    rows = math.ceil(n / cols)
    panel_w = WIDTH - 2 * margin
    cell_w = (panel_w - 2 * pad - gap * (cols - 1)) // cols
    cell_h = min(round(cell_w * 0.55), (bottom - top - 2 * pad - gap * (rows - 1)) // rows)
    panel_h = 2 * pad + rows * cell_h + gap * (rows - 1)
    y_panel = top + max(0, (bottom - top - panel_h) // 2)
    panel = Image.new("RGBA", (panel_w, panel_h), (255, 255, 255, PANEL_ALPHA))
    items = [Item(_shadowed(_rounded(panel, 36), blur=14, offset=6), margin - 14, y_panel - 14, start, "rise")]
    for i, logo in enumerate(logos):
        r, c = divmod(i, cols)
        in_row = min(cols, n - r * cols)                # vajaa viimeinen rivi keskelle
        x0 = (WIDTH - (in_row * cell_w + gap * (in_row - 1))) // 2
        k = min(cell_w * 0.9 / logo.width, cell_h * 0.85 / logo.height)
        img = logo.resize((max(1, round(logo.width * k)), max(1, round(logo.height * k))), Image.Resampling.LANCZOS)
        x = x0 + c * (cell_w + gap) + (cell_w - img.width) // 2
        y = y_panel + pad + r * (cell_h + gap) + (cell_h - img.height) // 2
        items.append(Item(img, x, y, start + 0.3 + i * GRID_STAGGER, "pop"))
    return items


ANNUAL_LAYOUTS = ("nimet", "lista", "paneeli", "logot")


def _fit_rows(make_rows, sizes, room: int, gap: int):
    """Suurin fonttikoko, jolla rivit mahtuvat tilaan. Palauttaa (rivit, korkeus)."""
    for size in sizes:
        rows = make_rows(size)
        height = sum(r.height for r in rows) + gap * (len(rows) - 1)
        if height <= room:
            break
    return rows, height


def annual_items(brand: Brand, sponsors: list[Sponsor], period: str = "", layout: str = "nimet") -> list[Item]:
    """KIITOS VÄYLÄISÄNNÄT, kausi ja isännät väylän mukaisessa järjestyksessä, ilman väylänumeroita.

    `layout`: nimet = tiiviisti rivitettynä • välissä (nimi ei katkea), lista = yksi nimi riviä kohden,
    paneeli = lista tummalla läpikuultavalla paneelilla, logot = logot vaalealla paneelilla omissa väreissään.
    """
    head = [(_words([("KIITOS", TEXT)], 80), 0, "now", False), (_title(brand, "VÄYLÄ", "ISÄNNÄT", 112), 0, "now", False)]
    if period:
        head.append((_period(brand, period, 62), 4, "now", False))
    items = _stack(head, brand)
    footer = items.pop() if _footer_logos(brand) is not None else None
    shift = items[0].y - (SAFE_TOP + 20)                 # otsikko ylös, nimille / logoille tilaa
    for it in items:
        it.y -= shift
    top = items[-1].y + items[-1].img.height + 60
    bottom = (footer.y if footer else SAFE_BOTTOM) - 50
    start = items[-1].start + STEP
    if layout == "logot":
        body = _logo_panel(sponsors, top, bottom, start)
    else:
        names = list(dict.fromkeys(s.name for s in sponsors))      # sama isäntä kahdella väylällä kerran
        body = _name_items(brand, names, top, bottom, start, layout)
    items += body
    if footer is not None:
        footer.start = start + len(body) * GRID_STAGGER + 0.2
        items.append(footer)
    return items


def _name_items(brand: Brand, names: list[str], top: int, bottom: int, start: float, layout: str) -> list[Item]:
    room = bottom - top
    if layout == "nimet":
        rows, height = _fit_rows(lambda size: [_name_row(line, size, brand.accent) for line in name_lines(names, size)],
                                 (60, 54, 48, 44, 40, 36, 32), room, -12)
        gap = -12
    else:
        panel = layout == "paneeli"
        width = WIDTH - 2 * MARGIN - (80 if panel else 0)
        rows, height = _fit_rows(lambda size: [_words([(n, TEXT)], size, width) for n in names],
                                 (60, 54, 50, 46, 42, 38, 34, 30), room - (80 if panel else 0), -14)
        gap = -14
    y = top + max(0, (room - height) // 2)
    out: list[Item] = []
    if layout == "paneeli":
        pw, ph = WIDTH - 2 * 70, height + 70
        y = top + max(0, (room - ph) // 2) + 35
        bg = _rounded(Image.new("RGBA", (pw, ph), (12, 12, 12, 150)), 32)
        ImageDraw.Draw(bg).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=32, outline=tuple(brand.accent) + (200,),
                                             width=3)
        out.append(Item(bg, 70, y - 35, start, "rise"))
        start += 0.2
    for i, row in enumerate(rows):
        out.append(Item(row, (WIDTH - row.width) // 2, y, start + i * GRID_STAGGER * (0.5 if layout != "nimet" else 1),
                        "rise"))
        y += row.height + gap
    return out


# ------------------------------------------------------------------ #
# Kuva ja video
# ------------------------------------------------------------------ #
def _ease_out_back(t: float) -> float:
    """0→1, menee hieman yli ja palaa (ponnahdus)."""
    t = min(max(t, 0.0), 1.0)
    c = 1.4
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


@lru_cache(maxsize=4)
def _shine_band(h: int) -> Image.Image:
    """Vino valojuova (L-kanava), jota liu'utetaan logon yli."""
    w = 180
    band = Image.new("L", (w, 1))
    for x in range(w):
        band.putpixel((x, 0), int(150 * math.exp(-((x - w / 2) / (w / 5)) ** 2)))
    band = band.resize((w, h * 2))
    return band.rotate(-18, resample=Image.Resampling.BILINEAR, expand=True)


def _shine(img: Image.Image, k: float) -> Image.Image:
    """Logon päälle valon välähdys kohdassa k (0–1), vain logon omien pikselien kohdalle."""
    band = _shine_band(img.height)
    mask = Image.new("L", img.size, 0)
    x = round(-band.width + (img.width + band.width) * k)
    mask.paste(band, (x, (img.height - band.height) // 2))
    mask = ImageChops.multiply(mask, img.getchannel("A"))
    light = Image.new("RGBA", img.size, (255, 255, 255, 0))
    light.putalpha(mask)
    out = img.copy()
    out.alpha_composite(light)
    return out


def _place(frame: Image.Image, item: Item, t: float) -> None:
    """Piirtää osan ruutuun hetkellä t (sekuntia osan alusta). "now" = näkyy heti ensimmäisestä ruudusta."""
    if item.effect == "now":
        frame.alpha_composite(item.img, (item.x, item.y))
        return
    if t <= 0:
        return
    img = item.img
    if item.effect == "pop":
        k = min(t / POP, 1.0)
        alpha = _smooth(k * 1.6)
        scale = 0.82 + 0.18 * _ease_out_back(k)
        if item.shine and SHINE_AFTER < t < SHINE_AFTER + SHINE_FOR:
            img = _shine(img, (t - SHINE_AFTER) / SHINE_FOR)
        if scale != 1.0 and k < 1:
            w, h = max(1, round(img.width * scale)), max(1, round(img.height * scale))
            img = img.resize((w, h), Image.Resampling.BILINEAR)
        x, y = item.x + (item.img.width - img.width) // 2, item.y + (item.img.height - img.height) // 2
    else:
        k = _smooth(t / RISE)
        alpha = k
        x, y = item.x, item.y + round(36 * (1 - k))
    if alpha < 1:
        img = img.copy()
        img.putalpha(img.getchannel("A").point(lambda a: int(a * alpha)))
    frame.alpha_composite(img, (x, y))


def _photo_path(brand: Brand, today: date | None) -> str | None:
    return None if brand.template else _story_photo(brand, "tulokset", today)


BW_DARK = 0.45                 # mustavalkoisen kuvan lisätummennus (0 = ei, 1 = musta), kuten seuran kuvissa


@lru_cache(maxsize=4)
def _bw_photo(path: str) -> Image.Image:
    """Kuva radalta mustavalkoisena ja hieman tummennettuna (seuran väyläisäntäkuvien tyyli)."""
    img = _photo(path).convert("L").convert("RGB")
    return Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), BW_DARK * 0.4)


def _bw_dark(img: Image.Image) -> Image.Image:
    return Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), BW_DARK)


STYLES = ("tumma", "eloisa")    # tumma = mustavalkoinen tummennettu kuva, eloisa = värikuva
END_CARD = 1.8                  # s loppukuvaa kohden: radan logo ja seuran logo mustalla
SPONSOR_INTRO = 0.5            # s kuvaa kirkkaana ennen tummennusta (otsikko näkyy jo)
VIVID_DARK = 0.72               # eloisan tyylin tummennus (värit näkyvät, teksti erottuu)


def _end_cards(brand: Brand) -> list[Image.Image]:
    return [im for im in (_black_logo(brand.course_logo, 760), _black_logo(brand.logo_path, 760)) if im is not None]


POSTER_SECONDS = 3.0            # s kumppanuusjulisteen (esim. nettisivun VÄYLÄISÄNNYYS-kuva) näkyminen lopussa


def _poster_img(path: str) -> Image.Image | None:
    """Valmis julistekuva (esim. nettisivun VÄYLÄISÄNNYYS) koko leveydelle. Puuttuva tai rikkinäinen = None."""
    try:
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    except (OSError, ValueError):
        return None
    return _shadowed(ImageOps.contain(img, (WIDTH - 60, HEIGHT - 2 * 200), Image.Resampling.LANCZOS), blur=16, offset=8)


BLACK_FADE = 0.45               # s häivytys mustaan tai mustasta (edellinen pois ennen kuin seuraava tulee)


def _fade_k(t: float, start: float, length: float = BLACK_FADE) -> float:
    return _smooth((t - start) / length)


def _black_tail(out: Image.Image, t: float, start: float, cards: list[Image.Image], hold: float) -> Image.Image:
    """Lopetus ilman ristikuvia: kuva häipyy mustaan, sitten jokainen logo mustalta esiin ja takaisin mustaan
    ennen seuraavaa (viimeinen jää näkyviin)."""
    if t < start:
        return out
    black = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    if t < start + BLACK_FADE:
        return Image.blend(out, black, _fade_k(t, start))
    at = start + BLACK_FADE
    for i, card in enumerate(cards):
        last = i == len(cards) - 1
        if t < at + BLACK_FADE:
            return Image.blend(black, card, _fade_k(t, at))
        if last or t < at + BLACK_FADE + hold:
            return card
        out_at = at + BLACK_FADE + hold
        if t < out_at + BLACK_FADE:
            return Image.blend(card, black, _fade_k(t, out_at))
        at = out_at + BLACK_FADE
    return black


def _tail_length(cards: int, hold: float) -> float:
    return BLACK_FADE + cards * BLACK_FADE + max(0, cards - 1) * (hold + BLACK_FADE) + (hold if cards else 0)


def _frames(brand: Brand, items: list[Item], photo: str | None, seconds: float = VIDEO_SECONDS,
            fps: int = VIDEO_FPS, style: str = "tumma", ending: bool = True, posters: tuple[str, ...] = ()):
    """Video: kuva ja tekstit. Julisteiden kanssa tekstit häipyvät, juliste tulee kuvan päälle ja häipyy.
    Lopuksi kuva häipyy mustaan ja radan ja seuran logot tulevat mustalta yksi kerrallaan."""
    vivid = style == "eloisa"
    clear = (_photo(photo) if vivid else _bw_photo(photo)) if photo else _background(brand)
    intro = SPONSOR_INTRO if photo else 0.0
    start = intro + (TEXT_START if photo else 0.2)
    logos = _end_cards(brand) if ending else []
    hold = END_CARD - BLACK_FADE
    tail_at = seconds - _tail_length(len(logos), hold) if logos else seconds
    shown = [p for p in (_poster_img(x) for x in posters) if p is not None]
    plan = []                                     # (tekstit pois, juliste sisään, juliste pois) aikoina
    at = tail_at - len(shown) * (BLACK_FADE + POSTER_SECONDS + BLACK_FADE) - (BLACK_FADE if shown else 0)
    text_out = at if shown else None
    at += BLACK_FADE
    for poster in shown:
        plan.append((poster, at, at + BLACK_FADE + POSTER_SECONDS))
        at += BLACK_FADE + POSTER_SECONDS + BLACK_FADE
    for i in range(int(seconds * fps)):
        t = i / fps
        if photo:
            img = _zoom_bg(clear, 1 + (ZOOM * 1.6 if vivid else ZOOM) * t / seconds)
            k = _smooth((t - intro) / DARKEN_SECONDS)
            img = _darken(img, k * (VIVID_DARK if vivid else 1.0))
            if k > 0 and not vivid:
                img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), BW_DARK * k)
        else:
            img = clear
        frame = img.convert("RGBA")
        gone = text_out is not None and t >= text_out + BLACK_FADE
        if not gone:
            for item in items:
                _place(frame, item, t - start - item.start)
            if text_out is not None and t >= text_out:              # tekstit häipyvät ennen julistetta
                frame = Image.blend(frame, img.convert("RGBA"), _fade_k(t, text_out))
        for poster, p_in, p_out in plan:                            # juliste kuvan päällä
            if p_in <= t < p_out + BLACK_FADE:
                k = _fade_k(t, p_in) * (1 - _fade_k(t, p_out))
                if k > 0:
                    im = poster.copy()
                    im.putalpha(im.getchannel("A").point(lambda a, k=k: int(a * k)))
                    frame.alpha_composite(im, ((WIDTH - im.width) // 2, (HEIGHT - im.height) // 2))
        yield _black_tail(frame.convert("RGB"), t, tail_at, logos, hold) if logos else frame.convert("RGB")


def _zoom_bg(img: Image.Image, factor: float) -> Image.Image:
    w, h = WIDTH / factor, HEIGHT / factor
    left, top = (WIDTH - w) / 2, (HEIGHT - h) / 2
    return img.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR, box=(left, top, left + w, top + h))


def _still(brand: Brand, items: list[Item], photo: str | None, style: str = "tumma") -> bytes:
    if photo and style == "eloisa":
        base = _darken(_photo(photo), VIVID_DARK)
    else:
        base = _bw_dark(_darken(_bw_photo(photo))) if photo else _background(brand)
    frame = base.convert("RGBA")
    for item in items:
        frame.alpha_composite(item.img, (item.x, item.y))
    return _png(frame.convert("RGB"))


def _story(brand: Brand, items: list[Item], name: str, caption: str, animate: bool, today: date | None,
           style: str = "tumma", posters: tuple[str, ...] = ()) -> Story:
    photo = _summer_photo(brand, today) if style == "eloisa" else _photo_path(brand, today)
    still = _still(brand, items, photo, style)
    if not animate:
        return Story(still, f"{name}.png", caption, still=still)
    data, ext = encode_video(_frames(brand, items, photo, style=style, posters=posters), crf=VIDEO_CRF)
    return Story(data, f"{name}.{ext}", caption, still=still)


def _slug(text: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", text.lower().translate(str.maketrans("äöå", "aoa"))).strip("-")[:40] or "isanta"


def feature_story(brand: Brand, s: Sponsor, course: str, period: str = "", animate: bool = True,
                  today: date | None = None, style: str = "tumma") -> Story:
    """Yhden väyläisännän esittely (viikkarikaudella vuorotellen). style: "tumma" tai "eloisa"."""
    caption = feature_caption(s, course, brand.club_name, period, brand.hashtag)
    return _story(brand, feature_items(brand, s, period), f"vaylaisanta-{s.hole}-{_slug(s.name)}", caption,
                  animate, today, style)


def _element(path: str, width: int) -> Image.Image | None:
    """Ahonkylän graafinen elementti (esim. kultaiset aallot), läpinäkyvät reunat rajattu. Puuttuva = None."""
    try:
        img = Image.open(path).convert("RGBA")
    except (OSError, ValueError):
        return None
    box = img.getchannel("A").getbbox()
    img = img.crop(box) if box else img
    return img.resize((width, max(1, round(img.height * width / img.width))), Image.Resampling.LANCZOS)


RECRUIT_LOGO_Y = 330            # radan logon yläreuna osissa 1 ja 2 (logo pysyy paikallaan, vain teksti vaihtuu)
RECRUIT_LOGO_W = 720


def _recruit_logo(brand: Brand) -> Image.Image | None:
    logo = _trimmed(brand.course_logo, 2000) if brand.course_logo else None
    if logo is None:
        return None
    return logo.resize((RECRUIT_LOGO_W, max(1, round(logo.height * RECRUIT_LOGO_W / logo.width))),
                       Image.Resampling.LANCZOS)


def _text_top(brand: Brand) -> int:
    logo = _recruit_logo(brand)
    return RECRUIT_LOGO_Y + (logo.height + 150 if logo is not None else 200)


def recruit_items(brand: Brand, contact: str = "", info: str = "") -> list[Item]:
    """Kumppanihaun osa 1 (info) radan logon alle: TUO BRÄNDISI RADALLE, OTA YHTEYTTÄ ja yhteystiedot."""
    rows = [(_words([("TUO BRÄNDISI", TEXT)], 96), 0), (_words([("RADALLE", brand.accent)], 124), 0),
            (_words([("OTA YHTEYTTÄ!", brand.accent)], 88), 110)]
    if contact:
        rows.append((_words([(contact, TEXT)], 48), 20))
    if info:
        rows.append((_words([("Lisätiedot: ", TEXT), (info, brand.accent)], 38), 30))
    items, y = [], _text_top(brand)
    for img, gap in rows:
        y += gap
        items.append(Item(img, (WIDTH - img.width) // 2, y, -5.0, "now"))
        y += img.height - 6
    return items


def _brand_text(parts: list[tuple[str, tuple]], size: int, font: str = "") -> Image.Image:
    """Teksti Ahonkylän fontilla (esim. Josefin Sans), jos tiedosto löytyy, muuten botin fontilla."""
    try:
        f = ImageFont.truetype(font, size) if font else None
    except OSError:
        f = None
    if f is None:
        return _words(parts, size)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    w = sum(probe.textlength(t, font=f) for t, _ in parts)
    while w > WIDTH - 2 * 60 and size > 30:
        size = int(size * 0.93)
        f = ImageFont.truetype(font, size)
        w = sum(probe.textlength(t, font=f) for t, _ in parts)
    asc, desc = f.getmetrics()
    pad = size // 3                           # ääkkösten pisteet ylärajan yli
    img = Image.new("RGBA", (math.ceil(w) + 4, asc + desc + pad + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x = 0.0
    for t, color in parts:
        d.text((x, pad), t, font=f, fill=tuple(color) + (255,))
        x += d.textlength(t, font=f)
    return _shadowed(img, blur=5, offset=3)


def recruit_part2(brand: Brand, font: str = "") -> Image.Image:
    """Kumppanihaun osa 2: VÄYLÄISÄNNYYS-julisteen tekstit radan logon alle läpinäkyvälle kerrokselle."""
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    y = _text_top(brand) + 60
    title = _brand_text([("VÄYLÄISÄNNYYS", brand.accent)], 112, font)
    layer.alpha_composite(title, ((WIDTH - title.width) // 2, y))
    y += title.height + 10
    line = _brand_text([("Brändisi esillä ", brand.accent), ("jokaisella kierroksella!", TEXT)], 54, font)
    layer.alpha_composite(line, ((WIDTH - line.width) // 2, y))
    return layer


# Kumppanihaun video osissa, ilman päällekkäisiä siirtymiä (edellinen pois ennen kuin seuraava tulee):
# osa 1 info → osa 2 julisteen tekstit samalla kuvalla → musta: Lakeuksen logo → Ahonkylän logo (aallot mustalla)
RECRUIT_PART1 = 5.0             # s osa 1 (info)
RECRUIT_PART2 = 4.6             # s osa 2 (sisään tulo mukaan lukien)
RECRUIT_LOGO = 2.0              # s Lakeuksen logo mustalla ennen vaihtoa


def recruit_frames(brand: Brand, items: list[Item], photo: str | None, font: str = "", waves: str = "",
                   seconds: float = VIDEO_SECONDS, fps: int = VIDEO_FPS, style: str = "eloisa"):
    vivid = style == "eloisa"
    base = (_photo(photo) if vivid else _bw_photo(photo)) if photo else _background(brand)
    part2 = recruit_part2(brand, font)
    logo = _recruit_logo(brand)
    black = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    deco = _element(waves, 520) if waves else None
    cards = []
    for path in (brand.logo_path, brand.course_logo):          # osa 3-1 Lakeus, osa 3-2 Ahonkylä
        card = _black_logo(path, 760)
        if card is not None:
            cards.append(card)
    wave_layer = black.copy()
    if deco is not None:
        wave_layer.paste(deco, (WIDTH - deco.width + 30, 1420), deco)
    F = BLACK_FADE
    t1_out = RECRUIT_PART1
    t2_in = t1_out + F
    t2_out = t2_in + RECRUIT_PART2
    t_black = t2_out + F
    for i in range(int(seconds * fps)):
        t = i / fps
        img = _zoom_bg(base, 1 + (ZOOM * 1.6 if vivid else ZOOM) * t / seconds)
        img = _darken(img, VIVID_DARK if vivid else 1.0).convert("RGBA")
        if logo is not None:                               # radan logo pysyy paikallaan osissa 1 ja 2
            img.alpha_composite(logo, ((WIDTH - logo.width) // 2, RECRUIT_LOGO_Y))
        if t < t2_in:                                      # osa 1 ja sen häivytys
            frame = img.copy()
            for item in items:
                frame.alpha_composite(item.img, (item.x, item.y))
            if t >= t1_out:
                frame = Image.blend(frame, img, _fade_k(t, t1_out))
            out = frame.convert("RGB")
        elif t < t2_out + F:                               # osa 2 samalla kuvalla, sitten mustaan
            k = _fade_k(t, t2_in)
            frame = img.copy()
            lay = part2 if k >= 1 else part2.copy()
            if k < 1:
                lay.putalpha(lay.getchannel("A").point(lambda a, k=k: int(a * k)))
            frame.alpha_composite(lay)
            out = frame.convert("RGB")
            if t >= t2_out:
                out = Image.blend(out, black, _fade_k(t, t2_out))
        else:                                              # osa 3: aallot mustalla ja logot vuorotellen
            at = t_black
            out = Image.blend(black, wave_layer, _fade_k(t, at))   # ilman logoja pelkät aallot
            if cards:
                first = cards[0].copy()
                if deco is not None:
                    first.paste(deco, (WIDTH - deco.width + 30, 1420), deco)
                out = Image.blend(black, first, _fade_k(t, at))
                if len(cards) > 1:
                    swap = at + F + RECRUIT_LOGO
                    second = cards[1].copy()
                    if deco is not None:
                        second.paste(deco, (WIDTH - deco.width + 30, 1420), deco)
                    if t >= swap:                          # logo pois (aallot jäävät), sitten seuraava logo
                        out = Image.blend(first, wave_layer, _fade_k(t, swap))
                    if t >= swap + F:
                        out = Image.blend(wave_layer, second, _fade_k(t, swap + F))
        yield out


def recruit_story(brand: Brand, contact: str = "", info: str = "", animate: bool = True, today: date | None = None,
                  style: str = "eloisa", font: str = "", waves: str = "") -> Story:
    """Kumppanihaun mainos (uudet väyläisännät), ei lukuja eikä kehuja. Video osissa: info → VÄYLÄISÄNNYYS →
    Lakeuksen logo → Ahonkylän logo (aallot mustalla). `font` = Ahonkylän fontti, `waves` = kultaiset aallot."""
    caption = recruit_caption(contact, info, brand.hashtag)
    items = recruit_items(brand, contact, info)
    logo = _recruit_logo(brand)
    if logo is not None:
        items = [Item(logo, (WIDTH - logo.width) // 2, RECRUIT_LOGO_Y, -5.0, "now")] + items
    photo = _summer_photo(brand, today)
    still = _still(brand, items, photo, style)
    items = items[1:] if logo is not None else items     # videossa logo piirretään taustan mukana
    if not animate:
        return Story(still, "vaylaisannaksi.png", caption, still=still)
    data, ext = encode_video(recruit_frames(brand, items, photo, font, waves, style=style), crf=VIDEO_CRF)
    return Story(data, f"vaylaisannaksi.{ext}", caption, still=still)


def weekly_story(brand: Brand, s: Sponsor, competition: str = "", animate: bool = True,
                 today: date | None = None, style: str = "tumma") -> Story:
    """"Tämän viikkokisan isäntänä: …" viikkariraportin yhteyteen."""
    return _story(brand, weekly_items(brand, s, competition), f"viikkarin-isanta-{_slug(s.name)}",
                  weekly_caption(s, competition, brand.hashtag), animate, today, style)


def annual_story(brand: Brand, sponsors: list[Sponsor], course: str, period: str = "", animate: bool = True,
                 today: date | None = None, style: str = "tumma", layout: str = "nimet") -> Story:
    """Vuosikooste: kaikki isännät yhdessä tarinassa."""
    caption = annual_caption(sponsors, course, brand.club_name, period, brand.hashtag)
    return _story(brand, annual_items(brand, sponsors, period, layout), "vaylaisannat", caption, animate, today, style)



# ------------------------------------------------------------------ #
# Nettisivun kortti (Ratakumppanit-sivu): 1080×1350 PNG
# ------------------------------------------------------------------ #
CARD_W, CARD_H = 1080, 1350
WEB_PAGE = "https://www.lakeusdiscgolf.com/valikko/ratakumppanit"


def _card_background(brand: Brand, today: date | None) -> Image.Image:
    """Kuva radalta 4:5-kokoon rajattuna ja tummennettuna (ylä- ja alareuna tummempia), tai tumma pohja."""
    photo = _photo_path(brand, today)
    if photo:
        img = ImageOps.fit(ImageOps.exif_transpose(Image.open(photo)).convert("L").convert("RGB"),
                           (CARD_W, CARD_H), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), BW_DARK)
    else:
        img = _background(brand).resize((CARD_W, CARD_H))
    shade = Image.new("L", (1, CARD_H))
    for y in range(CARD_H):
        t = y / CARD_H
        edge = max(0.0, 1 - min(t, 1 - t) * 4)
        shade.putpixel((0, y), int(255 * (0.64 + 0.24 * edge)))
    dark = Image.new("RGB", (CARD_W, CARD_H), (14, 14, 16))
    return Image.composite(dark, img, shade.resize((CARD_W, CARD_H))).convert("RGBA")


def web_card(brand: Brand, s: Sponsor, period: str = "", today: date | None = None) -> Story:
    """Väyläisännän kortti nettisivulle (sama ilme kuin Instagram-postauksissa). Ladataan sivulle käsin."""
    img = _card_background(brand, today)
    blocks = [_title(brand, "VÄYLÄ", "ISÄNNÄT" if s.many else "ISÄNTÄ", 104)]
    if period:
        blocks.append(_period(brand, period, 62))
    footer = _footer_logos(brand)
    logo = sponsor_logo(s.logo, 760, 360)
    hole = _hole(brand, s.hole, 76)
    top, bottom = 70, CARD_H - 60 - (footer.height if footer is not None else 0) - 30
    head_h = sum(b.height for b in blocks)
    room = bottom - top - head_h - hole.height - 80
    if logo.height > room:
        logo = logo.resize((max(1, round(logo.width * room / logo.height)), room), Image.Resampling.LANCZOS)
    y = top
    for b in blocks:
        img.alpha_composite(b, ((CARD_W - b.width) // 2, y))
        y += b.height
    rest = bottom - y - logo.height - hole.height
    y += max(30, rest // 2 - 20)
    img.alpha_composite(logo, ((CARD_W - logo.width) // 2, y))
    y += logo.height + 20
    img.alpha_composite(hole, ((CARD_W - hole.width) // 2, y))
    if footer is not None:
        img.alpha_composite(footer, ((CARD_W - footer.width) // 2, CARD_H - 60 - footer.height))
    data = _png(img.convert("RGB"))
    caption = f"{'Väyläisännät' if s.many else 'Väyläisäntä'}: {s.name} (väylä {s.hole}). Lataa kortti Ratakumppanit-sivulle: {WEB_PAGE}"
    return Story(data, f"vayla_{s.hole}_{_slug(s.name)}_nettisivu.png", caption, still=data)


def web_cards(brand: Brand, sponsors: list[Sponsor], period: str = "") -> list[Story]:
    return [web_card(brand, s, period) for s in sponsors]


# ------------------------------------------------------------------ #
# Reels-video (seuran aiempien väyläisäntävideoiden malli, ladataan käsin omalla musiikilla)
# ------------------------------------------------------------------ #
# Värikuva radalta, keskellä "VÄYLÄ 3" ja "VÄYLÄISÄNTÄNÄ", alareunassa vaalea lautapinta, jolla isännän
# logo omissa väreissään. Sitten radan logo mustalla ja lopuksi seuran logo mustalla. Ei ääntä.
REEL_SECONDS = 9.0
REEL_TEXT_Y = 1180               # "VÄYLÄ 3" -rivin yläreuna
REEL_BOARD_Y = 1500              # lautapinnan yläreuna
REEL_SCENES = (5.0, 7.0)         # radan logo alkaa, seuran logo alkaa
BOARD_PLANK = 54                 # lankun korkeus


def _wood_board(width: int, height: int, seed: int = 7) -> Image.Image:
    """Vaalea lautapinta (vaakalankut, syykuvio ja raot), piirretty ilman kuvatiedostoa."""
    import random

    rnd = random.Random(seed)
    board = Image.new("RGB", (width, height))
    d = ImageDraw.Draw(board)
    y = 0
    while y < height:
        base = (214 + rnd.randint(-10, 8), 168 + rnd.randint(-12, 8), 124 + rnd.randint(-12, 8))
        d.rectangle([0, y, width, y + BOARD_PLANK], fill=base)
        for _ in range(26):                                   # syyt: ohuet, hieman tummemmat aaltoviivat
            gy = y + rnd.randint(3, BOARD_PLANK - 3)
            amp, freq, phase = rnd.uniform(0.5, 2.2), rnd.uniform(0.004, 0.012), rnd.uniform(0, 6.3)
            shade = tuple(max(0, c - rnd.randint(10, 26)) for c in base)
            pts = [(x, gy + amp * math.sin(x * freq + phase)) for x in range(0, width + 20, 20)]
            d.line(pts, fill=shade, width=rnd.choice((1, 1, 2)))
        d.rectangle([0, y + BOARD_PLANK - 3, width, y + BOARD_PLANK], fill=(120, 86, 58))   # rako
        y += BOARD_PLANK
    board = board.filter(ImageFilter.GaussianBlur(0.7))
    shade = Image.linear_gradient("L").resize((width, height)).point(lambda v: int(v * 0.25))
    return Image.composite(Image.new("RGB", (width, height), (70, 50, 35)), board, shade)   # alaosa tummempi


def _summer_photo(brand: Brand, today: date | None) -> str | None:
    """Reels-videon kuva: kesäkuva (värikäs metsä), muuten mikä tahansa kuva."""
    import random

    if brand.photos:
        return random.choice(brand.photos)
    return _photo_path(brand, today)


def _black_logo(path: str, width: int) -> Image.Image | None:
    logo = _trimmed(path, width) if path else None
    if logo is None:
        return None
    frame = Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0))
    frame.paste(logo, ((WIDTH - logo.width) // 2, (HEIGHT - logo.height) // 2), logo)
    return frame


def reel_frames(brand: Brand, s: Sponsor, today: date | None = None, seconds: float = REEL_SECONDS,
                fps: int = VIDEO_FPS):
    photo = _summer_photo(brand, today)
    base = _photo(photo) if photo else _background(brand)
    board = _wood_board(WIDTH, HEIGHT - REEL_BOARD_Y)
    line1 = _words([("VÄYLÄ ", brand.accent), (str(s.hole), TEXT)], 128)
    line2 = _words([("VÄYLÄISÄNTINÄ" if s.many else "VÄYLÄISÄNTÄNÄ", TEXT)], 112)
    logo = _load_logo(s.logo)
    logo_img = None
    if logo is not None:
        room = (WIDTH - 2 * MARGIN, min(300, SAFE_BOTTOM - REEL_BOARD_Y - 40 + 120))
        k = min(room[0] / logo.width, room[1] / logo.height)
        logo_img = logo.resize((max(1, round(logo.width * k)), max(1, round(logo.height * k))), Image.Resampling.LANCZOS)
    course = _black_logo(brand.course_logo, 760)
    club = _black_logo(brand.logo_path, 760)
    ends = [im for im in (course, club) if im is not None]
    for i in range(int(seconds * fps)):
        t = i / fps
        frame = _zoom_bg(base, 1 + 0.06 * t / seconds).convert("RGBA")
        frame.paste(board, (0, REEL_BOARD_Y))
        for img, y, start in ((line1, REEL_TEXT_Y, -1.0), (line2, REEL_TEXT_Y + line1.height - 30, -1.0)):   # heti
            k = _smooth((t - start) / RISE)
            if k > 0:
                im = img if k >= 1 else img.copy()
                if k < 1:
                    im.putalpha(im.getchannel("A").point(lambda a, k=k: int(a * k)))
                frame.alpha_composite(im, ((WIDTH - img.width) // 2, y + round(30 * (1 - k))))
        if logo_img is not None:
            k = _smooth((t - 1.2) / 0.8)
            if k > 0:
                im = logo_img.copy()
                im.putalpha(im.getchannel("A").point(lambda a, k=k: int(a * k)))
                frame.alpha_composite(im, ((WIDTH - im.width) // 2,
                                           REEL_BOARD_Y + (min(HEIGHT, SAFE_BOTTOM + 120) - REEL_BOARD_Y - im.height) // 2))
        out = frame.convert("RGB")                                   # loppukuvat mustalla: rata, sitten seura
        yield _black_tail(out, t, REEL_SCENES[0], ends, REEL_SCENES[1] - REEL_SCENES[0] - 3 * BLACK_FADE)


def reel_video(brand: Brand, s: Sponsor, today: date | None = None) -> Story:
    """Väyläisännän Reels-video ilman ääntä (seuran aiempien videoiden malli). Musiikki lisätään Instagramissa."""
    data, ext = encode_video(reel_frames(brand, s, today), crf=VIDEO_CRF)
    caption = f"Väylä {s.hole} {'väyläisäntinä' if s.many else 'väyläisäntänä'} {s.name}. Kiitos tuesta!\n\n{brand.hashtag} #frisbeegolf #discgolf #väyläisäntä"
    return Story(data, f"vaylaisanta_reel_{s.hole}_{_slug(s.name)}.{ext}", caption)


# ------------------------------------------------------------------ #
# Viikkarin ennakko: aika, ilmoittautuneet, vapaat paikat, isäntä ja logo
# ------------------------------------------------------------------ #
def preview_items(brand: Brand, title: str, when: str, registered: int | None, max_players: int | None,
                  s: Sponsor | None) -> list[Item]:
    blocks = [(img, 0, "now", False) for img in _wrapped(title.upper(), 74, TEXT)]
    if when:
        blocks.append((_words([(when.upper(), brand.accent)], 62), 4, "now", False))
    if registered is not None:
        reg = f"Ilmoittautuneita {registered}" + (f" / {max_players}" if max_players else "")
        blocks.append((_words([(reg, TEXT)], 50), 40, "rise", False))
        if max_players:
            free = max(0, max_players - registered)
            text = f"Paikkoja vapaana {free}" if free else "Kisa on täynnä – jonoon mahtuu"
            blocks.append((_words([(text, brand.accent)], 50), -14, "rise", False))
    if s is not None:
        blocks += [(_words([("ISÄNTINÄ" if s.many else "ISÄNTÄNÄ", TEXT)], 54), 30, "rise", False),
                   (sponsor_logo(s.logo, 720, 300), 6, "pop", True),
                   (_hole(brand, s.hole, 60), 20, "rise", False)]
    blocks += [(_words([("TERVETULOA!", brand.accent)], 70), 30, "rise", False),
               (_words([("Ilmoittautuminen: discgolfmetrix.com", TEXT)], 34), 0, "rise", False)]
    return _stack(blocks, brand, top=SAFE_TOP)


def _wrapped(text: str, size: int, color) -> list[Image.Image]:
    """Pitkä otsikko kahdelle riville sanojen kohdalta (lyhyt yhdelle)."""
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    font = _font(size, True)
    if probe.textlength(text, font=font) <= WIDTH - 2 * MARGIN:
        return [_words([(text, color)], size)]
    words = text.split()
    best = min(range(1, len(words)), key=lambda i: abs(probe.textlength(" ".join(words[:i]), font=font)
                                                     - probe.textlength(" ".join(words[i:]), font=font)))
    return [_words([(" ".join(words[:best]), color)], size), _words([(" ".join(words[best:]), color)], size)]


def preview_caption(title: str, when: str, registered: int | None, max_players: int | None,
                    s: Sponsor | None, url: str = "", club_tag: str = "") -> str:
    lines = [f"{title} {when}".strip()]
    if registered is not None:
        lines.append(f"Kisaajia ilmoittautuneena: {registered}" +
                     (f", paikkoja vapaana: {max(0, max_players - registered)}." if max_players else "."))
        if max_players:
            lines.append(f"(Maksimimäärä kisaajille on {max_players}.)")
    if s is not None:
        lines += ["", f"Viikon {'kisaisäntinä' if s.many else 'kisaisäntänä'} {s.name} (väylä {s.hole}). Kiitos tuesta!"]
    lines += ["", "Tervetuloa!"]
    if url:
        lines.append(f"Ilmoittaudu: {url}")
    lines += ["", f"#frisbeegolf #discgolf #viikkokisat {club_tag}".strip()]
    return "\n".join(lines)


def weekly_preview_story(brand: Brand, title: str, when: str, registered: int | None, max_players: int | None,
                         s: Sponsor | None = None, url: str = "", animate: bool = True, today: date | None = None,
                         style: str = "tumma") -> Story:
    """Viikkarin ennakkotarina (kisapäivänä tai edellisenä päivänä). Linkki on saatetekstissä: Instagramin
    rajapinta ei osaa lisätä tarinaan linkkitarraa, joten sen voi lisätä käsin."""
    caption = preview_caption(title, when, registered, max_players, s, url, brand.hashtag)
    return _story(brand, preview_items(brand, title, when, registered, max_players, s), "viikkari-ennakko", caption,
                  animate, today, style)


# ------------------------------------------------------------------ #
# Vaalea vuosikooste somejulkaisuksi (1080×1350): logot omissa väreissään vaalealla pohjalla
# ------------------------------------------------------------------ #
POST_W, POST_H = 1080, 1350
LIGHT_VARIANTS = ("vaalea", "gradientti", "laatikko")
INK = (34, 34, 34)                       # tumma teksti vaalealla pohjalla
GOLD_DARK = (190, 140, 0)                # seuran kulta tummempana, jotta erottuu vaalealta


def _cover(path: str | None, w: int, h: int) -> Image.Image:
    """Kuva rajattuna ja skaalattuna täyttämään w×h (keskeltä). Ilman kuvaa vaalea harmaa."""
    try:
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGB") if path else None
    except (OSError, ValueError):
        img = None
    if img is None:
        return Image.new("RGB", (w, h), (205, 215, 205))
    return ImageOps.fit(img, (w, h), Image.Resampling.LANCZOS, centering=(0.5, 0.45))


def _ink_logo(img: Image.Image) -> Image.Image:
    """Valkoiset/vaaleat harmaat osat (esim. seuran logon teksti) tummiksi: logo näkyy vaalealla pohjalla."""
    hsv = img.convert("RGB").convert("HSV")
    _, sat, val = hsv.split()
    mask = ImageChops.multiply(sat.point(lambda v: 255 if v < 70 else 0), val.point(lambda v: 255 if v > 150 else 0))
    mask = ImageChops.multiply(mask, img.getchannel("A"))
    out = img.copy()
    out.paste(Image.new("RGBA", img.size, INK + (255,)), (0, 0), mask)
    return out


def _post_footer(brand: Brand, ink: bool, height: int = 96) -> Image.Image | None:
    logos = []
    for path in (brand.logo_path, brand.course_logo):
        logo = _trimmed(path, 600) if path else None
        if logo is not None:
            logo = logo.resize((max(1, round(logo.width * height / logo.height)), height), Image.Resampling.LANCZOS)
            logos.append(_ink_logo(logo) if ink else logo)
    if not logos:
        return None
    gap = 150
    w = sum(im.width for im in logos) + gap * (len(logos) - 1)
    out = Image.new("RGBA", (w, height), (0, 0, 0, 0))
    x = 0
    for im in logos:
        out.alpha_composite(im, (x, 0))
        x += im.width + gap
    return out


def _text_img(parts: list[tuple[str, tuple]], size: int, shadow: bool) -> Image.Image:
    font = _font(size, True)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    w = sum(probe.textlength(t, font=font) for t, _ in parts)
    asc, desc = font.getmetrics()
    img = Image.new("RGBA", (math.ceil(w) + 4, asc + desc + 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x = 0.0
    for t, color in parts:
        d.text((x, 0), t, font=font, fill=tuple(color) + (255,))
        x += d.textlength(t, font=font)
    return _shadowed(img, blur=5, offset=3) if shadow else img


def _logo_cells(sponsors: list[Sponsor], box: tuple[int, int, int, int]) -> list[tuple[Image.Image, int, int]]:
    """Logot ruudukkoon laatikon sisään: sarakemäärä valitaan niin, että logot ovat mahdollisimman suuria."""
    logos = [lg for lg in (_load_logo(s.logo) for s in sponsors) if lg is not None]
    if not logos:
        return []
    x0, y0, x1, y1 = box
    gap = 28
    best = None
    for cols in range(2, 6):
        rows = math.ceil(len(logos) / cols)
        cw = (x1 - x0 - gap * (cols - 1)) / cols
        ch = (y1 - y0 - gap * (rows - 1)) / rows
        if ch < 40:
            continue
        score = min(cw, ch * 2.2)                          # logot ovat yleensä leveitä
        if best is None or score > best[0]:
            best = (score, cols, rows, cw, ch)
    _, cols, rows, cw, ch = best
    grid_h = rows * ch + gap * (rows - 1)
    top = y0 + (y1 - y0 - grid_h) / 2
    out = []
    for i, logo in enumerate(logos):
        r, c = divmod(i, cols)
        in_row = min(cols, len(logos) - r * cols)          # vajaa viimeinen rivi keskelle
        left = x0 + (x1 - x0 - (in_row * cw + gap * (in_row - 1))) / 2
        # pinta-alan mukaan tasattu koko: neliömäiset logot eivät jää pieniksi leveiden rinnalla
        k = min(cw * 0.88 / logo.width, ch * 0.82 / logo.height,
                math.sqrt(cw * ch * 0.42 / (logo.width * logo.height)))
        img = logo.resize((max(1, round(logo.width * k)), max(1, round(logo.height * k))), Image.Resampling.LANCZOS)
        out.append((img, round(left + c * (cw + gap) + (cw - img.width) / 2),
                    round(top + r * (ch + gap) + (ch - img.height) / 2)))
    return out


def annual_post(brand: Brand, sponsors: list[Sponsor], course: str, period: str = "", variant: str = "vaalea",
                photo: str | None = None) -> Story:
    """KIITOS VÄYLÄISÄNNÄT somejulkaisuna (1080×1350): logot omissa väreissään vaalealla pohjalla.

    variant: vaalea = koko kuva vaalennettu, gradientti = taivas näkyy ylhäällä ja vaaleus kasvaa alaspäin,
    laatikko = sumennettu värikuva ja vaalea laatikko logoille (otsikko ja seuran logot kuvan päällä).
    """
    photo = photo or (brand.photos[0] if brand.photos else None)
    base = _cover(photo, POST_W, POST_H)
    white = Image.new("RGB", base.size, (255, 255, 255))
    if variant == "laatikko":
        img = base.filter(ImageFilter.GaussianBlur(10)).convert("RGBA")
        band = (0, 560, POST_W, 1130)
        img.alpha_composite(Image.new("RGBA", (POST_W, band[3] - band[1]), (250, 250, 250, 205)), (0, band[1]))
        dark_text = False
    else:
        if variant == "gradientti":
            mask = Image.linear_gradient("L").resize(base.size)          # 0 ylhäällä → 255 alhaalla
            mask = mask.point(lambda v: round(95 + v * 0.55))            # 37 % → 92 %
        else:
            mask = Image.new("L", base.size, 168)                        # 66 % vaalea
        img = Image.composite(white, base.filter(ImageFilter.GaussianBlur(2)), mask).convert("RGBA")
        band = (60, 470, POST_W - 60, 1150)
        dark_text = True
    ink, accent = (INK, GOLD_DARK) if dark_text else (TEXT, brand.accent)
    head = [_text_img([("KIITOS", ink)], 64, not dark_text),
            _text_img([("VÄYLÄ", ink), ("ISÄNNÄT", accent)], 104, not dark_text)]
    if period:
        a, _, b = period_text(period).partition("–")
        parts = [(a[:2], ink), (a[2:], accent)] + ([("–", ink), (b[:2], ink), (b[2:], accent)] if b else [])
        head.append(_text_img(parts, 56, not dark_text))
    y = 120 if dark_text else 150
    for i, part in enumerate(head):
        img.alpha_composite(part, ((POST_W - part.width) // 2, y))
        y += part.height + (4 if i == 0 else 14)
    if dark_text:
        band = (band[0], max(band[1], y + 50), band[2], band[3])
    for logo, x, yy in _logo_cells(sponsors, (band[0] + 50, band[1] + 40, band[2] - 50, band[3] - 40)):
        img.alpha_composite(logo, (x, yy))
    footer = _post_footer(brand, ink=dark_text)
    if footer is not None:
        img.alpha_composite(footer, ((POST_W - footer.width) // 2, POST_H - 90 - footer.height))
    caption = annual_caption(sponsors, course, brand.club_name, period, brand.hashtag)
    return Story(_png(img.convert("RGB")), f"vaylaisannat-{variant}.png", caption)
