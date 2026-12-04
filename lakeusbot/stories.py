"""Instagram-tarinat: kuvat ja animoitu video seuran somea varten.

Tarinan koko on 1080×1920 (9:16). Instagram peittää ylimmät ja alimmat noin
250 pikseliä omilla painikkeillaan, joten sisältö pidetään niiden välissä
(`SAFE_TOP`, `SAFE_BOTTOM`).

Tarinat:
    results_story()     onnistumiset: palkintosijat ja pistekisan kärki (/tarina onnistumiset)
    upcoming_story()    tulevat kisat kotiradalla                        (/tarina kisat)
    greeting_video()    kelitervehdys: rata auki tai kiinni, sää       (/tarina keli)

Jokainen palauttaa `Story`-olion: tiedoston tavut, tiedostonimen ja valmiin
saatetekstin, jonka voi kopioida Instagramiin. Jäsenet, jotka ovat kieltäneet
nimensä julkaisemisen (`/seura julkisuus`), jätetään pois kuvista ja teksteistä.

Ulkoasua muutetaan tämän tiedoston vakioista. Seuran pääväri, logo ja taustakuvat
radalta tulevat `.env`-tiedostosta (CLUB_COLOR, CLUB_LOGO, CLUB_PHOTOS). Taustakuva
tummennetaan, koska logon ja tekstien väri on valkoinen. Kuvia vaihdetaan päivittäin.

Video tehdään ffmpeg-ohjelmalla (Python-paketti imageio-ffmpeg tuo sen mukanaan).
Jos ffmpeg puuttuu, video tallennetaan animoituna GIF-kuvana.
"""
from __future__ import annotations

import io
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageFont

from .scoring import ClubResult, Standing, standings

if TYPE_CHECKING:
    from .db import CompRow
    from .services.weather import Forecast

RGB = tuple[int, int, int]

WIDTH, HEIGHT = 1080, 1920
MARGIN = 90
SAFE_TOP, SAFE_BOTTOM = 230, HEIGHT - 260
BACKGROUND_TOP: RGB = (14, 14, 16)
BACKGROUND_BOTTOM: RGB = (34, 34, 38)
TEXT: RGB = (250, 250, 246)
MUTED: RGB = (165, 165, 170)
CARD: RGB = (44, 44, 50)
MEDAL_COLORS: dict[int, RGB] = {1: (255, 205, 0), 2: (200, 205, 212), 3: (205, 127, 50)}
MAX_PODIUM_ROWS = 7
MAX_STANDING_ROWS = 5
MAX_UPCOMING = 4
VIDEO_SECONDS, VIDEO_FPS = 6, 25
ZOOM = 0.08                     # taustakuvan hidas zoomaus videon aikana (8 %)
WEEKDAYS = ["ma", "ti", "ke", "to", "pe", "la", "su"]

# Fontit haetaan järjestyksessä; ensimmäinen löytyvä käytetään.
FONT_CANDIDATES = {
    True: ["DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf", "C:/Windows/Fonts/arialbd.ttf"],
    False: ["DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf", "C:/Windows/Fonts/arial.ttf"],
}


@dataclass
class Story:
    data: bytes       # PNG, MP4 tai GIF
    filename: str     # esim. "onnistumiset.png"
    caption: str      # saateteksti Instagramiin


@dataclass
class Brand:
    """Seuran ilme: nimi, pääväri ja logo."""

    club_name: str
    accent: RGB = (255, 205, 0)
    logo_path: str = ""
    photos: tuple[str, ...] = ()     # taustakuvat radalta (tiedostot); tyhjä = tumma pohja

    @classmethod
    def from_config(cls, club_name: str, color: str, logo_path: str, photos: str = "") -> "Brand":
        return cls(club_name, parse_color(color), logo_path, find_photos(photos))

    @property
    def hashtag(self) -> str:
        return "#" + re.sub(r"[^0-9a-zA-ZäöåÄÖÅ]", "", self.club_name).lower()


