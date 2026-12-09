"""Haaleat sääefektit kelitervehdysvideoon: aurinko, pilviharso, sade, lumi ja sumu.

Efektit piirretään neljäsosakoossa (270×480) ja suurennetaan videon kokoon.
Suurennus pehmentää reunat, joten tulos on utuinen eikä piirretyn näköinen.
Jokainen efekti on läpinäkyvä kerros, joka lisätään kuvan päälle.

    fx = WeatherEffect("lumi", seed=1)
    for n in range(frames):
        layer = fx.layer(n / fps)       # RGBA 1080×1920

Sääsymbolista (Ilmatieteen laitoksen WeatherSymbol3) efekti valitaan funktiolla
`sky_for_symbol`. Efektien voimakkuutta säädetään tämän tiedoston vakioista.
"""
from __future__ import annotations

import math
import os
import random
import weakref
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

WIDTH, HEIGHT = 1080, 1920
SCALE = 4                                   # efektit piirretään 1/4-koossa
W, H = WIDTH // SCALE, HEIGHT // SCALE

SUN_COLOR = (255, 220, 150)
SUN_ALPHA = 150                             # auringon hehkun voimakkuus (0–255)
CLOUD_COLOR = (235, 238, 242)
CLOUD_ALPHA = {"puolipilvi": 70, "pilvi": 120, "sade": 110, "lumi": 90, "sumu": 150}
RAIN_DROPS, RAIN_ALPHA = 160, 95
SNOW_FLAKES, SNOW_ALPHA = 140, 210

SKIES = ("aurinko", "puolipilvi", "pilvi", "sade", "lumi", "sumu")


def sky_for_symbol(symbol: int | None) -> str:
    """WeatherSymbol3 -> efekti. Tuntematon -> puolipilvi."""
    if symbol is None:
        return "puolipilvi"
    if symbol == 1:
        return "aurinko"
    if symbol == 2:
        return "puolipilvi"
    if symbol == 3:
        return "pilvi"
    if symbol in (91, 92):
        return "sumu"
    if 41 <= symbol <= 53:
        return "lumi"
    return "sade"                           # vesi-, räntä- ja ukkossateet


def icon_for_symbol(symbol: int | None) -> str:
    """WeatherSymbol3 -> sääkuvake. Kuin sky_for_symbol, mutta räntä ja ukkonen saavat omat kuvakkeensa."""
    if symbol is not None and 61 <= symbol <= 64:
        return "ukkonen"
    if symbol is not None and 71 <= symbol <= 83:
        return "räntä"
    return sky_for_symbol(symbol)


@lru_cache(maxsize=4)
def _noise(width: int, height: int, seed: int) -> Image.Image:
    """Pehmeä pilvikohina (L-kuva): satunnaistasoja eri mittakaavoissa päällekkäin."""
    rnd = random.Random(seed)
    out = Image.new("L", (width, height), 0)
    for cells, weight in ((4, 0.5), (9, 0.3), (20, 0.2)):
        cols = cells * width // height + 2
        small = Image.new("L", (cols, cells + 2))
        small.putdata([rnd.randint(0, 255) for _ in range(cols * (cells + 2))])
        layer = small.resize((width, height), Image.Resampling.BICUBIC)
        out = ImageChops.add(out, layer.point(lambda v, w=weight: int(v * w)))
    return out.filter(ImageFilter.GaussianBlur(3))


def _cloud_mask(width: int, height: int, seed: int, cover: float) -> Image.Image:
    """Kohinasta pilvimaski: `cover` 0–1 kertoo, kuinka suuri osa taivaasta on pilveä."""
    noise = _noise(width, height, seed)
    cut = int(255 * (1 - cover) * 0.6)
    return noise.point(lambda v: 0 if v < cut else min(255, int((v - cut) * 255 / max(1, 255 - cut))))


