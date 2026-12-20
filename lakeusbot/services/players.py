"""Pelaajatiedot PDGA:sta ja Metrixistä.

Huomioita:
- PDGA:n pelaajasivu (pdga.com/player/<numero>) on Cloudflare-suojauksen takana,
  joten skriptin haku palauttaa usein 403-virheen. Siksi tiedot haetaan
  PDGA:n virallisesta API:sta (`pdga_api.py`), kun `PDGA_API_USER` ja
  `PDGA_API_PASSWORD` on asetettu. Muuten /pelaaja profiili näyttää linkin profiiliin.
- Metrixin pelaajasivu vaatii kirjautumisen, joka hoidetaan tiedostossa
  `metrix_login.py`. Ilman kirjautumista näytetään vain linkki.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timezone
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from .http import FetchError, HttpClient

if TYPE_CHECKING:
    from .pdga_api import PdgaApi

PDGA_PLAYER_URL = "https://www.pdga.com/player/{number}"
METRIX_PLAYER_URL = "https://discgolfmetrix.com/player/{id}"
# Profiilin "Ratingit"-kaavion data (vaatii kirjautumisen). Vastaus on JSON-lista, jossa on kolme
# sarjaa: [quick rating, Metrix-rating, radan rating -kierrokset]; jokainen piste on [ms, arvo, ""].
METRIX_RATING_URL = "https://discgolfmetrix.com/mystat_server_rating.php?user_id={id}&other=1&course_id=0"
METRIX_RATING_SERIES = 1
_HELSINKI = ZoneInfo("Europe/Helsinki")


# --------------------------------------------------------------------------- #
# PDGA
# --------------------------------------------------------------------------- #
@dataclass
class PdgaPlayer:
    number: str
    url: str
    name: str = ""
    rating: str = ""
    classification: str = ""
    membership: str = ""
    location: str = ""
    available: bool = True    # False = sivua ei saatu haettua (esim. Cloudflare)


def parse_pdga_player(text: str, number: str) -> PdgaPlayer:
    url = PDGA_PLAYER_URL.format(number=number)
    soup = BeautifulSoup(text, "html.parser")
    h1 = soup.find("h1")
    name = h1.get_text(strip=True) if h1 else ""
    if not name or "just a moment" in name.lower():
        return PdgaPlayer(number=number, url=url, available=False)
    page = soup.get_text("\n", strip=True)

    def find(label: str) -> str:
        m = re.search(rf"{label}:\s*([^\n]+)", page)
        return m.group(1).strip() if m else ""

    return PdgaPlayer(
        number=number,
        url=url,
        name=name,
        rating=find("Current Rating") or find("Player Rating"),
        classification=find("Classification"),
        membership=find("Membership Status"),
        location=find("Location"),
    )


_MEMBERSHIP = {"current": "Voimassa", "expired": "Vanhentunut"}
_CLASSIFICATION = {"P": "Pro", "A": "Amateur"}


def pdga_player_from_api(data: dict, number: str) -> PdgaPlayer:
    """Muuntaa PDGA:n API:n players-vastauksen rivin `PdgaPlayer`-olioksi."""
    name = " ".join(x for x in (data.get("first_name"), data.get("last_name")) if x) or f"PDGA #{number}"
    rating = str(data.get("rating") or "").strip()
    if rating and (eff := str(data.get("rating_effective_date") or "").strip()):
        rating = f"{rating} ({eff})"
    status = str(data.get("membership_status") or "").strip()
    membership = _MEMBERSHIP.get(status.lower(), status)
    if membership and (exp := str(data.get("membership_expiration_date") or "").strip()):
        membership = f"{membership} ({exp} asti)"
    cls = str(data.get("classification") or "").strip()
    location = ", ".join(str(x) for x in (data.get("city"), data.get("state_prov"), data.get("country")) if x)
    return PdgaPlayer(
        number=number,
        url=PDGA_PLAYER_URL.format(number=number),
        name=name,
        rating=rating,
        classification=_CLASSIFICATION.get(cls, cls),
        membership=membership,
        location=location,
    )


async def fetch_pdga_player(http: HttpClient, number: str, api: "PdgaApi | None" = None) -> PdgaPlayer:
    """Hakee pelaajan PDGA:n API:sta, jos tunnukset on asetettu, muuten pdga.com-sivulta."""
    url = PDGA_PLAYER_URL.format(number=number)
    if api is not None and api.configured:
        try:
            data = await api.player(number)
        except FetchError:
            return PdgaPlayer(number=number, url=url, available=False)
        if data is None:
            return PdgaPlayer(number=number, url=url, name=f"PDGA #{number} – pelaajaa ei löytynyt")
        return pdga_player_from_api(data, number)
    try:
        return parse_pdga_player(await http.get_text(url, timeout=15, retries=1), number)   # PDGA: ei uusintoja
    except FetchError:
        return PdgaPlayer(number=number, url=url, available=False)


# --------------------------------------------------------------------------- #
# Metrix
# --------------------------------------------------------------------------- #
@dataclass
class RatingRound:
    date: str
    competition: str
    rating: float
    competition_id: str = ""   # Metrix-kisan numero (rivin linkistä), jos löytyi


@dataclass
class MetrixPlayer:
    metrix_id: str
    url: str
    name: str = ""
    rating: float | None = None
    rating_change: float | None = None
    clubs: list[str] = field(default_factory=list)
    rounds: list[RatingRound] = field(default_factory=list)   # uusin ensin
    available: bool = True    # False = kirjautuminen puuttuu tai haku epäonnistui

    @property
    def best_round(self) -> RatingRound | None:
        return max(self.rounds, key=lambda r: r.rating) if self.rounds else None


def _num(text: str) -> float | None:
    try:
        return float(text.strip().replace(",", "."))
    except (ValueError, AttributeError):
        return None


CLUB_BLOCK_TITLES = {"seurat", "clubs"}


def parse_metrix_player(text: str, metrix_id: str) -> MetrixPlayer:
    """Lukee kirjautuneena haetun Metrix-profiilin tärkeimmät tiedot."""
    url = METRIX_PLAYER_URL.format(id=metrix_id)
    soup = BeautifulSoup(text, "html.parser")
    name_el = soup.select_one(".profile-name h1")
    if name_el is None:  # kirjautumissivu tai virhe
        return MetrixPlayer(metrix_id=metrix_id, url=url, available=False)

    player = MetrixPlayer(metrix_id=metrix_id, url=url, name=html.unescape(name_el.get_text(strip=True)))

    rating_el = soup.select_one(".metrix-rating span") or soup.select_one("a#rating")
    if rating_el:
        player.rating = _num(rating_el.get_text())
    change_el = soup.select_one("span#rating_change")
    if change_el and (m := re.search(r"[+\-]?\d+(?:[.,]\d+)?", change_el.get_text())):
        player.rating_change = _num(m.group(0))

    # Seurat: profiilin tilastolohko, jonka otsikko on "Seurat". Jokaisessa rivissä on
    # pelaajan sijoitus seurassa (linkki) ja seuran nimi <label>-elementissä.
    for block in soup.select("div.profile-stats-block"):
        title = block.find("label")
        if not title or title.get_text(strip=True).lower() not in CLUB_BLOCK_TITLES:
            continue
        for stat in block.select("div.profile-stat"):
            label = stat.find("label")
            club = html.unescape(label.get_text(" ", strip=True)) if label else ""
            if club and club not in player.clubs:
                player.clubs.append(club)

    # Rating-analyysitaulukko: kilpailu | ... | päivä | ... | radan rating (7.) | ... | laskettu (9.)
    for heading in ("Metrix-ratingin analyysi", "Viimeisin Metrix rating analyysi", "Metrix rating analysis"):
        node = soup.find(string=re.compile(re.escape(heading), re.I))
        if not node:
            continue
        table = node.find_next("table")
        for tr in table.select("tbody tr") if table else []:
            if "total" in (tr.get("class") or []):
                continue
            tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(tds) < 7:
                continue
            candidates = [v for v in (_num(tds[6]), _num(tds[8]) if len(tds) > 8 else None) if v is not None]
            if candidates:
                comp_id, name = _round_competition(tr, tds)
                player.rounds.append(RatingRound(date=tds[2], competition=name, rating=max(candidates),
                                                 competition_id=comp_id))
        break
    return player


def _round_competition(tr, tds: list[str]) -> tuple[str, str]:
    """(kisan numero, nimi) rating-analyysin riviltä.

    Ensimmäinen sarake voi olla pelkkä kierroksen numero ("1", "2"), joten nimeksi
    otetaan kisalinkin teksti tai ensimmäinen solu, joka ei ole pelkkä numero.
    Jos nimeä ei löydy, palautetaan tyhjä nimi ja komento hakee nimen omasta tietokannasta.
    """
    comp_id, name = "", ""
    for a in tr.find_all("a", href=True):
        m = re.search(r"/(\d{5,9})(?:$|[?#&])", a["href"])
        if m and not comp_id:
            comp_id = m.group(1)
        text = a.get_text(" ", strip=True)
        if m and text and not text.isdigit() and not name:
            name = text
    if not name:
        name = next((t for t in tds[:2] if t and not t.replace(".", "").isdigit()), "")
    return comp_id, name


def parse_rating_history(text: str) -> list[tuple[date, float]]:
    """Metrix-ratingin historia profiilin kaaviosta, vanhin ensin, yksi arvo päivää kohden.

    Saman päivän useasta pisteestä jää suurin, jotta paras rating ei katoa, kun samana
    päivänä pelataan useampi kierros (Juho 9.12.2026: paras 923 jäi näkymättä). Päivä
    lasketaan Suomen ajassa. Tuntematon tai rikkinäinen vastaus -> [].
    """
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    if not isinstance(data, list) or len(data) <= METRIX_RATING_SERIES:
        return []
    series = data[METRIX_RATING_SERIES]
    by_day: dict[date, float] = {}
    for point in series if isinstance(series, list) else []:
        if not isinstance(point, list) or len(point) < 2:
            continue
        try:
            ms, value = float(point[0]), float(point[1])
        except (TypeError, ValueError):
            continue
        if value <= 0:
            continue
        day = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(_HELSINKI).date()
        by_day[day] = max(value, by_day.get(day, value))
    return sorted(by_day.items())
