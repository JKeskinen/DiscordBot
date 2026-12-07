"""Yksittäisen kisan sivu: ilmoittautumisajat, paikkamäärät ja luokat.

Metrixin kisasivu avautuu ilmoittautumisnäkymään, jossa on:

- `ul.main-header-meta`: "Registration start: 12/1/26 08:00 +02:00",
  "Registration end: ...", "Maximum number of players: 72",
  "The number of registered players: 19"
- Conditions-taulukko: luokan koodi ja nimi sekä ehdot, esim.
  "MA3 Mixed Amateur 3" | "... PDGA rating < 900; ..."
- Summary-taulukko: ilmoittautuneet luokittain, esim. "Mixed Amateur 3:" | 4

Näistä saadaan /ilmot-komennon paikat ja /kisat luokka: -haun tiedot.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..dates import parse_datetime
from ..models import CompetitionDetails

_DT = r"(\d{4}-\d{2}-\d{2}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?|\d{1,2}[./]\d{1,2}[./]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)"
_OPENS_RE = re.compile(r"\b(?:registration (?:start|starts|opens)|ilmoittautuminen (?:alkaa|avautuu))\b\s*:?\s*" + _DT, re.I)
_CLOSES_RE = re.compile(r"\b(?:registration (?:end|ends|closes)|ilmoittautuminen (?:päättyy|sulkeutuu))\b\s*:?\s*" + _DT, re.I)
_MAX_RE = re.compile(r"(?:maximum number of players|max(?:imum)? players|maksimi\w*)\s*:?\s*(\d{1,4})", re.I)
_REG_RE = re.compile(r"(?:the number of registered players|registered players|ilmoittautuneita)\s*:?\s*(\d{1,4})", re.I)
_RATING_LIMIT_RE = re.compile(r"rating\s*<\s*(\d{3,4})", re.I)
_CLASS_CODE_RE = re.compile(r"^([A-Z]{1,3}\d{0,2})\s+(.+)$")


@dataclass
class ClassInfo:
    """Yksi kisan luokka."""

    code: str             # esim. "MA3"
    name: str             # esim. "Mixed Amateur 3"
    rating_limit: int | None = None  # "PDGA rating < 900" -> 900
    registered: int | None = None


@dataclass
class CompetitionPage:
    details: CompetitionDetails
    classes: list[ClassInfo] = field(default_factory=list)


def parse_competition_page(text: str, tz: ZoneInfo) -> CompetitionPage:
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style"]):  # sivun käännös-JSON sisältää samoja sanoja
        tag.decompose()

    header = " ".join(ul.get_text(" ", strip=True) for ul in soup.select("ul.main-header-meta"))
    page_text = soup.get_text(" ", strip=True)
    source = header or page_text

    details = CompetitionDetails()
    if m := _OPENS_RE.search(source):
        details.registration_opens_at = parse_datetime(m.group(1), tz)
    if m := _CLOSES_RE.search(source):
        details.registration_closes_at = parse_datetime(m.group(1), tz)
    if m := _MAX_RE.search(source):
        details.max_players = int(m.group(1))
    if m := _REG_RE.search(source):
        details.registered = int(m.group(1))

    for a in soup.find_all("a", href=True):
        if "tjing." in a["href"]:
            details.tjing_url = a["href"]
            break

    classes = _parse_classes(soup)
    details.class_counts = {c.code: c.registered for c in classes if c.registered is not None}
    return CompetitionPage(details=details, classes=classes)


def _parse_classes(soup: BeautifulSoup) -> list[ClassInfo]:
    """Lukee luokat Conditions-taulukosta ja niiden määrät Summary-taulukosta."""
    classes: dict[str, ClassInfo] = {}
    counts: dict[str, int] = {}

    for table in soup.find_all("table"):
        headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
        if headers[:2] == ["division", "conditions"]:
            for tr in table.find_all("tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) < 2 or tds[0].lower() == "general":
                    continue
                m = _CLASS_CODE_RE.match(tds[0])
                code, name = (m.group(1), m.group(2)) if m else (tds[0], tds[0])
                limit = _RATING_LIMIT_RE.search(tds[1])
                classes[name.lower()] = ClassInfo(code=code, name=name, rating_limit=int(limit.group(1)) if limit else None)
        elif headers[:2] == ["summary", "count"]:
            for tr in table.find_all("tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) >= 2 and tds[1].isdigit():
                    counts[tds[0].rstrip(":").strip().lower()] = int(tds[1])

    for key, info in classes.items():
        if key in counts:
            info.registered = counts[key]
    return list(classes.values())


def page_lines(text: str) -> str:
    """Kisasivun teksti riveittäin (kuvaus, kommentti ja otsikko), esim. väyläisäntien etsimiseen.

    Rivinvaihdot säilyvät, jotta "ISÄNTÄ: VÄYLÄ 3 - …" -rivit erottuvat toisistaan.
    """
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    # Lihavoinnit ym. eivät saa katkaista riviä: "VÄYLÄ 3 - POP <b>PANKKI</b> LAKEUS" on yksi rivi.
    for tag in soup.find_all(["b", "strong", "em", "i", "u", "span", "font", "a", "small"]):
        tag.unwrap()
    soup = BeautifulSoup(str(soup), "html.parser")
    raw = soup.get_text("\n")
    return "\n".join(line.strip() for line in raw.splitlines())
