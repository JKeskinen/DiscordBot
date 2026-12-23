"""Metrixin kisalistat: haku ja jäsennys.

Metrixillä on hakurajapinta `competitions_server.php`, joka palauttaa HTML-palasen
kisakortteja (`<a class="gridlist">`). Yksi vastaus sisältää enintään 30 kisaa,
joten pidemmät listat haetaan sivuittain (`from`/`to`).

Jokaisessa kortissa on rivejä, jotka tunnistetaan ikonista:

    fi-clock            -> päivämäärä        "12/5/26 12:00"
    #icon_flag_triangle -> rata              "Uimahallinpuisto Kauhajoki → 18 - Par 56"
    #icon_location      -> maakunta, kaupunki "Etelä-Pohjanmaa, Kauhajoki"
    #icon_group         -> pelaajia          "Players: 4"
    fi-list-thumbnails  -> ilmoittautuminen  "Registration open until ..."
    #icon_speech        -> järjestäjän kommentti (ei tallenneta)

Jäsennys on puhtaita funktioita, joten sitä voi testata ilman verkkoa
(katso tests/test_metrix_lists.py).
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urlencode, urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag

from ..dates import parse_date_range
from ..models import Competition, Kind
from .http import FetchError, HttpClient

log = logging.getLogger(__name__)

BASE_URL = "https://discgolfmetrix.com"
LAST_FETCH_KEY = "metrix.last_fetch"       # asetus: milloin kisalistat on viimeksi haettu
LAST_PDGA_FETCH_KEY = "metrix.last_pdga_fetch"      # asetus: milloin koko Suomen PDGA-lista (sfl) on viimeksi saatu
SERVER_URL = f"{BASE_URL}/competitions_server.php"
PAGE_SIZE = 30

PAIR_RE = re.compile(r"\b(pari\w*|parigolf|pairs?|doubles?|best ?shot|max ?2)\b", re.IGNORECASE)
SKIP_TYPES = {"training"}  # harjoituskierroksia ei tallenneta


@dataclass(frozen=True)
class Source:
    """Yksi Metrix-haku.

    key        lyhyt nimi lokeja varten
    params     hakuparametrit (maa, alue, seura...)
    days       kuinka monta päivää eteenpäin haetaan
    region     jos haku on rajattu maakuntaan, kisat merkitään siihen
    pdga_only  tallennetaan vain PDGA-kisat (SFL:n lista)
    max_pages  montako 30 kisan sivua enintään haetaan
    """

    key: str
    params: dict[str, str]
    days: int
    region: str = ""
    pdga_only: bool = False
    max_pages: int = 10

    def url(self, start: date, end: date, page: int) -> str:
        params = {
            "name": "",
            "date1": start.isoformat(),
            "date2": end.isoformat(),
            "registration_date1": "",
            "registration_date2": "",
            "from": str(page * PAGE_SIZE + 1),
            "to": str((page + 1) * PAGE_SIZE),
            "page": "all",
            **self.params,
        }
        return f"{SERVER_URL}?{urlencode(params)}"


def build_sources(
    country: str, regions: list[str], pdga_days: int, area_days: int, finland_days: int, home_region: str = ""
) -> list[Source]:
    """Kaikki haut, joilla kisatietokanta pidetään ajan tasalla."""
    sources = [
        # Suomen Frisbeegolfliiton (club 1) kisat: PDGA-kisat koko Suomesta vuodeksi eteenpäin.
        Source("sfl", {"country_code": country, "clubid": "1", "clubtype": "1"}, pdga_days, pdga_only=True,
               max_pages=60),   # koko kaudella on yli tuhat riviä, kun kierrokset ja lohkot lasketaan mukaan
        # Koko Suomen kisat pariksi viikoksi (/kisat ja /tulokset alue:Koko Suomi).
        Source("suomi", {"country_code": country}, finland_days, max_pages=40),
    ]
    for region in regions:
        # Lähimaakuntien kaikki kisat pidemmälle eteenpäin, oman maakunnan koko kausi kalenteria varten.
        home = region == home_region
        sources.append(Source(f"alue:{region}", {"country_code": country, "area": region},
                              max(pdga_days, area_days) if home else area_days, region=region, max_pages=30 if home else 10))
    return sources


# --------------------------------------------------------------------------- #
# Luokittelu
# --------------------------------------------------------------------------- #
def classify(tier: str, name: str, course: str) -> Kind:
    """Päättelee kisan tyypin Metrixin tyyppitekstistä ja nimestä."""
    t = (tier or "").lower()
    if "pdga" in t or "pdga" in (name or "").lower():
        return Kind.PDGA
    if t == "double" or PAIR_RE.search(f"{name} {course}"):
        return Kind.PARIKISA
    # Kaikki muut (Weekly, liigat, tyhjä tyyppi) ovat käytännössä viikkokisoja.
    return Kind.VIIKKOKISA


# --------------------------------------------------------------------------- #
# Listasivun jäsennys
# --------------------------------------------------------------------------- #
# Suomen maakunnat. Metrixissä sama maakunta voi olla kirjoitettu eri tavoin
# ("Keski-suomi") tai paikan kohdalla voi olla pelkkä kaupunki ("Kerava").
FINNISH_REGIONS = [
    "Ahvenanmaa", "Etelä-Karjala", "Etelä-Pohjanmaa", "Etelä-Savo", "Kainuu", "Kanta-Häme",
    "Keski-Pohjanmaa", "Keski-Suomi", "Kymenlaakso", "Lappi", "Pirkanmaa", "Pohjanmaa",
    "Pohjois-Karjala", "Pohjois-Pohjanmaa", "Pohjois-Savo", "Päijät-Häme", "Satakunta",
    "Uusimaa", "Varsinais-Suomi",
]
_REGION_BY_LOWER = {r.lower(): r for r in FINNISH_REGIONS}


def split_location(text: str) -> tuple[str, str]:
    """Erottaa Metrixin paikkatekstistä maakunnan ja kaupungin.

    "Etelä-Pohjanmaa, Seinäjoki" -> ("Etelä-Pohjanmaa", "Seinäjoki")
    "Keski-suomi, Jyväskylä"     -> ("Keski-Suomi", "Jyväskylä")
    "Kerava"                     -> ("", "Kerava")
    """
    parts = [p.strip() for p in text.split(",") if p.strip()]
    region = next((_REGION_BY_LOWER[p.lower()] for p in parts if p.lower() in _REGION_BY_LOWER), "")
    others = [p for p in parts if p.lower() not in _REGION_BY_LOWER]
    return region, (others[-1] if others else "")


_ID_RE = re.compile(r"/(\d+)")
_PLAYERS_RE = re.compile(r"(\d+)")


def _li_role(li: Tag) -> str:
    """Tunnistaa metadata-rivin roolin sen ikonista."""
    use = li.find("use")
    if use is not None:
        ref = use.get("xlink:href") or use.get("href") or ""
        return {
            "#icon_flag_triangle": "course",
            "#icon_location": "location",
            "#icon_group": "players",
            "#icon_speech": "comment",
        }.get(ref, "")
    icon = li.find("i")
    classes = " ".join(icon.get("class", [])) if icon is not None else ""
    if "fi-clock" in classes:
        return "date"
    if "fi-list-thumbnails" in classes:
        return "registration"
    return ""


def _parse_card(a: Tag, source: Source, tz: ZoneInfo) -> Competition | None:
    href = a.get("href", "")
    m = _ID_RE.search(href)
    if not m:
        return None
    tspan = a.select_one(".competition-type")
    tier = tspan.get_text(strip=True) if tspan else ""
    if tier.lower() in SKIP_TYPES:
        return None

    h2 = a.find("h2")
    name = html.unescape((h2 or a).get_text(" ", strip=True))

    fields: dict[str, str] = {}
    items = a.select(".metadata-list li")
    for i, li in enumerate(items):
        role = _li_role(li) or ("date" if i == 0 else "")
        if role and role not in fields:
            fields[role] = li.get_text(" ", strip=True)

    start, end = parse_date_range(fields.get("date", ""), tz)
    region, city = split_location(fields.get("location", ""))
    players = None
    if "players" in fields:
        pm = _PLAYERS_RE.search(fields["players"])
        players = int(pm.group(1)) if pm else None

    course = fields.get("course", "")
    return Competition(
        id=m.group(1),
        name=name,
        url=urljoin(BASE_URL, href),
        tier=tier,
        kind=classify(tier, name, course),
        series=name.split("→", 1)[0].strip() if "→" in name else "",
        start_at=start,
        end_at=end,
        date_raw=fields.get("date", ""),
        course=course,
        region=source.region or region,   # maakuntahaun maakunta on varmin tieto
        city=city,
        players=players,
        registration_status=fields.get("registration", ""),
        sources={source.key},
    )


def parse_competition_list(text: str, source: Source, tz: ZoneInfo) -> list[Competition]:
    """Jäsentää yhden Metrix-vastauksen kisat."""
    soup = BeautifulSoup(text, "html.parser")
    container = soup.find(id="competition_list2") or soup
    found: dict[str, Competition] = {}
    for a in container.select("a.gridlist"):
        comp = _parse_card(a, source, tz)
        if comp and comp.id not in found:
            found[comp.id] = comp
    comps = list(found.values())
    if source.pdga_only:
        comps = [c for c in comps if c.kind is Kind.PDGA]
    return comps


# --------------------------------------------------------------------------- #
# Verkkohaku
# --------------------------------------------------------------------------- #
@dataclass
class FetchReport:
    competitions: list[Competition] = field(default_factory=list)
    failed_sources: list[str] = field(default_factory=list)
    found_sources: list[str] = field(default_factory=list)       # haku onnistui ja palautti kisoja


_KIND_PRIORITY = {Kind.PDGA: 0, Kind.PARIKISA: 1, Kind.VIIKKOKISA: 2, Kind.MUU: 3}


async def fetch_source(http: HttpClient, source: Source, today: date, tz: ZoneInfo, pause: float = 0) -> list[Competition]:
    """Hakee yhden lähteen kaikki sivut. `pause` = tauko sekunteina jokaisen sivun jälkeen."""
    start, end = today - timedelta(days=1), today + timedelta(days=source.days)
    seen: dict[str, Competition] = {}
    for page in range(source.max_pages):
        text = await http.get_text(source.url(start, end, page))
        await asyncio.sleep(pause)
        page_comps = parse_competition_list(text, source, tz)
        new = [c for c in page_comps if c.id not in seen]
        for c in new:
            seen[c.id] = c
        # Lopetetaan, kun sivu ei ole täysi tai Metrix palauttaa samat kisat uudelleen.
        raw_count = text.count('class="gridlist"')
        if raw_count < PAGE_SIZE or not new:
            break
    return list(seen.values())


async def fetch_all(http: HttpClient, sources: list[Source], today: date, tz: ZoneInfo, pause: float = 0) -> FetchReport:
    """Hakee kaikki lähteet ja yhdistää saman kisan tiedot."""
    report = FetchReport()
    merged: dict[str, Competition] = {}
    for source in sources:  # peräkkäin, ettei Metrixiä kuormiteta turhaan
        try:
            comps = await fetch_source(http, source, today, tz, pause)
        except FetchError as exc:
            log.warning("Lähteen %s haku epäonnistui: %s", source.key, exc)
            report.failed_sources.append(source.key)
            await asyncio.sleep(pause)
            continue
        log.info("Lähde %s: %d kisaa", source.key, len(comps))
        if comps:
            report.found_sources.append(source.key)
        for c in comps:
            prev = merged.get(c.id)
            if prev is None:
                merged[c.id] = c
                continue
            prev.sources |= c.sources
            if _KIND_PRIORITY[c.kind] < _KIND_PRIORITY[prev.kind]:
                prev.kind = c.kind
            if c.region and (not prev.region or any(k.startswith("alue:") for k in c.sources)):
                prev.region = c.region
            prev.city = prev.city or c.city
    report.competitions = list(merged.values())
    return report
