"""Koko Suomen PDGA-kisat fribakalenteri.fi-sivulle (Google-taulukon välilehti PdgaKisat).

Metrixin kisalistan paikkatieto on sekava: kaupunki tai maakunta puuttuu usein tai on esim. "FI" tai "90100".
Siksi paikka päätellään järjestyksessä:
    1. radan nimi -> koordinaatit Metrixin ratalistasta (services/metrix_courses.py)
    2. kaupunki, radan nimen sanat ja kisan nimen sanat -> kaupungin ratojen keskikohta
    3. kisan kierrosten ja lohkojen radat samalla tavalla
Maakunta tulee koordinaateista (assets/maakunnat.json, rajat ennen vuoden 2021 kuntasiirtoja), paikkakunnan nimi radan tiedoista.
Jos paikkaa ei löydy, kisa viedään ilman koordinaatteja: sivu näyttää sen listassa mutta ei kartalla.

Kaikki viedään julkiselle sivulle: vain Metrixissä näkyvät tiedot, ei ihmisten nimiä.
"""
from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import replace
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Iterable, NamedTuple

from .calendar_sync import tier_letter
from .complist import drop_event_rounds, is_series
from .dates import parse_datetime
from .models import Kind
from .names import name_parts

if TYPE_CHECKING:
    from .db import CompRow

DATA_FILE = Path(__file__).parent / "assets" / "maakunnat.json"
# Metrixissä käytetyt ruotsinkieliset nimet, kylät ja entiset kunnat -> kunta
TOWNS = {"raseborg": "Raasepori", "karjaa": "Raasepori", "larsmo": "Luoto", "mariehamn": "Maarianhamina",
         "korsholm": "Mustasaari", "vuokatti": "Sotkamo", "hauho": "Hämeenlinna", "ylihärmä": "Kauhava"}
# Radat, joista kisan nimessä on vain lempinimi: nimen alku -> kunta
NICKNAMES = {"meikun": "helsinki", "meilah": "helsinki", "kaatis": "vihti", "kaatiksen": "vihti", "puula": "kangasniemi"}
ABROAD = {"luleå"}         # suomalaisen sarjan osakilpailu ulkomailla: ei kuulu Suomen kartalle
PART_DAYS = 5              # kisan kierrokset ja lohkot pelataan enintään näin monen päivän aikana
CANCELLED_RE = re.compile(r"peruttu|peruutettu|cancel|inställd", re.I)
SPONSOR_RE = re.compile(r"\s*\(?(sponsored:?|by|presented by|powered by) .*$", re.I)
OPEN_RE = re.compile(r"\bopen(?:\s+until\s+(.+))?$", re.I)


class Spot(NamedTuple):
    lon: float
    lat: float
    town: str


def _norm(text: str) -> str:
    return " ".join((text or "").replace("&rarr;", "→").split()).lower()


def _median(values: list[float]) -> float:
    return sorted(values)[len(values) // 2]


def _is_town(text: str) -> bool:
    """Onko kaupunkikentässä nimi? "FI", "90100" ja tyhjä eivät ole."""
    text = text.strip()
    return len(text) > 1 and text.lower() != "fi" and not text[0].isdigit()


class Places:
    """Ratojen ja paikkakuntien sijainnit. `courses` = metrix_courses.fetch_courses: [nimi, lon, lat, kaupunki, onko päärata]."""

    def __init__(self, courses: Iterable[list]):
        self.courses: dict[str, Spot] = {}
        by_town: dict[str, list[Spot]] = defaultdict(list)
        for name, lon, lat, town, main in courses:
            spot, name = Spot(lon, lat, town.strip()), _norm(name)
            self.courses.setdefault(name, spot)
            base = name.split(" → ")[0]
            if main:
                self.courses[base] = spot
            self.courses.setdefault(base, spot)
            if _is_town(town):
                by_town[_norm(town)].append(spot)
        self.towns = {name: Spot(_median([s.lon for s in spots]), _median([s.lat for s in spots]), name)
                      for name, spots in by_town.items()}

    def find(self, row: "CompRow") -> Spot | None:
        course = _norm(row.course)
        for name in (course, course.split(" → ")[0]):
            if name and (spot := self.courses.get(name)):
                return spot._replace(town=spot.town or row.city)
        for word in [row.city, *re.split(r"[,→\-–() ]", row.course or ""), *re.split(r"[,→–() ]", row.name)]:
            if spot := self.towns.get(_norm(word)):
                return spot
        return None

    def nickname(self, row: "CompRow") -> Spot | None:
        words = _norm(row.name).split()
        return next((self.towns.get(town) for nick, town in NICKNAMES.items() if any(w.startswith(nick) for w in words)), None)

    def town_name(self, spot: Spot) -> str:
        town = spot.town.strip()
        if not _is_town(town):            # radalla ei ole kaupunkia: lähin tunnettu paikkakunta
            town = min(self.towns.values(), key=lambda t: _distance(t.lon, t.lat, spot.lon, spot.lat)).town
        if key := TOWNS.get(town.lower()):
            return key
        return " ".join(w.capitalize() if w.isupper() or w.islower() else w for w in town.split())


# ------------------------------------------------------------------ #
# Maakunta koordinaateista
# ------------------------------------------------------------------ #
def _distance(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.hypot((x1 - x2) * math.cos(math.radians(y2)), y1 - y2)


@lru_cache(maxsize=1)
def _regions() -> dict[str, list[list[list[float]]]]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))["maakunnat"]


