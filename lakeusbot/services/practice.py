"""Harjoitus- ja hupikierrokset pois seuran aktiivisuussyötteestä.

Syötteessä on jäsenten kaikki Metrix-kierrokset, myös harjoituskierrokset, eikä siinä ole kisan tyyppiä.
Tyyppi haetaan ensin botin kisalistasta ja, jos sitä ei ole siellä, Metrixin rajapinnasta.
Pelattujen kierrosten tyypit jäävät talteen, joten samaa kierrosta ei haeta uudelleen joka yö.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Iterable

from .. import news_rules
from .http import FetchError
from .metrix_results import API_URL, parse_type

if TYPE_CHECKING:
    from ..db import Database
    from .http import HttpClient
    from .metrix_activity import Activity

log = logging.getLogger(__name__)

TYPES_KEY = "metrix.types"       # {"kisan id": "tyyppi"}
MAX_TYPES = 1000
PAUSE_S = 1                      # tauko hakujen välissä


async def practice_ids(http: "HttpClient", db: "Database", activities: Iterable["Activity"]) -> set[str]:
    """Harjoitus- ja hupikierrosten id:t annetuista syötteen riveistä.

    Jos tyyppiä ei saada, kierros ei ole mukana: verkkovirhe ei saa pudottaa oikeaa kisaa.
    """
    rounds: dict[str, "Activity"] = {}
    for a in activities:
        if a.competition_id not in rounds or a.played:
            rounds[a.competition_id] = a
    if not rounds:
        return set()
    types: dict[str, str] = json.loads(await db.get_setting(TYPES_KEY) or "{}")
    known = len(types)
    rules = await news_rules.load(db)
    out: set[str] = set()
    fetched = 0
    for cid, a in rounds.items():
        row = await db.get_competition(cid)
        if rules.blocked(a.event_name, kind=row.kind if row else None):
            out.add(cid)
            continue
        if row is not None and row.tier:
            continue                         # listan tyyppi ("Weekly", "C - PDGA"): ei harjoituskierros
        kind = types.get(cid)
        if kind is None:
            if fetched:
                await asyncio.sleep(PAUSE_S)
            fetched += 1
            try:
                kind = parse_type(await http.get_text(API_URL.format(id=cid)))
            except (FetchError, ValueError) as exc:
                log.warning("Kierroksen %s tyyppiä ei saatu: %s", cid, exc)
                continue
            if a.played and kind:            # ennen kisaa järjestäjä voi vielä vaihtaa tyypin
                types[cid] = kind
        if rules.blocked(a.event_name, kind):
            out.add(cid)
    if len(types) != known:
        await db.set_setting(TYPES_KEY, json.dumps(dict(list(types.items())[-MAX_TYPES:])))
    if out:
        log.info("Harjoituskierroksia ohitettu: %d", len(out))
    return out


async def drop_practice(http: "HttpClient", db: "Database", activities: list["Activity"],
                        check: Iterable["Activity"]) -> list["Activity"]:
    """Syöte ilman harjoituskierroksia. Tyyppi tarkistetaan vain riveistä `check` (julkaisuun tulevat päivät)."""
    practice = await practice_ids(http, db, check)
    return [a for a in activities if a.competition_id not in practice]
