"""Instagram-tarinat: kuvat ja animoitu video seuran somea varten.

Tarinan koko on 1080×1920 (9:16). Instagram peittää ylimmät ja alimmat noin
250 pikseliä omilla painikkeillaan, joten sisältö pidetään niiden välissä
(`SAFE_TOP`, `SAFE_BOTTOM`).

Tarinat:
    upcoming_story()    tulevat kisat kotiradalla                        (/julkaisu kisat)
    event_story()       seuran oma tapahtuma (talkoot, kisailta tms.)    (/julkaisu tapahtuma)
    greeting_video()    kelitervehdys: rata auki tai kiinni, sää       (/tarina keli)
                        seuran kesä- tai talvikuvalla: sääefektit, animoitu sääkuvake,
                        tuntiennuste ja lähteiden logot (_photo_greeting_frames)

Jokainen palauttaa `Story`-olion: tiedoston tavut, tiedostonimen ja valmiin
saatetekstin, jonka voi kopioida Instagramiin. Tarinoissa ei näytetä pelaajien
nimiä, tuloksia eikä seuran pistekisaa; ne pysyvät Discordissa.

Ulkoasua muutetaan tämän tiedoston vakioista. Seuran pääväri, logo ja taustakuvat
radalta tulevat `.env`-tiedostosta (CLUB_COLOR, CLUB_LOGO, CLUB_PHOTOS). Taustakuva
tummennetaan, koska logon ja tekstien väri on valkoinen. Kuvia vaihdetaan päivittäin.

Video tehdään ffmpeg-ohjelmalla (Python-paketti imageio-ffmpeg tuo sen mukanaan).
Jos ffmpeg puuttuu, video tallennetaan animoituna GIF-kuvana.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, replace
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .names import comp_name
from .tulos import par_label
from .dates import fmt_short
from .services.competition_day import (
    EVENING_TITLE,
    MORNING_CHEER,
    MORNING_TITLE,
    UPCOMING_CHEER,
    UPCOMING_TITLE,
    evening_caption,
    info_line,
    morning_caption,
    when_text,
)

if TYPE_CHECKING:
    from .db import CompRow
    from .models import CompetitionResults
    from .services.competition_day import DayCompetition, ResultBlock
    from .services.metrix_activity import CompetitionBlock
    from .season_summary import Summary
    from .services.weather import Forecast, WeatherLimits
    from .visitors import Report
    from .weekly_report import ClassReport

RGB = tuple[int, int, int]

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1080, 1920
MARGIN = 90
SAFE_TOP, SAFE_BOTTOM = 230, HEIGHT - 260
BACKGROUND_TOP: RGB = (14, 14, 16)
BACKGROUND_BOTTOM: RGB = (34, 34, 38)
TEXT: RGB = (250, 250, 246)
MUTED: RGB = (255, 255, 255)           # toissijainen teksti; harmaa ei erottunut kuvan päällä
CARD: RGB = (44, 44, 50)
MAX_UPCOMING = 4
VIDEO_SECONDS, VIDEO_FPS = 15, 30    # kaikki tarinavideot 15 s; 30 kuvaa/s: Instagram näyttää tarinat 30 kuvan sekuntinopeudella
VIDEO_CRF = 26                         # 15 s 30 fps -video jää alle Discordin 10 Mt:n rajan
ENCODE_PRESET = "medium"               # x264-nopeus: "slow" pakkaa hieman paremmin mutta on selvästi hitaampi
INTRO_SECONDS = 1.6             # taustakuva/-video näkyy ensin kirkkaana, sitten tummuu tekstien alle
DARKEN_SECONDS = 1.0
TEMPLATE_TEXT_TOP = 520         # omassa pohjakuvassa tekstit alkavat tästä (logolle jää tilaa ylös)
ZOOM = 0.08                # taustakuvan hidas zoomaus videon aikana (8 %)
BLUR_START = 1.2           # s tummennuksen alusta: sumennus alkaa, kun tekstit tulevat
BLUR_MAX = 1.0             # sumennuksen osuus lopussa (0–1) BLUR_RADIUS-säteestä
BLUR_RADIUS = 9            # sumennuksen säde lopussa (videopikseleinä)

# Fontit haetaan järjestyksessä; ensimmäinen löytyvä käytetään.
FONT_CANDIDATES = {
    True: ["DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf", "C:/Windows/Fonts/arialbd.ttf"],
    False: ["DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf", "C:/Windows/Fonts/arial.ttf"],
}


@dataclass
class Story:
    data: bytes       # PNG, MP4 tai GIF
    filename: str     # esim. "tulevat-kisat.png"
    caption: str      # saateteksti Instagramiin
    still: bytes = b""  # pysäytyskuva (PNG) tavalliseen Facebook-julkaisuun, tyhjä = ei ole


@dataclass
class Brand:
    """Seuran ilme: nimi, pääväri ja logo."""

    club_name: str
    accent: RGB = (255, 205, 0)
    logo_path: str = ""
    photos: tuple[str, ...] = ()     # taustakuvat radalta (tiedostot); tyhjä = tumma pohja
    template: str = ""               # oma pohjakuva 1080×1920 (logo mukana), käytetään sellaisenaan
    video: str = ""                  # taustavideo kelitervehdykseen (esim. MP4 radalta), tyhjä = kuva
    sun_point: tuple[float, float] | None = None  # auringon paikka taustakuvassa (0–1, 0–1), valonsäteille
    photos_winter: tuple[str, ...] = ()  # talvikuvat (marras–maaliskuu); tyhjä = käytetään photos-kuvia
    # Auringon paikka kuvakohtaisesti: ((tiedostonimi, (x, y)), ...), x ja y 0–1 kuvan leveydestä/korkeudesta
    sun_points: tuple[tuple[str, tuple[float, float]], ...] = ()
    # Lähteiden pienet logot tekstin sijaan (vain luvan kanssa): ((avain, tiedosto), ...), avain "fmi" tai "fgr"
    source_logos: tuple[tuple[str, str], ...] = ()
    # Tarinatyypin oma kuva (STORY_PHOTOS): ((tyyppi, tiedosto), ...), tyyppi aktiivisuus, kisat tai tulokset
    story_photos: tuple[tuple[str, str], ...] = ()
    course_logo: str = ""            # radan logo (COURSE_LOGO): videossa seuran logo vaihtuu siihen puolivälissä

    @classmethod
    def from_config(cls, club_name: str, color: str, logo_path: str, photos: str = "", template: str = "",
                    video: str = "", source_logos: str = "", photos_winter: str = "", photo_sun: str = "",
                    story_photos: str = "", course_logo: str = "") -> "Brand":
        template = template if template and Path(template).is_file() else ""
        video = video if video and Path(video).is_file() else ""
        logos = tuple((k.strip().lower(), v.strip()) for k, _, v in (p.partition("=") for p in source_logos.split(","))
                      if v.strip() and Path(v.strip()).is_file())
        return cls(club_name, parse_color(color), logo_path, find_photos(photos), template, video,
                   source_logos=logos, photos_winter=find_photos(photos_winter), sun_points=parse_sun_points(photo_sun),
                   story_photos=parse_story_photos(story_photos),
                   course_logo=course_logo if course_logo and Path(course_logo).is_file() else "")

    def sun_for(self, photo: str) -> tuple[float, float] | None:
        """Auringon paikka annetussa kuvassa (PHOTO_SUN-asetuksesta), tai None."""
        name = Path(photo).name.lower()
        return next((p for n, p in self.sun_points if n == name), self.sun_point)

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
    """Rivittää tekstin sanojen kohdalta (sitova välilyönti U+00A0 pitää sanat samalla rivillä, esim. "4 h")."""
    lines: list[str] = []
    for word in re.split(r"[ \t\r\n]+", text.strip()):
        if not word:
            continue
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


def parse_sun_points(spec: str) -> tuple[tuple[str, tuple[float, float]], ...]:
    """PHOTO_SUN-asetus "talvi.jpg=0.76,0.38;kesa.png=0.35,0.59" -> ((tiedostonimi, (x, y)), ...).

    x ja y ovat auringon paikka kuvassa osuutena leveydestä ja korkeudesta (0–1).
    Virheelliset kohdat ohitetaan.
    """
    out = []
    for part in (spec or "").split(";"):
        name, _, xy = part.partition("=")
        try:
            x, y = (float(v) for v in xy.split(","))
        except ValueError:
            continue
        if name.strip() and 0 <= x <= 1 and 0 <= y <= 1:
            out.append((Path(name.strip()).name.lower(), (x, y)))
    return tuple(out)


STORY_PHOTO_KINDS = {"tulevat-kisat": "aktiivisuus", "onnea-kisaan": "kisat"}   # muut tulostarinat: "tulokset"


def parse_story_photos(spec: str) -> tuple[tuple[str, str], ...]:
    """STORY_PHOTOS-asetus "aktiivisuus=data/kuvat/taivas,tulokset=data/kuvat/kori.jpg" -> ((tyyppi, tiedosto), ...).

    Tyypit: aktiivisuus (tulevat kisat), kisat (kisapäivän "Onnea kisaan!") ja tulokset (kaikki tulostarinat).
    Arvo voi olla kuvatiedosto tai kansio. Saman tyypin voi antaa useaan kertaan; silloin kuva
    arvotaan niistä joka julkaisuun. Puuttuvat tiedostot ohitetaan.
    """
    out = []
    for part in (spec or "").split(","):
        kind, _, path = part.partition("=")
        if kind.strip() and path.strip():
            out += [(kind.strip().lower(), f) for f in find_photos(path.strip())]
    return tuple(out)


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
def _photo(path: str) -> Image.Image:
    """Kuva rajattuna tarinan kokoon, sellaisenaan."""
    from PIL import ImageOps

    photo = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    return ImageOps.fit(photo, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))


@lru_cache(maxsize=1)
def _shade_mask() -> Image.Image:
    """Tummennuksen voimakkuus riveittäin: ylä- ja alareuna tummempia (logo, alateksti)."""
    shade = Image.new("L", (1, HEIGHT))
    for y in range(HEIGHT):
        t = y / HEIGHT
        edge = max(0.0, 1 - min(t, 1 - t) * 4)            # 1 reunoilla, 0 neljänneksen päässä
        shade.putpixel((0, y), int(255 * (0.62 + 0.25 * edge)))
    return shade.resize((WIDTH, HEIGHT))


def _darken(img: Image.Image, amount: float = 1.0) -> Image.Image:
    """Tummentaa kuvan tekstien alle. amount 0 = ei lainkaan, 1 = täysi tummennus."""
    if amount <= 0:
        return img
    mask = _shade_mask() if amount >= 1 else _shade_mask().point(lambda v: int(v * amount))
    return Image.composite(Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND_TOP), img, mask)


@lru_cache(maxsize=8)
def _photo_background(path: str) -> Image.Image:
    """Kuva rajattuna tarinan kokoon ja tummennettuna, jotta teksti erottuu."""
    return _darken(_photo(path))


@lru_cache(maxsize=2)
def _template(path: str) -> Image.Image:
    from PIL import ImageOps

    return ImageOps.fit(Image.open(path).convert("RGB"), (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS)


WINTER_MONTHS = {11, 12, 1, 2, 3}           # talvikuvat näinä kuukausina (sama kuin ratojen talvikausi)


def _season_photos(brand: Brand, today: date | None = None) -> tuple[str, ...]:
    """Vuodenajan kuvat: talvella talvikuvat, muuten kesäkuvat (tai toiset, jos niitä ei ole)."""
    winter = (today or date.today()).month in WINTER_MONTHS
    return (brand.photos_winter or brand.photos) if winter else (brand.photos or brand.photos_winter)


def _pick_photo(brand: Brand, today: date | None = None) -> str | None:
    """Kuva vuodenajan mukaan: talvella talvikuvat, muuten kesäkuvat.

    Jos jommankumman vuodenajan kuvia ei ole, käytetään toisia. Kuva arvotaan joka videoon,
    joten peräkkäiset julkaisut ja esikatselut saavat eri kuvan (jos kuvia on useita).
    """
    photos = _season_photos(brand, today)
    return random.choice(photos) if photos else None


def _pick_greeting_photo(brand: Brand, sky: str, seconds: float = 15, fps: int = 30,
                         today: date | None = None) -> str | None:
    """Kelitervehdyksen kuva: arvotaan ensisijaisesti niistä, joiden taustavideo on jo valmiina
    tämän päivän säälle. Valmiilla taustalla video valmistuu moninkertaisesti nopeammin."""
    photos = _season_photos(brand, today)
    ready = [p for p in photos if background_path(brand, p, sky, seconds, fps).is_file()]
    return random.choice(ready or list(photos)) if photos else None


def _story_photo(brand: Brand, kind: str, today: date | None = None) -> str | None:
    """Tarinatyypin oma kuva (STORY_PHOTOS, arvotaan jos useita), muuten vuodenajan kuva."""
    own = [path for k, path in brand.story_photos if k == kind]
    return random.choice(own) if own else _pick_photo(brand, today)


@lru_cache(maxsize=4)
def _logo(path: str, max_width: int) -> Image.Image | None:
    if not path or not Path(path).is_file():
        return None
    logo = Image.open(path).convert("RGBA")
    logo.thumbnail((max_width, max_width))
    return logo


# Videon puolivälissä seuran logo vaihtuu radan logoksi (COURSE_LOGO): ensin vanha häivytetään
# nopeasti kokonaan pois, vasta sitten uusi tuodaan esiin, jotta logot eivät ole päällekkäin.
LOGO_SWAP_AT, LOGO_OUT_FOR, LOGO_IN_FOR = 4.8, 0.5, 0.8


@lru_cache(maxsize=8)
def _trimmed(path: str, max_width: int) -> Image.Image | None:
    """Logo ilman läpinäkyviä reunoja, pienennettynä (itse logoa ei muuteta)."""
    if not path or not Path(path).is_file():
        return None
    logo = Image.open(path).convert("RGBA")
    box = logo.getchannel("A").getbbox()
    logo = logo.crop(box) if box else logo
    logo.thumbnail((max_width, max_width), Image.Resampling.LANCZOS)
    return logo


def _header_logo(brand: Brand, max_width: int) -> Image.Image | None:
    """Tarinan ylälaidan logo: seuran logo (CLUB_LOGO)."""
    return _logo(brand.logo_path, max_width)


def _course_logo(brand: Brand, max_width: int) -> Image.Image | None:
    """Radan logo (COURSE_LOGO), johon videon logo vaihtuu puolivälissä. None, jos ei asetettu."""
    return _trimmed(brand.course_logo, max_width) if brand.course_logo else None


def _background(brand: Brand) -> Image.Image:
    """Oma pohjakuva, päivän taustakuva radalta tummennettuna, tai tumma liukuväri."""
    if brand.template:
        return _template(brand.template).copy()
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
    """Piirtää ylös logon (tai seuran nimen). Oma pohjakuva (STORY_TEMPLATE) sisältää jo logon."""
    if brand.template:
        return img
    d = ImageDraw.Draw(img)
    logo = _header_logo(brand, 620)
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
    # Liukulukurajaus: kokonaisluvuilla rajaus hyppisi pikselin kerrallaan epätasaisin välein.
    w, h = WIDTH / factor, HEIGHT / factor
    left, top = (WIDTH - w) / 2, (HEIGHT - h) / 2
    return img.resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR, box=(left, top, left + w, top + h))


def _header_bottom(brand: Brand) -> int:
    if brand.template:
        return TEMPLATE_TEXT_TOP
    logo = _header_logo(brand, 620)
    return SAFE_TOP + (logo.height if logo is not None else 110) + 60


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()


FOOTER_Y = HEIGHT - 205                    # lähteet ihan alareunaan, juuri Instagramin vastauskentän yläpuolelle
SOURCE_LOGO_HEIGHT = 38


def _footer(d: ImageDraw.ImageDraw, text: str) -> None:
    """Lähteet pienellä tekstillä alareunaan."""
    _center(d, FOOTER_Y, text, _font(21), MUTED)


def _source_row(img: Image.Image, sources: tuple[tuple[str, str], ...], logos: dict[str, str]) -> None:
    """Lähteet yhdeksi riviksi alareunaan: logo sellaisenaan (vain koko muuttuu), muuten pieni teksti."""
    parts: list[Image.Image] = []
    for key, text in sources:
        im = None
        if key in logos:
            try:
                im = Image.open(logos[key]).convert("RGBA")
                w = round(im.width * SOURCE_LOGO_HEIGHT / im.height)
                im = im.resize((w, SOURCE_LOGO_HEIGHT), Image.Resampling.LANCZOS)
            except OSError:
                im = None
        if im is None:
            f = _font(21)
            probe = ImageDraw.Draw(img)
            im = Image.new("RGBA", (int(probe.textlength(text, font=f)) + 4, SOURCE_LOGO_HEIGHT), (0, 0, 0, 0))
            _text(ImageDraw.Draw(im), (0, (SOURCE_LOGO_HEIGHT - 24) // 2), text, font=f, fill=MUTED)
        parts.append(im)
    gap = 36
    x = (WIDTH - sum(im.width for im in parts) - gap * (len(parts) - 1)) // 2
    for im in parts:
        img.alpha_composite(im, (max(0, x), FOOTER_Y - 8))
        x += im.width + gap


# ------------------------------------------------------------------ #
# Tulevat kisat kotiradalla
# ------------------------------------------------------------------ #
def _when(dt: datetime | None, raw: str = "") -> str:
    if dt is None:
        return raw or "aika ei tiedossa"
    text = fmt_short(dt)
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
        x, inner = MARGIN + 44, width - 80
        _text(d, (x, y + 24), _when(c.start_at, c.date_raw).upper(), font=_font(32, True), fill=brand.accent)
        name_lines = _wrap(d, comp_name(c.name), _font(40, True), inner, max_lines=2)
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
        lines.append(f"📅 {_when(c.start_at, c.date_raw)} – {comp_name(c.name)}")
        lines.append(f"   Ilmoittaudu: {c.url}")
    lines += ["", "Tervetuloa heittämään! 👋", "", f"#frisbeegolf #discgolf #viikkokisat {brand.hashtag}"]
    return "\n".join(lines)


def upcoming_story(brand: Brand, course: str, comps: list["CompRow"]) -> Story:
    comps = comps[:MAX_UPCOMING]
    return Story(render_upcoming(brand, course, comps), "tulevat-kisat.png", upcoming_caption(brand, course, comps))


# ------------------------------------------------------------------ #
# Seuran oma tapahtuma
# ------------------------------------------------------------------ #
def render_event(brand: Brand, title: str, when: str, place: str, text: str) -> bytes:
    img = _canvas(brand)
    d = ImageDraw.Draw(img)
    width = WIDTH - 2 * MARGIN
    y = _header_bottom(brand) + 100
    for line in _wrap(d, title.upper(), _font(76, True), width, 3):
        _center(d, y, line, _font(76, True), TEXT)
        y += 92
    y += 20
    for line in (when, place):
        if line:
            _center(d, y, _fit(d, line, _font(44, True), width), _font(44, True), brand.accent)
            y += 62
    y += 40
    for line in _wrap(d, text, _font(38), width, 12):
        _center(d, y, line, _font(38), TEXT)
        y += 54
    return _png(img)


def event_story(brand: Brand, title: str, when: str, place: str = "", text: str = "") -> Story:
    caption = "\n".join(p for p in (f"📣 {title}", f"🗓️ {when}" if when else "", f"📍 {place}" if place else "",
                                     "", text, "", f"#frisbeegolf #discgolf {brand.hashtag}") if p is not None)
    caption = re.sub(r"\n{3,}", "\n\n", caption).strip()
    return Story(render_event(brand, title, when, place, text), "tapahtuma.png", caption)


# ------------------------------------------------------------------ #
# Viikon tulokset seuran jäseniltä (Metrixin seuran aktiivisuussyöte)
# ------------------------------------------------------------------ #
WEEK_TITLE = "Tämän viikon tuloksia seuran jäseniltä."
WEEK_CHEER = "Hienoa suorittamista!"


def _week_lines(blocks: list["CompetitionBlock"], won: list[str]) -> list[tuple[str, str, str]]:
    """Tarinan rivit: (tyyppi, vasen teksti, oikea teksti). Tyypit: comp, player, gap, cheer, win."""
    lines: list[tuple[str, str, str]] = []
    for b in blocks:
        lines.append(("comp", b.name, b.date_text))
        # Sama muoto kuin tekstissä (club_week_caption): luokka omana rivinään, pelaajarivit ilman luokkaa.
        lines += [("player", _week_name(p), par_label(p.to_par)) for p in b.players if not p.class_name]
        first = not any(not p.class_name for p in b.players)
        for cls in dict.fromkeys(p.class_name for p in b.players if p.class_name):
            if not first:
                lines.append(("gap", "", ""))
            first = False
            lines.append(("class", cls, ""))
            lines += [("player", _week_name(p), par_label(p.to_par)) for p in b.players if p.class_name == cls]
        lines.append(("gap", "", ""))
    lines.append(("cheer", WEEK_CHEER, ""))
    lines += [("win", text, "") for text in won]
    return lines


WEEK_ROW_HEIGHTS = {"comp": 64, "class": 50, "info": 46, "player": 52, "gap": 24, "cheer": 70, "win": 56, "host": 70, "season": 42,
                    "logo": 230}
SEASON_CHARS = 44                           # kauden isäntien lista rivitetään noin näin pitkiksi riveiksi
SEASON_LINES = 4                            # ... enintään näin monelle riville
NAME_SEP = "\x1f"                           # nimien erotin: rivitys vain nimien välistä, ei nimen keskeltä


def _wrap_names(draw: ImageDraw.ImageDraw, names: list[str], font, max_width: float,
                max_lines: int = SEASON_LINES, sep: str = " · ") -> list[str]:
    """Rivittää nimet kokonaisina: "Lännen/Palon Katsastus" ei katkea kahdelle riville."""
    lines: list[str] = []
    for name in names:
        if lines and draw.textlength(lines[-1] + sep + name, font=font) <= max_width:
            lines[-1] += sep + name
        else:
            lines.append(name)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _fit(draw, lines[-1] + " …", font, max_width)
    return [_fit(draw, line, font, max_width) for line in lines]
HOST_FONT = 54                              # väyläisännän nimi viikkarin tulostarinassa (isompi kuin tulosrivit)


WRAP_CHARS = 30                             # tätä pidemmät tsemppi- ja onnittelurivit jaetaan kahdelle riville


def _week_height(lines: list[tuple[str, str, str]]) -> int:
    def rows(kind: str, text: str) -> int:
        if kind == "season":
            return min(SEASON_LINES, -(-len(text.replace(NAME_SEP, " · ")) // SEASON_CHARS))
        return 2 if kind in ("cheer", "win", "host") and len(text) > WRAP_CHARS else 1
    return sum(WEEK_ROW_HEIGHTS[kind] * rows(kind, left) for kind, left, _ in lines)


def _rows_layer(brand: Brand, title: str, subtitle: str, count: int, make_lines, top: int | None = None
                ) -> tuple[Image.Image, list[tuple[int, int]]]:
    """Tulostarinan tekstit läpinäkyvälle kerrokselle: logo, otsikko ja rivit.

    `make_lines(n)` antaa rivit n ensimmäisestä ryhmästä. Paljon rivejä → teksti pienenee;
    viimeisenä keinona viimeisiä ryhmiä jätetään pois. Palauttaa (kerros, kaistat), jossa
    kaistat ovat jokaisen tekstirivin pystyalueet (y0, y1) videon porrastettua esiin tuloa varten.
    `top` annettuna: logoa ei piirretä (video piirtää sen itse) ja tekstit alkavat tästä.
    """
    img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    bands: list[tuple[int, int]] = []
    if top is None:
        img = _decorate(img, brand)
        y = _header_bottom(brand)
        bands.append((0, y))                               # logo
    else:
        y = top
    d = ImageDraw.Draw(img)
    width = WIDTH - 2 * MARGIN
    top = y
    for line in _wrap(d, title, _font(58, True), width, 3):
        _center(d, y, line, _font(58, True), TEXT)
        y += 72
    if subtitle:
        _center(d, y + 4, _fit(d, subtitle, _font(36), width), _font(36), MUTED)
        y += 56
    bands.append((top, y + 10))                            # otsikko
    y += 40

    room = SAFE_BOTTOM - y
    lines = make_lines(count)
    scale = next((k for k in (1.0, 0.9, 0.8, 0.7) if _week_height(lines) * k <= room), 0.62)
    while count > 1 and _week_height(lines) * scale > room:
        count -= 1
        lines = make_lines(count)
    fonts = {
        "comp": _font(round(42 * scale), True), "player": _font(round(38 * scale)), "info": _font(round(32 * scale)),
        "class": _font(round(36 * scale), True),
        "cheer": _font(round(46 * scale), True), "win": _font(round(40 * scale), True),
        "host": _font(round(HOST_FONT * scale), True), "season": _font(round(32 * scale)),
    }
    for kind, left, right in lines:
        if kind == "gap":
            y += round(24 * scale)
            continue
        top = y
        if kind == "logo":           # väyläisännän logo (polku), ilman taustaa
            from .sponsor_stories import sponsor_logo
            logo = sponsor_logo(left, round(560 * scale), round(160 * scale))   # pystylogo 1,3 × korkeampi
            if logo.width > 1:
                box = round(WEEK_ROW_HEIGHTS[kind] * scale)
                img.alpha_composite(logo, ((WIDTH - logo.width) // 2, y + max(0, (box - logo.height) // 2)))
            y += round(WEEK_ROW_HEIGHTS[kind] * scale)
            bands.append((max(top - 4, 0), min(y + 4, HEIGHT)))
            continue
        f = fonts[kind]
        if kind == "season":         # kauden muut isännät pienellä, keskitettynä, nimet kokonaisina
            for part in _wrap_names(d, left.split(NAME_SEP), f, width):
                _center(d, y, part, f, TEXT)
                y += round(42 * scale)
        elif kind in ("cheer", "win", "host"):
            if kind == "cheer":
                y += round(16 * scale)
                top = y
            for part in _wrap(d, left, f, width, 2):
                _center(d, y, part, f, TEXT)
                y += round({"cheer": 54, "win": 56, "host": 68}[kind] * scale)
        else:
            x = MARGIN + {"comp": 0, "class": 20}.get(kind, 40)
            right_w = d.textlength(right, font=f) if right else 0
            _text(d, (x, y), _fit(d, left, f, WIDTH - MARGIN - x - right_w - 30), font=f, fill=TEXT)
            if right:
                _text(d, (WIDTH - MARGIN - right_w, y), right, font=f, fill=TEXT)
            y += round(WEEK_ROW_HEIGHTS[kind] * scale)
        bands.append((max(top - 4, 0), min(y + 4, HEIGHT)))
    return img, bands


def _with_credit(rows: tuple[Image.Image, list[tuple[int, int]]], credit: str
                 ) -> tuple[Image.Image, list[tuple[int, int]]]:
    """Kuvan oikeuksien omistaja pienellä tekstillä alareunaan (esim. "Kuva: Etunimi Sukunimi / Unsplash")."""
    layer, bands = rows
    if credit:
        _footer(ImageDraw.Draw(layer), credit)
        bands = bands + [(FOOTER_Y - 4, FOOTER_Y + 34)]
    return layer, bands


def _render_rows(brand: Brand, title: str, subtitle: str, count: int, make_lines, today: date | None,
                 credit: str = "") -> bytes:
    """Tulostarina kuvana (PNG)."""
    img = _week_background(brand, today).convert("RGBA")
    layer, _ = _with_credit(_rows_layer(brand, title, subtitle, count, make_lines), credit)
    img.alpha_composite(layer)
    return _png(img.convert("RGB"))


# Tulostarinan animaatio, samaan tapaan kuin kelitervehdyksessä: kuva näkyy ensin kirkkaana,
# tummuu ja sumenee hieman, ja tekstit tulevat esiin rivi kerrallaan.
ROWS_SECONDS, ROWS_FPS = VIDEO_SECONDS, VIDEO_FPS   # sama pituus kuin kaikissa tarinoissa
ROWS_TEXT_START = 0.4        # s tummennuksen alusta, kun logo ja otsikko alkavat näkyä
ROWS_STAGGER = 0.12          # s rivien välillä
ROWS_FADE = 0.5              # s yhden rivin esiin tulo


def _rows_frames(brand: Brand, layer: Image.Image, bands: list[tuple[int, int]], today: date | None,
                 seconds: int = ROWS_SECONDS, fps: int = ROWS_FPS):
    photo = None if brand.template else _pick_photo(brand, today)
    clear = _photo(photo) if photo else _week_background(brand, today)
    intro = INTRO_SECONDS if photo else 0.0
    start = intro + (ROWS_TEXT_START if photo else 0.2)
    crops = [layer.crop((0, y0, WIDTH, y1)) for y0, y1 in bands]
    for i in range(seconds * fps):
        t = i / fps
        img = _zoom(clear, 1 + ZOOM * t / seconds) if photo else clear.copy()
        if photo:
            img = _darken(img, _smooth((t - intro) / DARKEN_SECONDS))
            img = _soften(img, BLUR_MAX * _smooth((t - intro - BLUR_START) / 2.0))
        frame = img.convert("RGBA")
        for j, ((y0, _), crop) in enumerate(zip(bands, crops)):
            k = _smooth((t - start - j * ROWS_STAGGER) / ROWS_FADE)
            if k <= 0:
                break
            frame.alpha_composite(_fade(crop, k), (0, y0))
        yield frame


def _rows_story(brand: Brand, title: str, subtitle: str, count: int, make_lines, today: date | None,
                name: str, caption: str, animate: bool = True, kind: str = "", credit: str = "",
                still: bool = False) -> Story:
    """Tulostarina animoituna videona (MP4, ilman ffmpegiä GIF) tai kuvana (animate=False).

    `kind` = STORY_PHOTOS-tyyppi, jonka kuvaa käytetään (oletus tarinan nimen mukaan).
    `credit` = kuvan oikeuksien omistaja, näytetään pienellä alareunassa.
    `still` = lisäksi pysäytyskuva (PNG) Facebookin kuvajulkaisuun (Story.still).
    """
    image = _render_rows(brand, title, subtitle, count, make_lines, today, credit) if still or not animate else b""
    if not animate:
        return Story(image, f"{name}.png", caption, still=image)
    kind = kind or STORY_PHOTO_KINDS.get(name, "tulokset")
    photo = None if brand.template or brand.video else _story_photo(brand, kind, today)
    if photo:
        # Sama video kuin kelitervehdyksessä (seuran kesä- tai talvikuva, valo, sumennus); vain tekstit vaihtuvat.
        logo, course = _header_logo(brand, PHOTO_LOGO_WIDTH), _course_logo(brand, PHOTO_LOGO_WIDTH)
        top = PHOTO_LOGO_Y + max(logo.height if logo is not None else 80, course.height if course is not None else 0) + 50
        rows = _with_credit(_rows_layer(brand, title, subtitle, count, make_lines, top=top), credit)
        frames = _photo_greeting_frames(brand, Greeting("", ""), photo, VIDEO_SECONDS, VIDEO_FPS, rows=rows)
        data, ext = encode_video(frames, crf=VIDEO_CRF)
    else:
        layer, bands = _with_credit(_rows_layer(brand, title, subtitle, count, make_lines), credit)
        data, ext = encode_video(_rows_frames(brand, layer, bands, today), fps=ROWS_FPS, crf=VIDEO_CRF)
    return Story(data, f"{name}.{ext}", caption, still=image)


def _week_background(brand: Brand, today: date | None) -> Image.Image:
    """Kesäkuva kesällä, talvikuva talvella (tummennettuna), muuten tavallinen tausta."""
    if not brand.template:
        photo = _pick_photo(brand, today)
        if photo:
            return _photo_background(photo).copy()
    return _background(brand)


def _week_name(p) -> str:
    """"5. Harri Paavola" (luokka on otsikkorivillä)."""
    return f"{p.place}. {p.name}" if p.place else p.name


def _week_player(p) -> str:
    """"5. Harri Paavola −7" (luokka on otsikkorivillä)."""
    return f"{_week_name(p)} {par_label(p.to_par)}".rstrip()


def club_week_caption(brand: Brand, blocks: list["CompetitionBlock"], won: list[str]) -> str:
    lines = [WEEK_TITLE, ""]
    for b in blocks:
        lines.append(f"{b.name} {b.date_text}".rstrip())
        # Luokka omana otsikkorivinään, pelaajarivit ilman luokkaa (Juho 19.12.2026). Luokat siinä
        # järjestyksessä kuin ne tulevat vastaan tuloksen mukaan; luokattomat (ei sijoitusta) heti kisan alle.
        lines += [_week_player(p) for p in b.players if not p.class_name]
        first = not any(not p.class_name for p in b.players)
        for cls in dict.fromkeys(p.class_name for p in b.players if p.class_name):
            if not first:
                lines.append("")
            first = False
            lines.append(cls)
            lines += [_week_player(p) for p in b.players if p.class_name == cls]
        lines.append("")
    lines.append(WEEK_CHEER)
    lines += [f"{text} 🏆" for text in won]
    lines += ["", f"#frisbeegolf #discgolf {brand.hashtag}"]
    return "\n".join(lines)


def club_week_story(brand: Brand, blocks: list["CompetitionBlock"], won: list[str], today: date | None = None,
                    animate: bool = True) -> Story:
    return _rows_story(brand, WEEK_TITLE, "", len(blocks), lambda n: _week_lines(blocks[:n], won), today,
                       "viikon-tulokset", club_week_caption(brand, blocks, won), animate)


# ------------------------------------------------------------------ #
# Juhlapäivän tervehdys (holidays.py)
# ------------------------------------------------------------------ #
CREDITS_FILE = "kuvaajat.txt"


def photo_credit(photo: str) -> str:
    """Kuvan oikeuksien omistaja kuvakansion tiedostosta kuvaajat.txt.

    Tiedostossa on rivi kuvaa kohden: `tiedostonimi = teksti`, esim.
    `itsenaisyyspaiva.jpg = Kuva: Joakim Honkasalo / Unsplash`. #-alkuiset rivit ovat
    kommentteja. Tyhjä, jos kuvaa ei ole tiedostossa (esim. seuran omat kuvat).
    """
    path = Path(photo)
    for folder in (path.parent, path.parent.parent):    # kuvakansio, tai sen yläkansio (data/juhlat/juhannus/a.jpg)
        credits = folder / CREDITS_FILE
        try:
            text = credits.read_text(encoding="utf-8-sig") if credits.is_file() else ""
        except (OSError, UnicodeDecodeError):
            continue
        for line in text.splitlines():
            name, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#") and name.strip().lower() == path.name.lower():
                return value.strip()
    return ""


def holiday_story(brand: Brand, title: str, subtitle: str, lines: tuple[str, ...], key: str, caption: str,
                  photos: tuple[str, ...] = (), today: date | None = None, animate: bool = True) -> Story:
    """Juhlatervehdys samalla videolla kuin muut tarinat: kuva, logo, otsikko ja tervehdys.

    `photos` = juhlan omat kuvat (data/juhlat/<key>.jpg); ilman niitä vuodenajan kuva. Kuvan
    oikeuksien omistaja (kuvaajat.txt) näytetään tarinan alareunassa ja lisätään saatetekstiin.
    Alaotsikko (esim. "Suomi 109v") näytetään isona otsikon alla.
    """
    credit = ""
    if photos:
        photo = random.choice(photos)
        credit = photo_credit(photo)
        brand = replace(brand, story_photos=brand.story_photos + ((f"juhla-{key}", photo),))
        if credit:
            body, sep, tags = caption.rpartition("\n\n#")
            caption = f"{body}\n\n{credit}{sep}{tags}" if sep else f"{caption}\n\n{credit}"

    def make_lines(_n: int) -> list[tuple[str, str, str]]:
        out: list[tuple[str, str, str]] = [("cheer", subtitle, ""), ("gap", "", "")] if subtitle else []
        return out + [("win", line, "") for line in lines]

    return _rows_story(brand, title, "", 1, make_lines, today, f"juhla-{key}", caption, animate, kind=f"juhla-{key}",
                       credit=credit)


# ------------------------------------------------------------------ #
# Kotiradan viikkarin tulokset (luokittain top 3)
# ------------------------------------------------------------------ #
def _podium_lines(podiums: list["ClassReport"], thanks: list[str] | None = None,
                  season: list[str] | None = None, logo: str = "") -> list[tuple[str, str, str]]:
    """Luokka otsikkona ja sen alla sijoitus (jaettu sija T2), nimi ja tulos. Lopuksi kiitos isännälle."""
    lines: list[tuple[str, str, str]] = []
    for c in podiums:
        lines.append(("comp", c.name, ""))
        lines += [("player", f"{p.label}. {p.name}", par_label(p.to_par)) for p in c.placings]
        lines.append(("gap", "", ""))
    if thanks:   # "Kiitos väyläisännälle!" ja isäntien nimet isommalla fontilla
        lines += [("gap", "", ""), ("win", thanks[0], "")]
        if logo:                     # isännän logo kiitosrivin alla (polku kansiosta)
            lines.append(("logo", logo, ""))
        lines += [("host", text, "") for text in thanks[1:]]
    if season:   # "Menossa mukana:" omalla rivillään ja kauden muut isännät pienemmällä sen alla
        lines += [("gap", "", ""), ("win", "Menossa mukana:", ""), ("season", NAME_SEP.join(season), "")]
    if thanks or season:
        return lines
    return lines[:-1] if lines else lines


def weekly_results_story(brand: Brand, results: "CompetitionResults", when: datetime | None = None,
                         url: str = "", animate: bool = True, report: str = "", hosts: list | None = None,
                         season: list[str] | None = None, logo: str = "") -> Story:
    """Viikkarin tulokset: jokaisen luokan kolme parasta. Taustana kauden kuva.

    `report` = viikkariraportti (weekly_report.build_report), joka on saatetekstinä sellaisenaan
    Instagramissa, Facebookissa ja Discordissa. Ilman sitä tehdään raportti ilman säätä ja isäntiä.
    `hosts` = viikon väyläisännät: kiitos näkyy myös kuvassa isolla (tarinassa julkaisun tekstiä ei näytetä).
    `season` = kauden muut isännät, kuvassa pienemmällä.
    `logo` = viikon isännän logo (polku väyläisäntäkansiosta), kiitosrivin alla.
    """
    from .weekly_report import build_report, class_reports, clean_title, host_story_lines

    name = clean_title(results.name)
    podiums = class_reports(results)
    subtitle = _when(when) if when else ""
    thanks = host_story_lines(hosts or [])
    if logo and len(hosts or []) == 1 and hosts[0].hole:   # logo kertoo nimen: sen alle vain väylä
        thanks = [thanks[0], f"Väylä {hosts[0].hole}"]
    caption = report or build_report(results, when, url, hosts, season=season)
    caption += f"\n\n#frisbeegolf #discgolf #viikkokisat {brand.hashtag}"
    return _rows_story(brand, f"Tulokset: {name}", subtitle, len(podiums),
                       lambda n: _podium_lines(podiums[:n], thanks, season, logo if thanks else ""),
                       when.date() if when else None, "viikkarin-tulokset", caption, animate)


# ------------------------------------------------------------------ #
# Kisapäivä: aamun "Onnea kisaan!" ja illan tulokset (services/competition_day.py)
# ------------------------------------------------------------------ #
def _morning_lines(comps: list["DayCompetition"], cheer: str = MORNING_CHEER,
                   with_date: bool = False) -> list[tuple[str, str, str]]:
    lines: list[tuple[str, str, str]] = []
    for c in comps:
        lines.append(("comp", c.name, when_text(c, with_date)))
        if info := info_line(c):
            lines.append(("info", info, ""))
        lines += [("player", name, "") for name in c.players.values()]
        lines.append(("gap", "", ""))
    lines.append(("cheer", cheer, ""))
    return lines


def _subtitle(group: str, day: date | None) -> str:
    """Alaotsikko: ryhmä (PDGA-kisat / Viikkokisat) ja päivä, esim. "PDGA-kisat · pe 11.12."."""
    when = fmt_short(day, missing="")
    return " · ".join(p for p in (group, when) if p)


def competition_morning_story(brand: Brand, comps: list["DayCompetition"], day: date, animate: bool = True,
                              group: str = "") -> Story:
    """Kisapäivän aamu: kisat, joihin seuran jäseniä on ilmoittautunut, ja sääennuste."""
    return _rows_story(brand, MORNING_TITLE, _subtitle(group, day), len(comps), lambda n: _morning_lines(comps[:n]), day,
                       "onnea-kisaan", morning_caption(comps, brand.hashtag, group=group), animate)


def competition_upcoming_story(brand: Brand, comps: list["DayCompetition"], today: date, animate: bool = True,
                               group: str = "") -> Story:
    """Tulevat kisat, joihin seuran jäseniä on ilmoittautunut (seuraava viikko), päivät ja sää."""
    caption = morning_caption(comps, brand.hashtag, UPCOMING_TITLE, UPCOMING_CHEER, with_date=True, group=group)
    return _rows_story(brand, UPCOMING_TITLE, group, len(comps),
                       lambda n: _morning_lines(comps[:n], UPCOMING_CHEER, with_date=True), today,
                       "tulevat-kisat", caption, animate)


def _evening_lines(blocks: list["ResultBlock"]) -> list[tuple[str, str, str]]:
    lines: list[tuple[str, str, str]] = []
    for b in blocks:
        lines.append(("comp", b.title, ""))
        lines += [("player", p.label, par_label(p.to_par)) for p in b.players]
        lines += [("cheer", text, "") for text in b.cheers]
        lines += [("win", text, "") for text in b.congrats]
        lines.append(("gap", "", ""))
    return lines[:-1] if lines else lines


def competition_evening_story(brand: Brand, blocks: list["ResultBlock"], day: date, animate: bool = True,
                              group: str = "") -> Story:
    """Kisapäivän ilta: kierroksen tulokset (kisa jatkuu) tai kisan lopputulos sijoituksineen."""
    return _rows_story(brand, EVENING_TITLE, _subtitle(group, day), len(blocks), lambda n: _evening_lines(blocks[:n]), day,
                       "kisapaivan-tulokset", evening_caption(blocks, brand.hashtag, group), animate)


# ------------------------------------------------------------------ #
# Kelitervehdys: animoitu video (rata auki tai kiinni)
# ------------------------------------------------------------------ #
@dataclass
class Greeting:
    """Tervehdyksen tekstit. `nice` = komia keli."""

    title: str
    sub: str
    weather: str = ""
    list_title: str = ""
    items: tuple[str, ...] = ()
    nice: bool = False
    sky: str = ""               # sääefekti: aurinko, puolipilvi, pilvi, sade, lumi, sumu (weather_fx.py)
    footer: str = ""            # lähteet, esim. "Sää: Ilmatieteen laitos · lähde: frisbeegolfradat.fi"
    hours: tuple = ()           # tuntiennuste (services.weather.Hour): 5 seuraavaa aikaa 2 h välein
    sources: tuple[tuple[str, str], ...] = ()   # ((avain, teksti), ...) alareunaan; logo korvaa tekstin
    temperature: float | None = None            # iso lämpötila sääkuvakkeen vieressä
    daylight: str = ""                          # "Aurinko laskee 15.02, joten aloita heitot 13.02"
    day: str = ""                               # päivän kulku: "Aamupäivällä on aurinkoista, illasta alkaa satamaan."
    level: str = ""                             # kelin taso (services/weather.py: LEVELS)
    icon: str = ""                              # ison sääkuvakkeen tyyppi (weather_fx.icon_for_symbol), tyhjä = sky
    sun: tuple[str, str, str] = ()              # (nousu, lasku, aloita viimeistään) "HH.MM" (services/sun.py: sun_times)
    note: str = ""                              # tilastorivi: vuoden ennätys tai kalenteripäivä (weather_stats.py)


# Kelitervehdyksen tekstit kelin tason mukaan (services/weather.py: Forecast.level): (otsikko, alarivi).
# Juho 8.12.2026: case 1 loistava, 2 epävakaista, 3 paska keli, 4 myrsky; muut tasot niiden väliin.
OPEN_TEXTS = {
    "taydellinen": ("Täydellinen frisbeegolfkeli!", "Aurinko paistaa ja tuuli on tyyntä. Nyt radalle!"),
    "loistava": ("Loistava keli kiekoille!", "Poutaa ja tyyntä, tervetuloa heittämään!"),
    "pakkanen": ("Pakkasta, mutta poutaa!", "Kerrasto alle ja lämpimät hanskat taskuun"),
    "helle": ("Hellekeli!", "Vesipullo bägiin ja aurinkorasvaa iholle"),
    "tuulinen": ("Tuulinen päivä", "Ota vakaampaa kiekkoa bägiin"),
    "sumu": ("Sumuinen keli", "Kirkasvärinen kiekko mukaan, ettei se katoa sumuun"),
    "lumi": ("Lumista heittelyä!", "Kirkkaanvärinen kiekko mukaan, niin se löytyy hangesta"),
    "epavakaa": ("Epävakaista keliä", "Varaudu sateen vaaraan"),
    "paska": ("Keli on asennekysymys", "Muista pukeutua oikein"),
    "myrsky": ("Älä lähde radalle", "Nyt on paree pysyä kotona"),
}
NEARBY_TITLE = "Suuntaa lähiradoille heittämään:"
# Kun kotirata on kiinni, ei kutsuta radalle (Juho 9.12.2026): "tervetuloa heittämään" -rivit vaihdetaan,
# ja kotirata näkyy lähiratalistan alussa merkinnällä (SULJETTU).
CLOSED_TEXTS = {"loistava": ("Hyvä keli kiekoille!", "Poutaa ja tyyntä")}
CLOSED_MARK = "(SULJETTU)"
MAX_NEARBY = 6       # lähiratoja kelitervehdyksessä (6. rata Mietaan Kierros, Juho 20.12.2026)


def greeting_texts(course: str, is_open: bool, forecast: "Forecast | None", limits: "WeatherLimits | None",
                   nearby: list[str], next_comp: str = "", reason: str = "", footer: str = "",
                   now: datetime | None = None, daylight: str = "", sun: tuple[str, str, str] = (),
                   note: str = "") -> Greeting:
    """Tervehdyksen sisältö radan tilan ja kelin tason mukaan (OPEN_TEXTS).

    Kun rata on kiinni, videon lopussa näytetään lähiradat (ei enää "rata on kiinni" -riviä, Juho 8.12.2026).
    Myrskyllä ei lähiratoja eikä auringonlaskua: radalle ei kannata lähteä.
    `nice` = tervehdys julkaistaan (ei liian kylmä).
    """
    from .weather_fx import icon_for_symbol, sky_for_symbol

    level = forecast.level(limits) if forecast is not None else None
    nice = level is not None or forecast is None       # ilman ennustetta tervehdys tehdään ilman säätietoja
    course = course or "Kotirata"
    weather = forecast.summary if forecast is not None else ""
    day = forecast.day_course if forecast is not None else ""
    sky = sky_for_symbol(forecast.symbol) if forecast is not None else ""
    hours = tuple(forecast.next_hours(now)) if forecast is not None else ()
    temp = forecast.temperature if forecast is not None else None
    if level:
        title, sub = OPEN_TEXTS[level]
        if not is_open:
            title, sub = CLOSED_TEXTS.get(level, (title, sub))
    elif is_open:
        title, sub = f"{course} on auki", "Tervetuloa heittämään!"
    else:
        title, sub = "Lähiradoilla pääsee heittämään", ""
    storm = level == "myrsky"
    if storm:
        list_title, items = "", ()
    elif is_open:
        items = (next_comp,) if next_comp else ()
        list_title = "Seuraava kisa:" if items else ""
    else:
        items = tuple(nearby[:MAX_NEARBY])
        list_title = NEARBY_TITLE if items else ""
        if items:
            items = (f"{course} {CLOSED_MARK}",) + items      # kotirata ensin: näkyy selvästi, että se on kiinni
    return Greeting(title, sub, weather, list_title, items, nice, sky, footer, hours, temperature=temp,
                    daylight=daylight if nice and not storm else "", day=day, level=level or "",
                    icon=icon_for_symbol(forecast.symbol) if forecast is not None else "",
                    sun=tuple(sun) if nice and not storm and sun and all(sun) else (), note=note)


def _ease(t: float) -> float:
    t = min(max(t, 0.0), 1.0)
    return 1 - (1 - t) ** 3


def _greeting_layers(brand: Brand, g: Greeting) -> tuple[Image.Image, list[tuple[Image.Image, int, float]]]:
    """Logo- ja alatekstikerros sekä tekstikerrokset: (kuva, y, ilmestymisaika s tekstien alusta)."""
    base = _decorate(Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0)), brand)
    width = WIDTH - 2 * MARGIN
    probe = ImageDraw.Draw(base)
    if g.sources:
        _source_row(base, g.sources, dict(brand.source_logos))
    elif g.footer:
        _footer(probe, _fit(probe, g.footer, _font(21), width))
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

    y = _header_bottom(brand) + 120
    title_lines = [(t, _font(62, True), TEXT) for t in _wrap(probe, g.title, _font(62, True), width, 3)]
    layers.append((layer(title_lines), y, 0.0))
    y += layers[-1][0].height + 20
    sub_lines = [(t, _font(58, True), brand.accent) for t in _wrap(probe, g.sub, _font(58, True), width, 2)]
    layers.append((layer(sub_lines), y, 0.8))
    y += layers[-1][0].height + 10
    if g.daylight:
        layers.append((layer([(_fit(probe, g.daylight, _font(34), width), _font(34), TEXT)]), y, 1.1))
        y += layers[-1][0].height + 10
    if g.weather:
        layers.append((layer([(g.weather, _font(36), MUTED)]), y, 1.3))
        y += layers[-1][0].height + (10 if g.day else 40)
    if g.day:
        layers.append((layer([(t, _font(34), MUTED) for t in _wrap(probe, g.day, _font(34), width, 2)]), y, 1.4))
        y += layers[-1][0].height + 40
    if g.note:
        layers.append((layer([(t, _font(34), brand.accent) for t in _wrap(probe, g.note, _font(34), width, 5)]), y, 1.5))
        y += layers[-1][0].height + 30
    if g.items:
        lines = [(g.list_title, _font(38, True), TEXT)]
        lines += [(_fit(probe, n, _font(38), width), _font(38), TEXT) for n in g.items]
        layers.append((layer(lines, gap=18), y, 1.9))
        y += layers[-1][0].height + 50
    if g.hours and y + 250 <= FOOTER_Y - 15:
        layers.append((_hours_layer(g.hours), y, 2.5))
    return base, layers


def _hours_layer(hours) -> Image.Image:
    """Päivän ennuste sarakkeina: kellonaika, lämpötila, sää ja tuuli (Ilmatieteen laitos)."""
    im = Image.new("RGBA", (WIDTH, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    _center(d, 0, "Ennuste tänään", _font(38, True), TEXT)
    col = (WIDTH - 2 * MARGIN) / len(hours)
    for i, h in enumerate(hours):
        cx = MARGIN + col * (i + 0.5)
        temp = f"{h.temperature:+.0f}°" if h.temperature is not None else "–"
        wind = f"{h.wind:.0f} m/s" if h.wind is not None else ""
        for text, f, fill, yy in ((f"klo {h.hour}", _font(30), MUTED, 64), (temp, _font(56, True), TEXT, 104),
                                  (h.short, _font(30), TEXT, 176), (wind, _font(28), MUTED, 218)):
            if text:
                _text(d, (cx - d.textlength(text, font=f) / 2, yy), text, font=f, fill=fill)
    return im


def _smooth(t: float) -> float:
    """Pehmeä 0→1-käyrä (alkaa ja päättyy hitaasti), ettei sumennus nyi liikkeelle."""
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def _soften(img: Image.Image, k: float) -> Image.Image:
    """Sumentaa taustaa: k (0–1) kertoo säteen osuuden BLUR_RADIUS-maksimista.

    Aito Gaussin sumennus liukulukusäteellä, joten se voimistuu tasaisesti ruudusta toiseen.
    (Terävän ja sumean kuvan sekoitus näyttäisi usvalta eikä sumennukselta.)
    """
    radius = BLUR_RADIUS * k
    if radius < 0.3:
        return img
    return img.filter(ImageFilter.GaussianBlur(radius))


def _fade(im: Image.Image, k: float) -> Image.Image:
    if k >= 1:
        return im
    faded = im.copy()
    faded.putalpha(faded.getchannel("A").point(lambda a: int(a * k)))
    return faded


def _video_frames(path: str, count: int, fps: int):
    """Taustavideon ruudut tarinan kokoon rajattuina. Lyhyt video toistetaan alusta."""
    exe = _ffmpeg()
    if not exe:
        return
    cmd = [
        exe, "-loglevel", "error", "-stream_loop", "-1", "-i", path,
        "-vf", f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},fps={fps}",
        "-frames:v", str(count), "-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    assert proc.stdout is not None
    size = WIDTH * HEIGHT * 3
    try:
        for _ in range(count):
            raw = proc.stdout.read(size)
            if len(raw) < size:
                return
            yield Image.frombytes("RGB", (WIDTH, HEIGHT), raw)
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()


def _photo_point(path: str, rel: tuple[float, float]) -> tuple[float, float]:
    """Kohta alkuperäisessä kuvassa (0–1) -> kohta tarinan kokoon rajatussa kuvassa (pikseleinä)."""
    from PIL import ImageOps

    w0, h0 = ImageOps.exif_transpose(Image.open(path)).size
    scale = max(WIDTH / w0, HEIGHT / h0)
    sw, sh = w0 * scale, h0 * scale
    return rel[0] * sw - (sw - WIDTH) * 0.5, rel[1] * sh - (sh - HEIGHT) * 0.45


def _media(brand: Brand, total: int, fps: int):
    """Taustan ruudut: video, hitaasti zoomautuva kuva tai None (tumma pohja)."""
    if brand.template:
        return None
    if brand.video:
        return _video_frames(brand.video, total, fps)
    photo = _pick_photo(brand)
    if photo:
        img = _photo(photo)
        return (_zoom(img, 1 + ZOOM * n / max(total - 1, 1)) for n in range(total))
    return None


# ------------------------------------------------------------------ #
# Kelitervehdys seuran kuvalla (kesä- tai talvikuva)
# ------------------------------------------------------------------ #
# Aikajana (s):
#   0–1,6   kuva kirkkaana sellaisenaan, hidas zoomaus
#   1,6     tummennus häivytetään esiin: yläosa tummempi, maa jää valoisammaksi
#   2,2     logo ja lähteiden logot alareunaan
#   2,7     animoitu sääkuvake ja iso lämpötila
#   3,1 →   säärivi, otsikko, alaotsikko ja lista liukuvat esiin
#   4,6 →   taustakuva sumenee kuin kameran syväterävyys; tekstit pysyvät terävinä.
#           Samalla päivän ennusteen mukainen sääefekti häivytetään esiin: värisävy,
#           valonsäteet kuvan omasta auringosta, pilvet puiden takana, sade tai lumisade.
#   5,0     tuntiennuste: paneeli ja sarakkeet yksi kerrallaan, kuvakkeet elävät
# Kaikki liike piirretään alle pikselin tarkkuudella (weather_fx.paste_f).
PHOTO_ZOOM = 0.07
PHOTO_DARK_AT, PHOTO_DARK_FOR = 1.6, 1.4
PHOTO_LOGO_AT, PHOTO_ICON_AT = 2.2, 2.7
PHOTO_TEXT_AT = (3.1, 3.5, 4.0, 4.5)        # säärivi, otsikko, alaotsikko, lista
PHOTO_BLUR_AT, PHOTO_BLUR_FOR = 4.6, 3.6
PHOTO_FX_AT, PHOTO_FX_FOR = 4.6, 1.4        # sääefekti tulee esiin sumennuksen ja tuntiennusteen kanssa
PHOTO_BLUR_RADIUS = 16.0                    # sumennuksen säde lopussa
PHOTO_BLUR_CONTRAST, PHOTO_BLUR_COLOR = 0.30, 0.25   # sumennus vie kontrastia ja värejä: ne palautetaan (ei maitomaista utua)
PHOTO_FORECAST_AT, PHOTO_CELL_AT, PHOTO_CELL_GAP = 3.5, 3.8, 0.14   # tuntiennuste heti sään alle
GREETING_TITLE_AT = 4.3                     # kelin otsikko, vinkki, auringonlasku ja lista ennusteen jälkeen
PHOTO_LOGO_WIDTH, PHOTO_LOGO_Y = 500, 200
BIG_ICON, SMALL_ICON = 200, 76
PANEL_H = 250
WHITE: RGB = (255, 255, 255)


@lru_cache(maxsize=1)
def _photo_shade() -> Image.Image:
    """Tummennus kuvan päälle: taivas ja tekstialue tummempia, maa vaaleampi, alareuna tummempi (lähteet)."""
    col = Image.new("L", (1, HEIGHT))
    for y in range(HEIGHT):
        t = y / HEIGHT
        top, bottom = max(0.0, 1 - t / 0.75), max(0.0, (t - 0.86) / 0.14)
        col.putpixel((0, y), int(255 * min(0.86, 0.34 + 0.40 * top + 0.45 * bottom)))
    return col.resize((WIDTH, HEIGHT))


@lru_cache(maxsize=4)
def _photo_sky(path: str) -> Image.Image:
    from .weather_fx import sky_mask

    return sky_mask(_photo(path))


def _soft_text(lines: list[tuple[str, ImageFont.FreeTypeFont, RGB]], gap: int = 14) -> Image.Image:
    """Keskitetyt rivit pehmeällä varjolla (erottuvat myös vaalealta taivaalta). 3 px reunus alipikselisiirtoa varten."""
    h = sum(f.size + gap for _, f, _ in lines) + 10
    im = Image.new("RGBA", (WIDTH, h + 6), (0, 0, 0, 0))
    y = 3
    for text, f, fill in lines:
        x = (WIDTH - ImageDraw.Draw(im).textlength(text, font=f)) / 2
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((x, y + 3), text, font=f, fill=(0, 0, 0, 150))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)))
        ImageDraw.Draw(im).text((x, y), text, font=f, fill=fill)
        y += f.size + gap
    return im


def _list_title_lines(probe, title: str, width: int) -> list[str]:
    return _wrap(probe, title, _font(32, True), width, 3) if title else []


def _list_block(probe, title: str, names: list[str], width: int, room: int) -> Image.Image | None:
    """Lista otsikkoineen (esim. rata kiinni + lähiradat) korkeintaan `room` pikselin korkeuteen.

    Ensin yksi nimi per rivi, sitten useampi samalle riville (" · "), ja jos ei vieläkään mahdu,
    listan lopusta jätetään nimiä pois. Palauttaa None, jos edes otsikko ei mahdu.
    """
    head = [(t, _font(32, True), WHITE) for t in _list_title_lines(probe, title, width)]
    names = [_fit(probe, n, _font(32), width) for n in names]

    def block(lines: list[str]) -> Image.Image:
        return _soft_text(head + [(n, _font(32), WHITE) for n in lines], gap=10)

    for count in range(len(names), -1, -1):
        for lines in (names[:count], _pack_names(probe, names[:count], _font(32), width)):
            im = block(lines)
            if im.height <= room:
                return im
    return None


def _pack_names(probe, names: list[str], font, width: int, sep: str = " · ") -> list[str]:
    """Pakkaa nimet riveille: samalle riville niin monta kuin mahtuu, erottimena " · "."""
    lines: list[str] = []
    for n in names:
        joined = f"{lines[-1]}{sep}{n}" if lines else n
        if lines and probe.textlength(joined, font=font) <= width:
            lines[-1] = joined
        else:
            lines.append(n)
    return lines


def _temp_text(t: float | None) -> str:
    return f"{round(t) + 0:+d}°".replace("-", "−") if t is not None else ""


def _forecast_panel(hours) -> tuple[Image.Image, list[tuple[Image.Image, float, str]]]:
    """Tuntiennusteen paneeli ja sarakkeet: (kuva, kuvakkeen x, sää). Kuvakkeet piirretään erikseen (animoituja)."""
    from .weather_fx import sky_for_symbol

    w = WIDTH - 2 * MARGIN
    panel = Image.new("RGBA", (WIDTH, PANEL_H + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(panel)
    d.rounded_rectangle([MARGIN, 3, MARGIN + w, PANEL_H + 3], radius=28, fill=(8, 12, 10, 120),
                        outline=(255, 255, 255, 46), width=2)
    d.text((WIDTH / 2, 33), "Ennuste tänään", font=_font(26, True), fill=WHITE, anchor="mm")
    col = w / len(hours)
    cells = []
    for i, h in enumerate(hours):
        cell = Image.new("RGBA", (WIDTH, PANEL_H + 6), (0, 0, 0, 0))
        cd = ImageDraw.Draw(cell)
        cx = MARGIN + col * (i + 0.5)
        cd.text((cx, 73), f"klo {h.hour}", font=_font(28), fill=WHITE, anchor="mm")
        cd.text((cx, 183), _temp_text(h.temperature) or "–", font=_font(42, True), fill=WHITE, anchor="mm")
        rain = getattr(h, "precipitation", 0.0) or 0.0
        extra = f"{rain:.1f} mm" if rain >= 0.1 else (f"{h.wind:.0f} m/s" if h.wind is not None else "")
        cd.text((cx, 225), extra, font=_font(22), fill=WHITE, anchor="mm")
        cells.append((cell, cx - SMALL_ICON / 2, sky_for_symbol(h.symbol)))
    return panel, cells


def _photo_greeting_frames(brand: Brand, g: Greeting, photo: str, seconds: float, fps: int,
                           rows: tuple[Image.Image, list[tuple[int, int]]] | None = None):
    """Kelitervehdys seuran kuvalla: sääefektit kuvan päällä, iso sääkuvake, tekstit ja tuntiennuste.

    `rows` = (tekstikerros, kaistat) tulostarinoille (_rows_layer): tervehdyksen tekstien ja ennusteen
    tilalle tulevat tarinan rivit, jotka liukuvat esiin yksi kerrallaan. Kuva ja animaatio ovat samat.
    """
    from .weather_fx import icon_frame, paste_f

    sky = g.sky or "puolipilvi"
    accent = brand.accent

    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    width = WIDTH - 2 * MARGIN
    logo = _header_logo(brand, PHOTO_LOGO_WIDTH)
    if logo is None:
        logo = _soft_text([(brand.club_name.upper(), _font(64, True), accent)])
    logo_layer = Image.new("RGBA", (logo.width + 6, logo.height + 6), (0, 0, 0, 0))
    logo_layer.alpha_composite(logo, (3, 3))
    course_logo = _course_logo(brand, PHOTO_LOGO_WIDTH)
    course_layer = None
    if course_logo is not None:
        course_layer = Image.new("RGBA", (course_logo.width + 6, course_logo.height + 6), (0, 0, 0, 0))
        course_layer.alpha_composite(course_logo, (3, 3))
    logo_h = max(logo.height, course_logo.height if course_logo is not None else 0)
    icon_y = PHOTO_LOGO_Y + logo_h + 34

    temp_txt = _temp_text(g.temperature)
    tf = _font(124, True)
    tw = int(probe.textlength(temp_txt, font=tf)) if temp_txt else 0
    icon_x = (WIDTH - BIG_ICON - (24 + tw if tw else 0)) // 2
    temp_layer = Image.new("RGBA", (WIDTH, BIG_ICON + 6), (0, 0, 0, 0))
    if temp_txt:
        sh = Image.new("RGBA", temp_layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((icon_x + BIG_ICON + 24, BIG_ICON // 2 + 7), temp_txt, font=tf, fill=(0, 0, 0, 140), anchor="lm")
        temp_layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)))
        ImageDraw.Draw(temp_layer).text((icon_x + BIG_ICON + 24, BIG_ICON // 2 + 3), temp_txt, font=tf, fill=WHITE, anchor="lm")

    weather = g.weather
    if temp_txt and weather[:1] in "+-−" and ", " in weather:
        weather = weather.split(", ", 1)[1]           # lämpötila näkyy jo isona kuvakkeen vieressä
    # Järjestys ylhäältä alas: sää, päivän kulku, tuntiennuste, kelin otsikko ja vinkki, auringonlasku,
    # lopuksi lista (lähiradat tai seuraava kisa). Jos tila loppuu, listan lopusta jätetään ratoja pois:
    # tuntiennuste ja kelin tekstit ovat tärkeämpiä (Juho 7.12.2026).
    y = icon_y + BIG_ICON + 6
    layers: list[tuple[Image.Image, float, float]] = []
    if weather:
        layers.append((_soft_text([(weather, _font(36), WHITE)]), y, PHOTO_TEXT_AT[0]))
        y += layers[-1][0].height + (2 if g.day else 16)
    if g.day:
        layers.append((_soft_text([(t, _font(32), WHITE) for t in _wrap(probe, g.day, _font(32), width, 2)], gap=10), y,
                       PHOTO_TEXT_AT[0]))
        y += layers[-1][0].height + 10
    hours = tuple(g.hours)
    fc_y = y + 6
    if hours:
        y = fc_y + PANEL_H + 24
    title = [(t, _font(52, True), WHITE) for t in _wrap(probe, g.title, _font(52, True), width, 3)]
    layers.append((_soft_text(title, gap=10), y, GREETING_TITLE_AT))
    y += layers[-1][0].height - 4
    sub = [(t, _font(44, True), accent) for t in _wrap(probe, g.sub, _font(44, True), width, 2)]
    layers.append((_soft_text(sub, gap=10), y, GREETING_TITLE_AT + 0.3))
    y += layers[-1][0].height + 10
    if g.daylight:
        layers.append((_soft_text([(_fit(probe, g.daylight, _font(32), width), _font(32), WHITE)]), y,
                       GREETING_TITLE_AT + 0.55))
        y += layers[-1][0].height + 8
    if g.items or g.list_title:
        block = _list_block(probe, g.list_title, list(g.items), width, FOOTER_Y - 20 - y)
        if block is not None:
            layers.append((block, y, GREETING_TITLE_AT + 0.8))
            y += block.height
    if hours and fc_y + PANEL_H > FOOTER_Y - 20:      # ei mahdu lähteiden yläpuolelle: pois
        hours = ()
    panel, cells = _forecast_panel(hours) if hours else (None, [])
    if rows is not None:                       # tulostarina: omat rivit tervehdyksen tekstien tilalle
        layer, bands = rows
        layers = [(layer.crop((0, y0, WIDTH, y1)), y0 + 3, PHOTO_TEXT_AT[1] + i * ROWS_STAGGER)
                  for i, (y0, y1) in enumerate(bands)]
        panel, cells = None, []

    foot = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))     # lähteet alareunaan (logot sellaisenaan)
    if g.sources:
        _source_row(foot, g.sources, dict(brand.source_logos))
    elif g.footer:
        _footer(ImageDraw.Draw(foot), _fit(probe, g.footer, _font(21), width))
    foot_box = foot.getbbox()
    foot = foot.crop((0, foot_box[1] - 3, WIDTH, foot_box[3] + 3)) if foot_box else None
    foot_y = foot_box[1] - 3 if foot_box else 0

    for n, bg in enumerate(background_frames(brand, photo, sky, seconds, fps)):
        t = n / fps
        frame = bg.convert("RGBA")
        k = _ease((t - PHOTO_LOGO_AT) / 1.0)
        if k > 0:
            # Seuran logo häipyy videon puolivälissä kokonaan, sen jälkeen radan logo tulee esiin
            out = _ease((t - LOGO_SWAP_AT) / LOGO_OUT_FOR) if course_layer is not None else 0.0
            into = _ease((t - LOGO_SWAP_AT - LOGO_OUT_FOR) / LOGO_IN_FOR) if course_layer is not None else 0.0
            dy = 20 * (1 - k)
            if out < 1:
                paste_f(frame, _fade(logo_layer, k * (1 - out)), (WIDTH - logo_layer.width) / 2,
                        PHOTO_LOGO_Y - 3 + (logo_h - logo.height) / 2 + dy)
            if into > 0:
                paste_f(frame, _fade(course_layer, k * into), (WIDTH - course_layer.width) / 2,
                        PHOTO_LOGO_Y - 3 + (logo_h - course_logo.height) / 2 + dy)
            if foot is not None:
                frame.alpha_composite(_fade(foot, k), (0, foot_y))
        k = _ease((t - PHOTO_ICON_AT) / 0.9)
        if k > 0 and g.sky:
            dy = 30 * (1 - k)
            paste_f(frame, _fade(icon_frame(sky, t, accent, BIG_ICON), k), icon_x, icon_y + dy)
            paste_f(frame, _fade(temp_layer, k), 0, icon_y - 3 + dy)
        for im, yy, start in layers:
            k = _ease((t - start) / 0.9)
            if k > 0:
                paste_f(frame, _fade(im, k), 0, yy - 3 + 36 * (1 - k))
        if panel is not None:
            k = _ease((t - PHOTO_FORECAST_AT) / 0.9)
            if k > 0:
                paste_f(frame, _fade(panel, k), 0, fc_y - 3 + 30 * (1 - k))
            for i, (cell, ix, csky) in enumerate(cells):
                k = _ease((t - PHOTO_CELL_AT - PHOTO_CELL_GAP * i) / 0.8)
                if k > 0:
                    dy = 24 * (1 - k)
                    paste_f(frame, _fade(cell, k), 0, fc_y - 3 + dy)
                    paste_f(frame, _fade(icon_frame(csky, t + i * 0.4, accent, SMALL_ICON), k), ix, fc_y + 88 + dy)
        yield frame.convert("RGB")



# ------------------------------------------------------------------ #
# Kelitervehdys 15 s (Juho 8.12.2026)
# ------------------------------------------------------------------ #
# Aikajana (s):
#   0–4     kuten ennen: kuva kirkkaana, tummennus, logo, iso sääkuvake ja lämpötila,
#           tuuli ja päivän kulku (samat paikat ja animaatiot)
#   4,0     tuntiennuste tulee isona keskelle, sarakkeet yksi kerrallaan, kuvakkeet elävät
#   7,2     ennuste pienenee ja liukuu päivän kulun alle
#   7,8     kelin otsikko, vinkki ja auringonlasku
#   11,4    otsikko ja vinkki vaihtuvat lähiratoihin (tai seuraavaan kisaan)
GREETING_SECONDS = VIDEO_SECONDS     # kaikki tarinat ovat yhtä pitkiä (15 s)
G_PANEL_AT, G_CELL_AT, G_CELL_GAP = 4.0, 4.3, 0.16
G_SHRINK_AT, G_SHRINK_FOR = 7.2, 0.9
G_TITLE_AT, G_SUB_AT, G_DAYLIGHT_AT = 7.8, 8.1, 8.4
G_NOTE_AT = 8.9                              # tilastorivi (vuoden ennätys tai kalenteripäivä) auringon rivin jälkeen
G_SWAP_AT, G_SWAP_OUT, G_LIST_IN = 11.4, 0.5, 0.7
G_LOGO_SWAP_AT = 5.6                      # seuran logo -> radan logo (ennusteen ollessa isona)
G_LIST_FONT = 34


# Tuntiennusteen kaksi asettelua: (paneelin leveys, korkeus, otsikon y ja koko, kellonajan y ja koko,
# kuvakkeen yläreuna ja koko, lämpötilan y ja koko, lisätiedon y ja koko). Isona kuvakkeet ja luvut
# ovat selvästi suurempia; pienentyessä jokainen osa skaalautuu ja liukuu omalle paikalleen.
PANEL_SMALL = dict(w=WIDTH - 2 * MARGIN, h=PANEL_H, title=(33, 26), label=(73, 28), icon=(88, SMALL_ICON),
                   temp=(183, 42), extra=(225, 22))
PANEL_BIG = dict(w=WIDTH - 60, h=440, title=(42, 34), label=(100, 40), icon=(132, 150),
                 temp=(332, 70), extra=(398, 34))


class _Panel:
    """Animoitu tuntiennuste: piirtää paneelin mihin tahansa kokoon isosta (q=1) normaaliin (q=0)."""

    def __init__(self, hours, accent: RGB):
        from .weather_fx import icon_for_symbol

        self.hours, self.accent = tuple(hours), accent
        big = PANEL_BIG
        self.title = self._text("Ennuste tänään", big["title"][1], True)
        self.cols = []
        for hr in self.hours:
            rain = getattr(hr, "precipitation", 0.0) or 0.0
            extra = f"{rain:.1f} mm".replace(".", ",") if rain >= 0.1 else (f"{hr.wind:.0f} m/s" if hr.wind is not None else "")
            self.cols.append((self._text(f"klo {hr.hour}", big["label"][1]),
                              self._text(_temp_text(hr.temperature) or "–", big["temp"][1], True),
                              self._text(extra, big["extra"][1]) if extra else None,
                              icon_for_symbol(hr.symbol)))

    @staticmethod
    def _text(text: str, size: int, bold: bool = False) -> Image.Image:
        f = _font(size, bold)
        box = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), text, font=f, anchor="mm")
        im = Image.new("RGBA", (box[2] - box[0] + 8, box[3] - box[1] + 8), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((im.width / 2, im.height / 2), text, font=f, fill=WHITE, anchor="mm")
        return im

    @staticmethod
    def geometry(q: float) -> dict:
        """Asettelu kohdassa q (1 = iso, 0 = normaali): luvut lineaarisesti välistä."""
        S, B = PANEL_SMALL, PANEL_BIG
        out = {}
        for k in S:
            if isinstance(S[k], tuple):
                out[k] = tuple(s + (b - s) * q for s, b in zip(S[k], B[k]))
            else:
                out[k] = S[k] + (B[k] - S[k]) * q
        return out

    def draw(self, frame: Image.Image, top: float, q: float, t: float, k: float, cell_k: list[float]) -> None:
        """Piirtää paneelin ruutuun: yläreuna `top`, koko `q`, näkyvyys `k`, sarakkeiden näkyvyydet `cell_k`."""
        from .weather_fx import icon_frame, paste_f

        g = self.geometry(q)
        w, h = g["w"], g["h"]
        left = (WIDTH - w) / 2
        box = Image.new("RGBA", (WIDTH, int(h) + 8), (0, 0, 0, 0))
        ImageDraw.Draw(box).rounded_rectangle([left, 3, left + w, 3 + h], radius=28 + 8 * q,
                                              fill=(8, 12, 10, 120), outline=(255, 255, 255, 46), width=2)
        paste_f(frame, _fade(box, k), 0, top - 3)

        def put(im: Image.Image, cx: float, cy: float, size: float, big: float, kk: float) -> None:
            f = size / big
            if abs(f - 1) > 0.002:
                im = im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.Resampling.LANCZOS)
            paste_f(frame, _fade(im, kk), cx - im.width / 2, top + cy - im.height / 2)

        put(self.title, WIDTH / 2, g["title"][0], g["title"][1], PANEL_BIG["title"][1], k)
        col = w / max(len(self.cols), 1)
        for i, (label, temp, extra, isky) in enumerate(self.cols):
            kc = cell_k[i] * k
            if kc <= 0:
                continue
            cx = left + col * (i + 0.5)
            dy = 20 * (1 - cell_k[i])
            put(label, cx, g["label"][0] + dy, g["label"][1], PANEL_BIG["label"][1], kc)
            size = g["icon"][1]
            ic = icon_frame(isky, t + i * 0.4, self.accent, PANEL_BIG["icon"][1])
            put(ic, cx, g["icon"][0] + size / 2 + dy, size, PANEL_BIG["icon"][1], kc)
            put(temp, cx, g["temp"][0] + dy, g["temp"][1], PANEL_BIG["temp"][1], kc)
            if extra is not None:
                put(extra, cx, g["extra"][0] + dy, g["extra"][1], PANEL_BIG["extra"][1], kc)


def _two_columns(probe, names: list[str], font, width: int) -> list[str]:
    """Lähiradat kahteen sarakkeeseen: palauttaa rivit, joissa vasen ja oikea nimi erotettuna tabilla."""
    names = [_fit(probe, n, font, width / 2 - 20) for n in names]
    half = (len(names) + 1) // 2
    left, right = names[:half], names[half:]
    return [f"{l}\t{right[i] if i < len(right) else ''}" for i, l in enumerate(left)]


def _list_layer(probe, title: str, items: list[str], width: int) -> Image.Image:
    """Lähiratalista: otsikko ja nimet kahdessa sarakkeessa (yksi nimi: keskelle)."""
    font = _font(G_LIST_FONT)
    closed = [n for n in items if n.endswith(CLOSED_MARK)]          # suljettu kotirata omalle rivilleen, koko nimi
    items = [n for n in items if n not in closed]
    head = _soft_text([(t, _font(42, True), WHITE) for t in _wrap(probe, title, _font(42, True), width, 2)]
                      + [(_fit(probe, n, font, width), font, WHITE) for n in closed], gap=10)
    if len(items) <= 2 and all(probe.textlength(n, font=font) <= width for n in items):
        body = _soft_text([(n, font, WHITE) for n in items], gap=10)
    else:
        rows = _two_columns(probe, items, font, width)
        line_h = G_LIST_FONT + 12
        body = Image.new("RGBA", (WIDTH, line_h * len(rows) + 12), (0, 0, 0, 0))
        for side, cx in ((0, WIDTH / 2 - width / 4), (1, WIDTH / 2 + width / 4)):
            col = [r.split("\t")[side] for r in rows]
            im = Image.new("RGBA", body.size, (0, 0, 0, 0))
            for i, n in enumerate(col):
                if n:
                    ImageDraw.Draw(im).text((cx, 3 + i * line_h + G_LIST_FONT / 2), n, font=font, fill=WHITE, anchor="mm")
            sh = Image.new("RGBA", body.size, (0, 0, 0, 0))
            sh.putalpha(im.getchannel("A").point(lambda a: a * 150 // 255))
            body.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)), (0, 3))
            body.alpha_composite(im)
    out = Image.new("RGBA", (WIDTH, head.height + body.height + 4), (0, 0, 0, 0))
    out.alpha_composite(head, (0, 0))
    out.alpha_composite(body, (0, head.height + 4))
    return out


class _SunRow:
    """Auringonnousu ja -lasku animoiduin kuvakkein sekä "Aloita kierros viimeistään klo HH.MM" (Juho 8.12.2026)."""

    ICON, H = 150, 260

    def __init__(self, sun: tuple[str, str, str], accent: RGB):
        self.accent = accent
        rise, down, start = sun
        self.static = Image.new("RGBA", (WIDTH, self.H), (0, 0, 0, 0))
        im = self.static
        for cx, (tm, lbl) in zip(self._centers(), ((rise, "Nousu"), (down, "Lasku"))):
            self._text(im, (cx + 50, 58), tm, _font(46, True), WHITE)
            self._text(im, (cx + 50, 105), lbl, _font(28), WHITE)
        self._text(im, (WIDTH / 2, 200), f"Aloita kierros viimeistään klo {start}", _font(38, True), accent)

    @staticmethod
    def _centers() -> tuple[float, float]:
        return WIDTH / 2 - 190, WIDTH / 2 + 190

    @staticmethod
    def _text(im: Image.Image, xy: tuple[float, float], text: str, font, fill) -> None:
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((xy[0], xy[1] + 3), text, font=font, fill=(0, 0, 0, 150), anchor="mm")
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4)))
        ImageDraw.Draw(im).text(xy, text, font=font, fill=fill, anchor="mm")

    def layer(self, t: float) -> Image.Image:
        from .weather_fx import sun_event_icon

        im = self.static.copy()
        for cx, rise in zip(self._centers(), (True, False)):
            progress = (t - G_DAYLIGHT_AT) / max(GREETING_SECONDS - G_DAYLIGHT_AT, 0.1)
            im.alpha_composite(sun_event_icon(rise, t, progress, self.ICON), (int(cx - self.ICON / 2 - 100), 3))
        return im


def _greeting_story_frames(brand: Brand, g: Greeting, photo: str, seconds: float = GREETING_SECONDS,
                           fps: int = VIDEO_FPS):
    """Kelitervehdys (15 s): alku kuten ennen, sitten iso tuntiennuste, kelin teksti ja lopuksi lähiradat."""
    from .weather_fx import icon_frame, paste_f

    sky = g.sky or "puolipilvi"
    accent = brand.accent
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    width = WIDTH - 2 * MARGIN

    # --- logot, iso kuvake ja lämpötila: samat paikat kuin ennen ---
    logo = _header_logo(brand, PHOTO_LOGO_WIDTH) or _soft_text([(brand.club_name.upper(), _font(64, True), accent)])
    logo_layer = Image.new("RGBA", (logo.width + 6, logo.height + 6), (0, 0, 0, 0))
    logo_layer.alpha_composite(logo, (3, 3))
    course_logo = _course_logo(brand, PHOTO_LOGO_WIDTH)
    course_layer = None
    if course_logo is not None:
        course_layer = Image.new("RGBA", (course_logo.width + 6, course_logo.height + 6), (0, 0, 0, 0))
        course_layer.alpha_composite(course_logo, (3, 3))
    logo_h = max(logo.height, course_logo.height if course_logo is not None else 0)
    icon_y = PHOTO_LOGO_Y + logo_h + 34
    temp_txt = _temp_text(g.temperature)
    tf = _font(124, True)
    tw = int(probe.textlength(temp_txt, font=tf)) if temp_txt else 0
    icon_x = (WIDTH - BIG_ICON - (24 + tw if tw else 0)) // 2
    temp_layer = Image.new("RGBA", (WIDTH, BIG_ICON + 6), (0, 0, 0, 0))
    if temp_txt:
        sh = Image.new("RGBA", temp_layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((icon_x + BIG_ICON + 24, BIG_ICON // 2 + 7), temp_txt, font=tf, fill=(0, 0, 0, 140), anchor="lm")
        temp_layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)))
        ImageDraw.Draw(temp_layer).text((icon_x + BIG_ICON + 24, BIG_ICON // 2 + 3), temp_txt, font=tf, fill=WHITE, anchor="lm")

    # --- tuuli ja päivän kulku ---
    weather = g.weather
    if temp_txt and weather[:1] in "+-−" and ", " in weather:
        weather = weather.split(", ", 1)[1]
    y = icon_y + BIG_ICON + 6
    intro: list[tuple[Image.Image, float, float]] = []
    if weather:
        intro.append((_soft_text([(weather, _font(36), WHITE)]), y, PHOTO_TEXT_AT[0]))
        y += intro[-1][0].height + (2 if g.day else 16)
    if g.day:
        intro.append((_soft_text([(t, _font(32), WHITE) for t in _wrap(probe, g.day, _font(32), width, 2)], gap=10), y,
                      PHOTO_TEXT_AT[0] + 0.3))
        y += intro[-1][0].height + 10

    # --- tuntiennuste: ensin isona keskellä, sitten normaalikokoisena päivän kulun alla ---
    hours = tuple(g.hours)
    fc_y = y + 6
    bottom = FOOTER_Y - 20
    panel = _Panel(hours, accent) if hours else None
    if panel is not None:
        big_y = max(fc_y, (fc_y + bottom) / 2 - PANEL_BIG["h"] / 2 - 40)
        area_top = fc_y + PANEL_H + 30
    else:
        area_top = fc_y

    # --- kelin teksti (vaihe 3) ja lähiradat (vaihe 4) samaan kohtaan ---
    case = [_soft_text([(t, _font(64, True), WHITE) for t in _wrap(probe, g.title, _font(64, True), width, 2)], gap=10)]
    if g.sub:
        case.append(_soft_text([(t, _font(50, True), accent) for t in _wrap(probe, g.sub, _font(50, True), width, 2)], gap=10))
    listing = _list_layer(probe, g.list_title, list(g.items), width) if g.items else None
    case_h = sum(im.height - 4 for im in case)
    area_h = max(case_h, listing.height if listing is not None else 0)
    sun_row = _SunRow(g.sun, accent) if g.sun else None
    sun_layer = sun_row.static if sun_row is not None else (
        _soft_text([(_fit(probe, g.daylight, _font(36), width), _font(36), WHITE)]) if g.daylight else None)
    note_layer = (_soft_text([(t, _font(32, True), WHITE) for t in _wrap(probe, g.note, _font(32, True), width, 5)],
                             gap=8) if g.note else None)
    note_h = note_layer.height + 10 if note_layer is not None else 0
    sun_y = area_top + area_h + 24
    used = sun_y + (sun_layer.height if sun_layer is not None else 0) + note_h - area_top
    shift = max(0.0, (bottom - area_top - used) / 2 - 30)      # tekstit tyhjän tilan keskelle (vähän yläpuolelle)
    area_top, sun_y = area_top + shift, sun_y + shift
    if sun_layer is not None and sun_y + sun_layer.height + note_h > bottom:      # ei mahdu: lista lyhyemmäksi
        sun_y = max(area_top + case_h + 8, bottom - sun_layer.height - note_h)
    note_y = (sun_y + sun_layer.height + 10) if sun_layer is not None else sun_y
    if note_layer is not None and note_y + note_layer.height > bottom:   # tilastorivi ei mahdu: ennen auringon riviä
        note_y = max(area_top + case_h + 8, bottom - note_layer.height)

    foot = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    if g.sources:
        _source_row(foot, g.sources, dict(brand.source_logos))
    elif g.footer:
        _footer(ImageDraw.Draw(foot), _fit(probe, g.footer, _font(21), width))
    foot_box = foot.getbbox()
    foot = foot.crop((0, foot_box[1] - 3, WIDTH, foot_box[3] + 3)) if foot_box else None
    foot_y = foot_box[1] - 3 if foot_box else 0

    swap = listing is not None
    for n, bg in enumerate(background_frames(brand, photo, sky, seconds, fps)):
        t = n / fps
        frame = bg.convert("RGBA")
        k = _ease((t - PHOTO_LOGO_AT) / 1.0)
        if k > 0:
            out = _ease((t - G_LOGO_SWAP_AT) / LOGO_OUT_FOR) if course_layer is not None else 0.0
            into = _ease((t - G_LOGO_SWAP_AT - LOGO_OUT_FOR) / LOGO_IN_FOR) if course_layer is not None else 0.0
            dy = 20 * (1 - k)
            if out < 1:
                paste_f(frame, _fade(logo_layer, k * (1 - out)), (WIDTH - logo_layer.width) / 2,
                        PHOTO_LOGO_Y - 3 + (logo_h - logo.height) / 2 + dy)
            if into > 0:
                paste_f(frame, _fade(course_layer, k * into), (WIDTH - course_layer.width) / 2,
                        PHOTO_LOGO_Y - 3 + (logo_h - course_logo.height) / 2 + dy)
            if foot is not None:
                frame.alpha_composite(_fade(foot, k), (0, foot_y))
        k = _ease((t - PHOTO_ICON_AT) / 0.9)
        if k > 0 and g.sky:
            dy = 30 * (1 - k)
            paste_f(frame, _fade(icon_frame(g.icon or sky, t, accent, BIG_ICON), k), icon_x, icon_y + dy)
            paste_f(frame, _fade(temp_layer, k), 0, icon_y - 3 + dy)
        for im, yy, start in intro:
            k = _ease((t - start) / 0.9)
            if k > 0:
                paste_f(frame, _fade(im, k), 0, yy - 3 + 36 * (1 - k))

        if panel is not None:
            k = _ease((t - G_PANEL_AT) / 0.9)
            if k > 0:
                p = _smooth((t - G_SHRINK_AT) / G_SHRINK_FOR)
                cell_k = [_ease((t - G_CELL_AT - G_CELL_GAP * i) / 0.8) for i in range(len(hours))]
                panel.draw(frame, big_y + (fc_y - big_y) * p + 30 * (1 - k), 1 - p, t, k, cell_k)

        # kelin teksti: tulee ennusteen pienennyttyä, väistyy lähiratojen tieltä
        out = _ease((t - G_SWAP_AT) / G_SWAP_OUT) if swap else 0.0
        yy = area_top
        for im, start in zip(case, (G_TITLE_AT, G_SUB_AT)):
            k = _ease((t - start) / 0.9) * (1 - out)
            if k > 0:
                paste_f(frame, _fade(im, k), 0, yy - 3 + 36 * (1 - min(1.0, _ease((t - start) / 0.9))) - 24 * out)
            yy += im.height - 4
        if swap:
            k = _ease((t - G_SWAP_AT - G_SWAP_OUT * 0.6) / G_LIST_IN)
            if k > 0:
                paste_f(frame, _fade(listing, k), 0, area_top - 3 + 36 * (1 - k))
        if sun_layer is not None:
            k = _ease((t - G_DAYLIGHT_AT) / 0.9)
            if k > 0:
                im = sun_row.layer(t) if sun_row is not None else sun_layer
                paste_f(frame, _fade(im, k), 0, sun_y - 3 + 36 * (1 - k))
        if note_layer is not None:
            k = _ease((t - G_NOTE_AT) / 0.9)
            if k > 0:
                paste_f(frame, _fade(note_layer, k), 0, note_y - 3 + 36 * (1 - k))
        yield frame.convert("RGB")


# ------------------------------------------------------------------ #
# Valmis taustavideo: kuva, sääefekti, zoomaus, sumennus ja tummennus
# ------------------------------------------------------------------ #
# Tausta on sama kaikissa videoissa, joissa on sama kuva ja sää, ja sen laskeminen vie lähes
# koko videon teon ajan. Se tallennetaan kerran MP4-tiedostoksi (VIDEO_CACHE_DIR) ja
# seuraavissa videoissa vain luetaan, ja päälle piirretään logo, kuvake ja tekstit.
# Muuta BACKGROUND_VERSION, jos taustan ulkoasu muuttuu: vanhat tiedostot jäävät käyttämättä.
BACKGROUND_VERSION = 1
BACKGROUND_CRF = 14                      # tallennettu tausta lähes häviöttömänä (pakataan vielä kerran)


def _background_dir() -> Path:
    return Path(os.environ.get("VIDEO_CACHE_DIR") or "data/cache/taustat")


def background_path(brand: Brand, photo: str, sky: str, seconds: float, fps: int) -> Path:
    """Taustavideon tiedosto: nimi muuttuu, jos kuva, sää, auringon paikka tai kesto muuttuu."""
    try:
        mtime = Path(photo).stat().st_mtime_ns
    except OSError:
        mtime = 0
    key = f"{BACKGROUND_VERSION}|{Path(photo).resolve()}|{mtime}|{sky}|{brand.sun_for(photo)}|{seconds}|{fps}"
    return _background_dir() / f"{Path(photo).stem}-{sky}-{hashlib.sha1(key.encode()).hexdigest()[:12]}.mp4"


def background_frames(brand: Brand, photo: str, sky: str, seconds: float, fps: int):
    """Taustan ruudut (RGB): tallennetusta videosta, tai lasketaan ja tallennetaan samalla."""
    total = max(int(seconds * fps), 1)
    path = background_path(brand, photo, sky, seconds, fps)
    if path.is_file() and _ffmpeg():
        frames = list(_take(_video_frames(str(path), total, fps), 1))   # tarkistetaan, että tiedosto aukeaa
        if frames:
            yield frames[0]
            yield from _take(_video_frames(str(path), total, fps), total, skip=1)
            return
        log.warning("Taustavideo %s ei aukea, lasketaan uudelleen", path)
    yield from _save_background(_render_background(brand, photo, sky, seconds, fps), path, fps)


def _blur(img: Image.Image, radius: float) -> Image.Image:
    """Gaussin sumennus. Isolla säteellä lasketaan puolikkaassa koossa: tulos on silmälle sama
    (ero alle 1 % kirkkaudessa), mutta laskenta on noin kaksi kertaa nopeampaa."""
    if radius < 4:
        return img.filter(ImageFilter.GaussianBlur(radius))
    return img.reduce(2).filter(ImageFilter.GaussianBlur(radius / 2)).resize(img.size, Image.Resampling.BILINEAR)


def _take(frames, count: int, skip: int = 0):
    for i, f in enumerate(frames):
        if i >= count:
            break
        if i >= skip:
            yield f


def _save_background(frames, path: Path, fps: int):
    """Antaa ruudut eteenpäin ja kirjoittaa ne samalla taustavideoksi (valmis tiedosto vasta lopussa)."""
    exe = _ffmpeg()
    proc = None
    tmp = path.with_suffix(".tmp.mp4")
    if exe:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen([
                exe, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}",
                "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-crf", str(BACKGROUND_CRF), str(tmp)], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as exc:
            log.warning("Taustavideota ei voi tallentaa: %s", exc)
            proc = None
    complete = False
    try:
        for f in frames:
            if proc is not None and proc.stdin is not None:
                try:
                    proc.stdin.write(f.tobytes())
                except OSError:
                    proc = None
            yield f
        complete = True
    finally:
        if proc is not None and proc.stdin is not None:
            proc.stdin.close()
            proc.wait(timeout=600)
            if complete and proc.returncode == 0:
                os.replace(tmp, path)
                log.info("Taustavideo tallennettu: %s", path)
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _render_background(brand: Brand, photo: str, sky: str, seconds: float, fps: int):
    """Laskee taustan ruudut: kuva kirkkaana, sääefekti, hidas zoomaus, sumennus ja tummennus."""
    from PIL import ImageChops, ImageEnhance

    from .weather_fx import Particles, SkyClouds, grade, sun_light

    base = _photo(photo)
    sun_rel = brand.sun_for(photo)
    sun = _photo_point(photo, sun_rel) if sun_rel else None
    graded = grade(base, sky, sun)
    sky_area = _photo_sky(photo)
    clouds = SkyClouds(sky)
    particles = Particles(sky) if sky in ("lumi", "sade") else None
    sunny = sky in ("aurinko", "puolipilvi") and sun is not None
    focus = sun if sun is not None else (WIDTH / 2, HEIGHT * 0.55)   # zoomataan kohti aurinkoa (puiden väli)
    dark = Image.new("RGBA", (WIDTH, HEIGHT), (10, 12, 14, 0))
    shade = _photo_shade()
    total = max(int(seconds * fps), 1)
    for n in range(total):
        t = n / fps
        p = n / max(total - 1, 1)
        z = 1 + PHOTO_ZOOM * (p * p * (3 - 2 * p) * 0.35 + p * 0.65)      # pehmeä alku ja loppu
        # 1) kuvan koordinaatistossa: valo ja pilvet liikkuvat kuvan mukana, sitten yksi zoomaus kaikelle
        kfx = _ease((t - PHOTO_FX_AT) / PHOTO_FX_FOR)                  # sääefektin voimakkuus 0–1
        scene = base if kfx <= 0 else graded if kfx >= 1 else Image.blend(base, graded, kfx)
        if sunny and kfx > 0:
            scene = ImageChops.screen(scene, sun_light(sun, t, (1.0 if sky == "aurinko" else 0.6) * kfx))
        scene = scene.convert("RGBA")
        if clouds.visible and kfx > 0:
            scene.alpha_composite(_fade(clouds.layer(t, sky_area), kfx))
        w, h = WIDTH / z, HEIGHT / z
        left, top = focus[0] - focus[0] * w / WIDTH, focus[1] - focus[1] * h / HEIGHT
        frame = scene.resize((WIDTH, HEIGHT), Image.Resampling.BICUBIC, box=(left, top, left + w, top + h))
        k = _ease((t - PHOTO_BLUR_AT) / PHOTO_BLUR_FOR)
        if k > 0:
            soft = _blur(frame.convert("RGB"), PHOTO_BLUR_RADIUS * k)
            soft = ImageEnhance.Contrast(soft).enhance(1 + PHOTO_BLUR_CONTRAST * k)
            frame = ImageEnhance.Color(soft).enhance(1 + PHOTO_BLUR_COLOR * k).convert("RGBA")
        # 2) näytön koordinaatistossa: hiukkaset, tummennus, logo, kuvake ja tekstit
        if particles is not None and kfx > 0:
            drops = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            particles.draw(drops, t)
            frame.alpha_composite(_fade(drops, kfx))
        k = _ease((t - PHOTO_DARK_AT) / PHOTO_DARK_FOR)
        if k > 0:
            dark.putalpha(shade.point(lambda a, k=k: int(a * k)))
            frame.alpha_composite(dark)
        yield frame.convert("RGB")


# ------------------------------------------------------------------ #
# Discordista lisätyt taustakuvat (/taustavideo, ylläpitäjä)
# ------------------------------------------------------------------ #
# Ylläpitäjä lähettää kuvan, botti tallentaa sen kansioon data/kuvat/lisatyt/<käyttö>/ ja laskee
# siitä heti valmiin taustavideon (VIDEO_SECONDS = 15 s). Seuraavat julkaisut lukevat valmiin
# taustan, joten ne valmistuvat nopeasti. Kuvan saa pois poistamalla tiedoston kansiosta.
ADDED_PHOTO_KINDS = {
    "kesa": "Kesä: kelitervehdys huhti–lokakuussa",
    "talvi": "Talvi: kelitervehdys marras–maaliskuussa",
    "kisat": "Kisat-tarinat",
    "tulokset": "Tulokset-tarinat",
    "aktiivisuus": "Aktiivisuus-tarinat (tulevat kisat)",
}
ADDED_PHOTO_MAX = 2400                      # pidempi sivu enintään (puhelimen kuvat ovat isoja)


def added_photos_dir() -> Path:
    return Path(os.environ.get("ADDED_PHOTOS_DIR") or "data/kuvat/lisatyt")


def with_added_photos(brand: Brand, base: Path | None = None) -> Brand:
    """Lisää /taustavideo-komennolla tallennetut kuvat .env-tiedoston kuvien rinnalle."""
    root = base or added_photos_dir()

    def found(kind: str) -> tuple[str, ...]:
        return find_photos(str(root / kind)) if (root / kind).is_dir() else ()

    stories_ = tuple((k, f) for k in ("kisat", "tulokset", "aktiivisuus") for f in found(k))
    return replace(brand, photos=brand.photos + found("kesa"), photos_winter=brand.photos_winter + found("talvi"),
                   story_photos=brand.story_photos + stories_)


def save_added_photo(data: bytes, kind: str, base: Path | None = None, now: datetime | None = None) -> str:
    """Tallentaa ladatun kuvan JPEG-tiedostoksi oikeaan kansioon. Palauttaa tiedoston polun.

    Kuva käännetään puhelimen asennon mukaan (EXIF) ja pienennetään, jos se on hyvin suuri.
    Virheellinen tiedosto nostaa poikkeuksen (PIL.UnidentifiedImageError).
    """
    from PIL import ImageOps

    if kind not in ADDED_PHOTO_KINDS:
        raise ValueError(f"Tuntematon käyttö: {kind}")
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((ADDED_PHOTO_MAX, ADDED_PHOTO_MAX), Image.Resampling.LANCZOS)
    folder = (base or added_photos_dir()) / kind
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{kind}-{(now or datetime.now()):%Y%m%d-%H%M%S}.jpg"
    img.save(path, "JPEG", quality=92)
    return str(path)


def render_backgrounds(brand: Brand, photo: str, skies: tuple[str, ...], seconds: float = VIDEO_SECONDS) -> int:
    """Laskee kuvasta valmiit taustavideot annetuille säille. Palauttaa uusien määrän.

    Taustan pituus on osa tiedoston nimeä: kaikki tarinat käyttävät samaa pituutta (VIDEO_SECONDS)."""
    made = 0
    for sky in skies:
        if not background_path(brand, photo, sky, seconds, VIDEO_FPS).is_file():
            for _ in background_frames(brand, photo, sky, seconds, VIDEO_FPS):
                pass
            made += 1
    return made


# Kelitervehdyksen säät siinä järjestyksessä, jossa niiden taustat lasketaan valmiiksi (yleisin ensin).
GREETING_WARM_ORDER = {
    "talvi": ("pilvi", "puolipilvi", "lumi", "aurinko", "sumu", "sade"),
    "kesa": ("puolipilvi", "aurinko", "pilvi", "sade", "sumu", "lumi"),
}
GREETING_WARM_PER_NIGHT = 6     # yhden yön enimmäismäärä, ettei kone ole tuntikausia täystyöllä


def warm_backgrounds(brand: Brand, today: date | None = None, skies: tuple[str, ...] = ("puolipilvi",),
                     greeting_limit: int = GREETING_WARM_PER_NIGHT) -> int:
    """Laskee valmiiksi taustavideot (yöllä), ettei päivän julkaisu odota.

    - Tarinoiden kuvat (sää "puolipilvi").
    - Kelitervehdyksen kauden kuvat kaikille säille, enintään greeting_limit uutta
      yössä. Valmis tausta lasketaan vain kerran: se säilyy, kunnes kuva vaihtuu.
    Palauttaa uusien taustojen määrän.
    """
    made = 0
    for photo in dict.fromkeys(_season_photos(brand, today) + tuple(p for _, p in brand.story_photos)):
        made += render_backgrounds(brand, photo, skies)
    winter = (today or date.today()).month in WINTER_MONTHS
    order = GREETING_WARM_ORDER["talvi" if winter else "kesa"]
    todo = [(p, sky) for sky in order for p in _season_photos(brand, today)
            if not background_path(brand, p, sky, VIDEO_SECONDS, VIDEO_FPS).is_file()]
    for photo, sky in todo[:greeting_limit]:
        made += render_backgrounds(brand, photo, (sky,))
    return made


def greeting_frames(brand: Brand, g: Greeting, seconds: int = GREETING_SECONDS, fps: int = VIDEO_FPS):
    """Tuottaa videon ruudut (PIL-kuvia) yksi kerrallaan.

    Aikajana, kun taustakuva tai -video on asetettu:
        0–1,6 s     tausta kirkkaana ja sääefekti (aurinko, pilviharso, sade, lumi)
        1,6–2,6 s   tausta tummuu tekstien alle
        2,2 s       logo tulee esiin
        2,8 s –     tekstit liukuvat esiin yksi kerrallaan
    Ilman taustakuvaa pohja on tumma alusta asti ja tekstit tulevat heti.

    Seuran kuvalla (CLUB_PHOTOS, CLUB_PHOTOS_WINTER) video tehdään _photo_greeting_frames():lla:
    sääefektit kuvan päällä, animoitu sääkuvake, tuntiennuste ja sumeneva tausta.
    """
    from .weather_fx import WeatherEffect

    if not brand.template and not brand.video:
        photo = _pick_greeting_photo(brand, g.sky or "puolipilvi", seconds, fps)
        if photo:
            yield from _greeting_story_frames(brand, g, photo, seconds, fps)
            return
    total = int(seconds * fps)
    media = _media(brand, total, fps)
    intro = INTRO_SECONDS if media is not None else 0.0
    plain = _background(brand) if media is None else None
    base, layers = _greeting_layers(brand, g)
    fx = WeatherEffect(g.sky) if g.sky else None
    photo = _pick_photo(brand) if media is not None and not brand.video else None
    sun_rel = brand.sun_for(photo) if photo else None
    sun = _photo_point(photo, sun_rel) if photo and sun_rel else None
    for n in range(total):
        t = n / fps
        sun_at = None
        if sun is not None:                                   # seuraa zoomausta
            f = 1 + ZOOM * n / max(total - 1, 1)
            sun_at = (WIDTH / 2 + (sun[0] - WIDTH / 2) * f, HEIGHT / 2 + (sun[1] - HEIGHT / 2) * f)
        if media is not None:
            src = next(media, None)
            if src is None:                                   # video loppui kesken
                media, plain = None, _background(brand)
                frame = plain.copy()
            else:
                blur_k = BLUR_MAX * _smooth((t - intro - BLUR_START) / max(seconds - intro - BLUR_START, 0.1))
                frame = _darken(_soften(src, blur_k), _ease((t - intro) / DARKEN_SECONDS))
        else:
            frame = plain.copy()
        frame = frame.convert("RGBA")
        if fx is not None:
            frame = Image.alpha_composite(frame, fx.layer(t, sun_at))
        logo_k = _ease((t - intro - 0.6) / 0.8) if intro else 1.0
        if logo_k > 0:
            frame.alpha_composite(_fade(base, logo_k))
        text_start = intro + 1.2 if intro else 0.4
        for im, y, start in layers:
            k = _ease((t - text_start - start) / 0.6)
            if k > 0:
                frame.alpha_composite(_fade(im, k), (0, y + int(40 * (1 - k))))
        yield frame.convert("RGB")


def _ffmpeg() -> str | None:
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - paketti puuttuu tai siinä ei ole ffmpegiä tälle alustalle
        return shutil.which("ffmpeg")


def encode_video(frames, fps: int = VIDEO_FPS, crf: int = 20) -> tuple[bytes, str]:
    """Koodaa ruudut MP4-videoksi (H.264). Ilman ffmpegiä tehdään GIF. Palauttaa (tavut, pääte)."""
    exe = _ffmpeg()
    if exe:
        # MP4:n "faststart" vaatii tiedoston (ei putkea), joten video kirjoitetaan väliaikaiskansioon.
        # Ruudut syötetään ffmpegille yksi kerrallaan, ettei koko video ole muistissa raakakuvina.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "video.mp4"
            cmd = [
                exe, "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}",
                "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", ENCODE_PRESET, "-pix_fmt", "yuv420p", "-crf", str(crf),
                "-movflags", "+faststart", str(out),
            ]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            assert proc.stdin is not None
            try:
                for f in frames:
                    proc.stdin.write(f.convert("RGB").tobytes())
            finally:
                proc.stdin.close()
            _, err = proc.communicate(timeout=600)
            if proc.returncode != 0:
                raise RuntimeError(f"ffmpeg epäonnistui: {err.decode(errors='replace')[-500:]}")
            return out.read_bytes(), "mp4"
    small = [f.convert("RGB").resize((WIDTH // 2, HEIGHT // 2)) for i, f in enumerate(frames) if i % 2 == 0]
    buf = io.BytesIO()
    small[0].save(buf, format="GIF", save_all=True, append_images=small[1:], duration=int(2000 / fps), loop=0)
    return buf.getvalue(), "gif"


def greeting_caption(brand: Brand, g: Greeting) -> str:
    if g.sub.startswith("mutta"):
        lines = [f"{g.title}, {g.sub}"]
    else:
        lines = [g.title if g.title.endswith("!") else f"{g.title}.", g.sub]
    if g.sky == "aurinko":
        lines[0] += " ☀️"
    if g.sun:
        lines.append(f"🌅 Aurinko nousee {g.sun[0]} ja laskee {g.sun[1]}. Aloita kierros viimeistään klo {g.sun[2]}.")
    elif g.daylight:
        lines.append(f"🌅 {g.daylight}.")
    if g.weather:
        lines.append(f"Sää tänään: {g.weather}")
    if g.day:
        lines.append(g.day)
    if g.note:
        lines.append(g.note)
    if g.items:
        lines += ["", g.list_title] + [f"🥏 {n}" for n in g.items]
    if g.footer:
        lines += ["", g.footer]
    lines += ["", f"#frisbeegolf #discgolf {brand.hashtag}"]
    return "\n".join(lines)


def still_video(png: bytes, seconds: int = VIDEO_SECONDS, fps: int = VIDEO_FPS) -> bytes:
    """Kuvatarina (PNG) lyhyeksi MP4-videoksi Instagram-julkaisua varten.

    Instagramin rajapinta ottaa koneelta suoraan vain videoita, joten kuva näytetään
    videona `seconds` sekuntia (tarinassa vähintään 3 s).
    """
    import io

    img = Image.open(io.BytesIO(png)).convert("RGB")
    data, ext = encode_video((img for _ in range(seconds * fps)), fps=fps)
    if ext != "mp4":
        raise RuntimeError("Kuvan muuttaminen videoksi vaatii ffmpegin (imageio-ffmpeg)")
    return data


def greeting_video(brand: Brand, g: Greeting, saavideo: str = "") -> Story:
    """Animoitu kelitervehdys MP4-videona (tai GIF, jos ffmpeg puuttuu).

    Seuran kuvalla video tehdään saavideo-ohjelmalla (saavideo = SAAVIDEO-asetus), jos se löytyy:
    noin 5 s Python-piirron puolentoista minuutin sijaan. Virheessä tehdään Python-piirrolla."""
    caption = greeting_caption(brand, g)
    exe = saavideo_path(saavideo)
    photos = _season_photos(brand) if exe and not brand.template and not brand.video else ()
    if photos:
        photo = random.choice(photos)
        try:
            data, _ = render_saavideo(exe, {"kind": "keli"}, "keli",
                                      media=lambda folder: greeting_json(brand, g, photo, folder))
            return Story(data, "keli.mp4", caption)
        except (RuntimeError, OSError) as exc:
            log.warning("Kelitervehdys Python-piirrolla, koska %s", exc)
    data, ext = encode_video(greeting_frames(brand, g), crf=VIDEO_CRF)
    return Story(data, f"keli.{ext}", caption)


# ------------------------------------------------------------------ #
# Kotiradan kävijät (visitors.py): viikko- ja kuukausiraportti
# ------------------------------------------------------------------ #
VISITOR_CHART_H = 330          # pylväiden enimmäiskorkeus


def render_visitors(brand: Brand, report: "Report", today: date | None = None) -> bytes:
    """Kävijäraportti kuvana: otsikko, iso kävijämäärä, kultaiset pylväät ja muutama rivi."""
    from .visitors import num

    img = _decorate(_week_background(brand, today), brand)
    d = ImageDraw.Draw(img)
    width = WIDTH - 2 * MARGIN
    y = _header_bottom(brand) + 10
    for line in _wrap(d, report.title, _font(58, True), width, 2):
        _center(d, y, line, _font(58, True), TEXT)
        y += 70
    _center(d, y, num(report.visitors), _font(150, True), brand.accent)
    y += 175
    for line in _wrap(d, report.sub, _font(40), width, 2):
        _center(d, y, line, _font(40), TEXT)
        y += 50
    # Pylväät: arvo yläpuolella, nimi alla
    y += 20
    bars = report.bars or [("", 0)]
    top = max((v for _, v in bars), default=0) or 1
    slot = width / len(bars)
    bar_w = min(90, slot * 0.62)
    base = y + VISITOR_CHART_H + 50
    value_font = _font(30 if len(bars) <= 7 else 26, True)
    label_font = _font(32 if len(bars) <= 7 else 26)
    for i, (label, value) in enumerate(bars):
        cx = MARGIN + slot * (i + 0.5)
        h = max(6, round(VISITOR_CHART_H * value / top)) if value > 0 else 4
        d.rounded_rectangle([cx - bar_w / 2, base - h, cx + bar_w / 2, base], radius=10, fill=brand.accent)
        val = num(value)
        _text(d, (cx - d.textlength(val, font=value_font) / 2, base - h - 44), val, value_font, TEXT)
        _text(d, (cx - d.textlength(label, font=label_font) / 2, base + 14), label, label_font, TEXT)
    y = base + 80
    step = 50 if len(report.lines) <= 5 else 44            # kuukausiraportissa rivejä on enemmän
    font = _font(36 if len(report.lines) <= 5 else 33)
    for line in report.lines:
        record = line.endswith("ennätys!")                # uusi ennätys kultaisella
        f = _font(40, True) if record else font
        _center(d, y, _fit(d, line, f, width), f, brand.accent if record else TEXT)
        y += step
    y += 16
    for part in _wrap(d, report.thanks, _font(44, True), width, 2):     # pitkä kiitos kahdelle riville
        _center(d, y, part, _font(44, True), brand.accent)
        y += 56
    return _png(img.convert("RGB"))


def visitors_caption(brand: Brand, report: "Report") -> str:
    return f"{report.text}\n\n#frisbeegolf #discgolf {brand.hashtag}"


def visitors_story(brand: Brand, report: "Report", today: date | None = None) -> Story:
    data = render_visitors(brand, report, today)
    return Story(data, report.filename, visitors_caption(brand, report), still=data)


# ------------------------------------------------------------------ #
# Kotiradan kauden kooste (season_summary.py)
# ------------------------------------------------------------------ #
def season_summary_stories(brand: Brand, summary: "Summary", animate: bool = True) -> list[Story]:
    """Kolme tarinaa: 1) kausi luvuin, 2) kauden kärki, 3) seura. Kunkin saate = sen videon osiot."""
    from .season_summary import caption, story_lines, video_title

    names = {1: f"kausi-{summary.season}", 2: f"kausi-{summary.season}-karki", 3: f"kausi-{summary.season}-seura"}
    subtitles = {1: f"{summary.course} – kiitos kaikille!", 2: summary.course, 3: summary.course}
    return [_rows_story(brand, video_title(summary, v), subtitles[v], 1, lambda n, v=v: story_lines(summary, v),
                        None, names[v], caption(summary, brand.hashtag, video=v), animate, kind="tulokset",
                        still=True)
            for v in (1, 2, 3)]


# ------------------------------------------------------------------ #
# Viikkoennuste (maanantaisin) ja viikonloppuennuste (keskiviikkoisin)
# ------------------------------------------------------------------ #
WEEKDAY_NAMES = ("maanantai", "tiistai", "keskiviikko", "torstai", "perjantai", "lauantai", "sunnuntai")
# Kelin tasot parhaasta huonoimpaan (services/weather.py: LEVELS). Nämä kelpaavat "parhaaksi heittopäiväksi".
GOOD_LEVELS = ("taydellinen", "loistava", "helle", "pakkanen", "tuulinen", "sumu", "lumi")
PLACE_IN = {"Ahonkylä": "Ahonkylässä", "Seinäjoki": "Seinäjoella", "Ilmajoki": "Ilmajoella", "Kauhava": "Kauhavalla", "Lapua": "Lapualla",
            "Kurikka": "Kurikassa", "Vaasa": "Vaasassa"}


def _round(v: float) -> int:
    """Pyöristys puolikkaat nollasta poispäin (4,5 mm -> 5, −0,5 °C -> −1), ei Pythonin pankkiiripyöristystä."""
    return int(math.copysign(math.floor(abs(v) + 0.5), v)) + 0


def _deg(v: float) -> str:
    n = _round(v)
    return f"−{abs(n)}" if n < 0 else (f"+{n}" if n > 0 else "0")


def temp_range(lo: float | None, hi: float | None) -> str:
    """"0…+3 °C", "−2…0 °C" tai "+1 °C", jos alin ja ylin pyöristyvät samaksi."""
    if lo is None and hi is None:
        return ""
    if lo is None or hi is None or _deg(lo) == _deg(hi):
        return f"{_deg(hi if hi is not None else lo)} °C"
    return f"{_deg(lo)}…{_deg(hi)} °C"


def day_weather(d) -> str:
    """Päivän sää: "sadetta 10 mm", "räntää", "pilvistä". Määrä vain, kun sitä tulee vähintään 1 mm."""
    word = d.weather_word
    if d.wet and _round(d.precipitation) >= 1:
        return f"{word} {_round(d.precipitation)} mm"
    return word


def day_line(d) -> str:
    """Yksi päivä tekstinä: "Ma 21.12. 0…+3 °C, tuulta 4 m/s, sadetta 10 mm"."""
    parts = [p for p in (temp_range(d.tmin, d.tmax),
                         f"tuulta {_round(d.wind)} m/s" if d.wind is not None else "", day_weather(d)) if p]
    return f"{fmt_short(d.day).capitalize()} " + ", ".join(parts)


def best_days(days: list) -> list:
    """Paras heittopäivä (tai tasapelissä useampi): kelin taso, sitten heikoin tuuli ja vähin sade.

    Tyhjä, jos yksikään päivä ei ole hyvä (GOOD_LEVELS)."""
    good = [d for d in days if d.level in GOOD_LEVELS]
    if not good:
        return []
    key = lambda d: (GOOD_LEVELS.index(d.level), _round(d.wind or 0), _round(d.precipitation))   # noqa: E731
    top = min(key(d) for d in good)
    return [d for d in good if key(d) == top]


def best_text(days: list) -> str:
    best = best_days(days)
    if not best:
        return ""
    names = [WEEKDAY_NAMES[d.day.weekday()] for d in best]
    if len(names) == 1:
        return f"Paras heittopäivä: {names[0]}."
    if len(names) == len(days):
        return ""                                     # kaikki yhtä hyviä: ei kerrottavaa
    return f"Parhaat heittopäivät: {', '.join(names[:-1])} ja {names[-1]}."


def forecast_title(kind: str, place: str = "") -> str:
    """Kuvan ja videon otsikko (Juho 21.12.2026: pelkkä "VIIKON SÄÄ"; paikka näkyy kartalla ja saatteessa)."""
    return "VIIKON SÄÄ" if kind == "viikko" else "VIIKONLOPUN SÄÄ"


def forecast_caption_title(kind: str, place: str) -> str:
    """Saatteen ensimmäinen rivi: "Viikon sää Ahonkylässä"."""
    where = PLACE_IN.get(place, "")
    base = "Viikon sää" if kind == "viikko" else "Viikonlopun sää"
    return f"{base} {where}" if where else f"{base}: {place}" if place else base


def forecast_caption(brand: Brand, title: str, days: list, best: str = "", saying: str = "") -> str:
    lines = [title, ""] + [day_line(d) for d in days]
    if best:
        lines += ["", best]
    if saying:
        lines += ["", saying]
    lines += ["", "Sää: Ilmatieteen laitos", "", f"#frisbeegolf #discgolf {brand.hashtag}"]
    return "\n".join(lines)


FORECAST_SECONDS = VIDEO_SECONDS           # sääkarttavideo (15 s kuten muut tarinat): kartta, nasta, päivät


FORECAST_LOGO_MAX_H = 180                # neliömäinen logo ei saa viedä tilaa kartalta
BRAND_FONTS = {                          # Ahonkylän brändifontit (Google Fonts, OFL), mukana assets/fonts
    "otsikko": "JosefinSans-Bold.ttf",
    "korostus": "Lexend-SemiBold.ttf",
    "teksti": "Lexend-Regular.ttf",
}


@lru_cache(maxsize=64)
def _bfont(kind: str, size: int) -> ImageFont.FreeTypeFont:
    """Brändifontti (otsikko = Josefin Sans, korostus/teksti = Lexend); puuttuessa botin oma fontti."""
    try:
        return ImageFont.truetype(str(Path(__file__).parent / "assets" / "fonts" / BRAND_FONTS[kind]), size)
    except OSError:
        return _font(size, kind != "teksti")


def _forecast_logo(brand: Brand) -> Image.Image | None:
    """Kotiradan (Ahonkylä, COURSE_LOGO) logo sellaisenaan, muuten seuran logo."""
    logo = _course_logo(brand, 620) or _header_logo(brand, 620)
    if logo is not None and logo.height > FORECAST_LOGO_MAX_H:
        w = max(1, round(logo.width * FORECAST_LOGO_MAX_H / logo.height))
        logo = logo.resize((w, FORECAST_LOGO_MAX_H), Image.Resampling.LANCZOS)
    return logo


def _forecast_header(brand: Brand) -> tuple[Image.Image, int]:
    """Logo (tai seuran nimi) läpinäkyvälle kerrokselle ja sen alareuna."""
    img = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    logo = _forecast_logo(brand)
    if logo is not None:
        img.alpha_composite(logo.convert("RGBA"), ((WIDTH - logo.width) // 2, SAFE_TOP))
        return img, SAFE_TOP + logo.height + 60
    _center(ImageDraw.Draw(img), SAFE_TOP + 40, brand.club_name.upper(), _bfont("otsikko", 58), brand.accent)
    return img, SAFE_TOP + 110 + 60


@dataclass
class _ForecastLayout:
    title: list[str]
    title_y: int
    box: tuple[int, int, int, int]            # kartan laatikko
    cards: list[tuple[object, int, int, int, int]]   # (päivä, x, y, leveys, korkeus)
    big: bool
    best_y: int
    saying_lines: list[str]
    saying_y: int


def _forecast_layout(brand: Brand, title: str, days: list, best: str, saying: str) -> _ForecastLayout:
    """Kortit alas (viikko 4 + 3, viikonloppu 3 isoa riviin), kartta otsikon ja korttien väliin."""
    probe = ImageDraw.Draw(Image.new("RGB", (WIDTH, 10)))
    width = WIDTH - 2 * MARGIN
    big = len(days) <= 3
    title_lines = _wrap(probe, title.upper(), _bfont("otsikko", 64), WIDTH - 80, 2)
    title_y = _forecast_header(brand)[1] + 10
    saying_lines = _wrap(probe, saying, _bfont("teksti", 34), width, 4) if saying else []
    bottom = FOOTER_Y - 30
    saying_y = bottom - 46 * len(saying_lines)
    if saying_lines:
        bottom = saying_y - 24
    best_y = bottom - 56
    if best:
        bottom = best_y - 20
    cw, ch, gap = (300, 330, 18) if big else (228, 272, 14)
    rows = [days] if big else [days[i:i + 4] for i in range(0, len(days), 4)]
    top = bottom - len(rows) * ch - (len(rows) - 1) * gap
    cards = []
    for r, row in enumerate(rows):
        x0 = (WIDTH - (len(row) * cw + (len(row) - 1) * gap)) // 2
        for i, day in enumerate(row):
            cards.append((day, x0 + i * (cw + gap), top + r * (ch + gap), cw, ch))
    map_top = title_y + 74 * len(title_lines) + 20
    box = (40, map_top, WIDTH - 40, max(map_top + 200, top - 25))
    return _ForecastLayout(title_lines, title_y, box, cards, big, best_y, saying_lines, saying_y)


def _forecast_card(day, cw: int, ch: int, big: bool, accent: RGB) -> Image.Image:
    """Päiväkortti ilman sääkuvaketta (kuvake animoidaan erikseen)."""
    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=22, fill=(12, 26, 50, 225), outline=accent + (140,), width=2)
    wd, _, dm = fmt_short(day.day).partition(" ")
    z = 1.2 if big else 1.0
    k = ch / 272
    d.text((cw / 2, 34 * k), f"{wd.capitalize()} {dm}", font=_bfont("otsikko", round(34 * z)), fill=accent, anchor="mm")
    d.text((cw / 2, 168 * k), temp_range(day.tmin, day.tmax), font=_bfont("korostus", round(30 * z)), fill=TEXT,
           anchor="mm")
    wind = f"tuulta {_round(day.wind)} m/s" if day.wind is not None else ""
    d.text((cw / 2, 206 * k), wind, font=_bfont("teksti", round(23 * z)), fill=TEXT, anchor="mm")
    d.text((cw / 2, 238 * k), _fit(d, day_weather(day), _bfont("teksti", round(23 * z)), cw - 16), font=_bfont("teksti", round(23 * z)),
           fill=TEXT, anchor="mm")
    return img


def forecast_frames(brand: Brand, title: str, days: list, best: str = "", saying: str = "",
                    latlon: tuple[float, float] | None = None, place: str = "",
                    seconds: float = 0, fps: int = VIDEO_FPS, only_last: bool = False):
    """Sääkarttavideon ruudut: kartta esiin, kotiradan nasta putoaa, päivät tulevat yksi kerrallaan.

    Aikajana: 0–0,9 s kartta, 0,2 s logo, 0,5 s otsikko, 1,0 s kunnat, 1,5–2,1 s nasta (sitten sykkivä
    rengas), 2,2 s alkaen päiväkortit 0,22 s välein, sen jälkeen paras päivä ja sanonta. only_last tuottaa
    vain viimeisen ruudun (pysäytyskuva)."""
    from . import forecast_map as fm
    from .weather_fx import icon_for_symbol, icon_frame, paste_f

    seconds = seconds or FORECAST_SECONDS
    size = (WIDTH, HEIGHT)
    lay = _forecast_layout(brand, title, days, best, saying)
    accent = brand.accent
    bg = fm.background(size)
    iso = fm.isobars(size, (lay.box[1] + lay.box[3]) / 2, extra=160)
    mapl = fm.map_layer(size, lay.box, accent)
    towns = fm.towns_layer(size, lay.box)
    header = _forecast_header(brand)[0]
    title_l = Image.new("RGBA", size, (0, 0, 0, 0))
    dt = ImageDraw.Draw(title_l)
    for i, line in enumerate(lay.title):
        _center(dt, lay.title_y + 74 * i, line, _bfont("otsikko", 64), TEXT)
    cards = [(_forecast_card(day, cw, ch, lay.big, accent), day, x, y, cw, ch) for day, x, y, cw, ch in lay.cards]
    icon = 110 if lay.big else 90
    best_l = Image.new("RGBA", size, (0, 0, 0, 0))
    if best:
        db = ImageDraw.Draw(best_l)
        _center(db, lay.best_y, _fit(db, best, _bfont("korostus", 42), WIDTH - 2 * MARGIN), _bfont("korostus", 42), accent)
    saying_l = Image.new("RGBA", size, (0, 0, 0, 0))
    ds = ImageDraw.Draw(saying_l)
    for i, line in enumerate(lay.saying_lines):
        _center(ds, lay.saying_y + 46 * i, line, _bfont("teksti", 34), TEXT)
    src = Image.new("RGBA", size, (0, 0, 0, 0))
    _source_row(src, (("fmi", "Sää: Ilmatieteen laitos"), ("kartta", fm.SOURCE_TEXT)), dict(brand.source_logos))
    cards_end = 2.2 + 0.22 * len(cards) + 0.5

    total = max(1, int(seconds * fps))
    for n in range(total - 1 if only_last else 0, total):
        t = n / fps
        frame = bg.copy()
        ox = int(t * 10) % 160
        frame.alpha_composite(iso, (0, 0), (ox, 0, ox + WIDTH, HEIGHT))
        frame.alpha_composite(_fade(mapl, _ease(t / 0.9)))
        k = _ease((t - 1.0) / 0.6)
        if k > 0:
            frame.alpha_composite(_fade(towns, k))
        if latlon is not None and t >= 1.5:
            p = min(1.0, (t - 1.5) / 0.6)
            drop = 1 - (1 - p) ** 2 * abs(math.cos(p * math.pi * 1.5))      # putoaa ja pomppaa kevyesti
            pulse = ((t - 2.1) % 1.6) / 1.6 if t >= 2.1 and not only_last else -1.0
            frame.alpha_composite(fm.pin_layer(size, lay.box, latlon, place, accent, drop, pulse))
        k = _ease((t - 0.2) / 0.7)
        if k > 0:
            frame.alpha_composite(_fade(header, k))
        k = _ease((t - 0.5) / 0.7)
        if k > 0:
            paste_f(frame, _fade(title_l, k), 0, 30 * (1 - k))
        k = _ease((t - 2.0) / 0.6)
        if k > 0:
            frame.alpha_composite(_fade(src, k))
        for i, (card, day, x, y, cw, ch) in enumerate(cards):
            k = _ease((t - 2.2 - 0.22 * i) / 0.5)
            if k <= 0:
                continue
            oy = 40 * (1 - k)
            paste_f(frame, _fade(card, k), x, y + oy)
            ic = icon_frame(icon_for_symbol(day.symbol), 0.0 if only_last else max(0.0, t - 2.2), accent, icon)
            paste_f(frame, _fade(ic, k), x + (cw - icon) / 2, y + oy + 55 * ch / 272)
        if best:
            k = _ease((t - cards_end - 0.1) / 0.6)
            if k > 0:
                paste_f(frame, _fade(best_l, k), 0, 20 * (1 - k))
        if saying:
            k = _ease((t - cards_end - 0.5) / 0.7)
            if k > 0:
                paste_f(frame, _fade(saying_l, k), 0, 20 * (1 - k))
        yield frame.convert("RGB")


def render_forecast_days(brand: Brand, title: str, days: list, best: str = "", saying: str = "",
                         latlon: tuple[float, float] | None = None, place: str = "") -> bytes:
    """Sääkartta pysäytyskuvana (videon viimeinen ruutu)."""
    return _png(next(forecast_frames(brand, title, days, best, saying, latlon, place, only_last=True)))


# Sääennustevideo erillisellä saavideo-ohjelmalla (saavideo/, fframes). Ohjelma tekee videon ja
# pysäytyskuvan JSON-syötteestä. Jos ohjelmaa ei ole tai se epäonnistuu, käytetään Python-piirtoa.
SAAVIDEO_DEFAULT = Path(__file__).resolve().parent.parent / "saavideo" / "target" / "release" / (
    "saavideo.exe" if os.name == "nt" else "saavideo")
SAAVIDEO_TIMEOUT = 300                       # s; normaalisti noin 5 s GPU:lla, 15 s CPU:lla
SAAVIDEO_SYMBOLS = {"räntä": "rantaa"}       # weather_fx.icon_for_symbol -> saavideon symboli


def saavideo_path(setting: str = "") -> str:
    """SAAVIDEO-asetuksen ohjelma, oletuksena repon käännetty saavideo. "off" tai puuttuva = ei käytössä."""
    if setting.strip().lower() in ("off", "ei", "0", "false"):
        return ""
    path = Path(setting.strip()) if setting.strip() else SAAVIDEO_DEFAULT
    return str(path) if path.is_file() else ""


def forecast_json(kind: str, title: str, place: str, days: list, best: str = "", saying: str = "",
                  latlon: tuple[float, float] | None = None) -> dict:
    """saavideon syöte (saavideo/README.md). Tekstit muotoillaan tässä valmiiksi samoin kuin saatteessa."""
    from . import forecast_map as fm
    from .weather_fx import icon_for_symbol

    lat, lon = latlon if latlon is not None else (62.7568, 22.7086)
    rows = []
    for d in days:
        sym = icon_for_symbol(d.symbol)
        rows.append({
            "label": fmt_short(d.day).capitalize(),
            "symbol": SAAVIDEO_SYMBOLS.get(sym, sym),
            "temp": temp_range(d.tmin, d.tmax),
            "wind": f"tuulta {_round(d.wind)} m/s" if d.wind is not None else "",
            "weather": day_weather(d),
        })
    return {
        "kind": "viikko" if kind == "viikko" else "viikonloppu",
        "title": title,
        "home": {"name": place, "lat": lat, "lon": lon},
        "days": rows,
        "best": best,
        "saying": saying,
        "sources": ["Sää: Ilmatieteen laitos", fm.SOURCE_TEXT],
    }


def render_saavideo(exe: str, data: dict, name: str, media=None) -> tuple[bytes, bytes]:
    """Ajaa saavideon ja palauttaa (MP4, PNG). Virhe = RuntimeError, jossa ohjelman oma viesti.

    `media(kansio) -> dict`: kirjoittaa kuvat kansioon (kelitervehdys) ja palauttaa JSONin lisäkentät."""
    with tempfile.TemporaryDirectory(prefix="saavideo-") as tmp:
        if media is not None:
            folder = Path(tmp) / "kuvat"
            folder.mkdir()
            data = {**data, **media(folder), "media": folder.name}
        src, mp4, png = Path(tmp) / "ennuste.json", Path(tmp) / f"{name}.mp4", Path(tmp) / f"{name}.png"
        src.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        try:
            res = subprocess.run([exe, "--data", str(src), "--out", str(mp4), "--still", str(png)],
                                 capture_output=True, timeout=SAAVIDEO_TIMEOUT, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"saavideo ei käynnistynyt tai jumittui: {exc}") from exc
        if res.returncode != 0 or not mp4.is_file() or not png.is_file():
            err = res.stderr.decode("utf-8", "replace").strip().splitlines()
            reason = next((ln for ln in reversed(err) if "error" in ln.lower()), err[-1] if err else "")
            raise RuntimeError(f"saavideo päättyi koodiin {res.returncode}: {reason}")
        return mp4.read_bytes(), png.read_bytes()


def _saavideo_logo(path: str, folder: Path, name: str) -> dict | None:
    """Logo saavideolle PNG:nä sellaisenaan (ei rajausta eikä värimuutoksia) ja sen näkyvä alue."""
    if not path or not Path(path).is_file():
        return None
    try:
        with Image.open(path) as im:
            im = im.convert("RGBA")
            box = im.getchannel("A").getbbox() or (0, 0, im.width, im.height)
            im.save(folder / f"{name}.png")
    except OSError:
        return None
    return {"file": f"{name}.png", "bbox": list(box)}


def greeting_json(brand: Brand, g: Greeting, photo: str, folder: Path) -> dict:
    """Kelitervehdyksen syöte saavideolle (kind "keli"); kuvat kirjoitetaan kansioon `folder`.

    Kuva rajataan tarinan kokoon ja sävytetään sään mukaan valmiiksi (weather_fx.grade), ja
    taivaan maski kertoo, mihin pilvet piirretään (puiden taakse). Muun animoinnin tekee saavideo."""
    from .weather_fx import grade, icon_for_symbol, sky_mask

    sky = g.sky or "puolipilvi"
    base = _photo(photo)
    sun_rel = brand.sun_for(photo)
    sun = _photo_point(photo, sun_rel) if sun_rel else None
    base.save(folder / "kuva.jpg", quality=92)
    grade(base, sky, sun).save(folder / "kuva-savy.jpg", quality=92)
    sky_mask(base).save(folder / "taivas.png")
    temp = _temp_text(g.temperature)
    weather = g.weather
    if temp and weather[:1] in "+-−" and ", " in weather:
        weather = weather.split(", ", 1)[1]
    hours = []
    for hr in g.hours:
        rain = getattr(hr, "precipitation", 0.0) or 0.0
        extra = f"{rain:.1f} mm".replace(".", ",") if rain >= 0.1 else (f"{hr.wind:.0f} m/s" if hr.wind is not None else "")
        symbol = icon_for_symbol(hr.symbol)
        hours.append({"label": f"klo {hr.hour}", "symbol": SAAVIDEO_SYMBOLS.get(symbol, symbol),
                      "temp": _temp_text(hr.temperature) or "–", "extra": extra})
    icon = (g.icon or g.sky) if g.sky else ""
    logos = dict(brand.source_logos)
    sources = [{"text": text, "logo": _saavideo_logo(logos.get(key, ""), folder, f"lahde-{i}")}
               for i, (key, text) in enumerate(g.sources)]
    return {
        "kind": "keli",
        "photo": "kuva.jpg", "graded": "kuva-savy.jpg", "sky_mask": "taivas.png",
        "sun": [round(sun[0], 1), round(sun[1], 1)] if sun else None,
        "sky": sky, "icon": SAAVIDEO_SYMBOLS.get(icon, icon),
        "accent": "#{:02X}{:02X}{:02X}".format(*brand.accent),
        "temperature": temp, "weather": weather, "day": g.day, "hours": hours,
        "title": g.title, "sub": g.sub, "list_title": g.list_title, "items": list(g.items),
        "sun_times": list(g.sun), "daylight": g.daylight, "note": g.note,
        "club_name": brand.club_name,
        "logo": _saavideo_logo(brand.logo_path, folder, "logo-seura"),
        "course_logo": _saavideo_logo(brand.course_logo, folder, "logo-rata"),
        "sources": sources, "footer": "" if g.sources else g.footer,
    }


def forecast_days_story(brand: Brand, kind: str, place: str, days: list, saying: str = "",
                        latlon: tuple[float, float] | None = None, video: bool = True,
                        saavideo: str = "") -> Story:
    """Viikkoennuste (kind="viikko") tai viikonloppuennuste ("viikonloppu", paras heittopäivä ja sanonta).

    Animoitu sääkarttavideo (MP4) ja pysäytyskuva; video=False tekee pelkän kuvan. Video tehdään
    saavideo-ohjelmalla (saavideo = SAAVIDEO-asetus), jos se löytyy; muuten Python-piirrolla."""
    title = forecast_title(kind, place)
    best = best_text(days) if kind == "viikonloppu" else ""
    name = "viikon-keli" if kind == "viikko" else "viikonlopun-keli"
    caption = forecast_caption(brand, forecast_caption_title(kind, place), days, best, saying)
    exe = saavideo_path(saavideo) if video else ""
    if exe:
        try:
            data, still = render_saavideo(exe, forecast_json(kind, title, place, days, best, saying, latlon), name)
            return Story(data, f"{name}.mp4", caption, still=still)
        except RuntimeError as exc:
            log.warning("Sääennustevideo Python-piirrolla, koska %s", exc)
    still = render_forecast_days(brand, title, days, best, saying, latlon, place)
    if not video:
        return Story(still, f"{name}.png", caption)
    data, ext = encode_video(forecast_frames(brand, title, days, best, saying, latlon, place), crf=VIDEO_CRF)
    return Story(data, f"{name}.{ext}", caption, still=still)
