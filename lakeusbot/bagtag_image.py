"""Virtuaalisen bagtagin kuva ja 3D-animaatio (`/bagtag`).

Ulkoasu (Juho 8.12.2026, hyväksytty mockupeina, project files lakeusbot/bagtag/):

- Tagi on Lakeuden L-ympyrän muotoinen: kultainen rengas, kultainen L ja harmaa
  (harjattu teräs) L kohokuviona tunnuksen mittasuhteilla. Ripustusreikä renkaassa ylhäällä.
- Valkoinen numero L:n sisällä oikeassa yläkulmassa (DejaVu Sans Bold).
- Valkoinen teksti "BAGTAG <vuosi>" L:n alla, fontti Orbitron Black (lähin vapaa
  vastine logon "DISC GOLF" -tekstille).
- Takapuolella sama rengas ja seuran logo alkuperäisenä (ei värjäystä, ei läpinäkyvyyttä).
- Animaatio: tagi pyörähtää kerran pystyakselinsa ympäri oikeassa perspektiivissä ja jää
  paikalleen edestä katsottuna. Reunalla on paksuus, pinta tummuu valosta poispäin ja
  heijastus liukuu pinnan yli. 240 px, toistetaan kerran (Juho 8.12.).

Kaikki tagit näyttävät samalta, myös ykkönen. Fontit ovat kansiossa lakeusbot/assets/fonts.
Animaatio tehdään kerran tagia kohden ja tallennetaan välimuistiin (data/bagtag/).
"""
from __future__ import annotations

import io
import logging
import math
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

log = logging.getLogger(__name__)

FONTS = Path(__file__).parent / "assets" / "fonts"
NUMBER_FONT = FONTS / "DejaVuSans-Bold.ttf"
TEXT_FONT = FONTS / "Orbitron-Black.ttf"
WHITE = (242, 242, 242)
SIZE = 800          # still-kuvan koko (px)
ANIM_SIZE = 100     # animaation koko (px); Juho 8.12.: enintään 100x100
ANIM_FPS = 20
ANIM_SECONDS = 1.6  # yksi pyörähdys, sitten tagi jää paikalleen (ei silmukkaa)
ANIM_SUPERSAMPLE = 3  # piirretään näin monta kertaa isompana ja pienennetään
CACHE_VERSION = 3   # kasvata, kun ulkoasu muuttuu (vanhat animaatiot tehdään uudelleen)

# Tunnuksen mitat 812 px:n mittakaavassa (mitattu seuran logosta)
_U = 812
_RING_W = 60
_GOLD_L = ((200, 70, 264, 650), (200, 596, 780, 650))
_GREY_L = ((336, 60, 400, 500), (336, 452, 735, 500))
_HOLE = (406, 32, 20)
_NUMBER_AREA = (410, 120, 700, 440)
_TEXT_Y = 672


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        log.warning("Fonttia ei löytynyt: %s", path)
        return ImageFont.load_default()


