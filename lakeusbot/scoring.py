"""Seuran pistekisa: säännöt ja pistetaulukko.

Pisteet lasketaan seuran jäsenten tallennetuista tuloksista (`club_results`-taulu).
Säännöt ovat tässä yhdessä paikassa, joten niitä on helppo muuttaa:

    osallistuminen        1 piste / kisa
    palkintosija          voitto +5, 2. sija +3, 3. sija +2
    PDGA-kisa             kaikki pisteet × 2

Esimerkki: PDGA-kisan voitto = (1 + 5) × 2 = 12 pistettä,
viikkarin 3. sija = 1 + 2 = 3 pistettä.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .models import Kind

PARTICIPATION_POINTS = 1
PODIUM_BONUS = {1: 5, 2: 3, 3: 2}
KIND_MULTIPLIER = {Kind.PDGA: 2}


def points_for(place: int | None, kind: Kind) -> int:
    """Yhden kisasuorituksen pisteet."""
    base = PARTICIPATION_POINTS + PODIUM_BONUS.get(place or 0, 0)
    return base * KIND_MULTIPLIER.get(kind, 1)


@dataclass
class ClubResult:
    """Seuran jäsenen yksi tulos (yksi kisa, yksi luokka)."""

    metrix_id: str
    name: str
    competition_id: str
    competition_name: str
    kind: Kind
    class_name: str
    place: int | None
    to_par: str
    played_at: int | None          # Unix-aikaleima

    @property
    def points(self) -> int:
        return points_for(self.place, self.kind)

    @property
    def is_podium(self) -> bool:
        return self.place is not None and self.place <= 3


@dataclass
class Standing:
    """Yhden pelaajan rivi pistetaulukossa."""

    metrix_id: str
    name: str
    points: int = 0
    played: int = 0
    wins: int = 0
    podiums: int = 0
    results: list[ClubResult] = field(default_factory=list)


def standings(results: list[ClubResult]) -> list[Standing]:
    """Pistetaulukko: eniten pisteitä ensin, tasapisteissä voitot ja sitten nimi."""
    table: dict[str, Standing] = {}
    for r in results:
        s = table.setdefault(r.metrix_id, Standing(r.metrix_id, r.name))
        s.points += r.points
        s.played += 1
        s.wins += r.place == 1
        s.podiums += r.is_podium
        s.results.append(r)
    return sorted(table.values(), key=lambda s: (-s.points, -s.wins, s.name))


# ------------------------------------------------------------------ #
# Jaksot: /seura pisteet ja /tarina onnistumiset
# ------------------------------------------------------------------ #
PERIODS = {"viikko": "Tämä viikko", "kuukausi": "Tämä kuukausi", "kausi": "Koko kausi"}
MONTHS = ["tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu",
          "heinäkuu", "elokuu", "syyskuu", "lokakuu", "marraskuu", "joulukuu"]


def period_start(period: str, now: datetime) -> tuple[datetime, str]:
    """Jakson alku ja otsikko. period = viikko | kuukausi | kausi (kalenterivuosi)."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "viikko":
        return midnight - timedelta(days=now.weekday()), f"viikko {now.isocalendar().week}"
    if period == "kuukausi":
        return midnight.replace(day=1), f"{MONTHS[now.month - 1]} {now.year}"
    return midnight.replace(month=1, day=1), f"kausi {now.year}"
