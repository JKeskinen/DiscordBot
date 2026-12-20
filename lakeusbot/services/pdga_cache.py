"""PDGA-tietojen tallennus: PDGA:n palveluihin haetaan vain KERRAN PÄIVÄSSÄ.

PDGA kielsi 5.12.2026 jatkuvat haut. Siksi:
- kaikki PDGA-haut (kiekkolista, kiekkojen kuvat, pelaajaprofiilit) tehdään yhdessä
  päivittäisessä ajossa (jobs.py, `update_discs`), ja ajon päivä tallennetaan
  tietokantaan (`pdga.last_run`), jottei uudelleenkäynnistys aiheuta uutta hakua;
- komennot /pelaaja profiili ja /kiekko näyttävät vain tallennettuja tietoja eivätkä koskaan
  hae PDGA:sta itse;
- uusi PDGA-numero (linkitys tai /pelaaja profiili pdga:numero) jää jonoon ja haetaan seuraavassa
  päivittäisessä ajossa.
"""
from __future__ import annotations

import dataclasses
import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from .http import FetchError
from .pdga_discs import fetch_image_url
from .players import PDGA_PLAYER_URL, PdgaPlayer, fetch_pdga_player

if TYPE_CHECKING:
    from ..db import Database
    from .http import HttpClient
    from .pdga_api import PdgaApi
    from .pdga_discs import Disc

log = logging.getLogger(__name__)

LAST_RUN_KEY = "pdga.last_run"
TRIES_KEY = "pdga.tries"          # "päivä:määrä" – yhteysvirheellä epäonnistuneet yritykset
MAX_TRIES_PER_DAY = 3             # yhteysvirheen jälkeen yritetään tunnin välein enintään näin monta kertaa
PENDING_KEY = "pdga.pending"
PLAYER_KEY = "pdga.player.{number}"
IMAGE_KEY = "pdga.disc_image.{cert}"
MAX_PLAYERS_PER_DAY = 50        # yhden päivän ajossa haetaan enintään näin monta profiilia
MAX_IMAGES_PER_DAY = 10


async def claim_daily_run(db: "Database", now: datetime) -> bool:
    """True, jos tänään ei ole vielä haettu PDGA:sta. Merkitsee päivän käytetyksi heti."""
    if not await may_run_today(db, now):
        return False
    await mark_daily_run(db, now)
    return True


async def may_run_today(db: "Database", now: datetime) -> bool:
    """Saako tänään hakea PDGA:sta: päivän haku tekemättä ja yhteysvirheellä epäonnistuneita
    yrityksiä alle MAX_TRIES_PER_DAY."""
    today = now.date().isoformat()
    if await db.get_setting(LAST_RUN_KEY) == today:
        return False
    day, _, count = (await db.get_setting(TRIES_KEY) or "").partition(":")
    return not (day == today and count.isdigit() and int(count) >= MAX_TRIES_PER_DAY)


async def mark_daily_run(db: "Database", now: datetime) -> None:
    """Päivän haku käytetty (PDGA vastasi). Uutta hakua ei tehdä ennen huomista."""
    await db.set_setting(LAST_RUN_KEY, now.date().isoformat())


async def note_failed_try(db: "Database", now: datetime) -> int:
    """Yhteys PDGA:han ei toiminut (ei vastausta): yritys kirjataan. Palauttaa päivän yritysten määrän."""
    today = now.date().isoformat()
    day, _, count = (await db.get_setting(TRIES_KEY) or "").partition(":")
    n = (int(count) if day == today and count.isdigit() else 0) + 1
    await db.set_setting(TRIES_KEY, f"{today}:{n}")
    return n


# --------------------------------------------------------------------------- #
# Pelaajat
# --------------------------------------------------------------------------- #
async def cached_player(db: "Database", number: str) -> PdgaPlayer | None:
    raw = await db.get_setting(PLAYER_KEY.format(number=number))
    if not raw:
        return None
    try:
        return PdgaPlayer(**json.loads(raw))
    except (ValueError, TypeError):
        return None


async def queue_player(db: "Database", number: str) -> None:
    """Lisää numeron seuraavaan päivittäiseen hakuun."""
    pending = await _pending(db)
    if number not in pending:
        pending.append(number)
        await db.set_setting(PENDING_KEY, ",".join(pending))


async def _pending(db: "Database") -> list[str]:
    return [n for n in (await db.get_setting(PENDING_KEY) or "").split(",") if n]


def placeholder(number: str) -> PdgaPlayer:
    """Näytetään, kun profiilia ei ole vielä haettu: vain linkki."""
    return PdgaPlayer(number=number, url=PDGA_PLAYER_URL.format(number=number), available=False)


async def refresh_players(db: "Database", http: "HttpClient", api: "PdgaApi | None", now: datetime) -> int:
    """Hakee jonossa olevat ja linkitetyt PDGA-numerot (osa päivittäistä ajoa)."""
    pending = await _pending(db)
    linked = [p for p, _ in await db.pdga_links()]
    numbers = list(dict.fromkeys(pending + linked))[:MAX_PLAYERS_PER_DAY]
    done = 0
    for number in numbers:
        player = await fetch_pdga_player(http, number, api)
        if player.available:
            await db.set_setting(PLAYER_KEY.format(number=number), json.dumps(dataclasses.asdict(player), ensure_ascii=False))
            done += 1
    left = [n for n in pending if n not in numbers]
    await db.set_setting(PENDING_KEY, ",".join(left))
    log.info("PDGA-profiilit päivitetty: %d/%d", done, len(numbers))
    return done


# --------------------------------------------------------------------------- #
# Kiekkojen kuvat
# --------------------------------------------------------------------------- #
async def cached_image(db: "Database", cert: str) -> str | None:
    return await db.get_setting(IMAGE_KEY.format(cert=cert)) or None


async def fetch_disc_images(db: "Database", http: "HttpClient", discs: list["Disc"]) -> None:
    """Uusien kiekkojen kuvat (osa päivittäistä ajoa)."""
    for disc in discs[:MAX_IMAGES_PER_DAY]:
        try:
            url = await fetch_image_url(http, disc)
        except FetchError:
            url = None
        if url:
            await db.set_setting(IMAGE_KEY.format(cert=disc.cert_number), url)