def _inside(ring: list[list[float]], x: float, y: float) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, [*ring[1:], ring[0]]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def region_at(lon: float, lat: float) -> str:
    """Maakunta, jossa piste on. Saaressa tai rannalla rajan ulkopuolella oleva piste kuuluu lähimpään maakuntaan."""
    for name, rings in _regions().items():
        if any(_inside(ring, lon, lat) for ring in rings):
            return name
    return min(((_distance(x, y, lon, lat), name) for name, rings in _regions().items() for ring in rings for x, y in ring))[1]


# ------------------------------------------------------------------ #
# Rivit
# ------------------------------------------------------------------ #
def event_name(name: str) -> str:
    """Kisan nimi sarjan kanssa: "Etelän PDGA-liiga → 3. osakilpailu" -> "Etelän PDGA-liiga: 3. osakilpailu"."""
    parts = [" ".join(p.split()) for p in name_parts(name)] or [name.strip()]
    title = parts[-1]
    if len(parts) > 2 and re.search(r"kierros|lohko", title, re.I):
        title = parts[-2]
    if len(parts) > 1:
        series = SPONSOR_RE.sub("", parts[0]).strip(" -(")
        if series and series.lower() not in title.lower():
            title = f"{series}: {title}"
    return title


def tier_name(tier: str) -> str:
    letter = tier_letter(tier)
    return "PDGA-liiga" if letter == "L" else f"{letter}-tier" if letter else ""


def _registration(row: "CompRow") -> dict[str, str]:
    """Ilmoittautumisaika. Kisalistan "open until" on tuorein tieto, aukeamisaika tulee kisasivulta."""
    status = OPEN_RE.search((row.registration_status or "").strip())
    closes = row.reg_closes_at
    if status and status[1]:
        closes = parse_datetime(status[1], row.start_at.tzinfo) or closes
    return {"ilmo_auki": "TRUE" if status else "",
            "ilmo_alkaa": f"{row.reg_opens_at:%Y-%m-%d %H:%M}" if row.reg_opens_at else "",
            "ilmo_paattyy": f"{closes:%Y-%m-%d %H:%M}" if closes else ""}


def _with_end(row: "CompRow", parts: list["CompRow"]) -> "CompRow":
    """Jos loppupäivää ei ole vielä haettu, viimeinen kierros tai lohko kertoo sen."""
    if row.end_at:
        return row
    ends = [p.end_at or p.start_at for p in parts]
    ends = [e for e in ends if 0 < (e.date() - row.start_at.date()).days <= PART_DAYS]
    return replace(row, end_at=max(ends)) if ends else row


def rows(comps: list["CompRow"], places: Places, since: date, gone: set[str] = frozenset()) -> list[dict]:
    """PdgaKisat-välilehden rivit alkamisjärjestyksessä: PDGA-kisat, jotka päättyvät aikaisintaan `since`.

    `gone` = kisat, joita ei enää ole Metrixin listalla. Tulevista ne jätetään pois.
    Sarjan pääkisa, kierrokset ja lohkot jäävät pois kuten kisakalentereista (complist.py).
    """
    comps = [c for c in comps if c.kind is Kind.PDGA and c.start_at and c.id not in gone
             and not CANCELLED_RE.search(c.name) and _norm(c.city) not in ABROAD]
    comps.sort(key=lambda c: (c.start_at, c.id))
    parts: dict[str, list["CompRow"]] = defaultdict(list)
    for c in comps:
        names = name_parts(c.name)
        for i in range(1, len(names)):
            parts[" → ".join(names[:i])].append(c)
    comps = [_with_end(c, parts[" → ".join(name_parts(c.name))]) for c in comps if not is_series(c)]
    out = []
    for c in drop_event_rounds(comps):
        last = max(c.start_at, c.end_at or c.start_at).date()
        if last < since:
            continue
        own_parts = parts[" → ".join(name_parts(c.name))]
        spot = next((s for r in [c, *own_parts] if (s := places.find(r))), None) or places.nickname(c)
        out.append({
            "metrix_id": c.id,
            "pvm": c.start_at.date().isoformat(),
            "loppu_pvm": last.isoformat() if last > c.start_at.date() else "",
            "kello": "" if (c.start_at.hour, c.start_at.minute) == (0, 0) else f"{c.start_at:%H:%M}",
            "nimi": event_name(c.name),
            "taso": tier_name(c.tier),
            "rata": (name_parts(c.course) or [""])[0].strip(" ,"),
            "paikkakunta": places.town_name(spot) if spot else "",
            "maakunta": region_at(spot.lon, spot.lat) if spot else "",
            "lat": round(spot.lat, 4) if spot else "",
            "lon": round(spot.lon, 4) if spot else "",
            **_registration(c),
        })
    return out
