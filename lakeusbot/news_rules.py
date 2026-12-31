"""Mistä kisoista botti julkaisee: taulukon LakeusSiteData välilehti Uutisoitavat (docs/SIVUSTO.md).

Rivillä on nimen osa ja arvo:
    kyllä    kisasta julkaistaan (voittaa arvon ei)
    ei       kisasta ei julkaista eikä kirjata pisteitä

Metrixin harjoituskierrokset (Training) jäävät aina pois, ja PDGA-kisat julkaistaan aina.
Kisa, joka ei osu mihinkään riviin, julkaistaan.

Muualla kuin kotiradalla pelatut kisat (ei PDGA): tulokset julkaistaan vain, kun seuran jäsen on podiumilla, ja
kisasta ja ilmoittautumisesta kerrotaan vain, kun jäsen on ilmoittautunut. Jäsenten kisat tulevat seuran
aktiivisuussyötteestä (cogs/competition_day.py), ja ne ovat tallessa tietokannassa.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

from .complist import course_matches
from .models import Kind
from .records import METRIX_TYPE_PDGA, is_practice, is_round, round_base

if TYPE_CHECKING:
    from .db import CompRow, Database
    from .models import CompetitionResults
    from .services.metrix_activity import Activity

SETTING_KEY = "news.names"       # [[nimi, arvo], …] taulukosta
MEMBERS_KEY = "news.member_events"   # jäsenten kisat syötteestä: numerot ja nimet
YES, NO = "kyllä", "ei"
VALUES = {"kyllä": YES, "kylla": YES, "true": YES, "ei": NO, "false": NO}
DEFAULT = [
    ("viikkari", YES), ("viikkokisa", YES),
    ("hupi", NO), ("neppailu", NO), ("treeni", NO), ("treenail", NO), ("harjoitus", NO), ("harjoittelu", NO),
    ("heittely", NO), ("höntsä", NO), ("höntsy", NO),
]


@dataclass(frozen=True)
class NewsRules:
    names: tuple[tuple[str, str], ...]

    def _match(self, value: str, text: str) -> bool:
        low = text.lower()
        return any(v == value and n.lower() in low for n, v in self.names)

    def blocked(self, name: str, metrix_type: str = "", kind: Kind | None = None) -> bool:
        """Jätetäänkö kisa kokonaan pois julkaisuista ja pisteistä?"""
        if is_practice(metrix_type, name):
            return True
        if kind is Kind.PDGA or metrix_type in METRIX_TYPE_PDGA:
            return False
        return self._match(NO, name) and not self._match(YES, name)

    def row_blocked(self, row: "CompRow") -> bool:
        return self.blocked(row.name, kind=row.kind)


def is_away(name: str, course: str, kind: Kind | None, home_course: str) -> bool:
    """Muualla kuin kotiradalla pelattu kisa, joka ei ole PDGA-kisa."""
    return kind is not Kind.PDGA and not course_matches(f"{name} {course}", home_course)


async def save_member_events(db: "Database", activities: Iterable["Activity"]) -> None:
    """Merkitsee tietokantaan kisat, joissa on seuran jäsen."""
    events: set[str] = set()
    for a in activities:
        events.add(a.competition_id)
        if not a.played:                 # pääkisa löytyy nimellä; vanhan kisan nimi ei saa osua uuteen samannimiseen
            name = a.event_name.strip()
            events |= {name, round_base(name) if is_round(name) else name}
    await db.set_setting(MEMBERS_KEY, json.dumps(sorted(events), ensure_ascii=False))


async def announceable(db: "Database", rows: Iterable["CompRow"], home_course: str) -> list["CompRow"]:
    """Kisat, joista ilmoitetaan: ei hupikisoja, ja muualta vain kisat, joissa on seuran jäsen."""
    rules = await load(db)
    events = set(json.loads(await db.get_setting(MEMBERS_KEY) or "[]"))
    return [r for r in rows if not rules.row_blocked(r)
            and (not is_away(r.name, r.course, r.kind, home_course) or r.id in events or r.name in events)]


def clean(rows: Iterable[tuple]) -> list[tuple[str, str]]:
    """Taulukon rivit säännöiksi. Tyhjä nimi tai tuntematon arvo ohitetaan."""
    return [(name, value) for n, v in rows
            if (name := " ".join(str(n).split())) and (value := VALUES.get(str(v).strip().lower()))]


async def load(db: "Database") -> NewsRules:
    """Taulukosta viimeksi luetut säännöt, tai oletukset, kun taulukkoa ei ole vielä luettu."""
    try:
        saved = clean(json.loads(await db.get_setting(SETTING_KEY) or "[]"))
    except (ValueError, TypeError):
        saved = []
    return NewsRules(tuple(saved or DEFAULT))


def on_podium(results: "CompetitionResults", members: Iterable[str]) -> bool:
    members = set(members)
    return any(r.metrix_id in members and r.place and r.place <= 3 for r in results.rows)
