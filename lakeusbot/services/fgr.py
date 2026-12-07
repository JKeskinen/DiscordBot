"""Ratojen tiedot frisbeegolfradat.fi:n avoimesta rajapinnasta (api/v1).

Käyttöehdot: ilmainen henkilökohtaiseen ja ei-kaupalliseen käyttöön, kun lähde
mainitaan ("lähde: frisbeegolfradat.fi"). Ilman tunnusta 60 kyselyä minuutissa;
botti tekee muutaman kyselyn päivässä.

Käytetyt rajapinnat:
    GET /api/v1/courses/<slug>                     radan tiedot (talvipelattavuus, kuvaus)
    GET /api/v1/courses?citySlug=<kunta>           kunnan radat (lähiradat)
    GET /api/v1/news?scope=course&courseSlug=<slug>&activeOnly=true
                                                   radan voimassa olevat tiedotteet;
                                                   kind = "closure" tarkoittaa, että rata on kiinni

Radan tila päätellään näin (`course_status`):
    1. voimassa oleva sulkutiedote (kind "closure")     -> kiinni, syy = tiedotteen otsikko
    2. listauksen `closed` = true                       -> kiinni
    3. talvikausi ja talvipelattavuus "2" (ei pelattavissa) -> kiinni ("talvikausi")
    4. muuten                                           -> auki
Ylläpitäjän komento /rata aseta:Kiinni tai Auki ohittaa tämän (cogs/social.py).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from .http import HttpClient

API = "https://frisbeegolfradat.fi/api/v1"
COURSE_PAGE = "https://frisbeegolfradat.fi/rata/{slug}"
ATTRIBUTION = "lähde: frisbeegolfradat.fi"

# Talvipelattavuus (kenttä `winter`)
WINTER_UNKNOWN, WINTER_CLOSED, WINTER_PLAYABLE, WINTER_MAINTAINED = "1", "2", "3", "4"
WINTER_MONTHS = {11, 12, 1, 2, 3}


@dataclass
class Course:
    slug: str
    name: str
    city: str = ""
    holes: int | None = None
    winter: str | None = None
    closed: bool = False
    lat: float | None = None
    lng: float | None = None
    summary: str = ""

    @property
    def url(self) -> str:
        return COURSE_PAGE.format(slug=self.slug)

    @property
    def winter_playable(self) -> bool:
        return self.winter in (WINTER_PLAYABLE, WINTER_MAINTAINED)

    @property
    def label(self) -> str:
        return f"{self.name} ({self.city})" if self.city and self.city not in self.name else self.name


@dataclass
class CourseStatus:
    is_open: bool
    reason: str = ""          # esim. "talvikausi" tai tiedotteen otsikko
    source: str = ""          # "tiedote", "talvi", "ylläpitäjä", ""


def _course(d: dict) -> Course:
    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    holes = d.get("holeCount")
    if holes is None and d.get("layouts"):
        holes = d["layouts"][0].get("holeCount")
    return Course(
        slug=d.get("slug", ""),
        name=(d.get("name") or "").strip(),
        city=d.get("cityName") or "",
        holes=int(holes) if isinstance(holes, (int, float)) else None,
        winter=str(d["winter"]) if d.get("winter") not in (None, "") else None,
        closed=bool(d.get("closed")),
        lat=num(d.get("lat")),
        lng=num(d.get("lng")),
        summary=d.get("summary") or "",
    )


def parse_course(text: str) -> Course:
    data = json.loads(text)
    return _course(data.get("data", data))


def parse_course_list(text: str) -> list[Course]:
    return [_course(d) for d in json.loads(text).get("data", [])]


def parse_closures(text: str) -> list[str]:
    """Voimassa olevien sulkutiedotteiden otsikot."""
    return [(n.get("title") or "suljettu").strip() for n in json.loads(text).get("data", []) if n.get("kind") == "closure"]


def decide_status(course: Course | None, closures: list[str], today: date) -> CourseStatus:
    if closures:
        return CourseStatus(False, closures[0], "tiedote")
    if course is not None and course.closed:
        return CourseStatus(False, "suljettu", "tiedote")
    if course is not None and course.winter == WINTER_CLOSED and today.month in WINTER_MONTHS:
        return CourseStatus(False, "talvikausi", "talvi")
    return CourseStatus(True)


def distance_km(a: Course, b: Course) -> float:
    if None in (a.lat, a.lng, b.lat, b.lng):
        return math.inf
    la1, lo1, la2, lo2 = map(math.radians, (a.lat, a.lng, b.lat, b.lng))  # type: ignore[arg-type]
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def pick_nearby(home: Course | None, candidates: list[Course], today: date, limit: int = 5) -> list[Course]:
    """Lähiradat: ei kotirataa eikä suljettuja; talvella talvipelattavat ensin; sitten lähimmät ja isoimmat."""
    winter = today.month in WINTER_MONTHS
    seen, out = set(), []
    for c in candidates:
        if c.slug in seen or (home and c.slug == home.slug) or c.closed:
            continue
        if winter and c.winter == WINTER_CLOSED:
            continue
        seen.add(c.slug)
        out.append(c)

    def key(c: Course):
        dist = distance_km(home, c) if home else math.inf
        return (not (winter and c.winter_playable), round(dist) if dist != math.inf else 9999, -(c.holes or 0), c.name)

    return sorted(out, key=key)[:limit]


class FgrClient:
    """Pieni asiakas frisbeegolfradat.fi:n rajapintaan."""

    def __init__(self, http: HttpClient):
        self.http = http

    async def course(self, slug: str) -> Course:
        return parse_course(await self.http.get_text(f"{API}/courses/{slug}"))

    async def courses_in(self, city_slug: str) -> list[Course]:
        return parse_course_list(await self.http.get_text(f"{API}/courses?" + urlencode({"citySlug": city_slug, "take": 100})))

    async def closures(self, slug: str) -> list[str]:
        q = urlencode({"scope": "course", "courseSlug": slug, "activeOnly": "true"})
        return parse_closures(await self.http.get_text(f"{API}/news?{q}"))

    async def status(self, slug: str, today: date) -> tuple[CourseStatus, Course]:
        course = await self.course(slug)
        return decide_status(course, await self.closures(slug), today), course

    async def nearby(self, home: Course | None, city_slugs: list[str], today: date, limit: int = 5) -> list[Course]:
        candidates: list[Course] = []
        for city in city_slugs:
            candidates += await self.courses_in(city)
        return pick_nearby(home, candidates, today, limit)
