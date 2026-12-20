"""Seuran jäsenlista Metrixistä.

Seuran sivu https://discgolfmetrix.com/club/<id> näyttää jäsenet 30 kerrallaan
(div#club_members). Seuraavat sivut haetaan osoitteilla /club/<id>&from=31&to=60 jne.
Jäsenlista näkyy ilman kirjautumista.

Jokainen jäsen on kortti:
    <a href="/player/131164" class="gridlist"><section>…<h2>Nimi</h2>…</section></a>

Seuran id löytyy seuran sivun osoitteesta (Lakeus Disc Golf = 2047), ja se
asetetaan .env-tiedostoon: METRIX_CLUB_ID=2047.
"""
from __future__ import annotations

import html
import logging
import re

from bs4 import BeautifulSoup

from .http import HttpClient

log = logging.getLogger(__name__)

CLUB_URL = "https://discgolfmetrix.com/club/{id}"
PAGE_SIZE = 30
MAX_PAGES = 20            # varmistus: enintään 600 jäsentä


def parse_club_members(text: str) -> list[tuple[str, str]]:
    """Palauttaa sivun jäsenet listana (metrix_id, nimi)."""
    soup = BeautifulSoup(text, "html.parser")
    root = soup.select_one("#club_members") or soup
    members: list[tuple[str, str]] = []
    for a in root.select('a[href*="/player/"]'):
        m = re.search(r"/player/(\d+)", a["href"])
        name_el = a.find("h2")
        if not m or not name_el:
            continue
        member = (m.group(1), html.unescape(name_el.get_text(" ", strip=True)))
        if member not in members:
            members.append(member)
    return members


async def fetch_club_members(http: HttpClient, club_id: str, account=None,
                             exclude: frozenset[str] = frozenset()) -> list[tuple[str, str]]:
    """Hakee seuran kaikki jäsenet sivu kerrallaan.

    Kirjautuneena (`account` = MetrixAccount) näkyvät myös jäsenet, joiden profiili ei
    näy julkisesti; ilman kirjautumista lista voi olla vajaa (Juho 9.12.2026: 82 vs 84).
    `exclude` = Metrix-numerot, joita ei lasketa jäseniksi (esim. botin oma tunnus).
    """
    found: dict[str, str] = {}
    seen: set[str] = set()                 # kaikki sivuilla näkyneet (myös pois jätetyt)
    for page in range(MAX_PAGES):
        url = CLUB_URL.format(id=club_id)
        if page:
            url += f"&from={page * PAGE_SIZE + 1}&to={(page + 1) * PAGE_SIZE}"
        text = await account.fetch_page(url) if account is not None else None
        if text is None:   # ei kirjautumista tai se epäonnistui: julkinen sivu
            text = await http.get_text(url)
        page_members = parse_club_members(text)
        # Sivun täyteys ja uudet nimet lasketaan ennen poisjättöä: muuten botin oma tunnus täydellä
        # sivulla näyttäisi viimeiseltä sivulta, ja loput jäsenet jäisivät hakematta.
        fresh = [(i, n) for i, n in page_members if i not in seen]
        seen.update(i for i, _ in page_members)
        found.update((i, n) for i, n in fresh if i not in exclude)
        if len(page_members) < PAGE_SIZE or not fresh:
            break
    log.info("Seuran %s jäsenlista: %d jäsentä", club_id, len(found))
    return list(found.items())
