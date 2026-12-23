"""Väylätilastot Metrixin ratasivulta nettisivulle (services/metrix_course.py). Näytteet: Ahonkylä NEW 2026, 23.12.2026."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from lakeusbot import site_data
from lakeusbot.services import site_sync
from lakeusbot.services.http import FetchError
from lakeusbot.services.metrix_course import CourseStatsError, HoleStats, parse_course_stats
from tests.test_site import cog, sheets  # noqa: F401 - fixturet

SAMPLES = Path(__file__).parent / "samples"
COURSE = (SAMPLES / "course_stats.html").read_text(encoding="utf-8")
RATING = (SAMPLES / "course_rating.html").read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self):
        self.urls, self.course = [], COURSE

    async def get_text(self, url):
        self.urls.append(url)
        if self.course is None:
            raise FetchError("ei yhteyttä")
        return RATING if "course_rating" in url else self.course


def test_parse():
    s = parse_course_stats(COURSE, RATING)
    assert (s.par, s.average, s.par_rating, s.throw_value, s.rounds, len(s.holes)) == (61, 67.6, 980, 11.52, 875, 18)
    assert s.holes[0] == HoleStats(1, 2.8, 18, 269, 497, 94, 15)            # helpoin
    assert s.holes[6] == HoleStats(7, 5.0, 1, 24, 294, 321, 236)            # vaikein
    assert (s.holes[13].birdie, s.holes[16].birdie) == (179, 208)           # 175 + 4 eaglea, 206 + 2 holaria
    assert {h.rounds for h in s.holes} == {875}


def _row(label: str) -> str:
    return next(r for r in re.findall(r"<tr.*?</tr>", COURSE, re.S) if re.search(rf">\s*{label}\b", r))


@pytest.mark.parametrize("course, rating", [
    (COURSE.replace(_row("Bogey"), ""), RATING),                             # rivi puuttuu
    (COURSE[:COURSE.index(_row("Bogey"))], RATING),                          # sivu katkesi kesken
    (COURSE.replace(_row("Bogey"), _row("Bogey").replace("Bogey", "Players").replace(">1<", "><") + _row("Bogey")), RATING),
    (COURSE.replace("67.6", "nan"), RATING),
    (COURSE.replace(">269<", ">26<"), RATING),                               # rivin summa ei täsmää
    ("<html></html>", RATING),
    (COURSE, "<html></html>"),
    (COURSE, RATING.replace("11.52", "21.52")),                              # ei täsmää rating-taulukkoon
    (COURSE.replace(">980<", "><"), RATING),
])
def test_changed_page_is_an_error(course, rating):
    with pytest.raises(CourseStatsError):
        parse_course_stats(course, rating)


async def test_stats_go_to_status_tab_once_a_day(cog, sheets):  # noqa: F811
    http = cog.bot.http_client = FakeHttp()
    assert await cog.sync("vaylat") == {"vaylat": "875 kisakierrosta viety."}
    row = next(r for r in sheets.tabs[site_sync.STATUS] if r[0] == "vaylatilastot")
    assert json.loads(row[1]) == json.loads(
        site_data.hole_stats_values(parse_course_stats(COURSE, RATING), date(2026, 12, 23))["vaylatilastot"])
    assert row[3] == "bot" and len(http.urls) == 2 and all("46755" in u for u in http.urls)
    assert await cog.sync("vaylat") == {"vaylat": "jo viety."}
    assert len(http.urls) == 2
    await cog.sync("vaylat", force=True)
    assert sum(r[0] == "vaylatilastot" for r in sheets.tabs[site_sync.STATUS]) == 1


@pytest.mark.parametrize("course", [None, "<html></html>"])
async def test_failed_fetch_keeps_old_stats(cog, sheets, course):  # noqa: F811
    http = cog.bot.http_client = FakeHttp()
    await cog.sync("vaylat")
    before = [list(r) for r in sheets.tabs[site_sync.STATUS]]
    http.course = course
    assert "taulukkoa ei muutettu" in (await cog.sync("vaylat", force=True))["vaylat"]
    assert sheets.tabs[site_sync.STATUS] == before