class WeatherEffect:
    """Yhden säätyypin animoitu kerros."""

    def __init__(self, sky: str, seed: int = 7):
        self.sky = sky if sky in SKIES else "puolipilvi"
        rnd = random.Random(seed)
        self.cloud_alpha = CLOUD_ALPHA.get(self.sky, 0)
        cover = {"puolipilvi": 0.45, "pilvi": 0.85, "sade": 0.9, "lumi": 0.8, "sumu": 1.0}.get(self.sky, 0)
        if self.cloud_alpha:
            # Kaksi kertaa leveämpi maski, jota liu'utetaan vaakasuunnassa.
            self.clouds = _cloud_mask(W * 2, H, seed, cover)
            if self.sky != "sumu":
                # Pilviharso yläosaan, häivytys alaspäin
                fade = Image.linear_gradient("L").resize((1, H)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                fade = fade.point(lambda v: int(v * 0.9 + 25)).resize((W * 2, H))
                self.clouds = ImageChops.multiply(self.clouds, fade)
        self.sun = self.sky in ("aurinko", "puolipilvi")
        self.drops = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(2.5, 4.5), rnd.uniform(0.6, 1.0))
                      for _ in range(RAIN_DROPS if self.sky == "sade" else 0)]
        self.flakes = [(rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(0.25, 0.7), rnd.uniform(0.4, 1.2),
                        rnd.uniform(0, math.tau), rnd.uniform(0.45, 1.0))
                       for _ in range(SNOW_FLAKES if self.sky == "lumi" else 0)]

    # -------------------------------------------------------------- #
    def _sun(self, t: float) -> Image.Image:
        """Lämmin hehku oikeasta yläkulmasta, hengittää hitaasti."""
        glow = _sun_glow()
        k = 0.82 + 0.18 * math.sin(t * 1.3)
        return glow.point(lambda a: int(a * k)) if k < 1 else glow

    def layer(self, t: float, sun_at: tuple[float, float] | None = None) -> Image.Image:
        """Efektikerros hetkellä t (sekunteina), RGBA videon koossa.

        sun_at: auringon paikka kuvassa (videon pikseleinä). Silloin hehku ja valonsäteet
        lähtevät kuvan omasta auringosta; muuten hehku tulee oikeasta yläkulmasta.
        """
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if self.sun and sun_at is not None:
            img = Image.alpha_composite(img, _sunbeams(t, sun_at[0] / SCALE, sun_at[1] / SCALE))
        elif self.sun:
            glow = Image.new("RGBA", (W, H), SUN_COLOR + (0,))
            glow.putalpha(self._sun(t))
            img = Image.alpha_composite(img, glow)
        if self.cloud_alpha:
            speed = 2.0 if self.sky == "sumu" else 5.0      # pikseliä sekunnissa (1/4-koossa)
            x = (t * speed) % W                              # liukuluku: siirto alipikselitarkasti
            mask = _shift(self.clouds, x, 0).point(lambda v: v * self.cloud_alpha // 255)
            cloud = Image.new("RGBA", (W, H), CLOUD_COLOR + (0,))
            cloud.putalpha(mask)
            img = Image.alpha_composite(img, cloud)
        img = img.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
        if self.drops or self.flakes:
            # Hiukkaset piirretään täydessä koossa, jotta ne liikkuvat tasaisesti (ei 4 px:n hyppyjä),
            # ja pehmennetään kevyesti, ettei pienten pisteiden muoto välky ruudusta toiseen.
            particles = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            d = ImageDraw.Draw(particles)
            s = SCALE
            for x0, y0, speed, a in self.drops:
                y = ((y0 + t * speed * 60) % (H + 20) - 10) * s
                x = ((x0 - t * 25) % W) * s
                d.line([(x, y), (x - 1.2 * s, y + speed * 2.4 * s)], fill=(220, 228, 240, int(RAIN_ALPHA * a)), width=3)
            for x0, y0, speed, size, phase, a in self.flakes:
                y = ((y0 + t * speed * 25) % (H + 6) - 3) * s
                x = ((x0 + math.sin(t * 0.9 + phase) * 4) % W) * s
                r = size * s
                d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, int(SNOW_ALPHA * a)))
            img = Image.alpha_composite(img, particles.filter(ImageFilter.GaussianBlur(1.6)))
        return img


def _shift(img: Image.Image, x: float, y: float) -> Image.Image:
    """W×H-ikkuna kohdasta (x, y) liukulukutarkkuudella (bilineaarinen interpolointi).

    Kokonaislukurajaus hyppäisi 1/4-koossa neljä videopikseliä kerrallaan, mikä näkyy nykimisenä.
    """
    return img.transform((W, H), Image.Transform.AFFINE, (1, 0, x, 0, 1, y), Image.Resampling.BILINEAR)