# ------------------------------------------------------------------ #
# Apufunktiot
# ------------------------------------------------------------------ #
@lru_cache(maxsize=64)
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for name in FONT_CANDIDATES[bold]:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def parse_color(text: str, default: RGB = (255, 205, 0)) -> RGB:
    """'#ffcd00' -> (255, 205, 0). Virheellinen arvo -> oletusväri."""
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", (text or "").strip())
    if not m:
        return default
    h = m.group(1)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _fit(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> str:
    """Lyhentää tekstin "…":llä, jos se ei mahdu riville."""
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: float, max_lines: int = 3) -> list[str]:
    """Rivittää tekstin sanojen kohdalta."""
    lines: list[str] = []
    for word in text.split():
        if lines and draw.textlength(lines[-1] + " " + word, font=font) <= max_width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _fit(draw, lines[-1] + " …", font, max_width)
    return [_fit(draw, line, font, max_width) for line in lines]


SHADOW = (0, 0, 0)


def _text(draw: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font=None, fill=None) -> None:
    """Teksti varjolla, jotta se erottuu myös vaaleasta taustakuvasta."""
    x, y = xy
    off = max(2, getattr(font, "size", 40) // 20)
    draw.text((x + off, y + off), text, font=font, fill=SHADOW)
    draw.text((x, y), text, font=font, fill=fill)


def _center(draw: ImageDraw.ImageDraw, y: float, text: str, font, fill) -> None:
    _text(draw, ((WIDTH - draw.textlength(text, font=font)) / 2, y), text, font=font, fill=fill)


PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def find_photos(spec: str) -> tuple[str, ...]:
    """CLUB_PHOTOS-asetus -> kuvatiedostot. Arvo voi olla kansio tai pilkuilla eroteltu lista tiedostoja."""
    out: list[str] = []
    for part in (p.strip() for p in (spec or "").split(",") if p.strip()):
        path = Path(part)
        if path.is_dir():
            out += sorted(str(f) for f in path.iterdir() if f.suffix.lower() in PHOTO_SUFFIXES)
        elif path.is_file():
            out.append(str(path))
    return tuple(out)


@lru_cache(maxsize=8)
def _photo_background(path: str) -> Image.Image:
    """Kuva rajattuna tarinan kokoon ja tummennettuna, jotta teksti erottuu."""
    from PIL import ImageOps

    photo = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    photo = ImageOps.fit(photo, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
    # Tummennus: ylä- ja alareuna tummempia (logo, alateksti), keskikohta hieman vaaleampi.
    shade = Image.new("L", (1, HEIGHT))
    for y in range(HEIGHT):
        t = y / HEIGHT
        edge = max(0.0, 1 - min(t, 1 - t) * 4)            # 1 reunoilla, 0 neljänneksen päässä
        shade.putpixel((0, y), int(255 * (0.62 + 0.25 * edge)))
    shade = shade.resize((WIDTH, HEIGHT))
    dark = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND_TOP)
    return Image.composite(dark, photo, shade)


def _pick_photo(brand: Brand) -> str | None:
    """Päivän kuva: sama kuva koko päivän, seuraavana päivänä seuraava."""
    if not brand.photos:
        return None
    import time

    return brand.photos[int(time.time() // 86400) % len(brand.photos)]


@lru_cache(maxsize=4)
def _logo(path: str, max_width: int) -> Image.Image | None:
    if not path or not Path(path).is_file():
        return None
    logo = Image.open(path).convert("RGBA")
    logo.thumbnail((max_width, max_width))
    return logo


def _background(brand: Brand) -> Image.Image:
    """Päivän taustakuva radalta tummennettuna, tai tumma liukuväri, jos kuvia ei ole."""
    photo = _pick_photo(brand)
    if photo:
        return _photo_background(photo).copy()
    img = Image.new("RGB", (WIDTH, HEIGHT))
    d = ImageDraw.Draw(img)
    for y in range(HEIGHT):
        t = y / HEIGHT
        d.line([(0, y), (WIDTH, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(BACKGROUND_TOP, BACKGROUND_BOTTOM)))
    return img


def _decorate(img: Image.Image, brand: Brand) -> Image.Image:
    """Piirtää kulmiin seuran värin raidat ja ylös logon (tai seuran nimen)."""
    d = ImageDraw.Draw(img)
    for i, w in enumerate((26, 12)):
        off = i * 60
        d.polygon([(WIDTH - 260 + off, 0), (WIDTH - 260 + off + w, 0), (WIDTH, 260 - off - w), (WIDTH, 260 - off)], fill=brand.accent)
        d.polygon([(0, HEIGHT - 260 + off), (0, HEIGHT - 260 + off + w), (260 - off - w, HEIGHT), (260 - off, HEIGHT)], fill=brand.accent)
    logo = _logo(brand.logo_path, 620)
    if logo is not None:
        img.paste(logo, ((WIDTH - logo.width) // 2, SAFE_TOP), logo)
    else:
        _center(d, SAFE_TOP + 40, brand.club_name.upper(), _font(54, True), brand.accent)
    return img


def _canvas(brand: Brand) -> Image.Image:
    """Tarinan pohja: taustakuva, raidat ja logo."""
    return _decorate(_background(brand), brand)


def _zoom(img: Image.Image, factor: float) -> Image.Image:
    """Rajaa keskeltä ja suurentaa (hidas zoomaus videossa)."""
    if factor <= 1.0:
        return img.copy()
    w, h = int(WIDTH / factor), int(HEIGHT / factor)
    left, top = (WIDTH - w) // 2, (HEIGHT - h) // 2
    return img.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR, box=(left, top, left + w, top + h))


def _header_bottom(brand: Brand) -> int:
    logo = _logo(brand.logo_path, 620)
    return SAFE_TOP + (logo.height if logo is not None else 110) + 60


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _section(d: ImageDraw.ImageDraw, y: int, title: str, brand: Brand) -> int:
    f = _font(32, True)
    _text(d, (MARGIN, y), title, font=f, fill=brand.accent)
    d.rectangle([MARGIN, y + 46, MARGIN + 90, y + 51], fill=brand.accent)
    return y + 80


def _footer(d: ImageDraw.ImageDraw, text: str) -> None:
    _center(d, SAFE_BOTTOM - 10, text, _font(26), MUTED)


# ------------------------------------------------------------------ #
# Onnistumiset: palkintosijat ja pistekisa
# ------------------------------------------------------------------ #
def render_results(brand: Brand, period: str, podiums: list[ClubResult], table: list[Standing]) -> bytes:
    img = _canvas(brand)
    d = ImageDraw.Draw(img)
    width = WIDTH - 2 * MARGIN
    y = _header_bottom(brand)
    _center(d, y, "ONNISTUMISET", _font(92, True), TEXT)
    _center(d, y + 115, period, _font(40), MUTED)
    y += 210

    y = _section(d, y, "PALKINTOSIJAT", brand)
    rows = sorted(podiums, key=lambda p: (p.place or 9, p.name))[:MAX_PODIUM_ROWS]
    if not rows:
        _text(d, (MARGIN, y), "Ei palkintosijoja tällä jaksolla.", font=_font(36), fill=MUTED)
        y += 70
    for p in rows:
        color = MEDAL_COLORS.get(p.place or 0, brand.accent)
        d.ellipse([MARGIN, y + 2, MARGIN + 64, y + 66], fill=color)
        num, f = str(p.place), _font(36, True)
        d.text((MARGIN + 32 - d.textlength(num, font=f) / 2, y + 12), num, font=f, fill=BACKGROUND_TOP)
        name_font = _font(40, True)
        _text(d, (MARGIN + 90, y - 2), _fit(d, f"{p.name}  {p.to_par}", name_font, width - 90), font=name_font, fill=TEXT)
        _text(d, (MARGIN + 90, y + 48), _fit(d, f"{p.competition_name} · {p.class_name}", _font(28), width - 90), font=_font(28), fill=MUTED)
        y += 112

    y = max(y + 30, SAFE_BOTTOM - 90 - 80 - MAX_STANDING_ROWS * 62)
    y = _section(d, y, "PISTEKISAN KÄRKI", brand)
    for i, s in enumerate(table[:MAX_STANDING_ROWS], start=1):
        f, fb = _font(38), _font(38, True)
        _text(d, (MARGIN, y), f"{i}.", font=fb, fill=MUTED)
        _text(d, (MARGIN + 70, y), _fit(d, s.name, f, width - 280), font=f, fill=TEXT)
        pts = f"{s.points} p"
        _text(d, (WIDTH - MARGIN - d.textlength(pts, font=fb), y), pts, font=fb, fill=brand.accent)
        y += 62
    _footer(d, "Tulokset: Disc Golf Metrix")
    return _png(img)


def results_caption(brand: Brand, period: str, podiums: list[ClubResult], table: list[Standing],
                    instagram: dict[str, str]) -> str:
    """Saateteksti. Pelaajan @-tunnus lisätään, jos se on linkitetty."""
    def who(metrix_id: str, name: str) -> str:
        handle = instagram.get(metrix_id)
        return f"{name} (@{handle})" if handle else name

    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    lines = [f"{brand.club_name}: onnistumiset {period} 🥏", ""]
    if podiums:
        for p in sorted(podiums, key=lambda p: (p.place or 9, p.name)):
            lines.append(f"{medals.get(p.place or 0, '•')} {who(p.metrix_id, p.name)} – {p.competition_name}, {p.class_name} ({p.to_par})")
        lines += ["", "Onnittelut kaikille! 👏"]
    if table:
        lines += ["", "Pistekisan kärki:"]
        lines += [f"{i}. {who(s.metrix_id, s.name)} {s.points} p" for i, s in enumerate(table[:MAX_STANDING_ROWS], start=1)]
    lines += ["", f"#frisbeegolf #discgolf {brand.hashtag}"]
    return "\n".join(lines)


def results_story(
    brand: Brand, period: str, results: list[ClubResult], season_results: list[ClubResult],
    profiles: dict[str, tuple[str | None, bool]],
) -> Story:
    """Onnistumiset-tarina.

    results          jakson tulokset (palkintosijat poimitaan näistä)
    season_results   kauden tulokset (pistekisan kärki)
    profiles         metrix_id -> (Instagram-tunnus, saako nimen julkaista)
    """
    def public(metrix_id: str) -> bool:
        return profiles.get(metrix_id, (None, True))[1]

    podiums = [r for r in results if r.is_podium and public(r.metrix_id)]
    table = [s for s in standings(season_results) if public(s.metrix_id)]
    instagram = {mid: h for mid, (h, pub) in profiles.items() if h and pub}
    return Story(
        data=render_results(brand, period, podiums, table),
        filename="onnistumiset.png",
        caption=results_caption(brand, period, podiums, table, instagram),
    )


# ------------------------------------------------------------------ #
# Tulevat kisat kotiradalla
# ------------------------------------------------------------------ #
def _when(dt: datetime | None, raw: str = "") -> str:
    if dt is None:
        return raw or "aika ei tiedossa"
    text = f"{WEEKDAYS[dt.weekday()]} {dt.day}.{dt.month}."
    return text + (f" klo {dt:%H:%M}" if (dt.hour, dt.minute) != (0, 0) else "")


def render_upcoming(brand: Brand, course: str, comps: list["CompRow"]) -> bytes:
    img = _canvas(brand)
    d = ImageDraw.Draw(img)
    width = WIDTH - 2 * MARGIN
    y = _header_bottom(brand)
    _center(d, y, "TULEVAT KISAT", _font(86, True), TEXT)
    _center(d, y + 108, _fit(d, course, _font(38), width), _font(38), MUTED)
    y += 200

    if not comps:
        _center(d, y + 40, "Ei tulevia kisoja.", _font(40), MUTED)
    room = SAFE_BOTTOM - 60 - y
    card_h = min(250, room // max(len(comps[:MAX_UPCOMING]), 1) - 26)
    for c in comps[:MAX_UPCOMING]:
        d.rounded_rectangle([MARGIN, y, WIDTH - MARGIN, y + card_h], radius=28, fill=CARD)
        d.rounded_rectangle([MARGIN, y, MARGIN + 14, y + card_h], radius=7, fill=brand.accent)
        x, inner = MARGIN + 44, width - 80
        _text(d, (x, y + 24), _when(c.start_at, c.date_raw).upper(), font=_font(32, True), fill=brand.accent)
        name_lines = _wrap(d, c.name, _font(40, True), inner, max_lines=2)
        ty = y + 70
        for line in name_lines:
            _text(d, (x, ty), line, font=_font(40, True), fill=TEXT)
            ty += 50
        info = []
        if c.classes:
            info.append(" · ".join(ci.code or ci.name for ci in c.classes[:6]))
        if c.max_players and c.signups is not None:
            info.append(f"{c.signups}/{c.max_players} ilmoittautunut")
        elif c.signups:
            info.append(f"{c.signups} ilmoittautunut")
        if info and ty + 40 <= y + card_h:
            _text(d, (x, ty + 6), _fit(d, "   ".join(info), _font(28), inner), font=_font(28), fill=MUTED)
        y += card_h + 26
    _footer(d, "Ilmoittautuminen: discgolfmetrix.com")
    return _png(img)


def upcoming_caption(brand: Brand, course: str, comps: list["CompRow"]) -> str:
    lines = [f"Tulevat kisat: {course} 🥏", ""]
    for c in comps[:MAX_UPCOMING]:
        lines.append(f"📅 {_when(c.start_at, c.date_raw)} – {c.name}")
        lines.append(f"   Ilmoittaudu: {c.url}")
    lines += ["", "Tervetuloa heittämään! 👋", "", f"#frisbeegolf #discgolf #viikkokisat {brand.hashtag}"]
    return "\n".join(lines)


def upcoming_story(brand: Brand, course: str, comps: list["CompRow"]) -> Story:
    comps = comps[:MAX_UPCOMING]
    return Story(render_upcoming(brand, course, comps), "tulevat-kisat.png", upcoming_caption(brand, course, comps))


# ------------------------------------------------------------------ #
# Kelitervehdys: animoitu video (rata auki tai kiinni)
# ------------------------------------------------------------------ #
@dataclass
class Greeting:
    """Tervehdyksen tekstit. `nice` = komia keli (aurinko), muuten pilvi."""

    title: str
    sub: str
    weather: str = ""
    list_title: str = ""
    items: tuple[str, ...] = ()
    nice: bool = False
    footer: str = ""            # lähteet, esim. "Sää: Ilmatieteen laitos · lähde: frisbeegolfradat.fi"


def greeting_texts(course: str, is_open: bool, forecast: "Forecast | None", min_temp: float,
                   nearby: list[str], next_comp: str = "", reason: str = "", footer: str = "") -> Greeting:
    """Tervehdyksen sisältö radan tilan ja sään mukaan.

    Rata auki, hyvä keli:   "Nyt on oikein hyvä keli tulla heittämään!" + seuraava kisa
    Rata kiinni:            "<rata> on tänään kiinni, mutta sää on komia!" + lähiradat
    """
    nice = forecast is not None and forecast.is_nice(min_temp)
    course = course or "Kotirata"
    weather = forecast.summary if forecast is not None else ""
    if is_open:
        title = "Nyt on oikein hyvä keli tulla heittämään!" if nice else f"{course} on auki"
        sub = course if nice else "Tervetuloa heittämään!"
        items = (next_comp,) if next_comp else ()
        return Greeting(title, sub, weather, "Seuraava kisa:" if items else "", items, nice, footer)
    title = f"{course} on tänään kiinni" + (f" ({reason})" if reason else "")
    sub = "mutta sää on komia!" if nice else "Lähiradoilla pääsee heittämään."
    return Greeting(title, sub, weather, "Suuntaa lähiradoille heittämään:" if nearby else "", tuple(nearby[:6]), nice, footer)


def _ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


def _greeting_layers(brand: Brand, g: Greeting) -> tuple[Image.Image, Image.Image, list[tuple[Image.Image, int, float]]]:
    """Tausta, kiinteä kerros (raidat, logo, alateksti) ja tekstikerrokset: (kuva, y, ilmestymisaika s)."""
    background = _background(brand)
    base = _decorate(Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0)), brand)
    width = WIDTH - 2 * MARGIN
    probe = ImageDraw.Draw(base)
    if g.footer:
        _footer(probe, _fit(probe, g.footer, _font(26), width))
    layers: list[tuple[Image.Image, int, float]] = []

    def layer(lines: list[tuple[str, ImageFont.FreeTypeFont, RGB]], gap: int = 14) -> Image.Image:
        h = sum(f.size + gap for _, f, _ in lines) + 10
        im = Image.new("RGBA", (WIDTH, h), (0, 0, 0, 0))
        dd = ImageDraw.Draw(im)
        yy = 0
        for text, f, fill in lines:
            _center(dd, yy, text, f, fill)
            yy += f.size + gap
        return im

    y = _header_bottom(brand) + 330          # aurinko/pilvi piirretään väliin
    title_lines = [(t, _font(62, True), TEXT) for t in _wrap(probe, g.title, _font(62, True), width, 3)]
    layers.append((layer(title_lines), y, 0.4))
    y += layers[-1][0].height + 20
    sub_lines = [(t, _font(58, True), brand.accent) for t in _wrap(probe, g.sub, _font(58, True), width, 2)]
    layers.append((layer(sub_lines), y, 1.3))
    y += layers[-1][0].height + 10
    if g.weather:
        layers.append((layer([(g.weather, _font(36), MUTED)]), y, 1.8))
        y += layers[-1][0].height + 40
    if g.items:
        lines = [(g.list_title, _font(38, True), TEXT)]
        lines += [(_fit(probe, n, _font(38), width), _font(38), TEXT) for n in g.items]
        layers.append((layer(lines, gap=18), y, 2.5))
    return background, base, layers


def _draw_sun(d: ImageDraw.ImageDraw, cx: int, cy: int, t: float, color: RGB) -> None:
    r = 95
    for i in range(12):
        a = t * 0.6 + i * math.pi / 6
        inner, outer = r + 28, r + 70 + 10 * math.sin(t * 4 + i)
        d.line([(cx + inner * math.cos(a), cy + inner * math.sin(a)), (cx + outer * math.cos(a), cy + outer * math.sin(a))], fill=color, width=14)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)


def _draw_cloud(d: ImageDraw.ImageDraw, cx: int, cy: int, t: float) -> None:
    cx += int(25 * math.sin(t * 1.2))
    for dx, dy, r in ((-90, 20, 70), (0, -20, 95), (95, 15, 75), (0, 45, 70)):
        d.ellipse([cx + dx - r, cy + dy - r, cx + dx + r, cy + dy + r], fill=(205, 208, 214))


def _draw_disc(d: ImageDraw.ImageDraw, t: float, top: int, color: RGB) -> None:
    """Kiekko lentää hyzer-kaarta vasemmalta oikealle ja takaisin näkyviin silmukassa."""
    p = (t % 3.0) / 3.0
    x = -120 + p * (WIDTH + 240)
    y = top + 250 - math.sin(p * math.pi) * 160
    w, h = 170, 56
    tilt = 10 * math.sin(p * math.pi)
    d.ellipse([x - w / 2, y - h / 2 + tilt, x + w / 2, y + h / 2 - tilt], fill=color, outline=TEXT, width=4)
    d.ellipse([x - w / 4, y - h / 5, x + w / 4, y + h / 5], outline=BACKGROUND_TOP, width=3)


def greeting_frames(brand: Brand, g: Greeting, seconds: int = VIDEO_SECONDS, fps: int = VIDEO_FPS):
    """Tuottaa videon ruudut (PIL-kuvia) yksi kerrallaan."""
    background, base, layers = _greeting_layers(brand, g)
    zoom = ZOOM if _pick_photo(brand) else 0.0       # liukuväriä ei kannata zoomata
    icon_y = _header_bottom(brand) + 150
    total = seconds * fps
    for n in range(total):
        t = n / fps
        frame = _zoom(background, 1 + zoom * n / max(total - 1, 1)) if zoom else background.copy()
        frame.paste(base, (0, 0), base)
        d = ImageDraw.Draw(frame)
        if g.nice:
            _draw_sun(d, WIDTH // 2, icon_y, t, brand.accent)
        else:
            _draw_cloud(d, WIDTH // 2, icon_y, t)
        _draw_disc(d, t, icon_y - 200, brand.accent)
        for im, y, start in layers:
            k = _ease((t - start) / 0.6)
            if k <= 0:
                continue
            faded = im.copy()
            faded.putalpha(faded.getchannel("A").point(lambda a, k=k: int(a * k)))
            frame.paste(faded, (0, y + int(40 * (1 - k))), faded)
        yield frame


def _ffmpeg() -> str | None:
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - paketti puuttuu tai siinä ei ole ffmpegiä tälle alustalle
        return shutil.which("ffmpeg")


def encode_video(frames, fps: int = VIDEO_FPS) -> tuple[bytes, str]:
    """Koodaa ruudut MP4-videoksi (H.264). Ilman ffmpegiä tehdään GIF. Palauttaa (tavut, pääte)."""
    exe = _ffmpeg()
    if exe:
        # MP4:n "faststart" vaatii tiedoston (ei putkea), joten video kirjoitetaan väliaikaiskansioon.
        # Ruudut syötetään ffmpegille yksi kerrallaan, ettei koko video ole muistissa raakakuvina.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "video.mp4"
            cmd = [
                exe, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}",
                "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23",
                "-movflags", "+faststart", str(out),
            ]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            assert proc.stdin is not None
            try:
                for f in frames:
                    proc.stdin.write(f.convert("RGB").tobytes())
            finally:
                proc.stdin.close()
            _, err = proc.communicate(timeout=180)
            if proc.returncode != 0:
                raise RuntimeError(f"ffmpeg epäonnistui: {err.decode(errors='replace')[-500:]}")
            return out.read_bytes(), "mp4"
    small = [f.convert("RGB").resize((WIDTH // 2, HEIGHT // 2)) for i, f in enumerate(frames) if i % 2 == 0]
    buf = io.BytesIO()
    small[0].save(buf, format="GIF", save_all=True, append_images=small[1:], duration=int(2000 / fps), loop=0)
    return buf.getvalue(), "gif"


def greeting_caption(brand: Brand, g: Greeting) -> str:
    if g.sub.startswith("mutta"):
        first = f"{g.title}, {g.sub}"
    elif g.title.endswith("!"):
        first = f"{g.title} 📍 {g.sub}"
    else:
        first = f"{g.title}. {g.sub}"
    lines = [first + (" ☀️" if g.nice else "")]
    if g.weather:
        lines.append(f"Sää tänään: {g.weather}")
    if g.items:
        lines += ["", g.list_title] + [f"🥏 {n}" for n in g.items]
    if g.footer:
        lines += ["", g.footer]
    lines += ["", f"#frisbeegolf #discgolf {brand.hashtag}"]
    return "\n".join(lines)


def greeting_video(brand: Brand, g: Greeting) -> Story:
    """Animoitu kelitervehdys MP4-videona (tai GIF, jos ffmpeg puuttuu)."""
    data, ext = encode_video(greeting_frames(brand, g))
    return Story(data, f"keli.{ext}", greeting_caption(brand, g))
