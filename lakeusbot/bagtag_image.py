"""Virtuaalisen bagtagin kuva (`/bagtag`).

Pyöreä tagi mustalla taustalla: tumma harjattu metalli, kultainen reunus ja
ripustusreikä, iso valkoinen numero (DejaVu Sans Bold), seuran logo numeron alla ja
valkoinen teksti "BAGTAG <vuosi>" (Orbitron Black, lähin vapaa fontti logon DISC GOLF
-tekstille). Kaikki tagit näyttävät
samalta, myös ykkönen (Juho 8.12.2026). Logoa käytetään alkuperäisenä: ei värjäystä,
ei läpinäkyvyyttä.

Ulkoasu hyväksyttiin mockupina (project files lakeusbot/bagtag/). Juho 8.12.2026: still-kuva,
ei animaatiota eikä L-elementtejä. Fontit ovat kansiossa lakeusbot/assets/fonts/.
"""
from __future__ import annotations

import io
import logging
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

log = logging.getLogger(__name__)

FONTS = Path(__file__).parent / "assets" / "fonts"
NUMBER_FONT = FONTS / "DejaVuSans-Bold.ttf"
TEXT_FONT = FONTS / "Orbitron-Black.ttf"
BACKGROUND = (17, 18, 20)   # musta tausta tagin ympärillä
WHITE = (242, 242, 242)
SIZE = 240     # valmiin kuvan leveys ja korkeus (px); Discord näyttää sen embedin pikkukuvana


@lru_cache(maxsize=16)
def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        log.warning("Fonttia ei löytynyt: %s", path)
        return ImageFont.load_default(size)


def _gradient(size: int, c1, c2, angle: float = 30) -> Image.Image:
    """Vino liukuväri c1 (vasen yläkulma) -> c2 (oikea alakulma)."""
    big = Image.linear_gradient("L").rotate(90).resize((size * 2, size * 2))
    big = big.rotate(-angle).crop((size // 2, size // 2, size // 2 + size, size // 2 + size))
    return Image.merge("RGB", [big.point(lambda v, a=a, b=b: int(a + (b - a) * v / 255)) for a, b in zip(c1, c2)])


def _metal(size: int, dark, light) -> Image.Image:
    base = _gradient(size, light, dark)
    noise = Image.effect_noise((max(size // 8, 1), size), 40).resize((size, size), Image.BILINEAR)
    base = ImageChops.blend(base, ImageChops.overlay(base, noise.convert("RGB")), 0.25)
    sheen = Image.new("L", (size, size), 0)
    ImageDraw.Draw(sheen).polygon(
        [(0, size * .30), (size, size * .02), (size, size * .16), (0, size * .44)], fill=38)
    sheen = sheen.filter(ImageFilter.GaussianBlur(size // 10))
    return Image.composite(Image.new("RGB", (size, size), (255, 255, 255)), base, sheen)


@lru_cache(maxsize=4)
def _logo(path: str) -> Image.Image | None:
    try:
        return Image.open(path).convert("RGBA") if path and Path(path).is_file() else None
    except OSError:
        log.warning("Seuran logoa ei voitu avata: %s", path)
        return None


def render_tag(number: int, season: int, logo_path: str = "", size: int = SIZE) -> Image.Image:
    """Piirtää tagin mustalle taustalle (RGB)."""
    S = size * 2                       # piirretään kaksinkertaisena ja pienennetään (pehmeät reunat)
    cx = cy = S // 2
    R = int(S * 0.47)
    face = _metal(S, (20, 21, 24), (70, 72, 78))
    rim = _metal(S, (170, 120, 0), (255, 236, 120))
    img = Image.new("RGBA", (S, S), BACKGROUND + (255,))
    hr, hy = int(S * 0.04), cy - R + int(S * 0.085)

    def disc(r: int) -> Image.Image:
        m = Image.new("L", (S, S), 0)
        d = ImageDraw.Draw(m)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
        d.ellipse((cx - hr, hy - hr, cx + hr, hy + hr), fill=0)
        return m

    shadow = disc(R).filter(ImageFilter.GaussianBlur(S // 60)).point(lambda v: v * 170 // 255)
    img.paste((0, 0, 0, 255), (int(S * .012), int(S * .02)), shadow)
    img.paste(rim, (0, 0), disc(R))
    img.paste(face, (0, 0), disc(R - int(S * 0.028)))
    ring = Image.new("L", (S, S), 0)
    rd = ImageDraw.Draw(ring)
    w = int(S * .012)
    rd.ellipse((cx - hr - w, hy - hr - w, cx + hr + w, hy + hr + w), fill=255)
    rd.ellipse((cx - hr, hy - hr, cx + hr, hy + hr), fill=0)
    img.paste(rim, (0, 0), ring)

    # Numero kaiverretun näköisenä
    d = ImageDraw.Draw(img)
    num = str(number)
    font = _font(NUMBER_FONT, int(S * (0.40 if len(num) == 1 else 0.34 if len(num) == 2 else 0.26)))
    bb = d.textbbox((0, 0), num, font=font)
    x = cx - (bb[2] - bb[0]) // 2 - bb[0]
    y = cy - int(S * 0.02) - (bb[3] - bb[1]) // 2 - bb[1]
    txt = Image.new("L", (S, S), 0)
    ImageDraw.Draw(txt).text((x, y), num, font=font, fill=255)
    hi = ImageChops.offset(txt, 4, 6).filter(ImageFilter.GaussianBlur(3))
    lo = ImageChops.offset(txt, -4, -6).filter(ImageFilter.GaussianBlur(3))
    img.paste((255, 255, 255, 255), (0, 0), ImageChops.subtract(hi, txt).point(lambda v: v * 90 // 255))
    img.paste((0, 0, 0, 255), (0, 0), ImageChops.subtract(lo, txt).point(lambda v: v * 200 // 255))
    img.paste(WHITE + (255,), (0, 0), txt)

    # Seuran logo alkuperäisenä numeron alla
    logo = _logo(logo_path)
    if logo is not None:
        lw = int(S * 0.46)
        lh = round(lw * logo.height / logo.width)
        img.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (cx - lw // 2, cy + int(S * 0.215)))
    label = f"BAGTAG {season}"
    small = _font(TEXT_FONT, int(S * 0.034))
    d.text((cx - d.textlength(label, font=small) / 2, cy + R - int(S * 0.098)), label, font=small, fill=WHITE)
    return img.convert("RGB").resize((size, size), Image.LANCZOS)


def tag_png(number: int, season: int, logo_path: str = "", size: int = SIZE) -> bytes:
    """Tagi PNG-tiedostona Discordiin."""
    buf = io.BytesIO()
    render_tag(number, season, logo_path, size).save(buf, "PNG")
    return buf.getvalue()