@lru_cache(maxsize=1)
def _sun_glow() -> Image.Image:
    """Säteittäinen hehku (L-kuva) oikeassa yläkulmassa, 1/4-koossa."""
    glow = Image.new("L", (W, H), 0)
    cx, cy, r = W * 0.85, H * 0.08, W * 1.1
    px = glow.load()
    for y in range(H):
        for x in range(W):
            dist = math.hypot(x - cx, y - cy) / r
            if dist < 1:
                px[x, y] = int(SUN_ALPHA * (1 - dist) ** 2.2)
    return glow.filter(ImageFilter.GaussianBlur(4))


@lru_cache(maxsize=1)
def _beam_sources() -> tuple[Image.Image, Image.Image]:
    """Keskitetty hehku ja valonsäteet kaksinkertaiselle pohjalle (L-kuvat, 1/4-koossa)."""
    rnd = random.Random(11)
    cx, cy = W, H                                     # keskipiste 2W×2H-kuvassa
    glow = Image.new("L", (W * 2, H * 2), 0)
    d = ImageDraw.Draw(glow)
    for r, a in ((W * 0.9, 40), (W * 0.5, 70), (W * 0.25, 120), (W * 0.08, 230)):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=a)
    glow = glow.filter(ImageFilter.GaussianBlur(W * 0.08))
    rays = Image.new("L", (W * 2, H * 2), 0)
    d = ImageDraw.Draw(rays)
    length = H * 1.4
    for _ in range(26):
        ang = rnd.uniform(0, math.tau)
        spread = math.radians(rnd.uniform(0.8, 2.6))
        a = rnd.randint(12, 32)
        d.polygon([(cx, cy),
                   (cx + length * math.cos(ang - spread), cy + length * math.sin(ang - spread)),
                   (cx + length * math.cos(ang + spread), cy + length * math.sin(ang + spread))], fill=a)
    # Säteet hiipuvat etäisyyden mukana
    falloff = Image.radial_gradient("L").resize((W * 2, H * 2)).point(lambda v: int(max(0, 255 - v * 1.6)))
    rays = ImageChops.multiply(rays.filter(ImageFilter.GaussianBlur(2.5)), falloff)
    return glow, rays


