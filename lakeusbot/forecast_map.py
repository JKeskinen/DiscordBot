"""Etelä-Pohjanmaan sääkartta viikko- ja viikonloppuennusteen taustaksi.

Kartta piirretään oikeista rajoista (assets/etela-pohjanmaa.json):
    kuntarajat      EuroGeographics / Eurostat GISCO LAU 2024 (1:1 000 000)
    kuntakeskukset  Maanmittauslaitos (CC BY 4.0)
    naapurit, järvet Natural Earth (public domain)

Kotiradan nasta (HOME_LATLON, Ahonkylä) piirretään oikeaan kohtaan. Kerrokset tehdään kerran
laatikkoa kohden ja muistetaan, joten videon jokainen ruutu vain yhdistää valmiit kerrokset.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

DATA_FILE = Path(__file__).parent / "assets" / "etela-pohjanmaa.json"
SOURCE_TEXT = "Kartta: EuroGeographics, MML"

NAVY: tuple[int, int, int] = (10, 22, 44)
NAVY_TOP: tuple[int, int, int] = (18, 38, 70)
LAND = (30, 62, 104, 255)
WATER = (16, 34, 62, 255)
BORDER = (110, 150, 200, 150)
NEIGHBOUR = (28, 52, 88, 150)
TOWN = (235, 240, 248)
BIG_TOWNS = ("Seinäjoki",)
LEFT_LABELS = ("Ilmajoki", "Lappajärvi", "Alavus")   # nimi pisteen vasemmalle (ei osu nastaan eikä naapuriin)


@lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def projection(box: tuple[int, int, int, int]) -> Projection:
    return Projection(box)


class Projection:
    """Pituus- ja leveyspiiri kuvan pikseleiksi niin, että maakunta mahtuu laatikkoon (x0, y0, x1, y1)."""

    def __init__(self, box: tuple[int, int, int, int]):
        rings = [r for m in load()["municipalities"] for r in m["rings"]]
        xs = [p[0] for r in rings for p in r]
        ys = [p[1] for r in rings for p in r]
        self.k = math.cos(math.radians((min(ys) + max(ys)) / 2))
        sx = (box[2] - box[0]) / ((max(xs) - min(xs)) * self.k)
        sy = (box[3] - box[1]) / (max(ys) - min(ys))
        self.s = min(sx, sy) * 0.98
        self.cx, self.cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        self.mx, self.my = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2

    def __call__(self, lon: float, lat: float) -> tuple[float, float]:
        return self.mx + (lon - self.cx) * self.k * self.s, self.my - (lat - self.cy) * self.s

    def ring(self, ring: list) -> list[tuple[float, float]]:
        return [self(x, y) for x, y in ring]


def background(size: tuple[int, int]) -> Image.Image:
    """Tumma pystyliukuväri."""
    w, h = size
    col = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(h - 1, 1)
        col.putpixel((0, y), tuple(int(NAVY_TOP[i] * (1 - t) + NAVY[i] * t) for i in range(3)))
    return col.resize((w, h)).convert("RGBA")


def isobars(size: tuple[int, int], center_y: float, extra: int = 0) -> Image.Image:
    """Koristeelliset painekäyrät (leveämpi kuin kuva, jotta niitä voi liu'uttaa videossa)."""
    w, h = size
    img = Image.new("RGBA", (w + extra, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for k in range(-7, 8):
        pts = [(x, center_y + k * 115 + 90 * math.sin(x / 260 + k * 0.6) + 40 * math.sin(x / 97))
               for x in range(-20, w + extra + 21, 10)]
        d.line(pts, fill=(120, 160, 210, 38), width=2)
    return img


@lru_cache(maxsize=4)
def map_layer(size: tuple[int, int], box: tuple[int, int, int, int], accent: tuple[int, int, int]) -> Image.Image:
    """Läpinäkyvä karttakerros: naapurimaakunnat himmeinä, maakunnan hehku, kunnat, järvet ja rajat."""
    data, proj = load(), projection(box)
    w, h = size
    out = Image.new("RGBA", size, (0, 0, 0, 0))

    nb = Image.new("RGBA", size, (0, 0, 0, 0))
    gn = ImageDraw.Draw(nb)
    for ring in data["neighbours"]:
        gn.polygon(proj.ring(ring), fill=NEIGHBOUR, outline=(70, 100, 140, 120))
    band = Image.new("L", size, 0)        # naapurit vain kartan korkeudelta, reunat pehmeinä
    ImageDraw.Draw(band).rectangle([0, box[1] - 60, w, box[3] + 40], fill=255)
    band = band.filter(ImageFilter.GaussianBlur(40))
    nb.putalpha(Image.composite(nb.getchannel("A"), Image.new("L", size, 0), band))
    out.alpha_composite(nb)

    glow = Image.new("RGBA", (w // 4, h // 4), (0, 0, 0, 0))     # hehku neljäsosakoossa (nopea sumennus)
    gg = ImageDraw.Draw(glow)
    for m in data["municipalities"]:
        for ring in m["rings"]:
            gg.polygon([(x / 4, y / 4) for x, y in proj.ring(ring)], fill=accent + (90,))
    out.alpha_composite(glow.filter(ImageFilter.GaussianBlur(4.5)).resize(size, Image.Resampling.BILINEAR))

    land = Image.new("RGBA", size, (0, 0, 0, 0))
    gl = ImageDraw.Draw(land)
    for m in data["municipalities"]:
        for ring in m["rings"]:
            gl.polygon(proj.ring(ring), fill=LAND)
    for ring in data["lakes"]:
        gl.polygon(proj.ring(ring), fill=WATER)
    for m in data["municipalities"]:
        for ring in m["rings"]:
            gl.line(proj.ring(ring) + proj.ring(ring[:1]), fill=BORDER, width=2)
    out.alpha_composite(land)
    return out


def _label(d: ImageDraw.ImageDraw, xy, text: str, font, fill, anchor: str) -> None:
    d.text(xy, text, font=font, fill=fill, anchor=anchor, stroke_width=4, stroke_fill=NAVY)


@lru_cache(maxsize=4)
def towns_layer(size: tuple[int, int], box: tuple[int, int, int, int]) -> Image.Image:
    """Kuntakeskukset pisteinä nimineen."""
    from .stories import _bfont

    proj = projection(box)
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    scale = (box[3] - box[1]) / 625              # nimien koko kartan koon mukaan (625 = viikkoennusteen kartta)
    for name, (lon, lat) in load()["towns"].items():
        x, y = proj(lon, lat)
        big = name in BIG_TOWNS
        r = 7 if big else 5
        d.ellipse([x - r, y - r, x + r, y + r], fill=TOWN)
        if big:
            _label(d, (x + 4, y + 14), name, _bfont("korostus", round(32 * scale)), TOWN, "lt")
        elif name in LEFT_LABELS:
            _label(d, (x - 12, y), name, _bfont("teksti", round(24 * scale)), TOWN, "rm")
        else:
            _label(d, (x + 12, y), name, _bfont("teksti", round(24 * scale)), TOWN, "lm")
    return img


def pin_layer(size: tuple[int, int], box: tuple[int, int, int, int], latlon: tuple[float, float], text: str,
              accent: tuple[int, int, int], drop: float = 1.0, pulse: float = -1.0) -> Image.Image:
    """Kotiradan nasta. drop 0..1 = putoaminen paikalleen, pulse 0..1 = laajeneva rengas (negatiivinen = ei)."""
    from .stories import _bfont

    x, y = projection(box)(latlon[1], latlon[0])
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if pulse >= 0:
        rr = 10 + 60 * pulse
        a = int(200 * (1 - pulse))
        d.ellipse([x - rr, y - rr * 0.45, x + rr, y + rr * 0.45], outline=accent + (a,), width=4)
    if drop <= 0:
        return img
    lift = (1 - drop) * 140
    alpha = int(255 * min(1.0, drop * 2))
    sh = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse([x - 16, y - 6, x + 16, y + 8], fill=(0, 0, 0, int(120 * drop)))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)))
    r = 22
    top = y - 62 - lift
    tip = y - lift
    d.polygon([(x - r * 0.8, top + r * 1.3), (x + r * 0.8, top + r * 1.3), (x, tip)], fill=accent + (alpha,))
    d.ellipse([x - r, top, x + r, top + 2 * r], fill=accent + (alpha,))
    d.ellipse([x - 8, top + r - 8, x + 8, top + r + 8], fill=NAVY + (alpha,))
    if text:
        scale = (box[3] - box[1]) / 625
        _label(d, (x - 30, top + r - 4), text, _bfont("otsikko", round(44 * scale)), accent + (alpha,), "rm")
    return img
