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
import random
from functools import lru_cache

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