def _sunbeams(t: float, x: float, y: float) -> Image.Image:
    """Auringon hehku ja hitaasti kääntyvät, väreilevät valonsäteet pisteestä (x, y) (1/4-koossa)."""
    glow, rays = _beam_sources()
    rays = rays.rotate(math.sin(t * 0.35) * 4, resample=Image.Resampling.BILINEAR, center=(W, H))
    k = 0.75 + 0.25 * math.sin(t * 1.1)
    mask = ImageChops.add(glow, rays.point(lambda v: int(v * k)))
    mask = _shift(mask, W - x, H - y)                # alipikselitarkka rajaus, ei nykäyksiä
    out = Image.new("RGBA", (W, H), SUN_COLOR + (0,))
    out.putalpha(mask.point(lambda v: v * SUN_ALPHA // 150))
    return out


# ------------------------------------------------------------------ #
# Kelitervehdys seuran kuvalla: efektit kuvan omassa koordinaatistossa
# ------------------------------------------------------------------ #
# Nämä tekevät kesä- ja talvikuvasta mockupin mukaisen: värisävy sään mukaan, valonsäteet
# kuvan omasta auringosta, pilvet vain taivaan alueella (puiden takana) ja pehmeät
# lumihiutaleet tai sadepisarat. Kaikki liike on alle pikselin tarkkaa, jotta 60 kuvan
# sekunnissa video on sulava.

_SHIFTED: dict[int, tuple[weakref.ref, dict]] = {}


def paste_f(dst: Image.Image, im: Image.Image, x: float, y: float) -> None:
    """alpha_composite liukulukukohtaan: kokonaisosa siirtona, murto-osa bikuubisella uudelleennäytteistyksellä.

    Sama kuva samalla murto-osalla (esim. paikallaan oleva teksti) siirretään vain kerran: tulos
    muistetaan niin kauan kuin kuva on olemassa."""
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = round(x - ix, 2), round(y - iy, 2)
    if fx >= 1:
        ix, fx = ix + 1, 0.0
    if fy >= 1:
        iy, fy = iy + 1, 0.0
    if fx >= 0.01 or fy >= 0.01:
        entry = _SHIFTED.get(id(im))
        if entry is None or entry[0]() is not im:
            if len(_SHIFTED) > 64:
                for k in [k for k, (ref, _) in _SHIFTED.items() if ref() is None]:
                    del _SHIFTED[k]
            entry = (weakref.ref(im), {})
            _SHIFTED[id(im)] = entry
        done = entry[1].get((fx, fy))
        if done is None:
            bb = im.getbbox(alpha_only=True)        # vain näkyvä osa siirretään (tekstikerrokset ovat ruudun levyisiä)
            if bb is None:
                entry[1][fx, fy] = done = (None, 0, 0)
            else:
                left, top = max(bb[0] - 2, 0), max(bb[1] - 2, 0)
                part = im.crop((left, top, min(bb[2] + 2, im.width), min(bb[3] + 2, im.height)))
                part = part.transform(part.size, Image.Transform.AFFINE, (1, 0, -fx, 0, 1, -fy),
                                      resample=Image.Resampling.BICUBIC)
                entry[1][fx, fy] = done = (part, left, top)
        part, left, top = done
        if part is not None:
            dst.alpha_composite(part, (ix + left, iy + top))
        return
    dst.alpha_composite(im, (ix, iy))


def sky_mask(img: Image.Image) -> Image.Image:
    """Sininen taivas kuvasta (L-kuva): sininen kanava selvästi punaista suurempi ja kirkas."""
    r, _, b = img.convert("RGB").split()
    m = Image.eval(ImageChops.subtract(b, r), lambda v: 255 if v > 55 else 0)
    m = ImageChops.multiply(m, Image.eval(b, lambda v: 255 if v > 120 else 0))
    return m.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(4))


def grade(img: Image.Image, sky: str, sun: tuple[float, float] | None = None) -> Image.Image:
    """Värisävy sään mukaan: aurinko lämmin, pilvinen viileä ja haalea, lumi kylmä ja kalpea.

    Pilvisellä säällä kuvan oma aurinko (sun, pikseleinä) pehmennetään pois.
    """
    from PIL import ImageEnhance, ImageOps

    img = img.convert("RGB")
    if sky in ("aurinko", "puolipilvi"):
        warm = Image.new("RGB", img.size, (255, 196, 120))
        img = Image.blend(img, ImageChops.soft_light(img, warm), 0.35)
        return ImageEnhance.Color(img).enhance(1.08)
    if sun is not None:
        r = 110
        soft = ImageEnhance.Brightness(img.filter(ImageFilter.GaussianBlur(30))).enhance(0.85)
        m = Image.new("L", img.size, 0)
        m.paste(ImageOps.invert(Image.radial_gradient("L").resize((2 * r, 2 * r))), (int(sun[0] - r), int(sun[1] - r)))
        img = Image.composite(soft, img, m)
    if sky == "lumi":
        img = ImageEnhance.Color(img).enhance(0.35)
        img = Image.blend(img, Image.new("RGB", img.size, (200, 215, 235)), 0.22)
        return ImageEnhance.Brightness(img).enhance(1.04)
    img = ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(0.55)).enhance(0.85)
    return Image.blend(img, Image.new("RGB", img.size, (150, 160, 175)), 0.18)


@lru_cache(maxsize=1)
def _photo_rays() -> Image.Image:
    from PIL import ImageOps

    size, rnd = 2600, random.Random(3)
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    c = size / 2
    for _ in range(22):
        a, w = math.radians(rnd.uniform(-10, 190)), math.radians(rnd.uniform(0.6, 2.2))   # enimmäkseen alas puiden läpi
        d.polygon([(c, c), (c + math.cos(a - w) * c, c + math.sin(a - w) * c),
                   (c + math.cos(a + w) * c, c + math.sin(a + w) * c)], fill=rnd.randint(40, 110))
    m = m.filter(ImageFilter.GaussianBlur(14))
    return ImageChops.multiply(m, ImageOps.invert(Image.radial_gradient("L").resize((size, size))))


@lru_cache(maxsize=1)
def _photo_glow() -> Image.Image:
    from PIL import ImageOps

    return ImageOps.invert(Image.radial_gradient("L").resize((700, 700))).point(lambda v: int(255 * (v / 255) ** 3.2))


