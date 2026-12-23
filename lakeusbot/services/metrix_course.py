"""Radan väylätilastot ja yhden heiton arvo Metrixistä (nettisivun caddiebook).

Kaksi julkista sivua, joissa `id` on layoutin numero (46755 = Ahonkylä NEW 2026):
    https://discgolfmetrix.com/course/<id>              väylätilastot (kisat ilman parikisoja) ja tulos → rating -taulukko
    https://discgolfmetrix.com/?u=course_rating&ID=<id>  rating-analyysi, jossa on yhden heiton arvo ("1 point rating value")

Sivun kieli voi vaihdella, joten taulukot luetaan rakenteen ja lukujen perusteella, ei tekstien:
    otsikko 1…18 | Par | keskitulos | vaikeus (1 = helpoin) | hole in one | Eagle -2 | Birdie -1 | Par 0 | Bogey 1 | … | Other >3
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from .http import HttpClient

COURSE_URL = "https://discgolfmetrix.com/course/{id}"
RATING_URL = "https://discgolfmetrix.com/?u=course_rating&ID={id}"


class CourseStatsError(Exception):
    """Metrixin sivulla ei ole tilastoja tai sivun rakenne on muuttunut."""


@dataclass(frozen=True)
class HoleStats:
    hole: int
    average: float
    difficulty: int         # 1 = vaikein (Metrixissä 1 = helpoin)
    birdie: int             # birdie tai parempi, myös holarit
    par: int
    bogey: int
    double: int             # tuplabogi tai enemmän

    @property
    def rounds(self) -> int:
        return self.birdie + self.par + self.bogey + self.double


@dataclass(frozen=True)
class CourseStats:
    par: int
    average: float          # kierroksen keskitulos
    par_rating: int         # par-kierroksen rating
    throw_value: float      # yhden heiton arvo ratingpisteinä
    holes: tuple[HoleStats, ...]

    @property
    def rounds(self) -> int:
        return max(h.rounds for h in self.holes)


def _rows(table) -> list[list[str]]:
    return [[cell.get_text(" ", strip=True) for cell in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]


def _diff(label: str) -> int | None:
    """Tulosrivin ero pariin nimen lopusta: "Birdie -1" -> -1, "Other >3" -> 4. Holaririvillä sitä ei ole (None)."""
    m = re.search(r"(>\s*)?(-?\d+)$", label)
    return int(m[2]) + bool(m[1]) if m else None


def _parse_holes(rows: list[list[str]]) -> tuple[int, float, tuple[HoleStats, ...]]:
    count = sum(cell.isdigit() for cell in rows[0])
    pars, averages, ranks = ([*map(float, row[1:count + 2])] for row in rows[1:4])
    if sorted(ranks[:count]) != [*range(1, count + 1)] or sum(pars[:count]) != pars[count]:
        raise CourseStatsError("väylätilastojen rivit eivät ole odotetussa järjestyksessä")
    if not abs(sum(averages[:count]) - averages[count]) <= 0.05 * (count + 1):      # hylkää myös arvon nan
        raise CourseStatsError("väylien keskitulokset eivät täsmää kierroksen keskitulokseen")
    # Vain ensimmäinen tulosrivi (hole in one) saa olla ilman erotusta. Vajaata taulukkoa ei hyväksytä.
    diffs = [_diff(row[0]) for row in rows[4:]]
    if not {-1, 0, 1, 2, 3, 4} <= set(diffs) or None in diffs[1:] or len(set(diffs)) != len(diffs):
        raise CourseStatsError("väylätilastojen tulosrivit eivät ole odotetut")
    sums = [dict.fromkeys(("birdie", "par", "bogey", "double"), 0) for _ in range(count)]
    for diff, row in zip(diffs, rows[4:]):
        group = "birdie" if diff is None or diff < 0 else {0: "par", 1: "bogey"}.get(diff, "double")
        counts = [int(cell or 0) for cell in row[1:count + 2]]
        if sum(counts[:count]) != counts[count]:
            raise CourseStatsError(f"rivin {row[0]} summa ei täsmää")
        for i in range(count):
            sums[i][group] += counts[i]
    holes = tuple(HoleStats(i + 1, averages[i], count + 1 - int(ranks[i]), **sums[i]) for i in range(count))
    if not all(h.rounds for h in holes):
        raise CourseStatsError("väylällä ei ole yhtään tulosta")
    return int(pars[count]), averages[count], holes


def parse_course_stats(course_html: str, rating_html: str) -> CourseStats:
    """Molemmat sivut -> CourseStats. Heittää CourseStatsErrorin, jos jokin luku puuttuu tai ei täsmää."""
    try:
        tables = [_rows(t) for t in BeautifulSoup(course_html, "html.parser").find_all("table")]
        # Väylätilastot: otsikossa väylät peräkkäin 1:stä alkaen, ensimmäinen solu tyhjä ja neljä tai useampi riviä.
        # Parhaiden tulosten taulukossa on samat otsikot, mutta niitä ennen on useita tyhjiä soluja.
        stats = next((t for t in tables if len(t) > 4 and t[0][:3] == ["", "1", "2"]), None)
        if stats is None:
            raise CourseStatsError("väylätilastoja ei löytynyt")
        par, average, holes = _parse_holes(stats)
        ratings = next((r for t in tables if (r := _rating_table(t))), {})
        values = [el.get_text(strip=True) for el in BeautifulSoup(rating_html, "html.parser").select(".input-placeholder")]
        throws = [float(v) for v in values if re.fullmatch(r"\d+\.\d+", v)]
    except (IndexError, ValueError) as exc:
        raise CourseStatsError(f"sivun rakenne on muuttunut ({exc})") from exc
    if par not in ratings or par - 5 not in ratings or len(throws) != 1:
        raise CourseStatsError("ratingtietoja ei löytynyt")
    # Taulukon ratingit ovat kokonaislukuja, joten viiden heiton ero voi poiketa pyöristyksen verran.
    if abs(ratings[par - 5] - ratings[par] - 5 * throws[0]) > 1.5:
        raise CourseStatsError("heiton arvo ei täsmää rating-taulukkoon")
    return CourseStats(par, average, ratings[par], throws[0], holes)


def _rating_table(rows: list[list[str]]) -> dict[int, int]:
    """Tulos -> rating. Taulukossa on vierekkäin useita sarakepareja: tulos, rating, tulos, rating…"""
    cells = [row for row in rows[1:] if row]
    if not cells or len(cells[0]) % 2 or not all(c.isdigit() or not c for row in cells for c in row):
        return {}
    return {int(a): int(b) for row in cells for a, b in zip(row[::2], row[1::2]) if a and b}


async def fetch_course_stats(http: HttpClient, layout: str) -> CourseStats:
    return parse_course_stats(await http.get_text(COURSE_URL.format(id=layout)),
                              await http.get_text(RATING_URL.format(id=layout)))
