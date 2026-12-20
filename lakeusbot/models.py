"""Tietorakenteet, joita botin eri osat välittävät toisilleen.

Nämä ovat tavallisia dataclasseja ilman logiikkaa. Tietokanta (`db.py`)
tallentaa ne ja palvelut (`services/`) täyttävät ne verkosta haetuilla tiedoilla.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class Kind(str, Enum):
    """Kisan tyyppi. Arvo tallennetaan tietokantaan tekstinä."""

    PDGA = "PDGA"
    VIIKKOKISA = "VIIKKOKISA"
    PARIKISA = "PARIKISA"
    MUU = "MUU"

    @property
    def label(self) -> str:
        return {
            Kind.PDGA: "PDGA-kisa",
            Kind.VIIKKOKISA: "Viikkokisa",
            Kind.PARIKISA: "Parikisa",
            Kind.MUU: "Muu kisa",
        }[self]

    @property
    def plural(self) -> str:
        return {
            Kind.PDGA: "PDGA-kisat",
            Kind.VIIKKOKISA: "Viikkokisat",
            Kind.PARIKISA: "Parikisat",
            Kind.MUU: "Muut kisat",
        }[self]


@dataclass
class Competition:
    """Yksi kisa Metrixin kisalistalta (listasivulla näkyvät tiedot)."""

    id: str
    name: str
    url: str
    tier: str = ""                 # Metrixin tyyppiteksti, esim. "C - PDGA" tai "Weekly"
    kind: Kind = Kind.MUU
    series: str = ""               # sarjan nimi, jos kisa on osa sarjaa ("Sarja → osakilpailu")
    start_at: datetime | None = None
    end_at: datetime | None = None
    date_raw: str = ""             # päivämäärä sellaisenaan, jos jäsennys ei onnistunut
    course: str = ""               # rata ja layout
    region: str = ""               # maakunta, esim. "Etelä-Pohjanmaa"
    city: str = ""
    players: int | None = None     # ilmoittautuneiden määrä listasivulla
    registration_status: str = ""  # esim. "Registration open"
    sources: set[str] = field(default_factory=set)


@dataclass
class CompetitionDetails:
    """Kisasivulta (ilmoittautumisnäkymä) haettavat lisätiedot."""

    registration_opens_at: datetime | None = None
    registration_closes_at: datetime | None = None
    max_players: int | None = None
    registered: int | None = None
    # Luokka -> ilmoittautuneiden määrä, esim. {"MA3": 12}
    class_counts: dict[str, int] = field(default_factory=dict)
    tjing_url: str = ""

    @property
    def remaining(self) -> int | None:
        if self.max_players is None or self.registered is None:
            return None
        return max(self.max_players - self.registered, 0)


@dataclass
class ResultRow:
    """Yksi pelaaja kisan tuloksissa."""

    place: int | None
    name: str
    class_name: str
    total: str = ""                # heittojen summa
    to_par: str = ""               # tulos suhteessa pariin, esim. "-3"
    metrix_id: str = ""            # Metrixin pelaaja-ID, jos tiedossa
    holes: int = 0                 # pelattujen väylien määrä (täysi kierros = CompetitionResults.holes)
    aces: list[int] = field(default_factory=list)   # väylät, joilla holari (hole in one)


@dataclass
class HandicapRow:
    """Tasoituskisan (HC) tulosrivi."""

    place: int | None
    name: str
    metrix_rating: str = ""
    score_rating: str = ""
    change: str = ""


@dataclass
class CompetitionResults:
    competition_id: str
    name: str
    rows: list[ResultRow] = field(default_factory=list)
    handicap: list[HandicapRow] = field(default_factory=list)
    date: str = ""                 # pelipäivä Metrixin rajapinnasta, esim. "2026-09-20"
    time: str = ""                 # alkamisaika, esim. "14:00:00"
    course: str = ""               # rata ja layout, esim. "Ahonkylä Disc Golf → NEW 2026"
    course_id: str = ""            # layoutin Metrix-numero, esim. "46755" (rataennätykset lasketaan layoutittain)
    holes: int = 0                 # väylien määrä
    par: int | None = None         # radan par (väylien parien summa)
    metrix_type: str = ""          # Metrixin kisatyyppi numerona (esim. 6 = parikisa, 10–13 = PDGA)
    rounds: int = 1                # >1: yhteistulos laskettu kierroksista (metrix_results.combine_rounds)

    def podium_by_class(self, top: int = 3) -> dict[str, list[ResultRow]]:
        """Palauttaa jokaisen luokan kolme parasta (tasapisteet mukaan lukien)."""
        out: dict[str, list[ResultRow]] = {}
        for row in self.rows:
            if row.place is not None and row.place <= top:
                out.setdefault(row.class_name or "Kaikki", []).append(row)
        for rows in out.values():
            rows.sort(key=lambda r: (r.place or 999, r.name))
        return out