def sun_light(sun: tuple[float, float], t: float, strength: float, size: tuple[int, int] = (WIDTH, HEIGHT)) -> Image.Image:
    """Valonsäteet ja hehku kuvan auringon kohdalla (RGB, screen-sekoitukseen kuvan päälle)."""
    rays, glow = _photo_rays(), _photo_glow()
    sx, sy = sun
    layer = Image.new("L", size, 0)
    pulse = 0.8 + 0.2 * math.sin(t * 1.7)
    r = rays.rotate(math.sin(t * 0.5) * 2.5, resample=Image.Resampling.BILINEAR).point(lambda v: int(v * strength * pulse))
    layer.paste(r, (int(sx - rays.width / 2), int(sy - rays.height / 2)))
    g = glow.point(lambda v: int(v * strength * (0.85 + 0.15 * math.sin(t * 2.3))))
    box = (int(sx - 350), int(sy - 350), int(sx + 350), int(sy + 350))
    layer.paste(ImageChops.lighter(layer.crop(box), g), box[:2])
    return Image.merge("RGB", (layer, layer.point(lambda v: int(v * 0.88)), layer.point(lambda v: int(v * 0.62))))


@lru_cache(maxsize=16)
def _cloud(w: int, h: int, seed: int, shade: int = 255, alpha: int = 150) -> Image.Image:
    """Pehmeä pilvi: päällekkäisiä ellipsejä sumennettuna (RGBA)."""
    rnd = random.Random(seed)
    pad = 60
    im = Image.new("L", (w + 2 * pad, h + 2 * pad), 0)
    d = ImageDraw.Draw(im)
    for _ in range(9):
        cw, ch = rnd.uniform(0.3, 0.55) * w, rnd.uniform(0.45, 0.9) * h
        cx, cy = rnd.uniform(cw / 2, w - cw / 2), rnd.uniform(h * 0.35, h - ch / 2)
        d.ellipse([pad + cx - cw / 2, pad + cy - ch / 2, pad + cx + cw / 2, pad + cy + ch / 2], fill=alpha)
    d.rectangle([pad + w * 0.1, pad + h * 0.7, pad + w * 0.9, pad + h], fill=alpha)
    out = Image.new("RGBA", im.size, (shade, shade, shade, 0))
    out.putalpha(im.filter(ImageFilter.GaussianBlur(26)))
    return out