def _gradient(size: int, c1, c2, angle: float = 30) -> Image.Image:
    """Vino liukuväri c1 (vasen yläkulma) -> c2 (oikea alakulma)."""
    big = Image.linear_gradient("L").rotate(90).resize((size * 2, size * 2))
    big = big.rotate(-angle).crop((size // 2, size // 2, size // 2 + size, size // 2 + size))
    return Image.merge("RGB", [big.point(lambda v, a=a, b=b: int(a + (b - a) * v / 255)) for a, b in zip(c1, c2)])


def _metal(size: int, dark, light) -> Image.Image:
    """Harjattu metallipinta: liukuväri, vaakasuuntainen harjaus ja pehmeä kiilto."""
    base = _gradient(size, light, dark)
    noise = Image.effect_noise((max(size // 8, 1), size), 40).resize((size, size), Image.BILINEAR)
    base = ImageChops.blend(base, ImageChops.overlay(base, noise.convert("RGB")), 0.25)
    sheen = Image.new("L", (size, size), 0)
    ImageDraw.Draw(sheen).polygon(
        [(0, size * .30), (size, size * .02), (size, size * .16), (0, size * .44)], fill=38)
    sheen = sheen.filter(ImageFilter.GaussianBlur(size // 10))
    return Image.composite(Image.new("RGB", (size, size), (255, 255, 255)), base, sheen)


def _shadow(img: Image.Image, mask: Image.Image, strength: int) -> None:
    """Musta varjo maskin mukaan kuvan päälle (läpinäkyvyys ei muutu)."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    layer.putalpha(mask.point(lambda v: v * strength // 255))
    img.alpha_composite(layer)


def _mask(size: int, draw) -> Image.Image:
    m = Image.new("L", (size, size), 0)
    draw(ImageDraw.Draw(m))
    return m


@lru_cache(maxsize=4)
def _logo(path: str) -> Image.Image | None:
    try:
        return Image.open(path).convert("RGBA") if path and Path(path).is_file() else None
    except OSError:
        log.warning("Seuran logoa ei voitu avata: %s", path)
        return None


def _base(S: int):
    """Yhteiset osat: (rengas, sisäpinta, reikä) maskeina ja mittakaava."""
    k = S / _U
    c, R = S / 2, S / 2 - 2
    rw = _RING_W * k
    hx, hy, hr = (v * k for v in _HOLE)
    disc = _mask(S, lambda d: d.ellipse((c - R, c - R, c + R, c + R), fill=255))
    hole = _mask(S, lambda d: d.ellipse((hx - hr, hy - hr, hx + hr, hy + hr), fill=255))
    inner = _mask(S, lambda d: d.ellipse((c - R + rw, c - R + rw, c + R - rw, c + R - rw), fill=255))
    ring = ImageChops.subtract(ImageChops.subtract(disc, inner), hole)
    return k, ring, inner, hole, (hx, hy, hr)


def _gold(S: int) -> Image.Image:
    return _metal(S, (176, 124, 0), (255, 228, 70))


def front(number: int, season: int, size: int = SIZE) -> Image.Image:
    """Tagin etupuoli (RGBA, läpinäkyvä tausta)."""
    S = size * 2   # piirretään kaksinkertaisena ja pienennetään (pehmeät reunat)
    k, ring, inner, hole, (hx, hy, hr) = _base(S)
    gold = _gold(S)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(_metal(S, (18, 19, 22), (62, 64, 70)), (0, 0), inner)

    def bars(rects):
        m = _mask(S, lambda d: [d.rectangle([v * k for v in r], fill=255) for r in rects])
        return ImageChops.multiply(m, inner)

    gold_l, grey_l = bars(_GOLD_L), bars(_GREY_L)
    for m in (gold_l, grey_l):   # kohokuvion varjo (alpha_composite: pinta pysyy läpinäkymättömänä)
        _shadow(img, ImageChops.multiply(ImageChops.offset(m.filter(ImageFilter.GaussianBlur(S * .006)),
                                                           int(S * .006), int(S * .009)), inner), 150)
    img.paste(_metal(S, (120, 122, 128), (235, 236, 240)), (0, 0), grey_l)
    img.paste(gold, (0, 0), gold_l)
    img.paste(gold, (0, 0), ring)
    w = S * .008
    rim = _mask(S, lambda d: d.ellipse((hx - hr - w, hy - hr - w, hx + hr + w, hy + hr + w), fill=255))
    img.paste((120, 85, 0, 255), (0, 0), ImageChops.subtract(rim, hole))

    # Numero L:n sisällä
    d = ImageDraw.Draw(img)
    num = str(number)
    x0, y0, x1, y1 = (v * k for v in _NUMBER_AREA)
    fs = int((y1 - y0) * (0.95 if len(num) <= 2 else 0.7))
    font = _font(NUMBER_FONT, fs)
    while d.textlength(num, font=font) > (x1 - x0) * 0.95 and fs > 10:
        fs = int(fs * 0.92)
        font = _font(NUMBER_FONT, fs)
    bb = d.textbbox((0, 0), num, font=font)
    x = (x0 + x1) / 2 - (bb[2] - bb[0]) / 2 - bb[0]
    y = (y0 + y1) / 2 - (bb[3] - bb[1]) / 2 - bb[1]
    txt = _mask(S, lambda dd: dd.text((x, y), num, font=font, fill=255))
    _shadow(img, ImageChops.offset(txt.filter(ImageFilter.GaussianBlur(4)), int(S * .005), int(S * .008)), 200)
    img.paste(WHITE + (255,), (0, 0), txt)

    label = f"BAGTAG {season}"
    small = _font(TEXT_FONT, int(S * 0.04))
    d.text((S / 2 - d.textlength(label, font=small) / 2, _TEXT_Y * k), label, font=small, fill=WHITE)
    img.putalpha(ImageChops.multiply(img.getchannel("A"), ImageChops.invert(hole)))
    return img.resize((size, size), Image.LANCZOS)


def back(logo_path: str = "", size: int = SIZE) -> Image.Image:
    """Takapuoli: kultainen rengas, tumma pinta ja seuran logo alkuperäisenä."""
    S = size * 2
    _, ring, inner, hole, _ = _base(S)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(_metal(S, (18, 19, 22), (62, 64, 70)), (0, 0), inner)
    img.paste(_gold(S), (0, 0), ring)
    logo = _logo(logo_path)
    if logo is not None:
        lw = int(S * 0.62)
        lh = round(lw * logo.height / logo.width)
        img.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (S // 2 - lw // 2, S // 2 - lh // 2))
    img.putalpha(ImageChops.multiply(img.getchannel("A"), ImageChops.invert(hole)))
    return img.resize((size, size), Image.LANCZOS)


def render_tag(number: int, season: int, logo_path: str = "", size: int = SIZE) -> Image.Image:
    """Etupuoli tummalla taustalla (still-kuva)."""
    return front(number, season, size)


def tag_png(number: int, season: int, logo_path: str = "", size: int = SIZE) -> bytes:
    buf = io.BytesIO()
    render_tag(number, season, logo_path, size).save(buf, "PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ #
# 3D-animaatio
# ------------------------------------------------------------------ #
def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Lineaarinen yhtälöryhmä (Gaussin eliminointi), 8×8 perspektiivimuunnokseen."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        p = m[col][col]
        for r in range(n):
            if r != col and m[r][col]:
                f = m[r][col] / p
                m[r] = [x - f * y for x, y in zip(m[r], m[col])]
    return [m[i][n] / m[i][i] for i in range(n)]


def _coeffs(dst, src) -> list[float]:
    a, b = [], []
    for (x, y), (u, v) in zip(dst, src):
        a += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        b += [u, v]
    return _solve(a, b)


def animation_frames(number: int, season: int, logo_path: str = "", size: int = ANIM_SIZE,
                     fps: int = ANIM_FPS, seconds: float = ANIM_SECONDS) -> list[Image.Image]:
    """Yksi täysi kierros: nopea alku, pehmeä pysähdys etupuoli kameraan päin.

    Viimeinen ruutu on tagi suoraan edestä, ja GIF jää siihen (toistetaan kerran).
    """
    tex = int(size * 0.8)
    W = H = size
    R = tex / 2
    D = tex * 2.6               # kameran etäisyys
    T = tex * 0.035             # tagin paksuus
    light = math.radians(-35)
    face_f = front(number, season, tex)
    face_b = back(logo_path, tex).transpose(Image.FLIP_LEFT_RIGHT)   # takaa katsottuna oikein päin
    sil = face_f.getchannel("A")
    corners = [(-R, -R), (R, -R), (R, R), (-R, R)]
    src = [(0, 0), (tex, 0), (tex, tex), (0, tex)]

    def proj(x, y, z, th):
        X = x * math.cos(th) + z * math.sin(th)
        Z = -x * math.sin(th) + z * math.cos(th)
        s = D / (D - Z)
        return (W / 2 + X * s, H / 2 + y * s), Z

    def place(img, z, th):
        dst = [proj(x, y, z, th)[0] for x, y in corners]
        if max(p[0] for p in dst) - min(p[0] for p in dst) < 1.5:
            return None
        return img.transform((W, H), Image.PERSPECTIVE, _coeffs(dst, src), Image.BICUBIC)

    def shade(img, k):
        rgb = ImageEnhance.Brightness(img.convert("RGB")).enhance(k)
        rgb.putalpha(img.getchannel("A"))
        return rgb

    bg = Image.new("RGBA", (W, H), (14, 16, 18, 255))
    glow = _mask(W, lambda d: d.ellipse((W * .15, H * .1, W * .85, H * .9), fill=45))
    bg = Image.composite(Image.new("RGBA", (W, H), (42, 44, 48, 255)), bg, glow.filter(ImageFilter.GaussianBlur(W // 8)))
    frames = []
    count = int(fps * seconds)
    steps = 12
    for i in range(count + 1):
        t = i / count
        th = 2 * math.pi * (1 - (1 - t) ** 3)   # hidastuu loppua kohti ja pysähtyy edestä
        frame = bg.copy()
        w = abs(math.cos(th)) * R + abs(math.sin(th)) * T / 2
        shadow = _mask(W, lambda d: d.ellipse((W / 2 - w - 6, H * 0.93 - 8, W / 2 + w + 6, H * 0.93 + 8), fill=140))
        frame.paste((0, 0, 0, 255), (0, 0), shadow.filter(ImageFilter.GaussianBlur(10)))
        nz = math.cos(th)
        edge_k = 0.55 + 0.45 * abs(math.sin(th - light))
        gold = Image.new("RGBA", (W, H), (int(190 * edge_k), int(140 * edge_k), int(10 * edge_k), 255))
        # Reunakerrokset kaukaisimmasta lähimpään, sitten kameraan päin oleva pinta päällimmäiseksi.
        layers = sorted((proj(0, 0, -T / 2 + T * j / steps, th)[1], -T / 2 + T * j / steps) for j in range(steps + 1))
        for _, z in layers:
            m = place(sil, z, th)
            if m is not None:
                frame.paste(gold, (0, 0), m)
        if nz > 0:
            f = place(shade(face_f, 0.62 + 0.45 * max(0.0, math.cos(th - light))), T / 2, th)
        else:
            f = place(shade(face_b, 0.62 + 0.45 * max(0.0, math.cos(th + math.pi - light))), -T / 2, th)
        if f is not None:
            frame.alpha_composite(f)
        # heijastus: valojuova liukuu kiertymän mukaan ja kirkastuu kohti valoa
        visible = face_f if nz > 0 else face_b
        a = place(visible.getchannel("A"), T / 2 if nz > 0 else -T / 2, th)
        if a is not None:
            facing = th if nz > 0 else th + math.pi
            rel = math.atan2(math.sin(facing - light), math.cos(facing - light))
            spec = max(0.0, math.cos(rel)) ** 3
            x = W * (0.2 + 0.6 * (0.5 + rel / (math.pi / 2) * 0.6))
            bw = W * 0.09
            band = _mask(W, lambda d: d.polygon([(x, 0), (x + bw, 0), (x + bw - 0.5 * H, H), (x - 0.5 * H, H)],
                                                fill=int(170 * spec)))
            band = ImageChops.multiply(band.filter(ImageFilter.GaussianBlur(W * 0.03)), a)
            frame.paste((255, 255, 255, 255), (0, 0), band)
        frames.append(frame.convert("RGB"))
    return frames


def _ffmpeg() -> str | None:
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - paketti puuttuu
        return None


def animation_gif(number: int, season: int, logo_path: str = "", cache_dir: str | Path = "data/bagtag") -> Path:
    """Animoitu GIF (Discord toistaa sen automaattisesti). Tehdään kerran ja tallennetaan.

    ffmpegillä (imageio-ffmpeg) GIF saa tarkan väripaletin; ilman sitä käytetään Pillowia.
    """
    out = Path(cache_dir) / f"bagtag-{season}-{number}-v{CACHE_VERSION}.gif"
    if out.is_file():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    # Piirretään 3x isompana ja pienennetään: 100 px:n kuvaan tulee terävät, pehmeät reunat.
    frames = [f.resize((ANIM_SIZE, ANIM_SIZE), Image.LANCZOS)
              for f in animation_frames(number, season, logo_path, size=ANIM_SIZE * ANIM_SUPERSAMPLE)]
    exe = _ffmpeg()
    tmp = out.with_suffix(".tmp.gif")
    if exe:
        with tempfile.TemporaryDirectory() as d:
            for i, f in enumerate(frames):
                f.save(Path(d) / f"f{i:03d}.png")
            subprocess.run(
                [exe, "-loglevel", "error", "-y", "-framerate", str(ANIM_FPS), "-i", str(Path(d) / "f%03d.png"),
                 "-vf", "split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
                 "-loop", "-1", str(tmp)],   # -1 = toistetaan kerran, jää viimeiseen ruutuun
                check=True, timeout=300,
            )
    else:
        frames[0].save(tmp, save_all=True, append_images=frames[1:], duration=int(1000 / ANIM_FPS))   # ei silmukkaa
    tmp.replace(out)
    return out