class SkyClouds:
    """Pilvet, jotka ajelehtivat vain taivaan alueella (sky_mask), eli puiden takana."""

    def __init__(self, sky: str, seed: int = 5):
        rnd = random.Random(seed)
        n = {"puolipilvi": 4, "pilvi": 7, "lumi": 7, "sade": 8, "sumu": 6}.get(sky, 0)
        shade = {"lumi": 238, "sade": 200}.get(sky, 245)
        alpha = {"puolipilvi": 170, "pilvi": 215, "lumi": 210, "sade": 225}.get(sky, 210)
        self.items = []
        for i in range(n):
            w = int(rnd.uniform(600, 1000))
            self.items.append((_cloud(w, int(w * 0.45), seed * 13 + i, shade, alpha), rnd.uniform(-w, WIDTH),
                               rnd.uniform(-80, 1250), rnd.uniform(14, 30)))
        self.veil = sky in ("pilvi", "lumi", "sade", "sumu")        # ohut pilviharso sinisen päälle
        self._cache: dict[tuple[int, int], Image.Image] = {}

    # Pilvet liikkuvat vain vaakasuunnassa. Alipikselisiirretyt versiot lasketaan kerran
    # (SUB kpl / pilvi) ja käytetään uudelleen joka ruudussa: pilvet ovat valmiiksi sumeita,
    # joten 1/SUB pikselin porrastus ei näy, mutta laskenta on moninkertaisesti nopeampaa.
    SUB = 4

    def _shifted(self, i: int, im: Image.Image, q: int, y: float) -> Image.Image:
        key = (i, q)
        out = self._cache.get(key)
        if out is None:
            fx, fy = q / self.SUB, y - math.floor(y)
            out = im if fx < 0.01 and fy < 0.01 else im.transform(
                im.size, Image.Transform.AFFINE, (1, 0, -fx, 0, 1, -fy), resample=Image.Resampling.BICUBIC)
            self._cache[key] = out
        return out

    @property
    def visible(self) -> bool:
        return bool(self.items) or self.veil

    def layer(self, t: float, sky: Image.Image) -> Image.Image:
        lay = Image.new("RGBA", sky.size, (214, 220, 228, 150) if self.veil else (0, 0, 0, 0))   # ohut pilviharso
        for i, (im, x0, y, v) in enumerate(self.items):
            span = sky.width + im.width
            x = round(((x0 + v * t + im.width) % span - im.width) * self.SUB)     # 1/SUB pikselin tarkkuus
            lay.alpha_composite(self._shifted(i, im, x % self.SUB, y), (x // self.SUB, math.floor(y)))
        lay.putalpha(ImageChops.multiply(lay.getchannel("A"), sky))
        return lay


class Particles:
    """Lumihiutaleet tai sadepisarat pehmeinä spriteinä, sijoitus neljäsosapikselin tarkkuudella."""

    SUB = 4

    def __init__(self, sky: str, seed: int = 11):
        rnd = random.Random(seed)
        self.rain = sky == "sade"
        self.sizes = [1.0, 1.4, 1.8] if self.rain else [1.6, 2.2, 3.0, 3.8, 4.8, 6.0]
        n = {"lumi": 220, "sade": 260}.get(sky, 0)
        self.sprites = {(si, ox, oy): self._sprite(r, ox / self.SUB, oy / self.SUB)
                        for si, r in enumerate(self.sizes) for ox in range(self.SUB) for oy in range(self.SUB)} if n else {}
        self.items = []
        for _ in range(n):
            si = min(int(rnd.random() ** 1.6 * len(self.sizes)), len(self.sizes) - 1)
            depth = (si + 1) / len(self.sizes)                     # isompi = lähempänä = nopeampi
            speed = (900 + 700 * depth) if self.rain else (45 + 120 * depth)
            self.items.append((rnd.uniform(0, WIDTH), rnd.uniform(0, HEIGHT), si, speed + rnd.uniform(-10, 10),
                               0.0 if self.rain else rnd.uniform(10, 26) * depth, rnd.uniform(0.35, 0.9),
                               rnd.uniform(0, math.tau), (60 if self.rain else 10) * depth))

    def _sprite(self, r: float, ox: float, oy: float) -> Image.Image:
        k = 8
        w = int(math.ceil(r * 2 + 4))
        h = w * 6 if self.rain else w
        big = Image.new("L", (w * k, h * k), 0)
        c = w / 2
        d = ImageDraw.Draw(big)
        if self.rain:
            d.rounded_rectangle([(c + ox - r / 2) * k, (oy + 2) * k, (c + ox + r / 2) * k, (h - 2 + oy) * k],
                                radius=r * k / 2, fill=150)
        else:
            d.ellipse([(c + ox - r) * k, (c + oy - r) * k, (c + ox + r) * k, (c + oy + r) * k], fill=235)
        a = big.resize((w, h), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(r * 0.25))
        im = Image.new("RGBA", (w, h), (255, 255, 255, 0))
        im.putalpha(a)
        return im

    def draw(self, frame: Image.Image, t: float) -> None:
        span = HEIGHT + 60
        for x0, y0, si, v, amp, sway, phase, drift in self.items:
            y = (y0 + v * t) % span - 30
            x = (x0 + drift * t + math.sin(t * sway + phase) * amp) % WIDTH
            ix, iy = math.floor(x), math.floor(y)
            spr = self.sprites[si, int((x - ix) * self.SUB), int((y - iy) * self.SUB)]
            frame.alpha_composite(spr, (ix - spr.width // 2, iy - spr.height // 2))


# ------------------------------------------------------------------ #
# Animoitu sääkuvake (iso lämpötilan vieressä ja pieni tuntiennusteessa)
# ------------------------------------------------------------------ #
ICON = 260


def _icon_cloud(d: ImageDraw.ImageDraw, cx: float, cy: float, s: float, fill) -> None:
    d.ellipse([cx - s * 0.55, cy - s * 0.05, cx - s * 0.05, cy + s * 0.38], fill=fill)
    d.ellipse([cx - s * 0.30, cy - s * 0.32, cx + s * 0.22, cy + s * 0.30], fill=fill)
    d.ellipse([cx + s * 0.02, cy - s * 0.14, cx + s * 0.52, cy + s * 0.36], fill=fill)
    d.rounded_rectangle([cx - s * 0.55, cy + s * 0.10, cx + s * 0.52, cy + s * 0.38], radius=s * 0.14, fill=fill)


def _icon_sun(d: ImageDraw.ImageDraw, cx: float, cy: float, s: float, t: float, color) -> None:
    r = s * 0.24
    for i in range(8):
        a = math.radians(i * 45 + t * 25)
        r1, r2 = r * 1.35, r * (1.75 + 0.08 * math.sin(t * 3 + i))
        d.line([(cx + math.cos(a) * r1, cy + math.sin(a) * r1), (cx + math.cos(a) * r2, cy + math.sin(a) * r2)],
               fill=color, width=int(s * 0.05))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)


# Sääkuvakkeet ovat samat kaikissa videoissa: kunkin sään ja koon ruudut piirretään kerran ja
# tallennetaan PNG-kuviksi (ICON_CACHE_DIR, oletus data/cache/ikonit). Seuraavat videot vain
# lukevat valmiin ruudun ja liittävät sen videon päälle. Muuta ICON_VERSION, jos kuvakkeet muuttuvat.
ICON_VERSION = 1
ICON_FPS = 30


def _icon_dir() -> Path:
    return Path(os.environ.get("ICON_CACHE_DIR") or "data/cache/ikonit")


@lru_cache(maxsize=128)
def _icon_file(path: str) -> Image.Image | None:
    try:
        with Image.open(path) as im:
            return im.convert("RGBA")
    except (OSError, ValueError):
        return None


def icon_frame(sky: str, t: float, accent: tuple[int, int, int] = (255, 205, 0), size: int = ICON) -> Image.Image:
    """Sääkuvake hetkellä t valmiista ruudusta. Puuttuva ruutu piirretään ja tallennetaan."""
    n = round(t * ICON_FPS)
    folder = _icon_dir() / f"v{ICON_VERSION}-{sky}-{size}-{accent[0]:02x}{accent[1]:02x}{accent[2]:02x}"
    path = folder / f"{n:05d}.png"
    if path.is_file() and (im := _icon_file(str(path))) is not None:
        return im
    im = icon(sky, n / ICON_FPS, accent, size)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.png")
        im.save(tmp, "PNG", compress_level=1)
        os.replace(tmp, path)
    except OSError:
        pass                                     # tallennus ei onnistunut: kuvake silti videoon
    return im


def icon(sky: str, t: float, accent: tuple[int, int, int] = (255, 205, 0), size: int = ICON) -> Image.Image:
    """Sääkuvake hetkellä t: aurinko pyörii, pilvi kelluu, pisarat ja hiutaleet putoavat."""
    S = 2 * max(size, 80)                          # piirretään tuplakokoon ja pienennetään (pehmeät reunat)
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    white = (250, 250, 248, 255)
    sun = accent + (255,)
    bob = math.sin(t * 1.6) * S * 0.015
    if sky == "aurinko":
        _icon_sun(d, S / 2, S / 2, S, t, sun)
    elif sky == "puolipilvi":
        _icon_sun(d, S * 0.62, S * 0.36, S * 0.8, t, sun)
        _icon_cloud(d, S * 0.44, S * 0.56 + bob, S * 0.78, white)
    elif sky == "sumu":
        for i in range(4):
            off = math.sin(t * 1.2 + i) * S * 0.06
            y = S * (0.3 + i * 0.13)
            d.rounded_rectangle([S * 0.16 + off, y, S * 0.84 + off, y + S * 0.06], radius=S * 0.03, fill=white)
    else:
        cy = S * 0.36 + bob
        _icon_cloud(d, S / 2, cy, S * 0.9, white if sky == "lumi" else (226, 230, 236, 255))
        bottom, fall = cy + S * 0.36, S * 0.30
        if sky == "ukkonen":                       # salama välähtää välillä
            flash = 0.55 + 0.45 * max(0.0, math.sin(t * 2.2)) ** 6
            x0, y0 = S * 0.52, bottom - S * 0.02
            bolt = [(x0, y0), (x0 - S * 0.10, y0 + S * 0.16), (x0 - S * 0.02, y0 + S * 0.16),
                    (x0 - S * 0.09, y0 + S * 0.32), (x0 + S * 0.08, y0 + S * 0.11), (x0, y0 + S * 0.11),
                    (x0 + S * 0.06, y0)]
            d.polygon(bolt, fill=sun[:3] + (int(255 * flash),))
        if sky == "räntä":                         # vesipisaroita ja hiutaleita vuorotellen
            for i, x in enumerate((0.32, 0.5, 0.68)):
                p = (t * 1.1 + i * 0.37) % 1.0
                y = bottom + p * fall
                a = int(255 * (1 - p))
                if i % 2:
                    r = S * 0.026
                    d.ellipse([S * x - r, y - r, S * x + r, y + r], fill=(255, 255, 255, a))
                else:
                    d.line([(S * x, y), (S * x - S * 0.03, y + S * 0.08)], fill=(150, 200, 255, a), width=int(S * 0.028))
        if sky == "sade":
            for i, x in enumerate((0.34, 0.5, 0.66)):
                p = (t * 1.4 + i * 0.37) % 1.0
                y = bottom + p * fall
                d.line([(S * x, y), (S * x - S * 0.03, y + S * 0.08)], fill=(150, 200, 255, int(255 * (1 - p))),
                       width=int(S * 0.028))
        if sky == "lumi":
            for i, x in enumerate((0.32, 0.5, 0.68)):
                p = (t * 0.8 + i * 0.33) % 1.0
                y = bottom + p * fall
                xx = S * x + math.sin(t * 3 + i) * S * 0.02
                r = S * 0.026
                d.ellipse([xx - r, y - r, xx + r, y + r], fill=(255, 255, 255, int(255 * (1 - p))))
    return im.resize((size, size), Image.Resampling.LANCZOS)


# Auringon väri korkeuden mukaan: horisontissa ruskon punainen, ylempänä kirkkaan keltainen
SUN_RAMP = ((0.0, (205, 60, 45)), (0.35, (245, 120, 40)), (0.7, (255, 190, 30)), (1.0, (255, 226, 110)))


def _ramp(h: float) -> tuple[int, int, int]:
    h = min(max(h, 0.0), 1.0)
    for (h0, c0), (h1, c1) in zip(SUN_RAMP, SUN_RAMP[1:]):
        if h <= h1:
            k = (h - h0) / (h1 - h0)
            return tuple(round(a + (b - a) * k) for a, b in zip(c0, c1))
    return SUN_RAMP[-1][1]


def sun_event_icon(rise: bool, t: float, progress: float, size: int = 150) -> Image.Image:
    """Auringonnousu tai -lasku hetkellä t. `progress` 0→1 kulkee koko näkyvissäoloajan:

    nousu: aurinko nousee hitaasti horisontin takaa, väri muuttuu ruskon punaisesta kirkkaan
    keltaiseksi ja hehku voimistuu. Lasku: päinvastoin, aurinko painuu horisontin taakse ja himmenee.
    Säteet kiertyvät hitaasti ja pitenevät auringon noustessa.
    """
    S = size * 3
    p = min(max(progress, 0.0), 1.0)
    p = p * p * (3 - 2 * p)
    h = p if rise else 1 - p                              # auringon korkeus 0 (horisontissa) … 1 (ylhäällä)
    horizon = S * 0.70
    r = S * 0.15
    cx, cy = S / 2, horizon + r * 0.55 - h * S * 0.30
    color = _ramp(h)
    bright = 0.55 + 0.45 * h                              # himmeämpi horisontissa
    sky = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))        # hehku ja horisontin rusko
    gd = ImageDraw.Draw(glow)
    gr = r * (2.0 + 0.6 * h)
    gd.ellipse([cx - gr, cy - gr, cx + gr, cy + gr], fill=color + (int(110 * bright),))
    gd.ellipse([S * 0.10, horizon - S * 0.07, S * 0.90, horizon + S * 0.07],
               fill=_ramp(h * 0.4) + (int(120 * (1 - h * 0.6)),))
    sky.alpha_composite(glow.filter(ImageFilter.GaussianBlur(S * 0.05)))
    d = ImageDraw.Draw(sky)
    n = 12
    for i in range(n):                                    # säteet kiertyvät hitaasti ja sykkivät
        a = math.radians(i * 360 / n + t * 9)
        grow = 1.0 + 0.12 * math.sin(t * 1.7 + i * 1.3)
        r1, r2 = r * 1.30, r * (1.45 + 0.55 * h) * grow
        d.line([(cx + math.cos(a) * r1, cy + math.sin(a) * r1), (cx + math.cos(a) * r2, cy + math.sin(a) * r2)],
               fill=color + (int(255 * bright),), width=max(2, int(S * 0.028)))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color + (255,))
    clip = Image.new("L", (S, S), 0)                      # horisontin alapuoli piiloon
    ImageDraw.Draw(clip).rectangle([0, 0, S, horizon], fill=255)
    sky.putalpha(Image.composite(sky.getchannel("A"), Image.new("L", (S, S), 0), clip))
    ImageDraw.Draw(sky).rounded_rectangle([S * 0.08, horizon, S * 0.92, horizon + S * 0.03], radius=S * 0.015,
                                          fill=(250, 250, 248, 255))
    return sky.resize((size, size), Image.Resampling.LANCZOS)
