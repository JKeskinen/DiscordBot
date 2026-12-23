"""Koko Suomen PDGA-kisat fribakalenteri.fi-sivulle (pdga_map.py, metrix_courses.py, cogs/site.py)."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from lakeusbot import pdga_map
from lakeusbot.config import Config
from lakeusbot.jobs import Jobs
from lakeusbot.models import Competition, Kind
from lakeusbot.services import metrix_lists, site_sync
from lakeusbot.services.http import FetchError
from lakeusbot.services.metrix_courses import parse_courses
from lakeusbot.services.metrix_lists import LAST_PDGA_FETCH_KEY

from .test_site import NOW, TZ, cog, comp, sheets  # noqa: F401

# Metrixin ratalistan rivejä 23.12.2026: X = leveysaste, Y = pituusaste
COURSES = json.dumps({"courses": [
    {"ParentID": None, "Fullname": "Ahonkylä Disc Golf", "City": "Ilmajoki", "X": "62.7601", "Y": "22.7031"},
    {"ParentID": "1", "Fullname": "Ahonkylä Disc Golf &rarr; NEW 2026", "City": "Ilmajoki", "X": "62.7601", "Y": "22.7031"},
    {"ParentID": "2605", "Fullname": "Talin frisbeegolfpuisto &rarr; 18-Par 58", "City": "HELSINKI", "X": "60.2132", "Y": "24.8468"},
    {"ParentID": None, "Fullname": "Västerby", "City": "Raseborg", "X": "59.99", "Y": "23.47"},
    {"ParentID": None, "Fullname": "Backeberg", "City": "FI", "X": "60.21", "Y": "19.98"},
    {"ParentID": None, "Fullname": "Slottet", "City": "Mariehamn", "X": "60.10", "Y": "19.94"},
    {"ParentID": None, "Fullname": "Tyhjä", "City": "Oulu", "X": None, "Y": ""},
    {"ParentID": None, "Fullname": "Väärin päin", "City": "Oulu", "X": "25.4", "Y": "65.0"},
], "Errors": []})
PLACES = pdga_map.Places(parse_courses(COURSES))


def pdga(cid, name="Kisa", course="", city="", start=NOW + timedelta(days=9), **kw):
    return comp(cid, name, Kind.PDGA, kw.pop("tier", "C - PDGA"), course, "", start, city=city, **kw)


def rows(*comps, **kw):
    return pdga_map.rows(list(comps), PLACES, date(2026, 1, 1), **kw)


def test_courses_outside_finland_and_without_coordinates_are_skipped():
    assert len(parse_courses(COURSES)) == 6
    for bad in ("[]", '{"courses": []}', "<html>"):
        with pytest.raises(ValueError):
            parse_courses(bad)


@pytest.mark.parametrize("kw, town, region", [
    ({"course": "Ahonkylä Disc Golf → NEW 2026"}, "Ilmajoki", "Etelä-Pohjanmaa"),
    ({"course": "Ahonkylä Disc Golf → uusi layout"}, "Ilmajoki", "Etelä-Pohjanmaa"),     # tuntematon layout: päärata
    ({"course": "Talin frisbeegolfpuisto → 18-Par 58"}, "Helsinki", "Uusimaa"),
    ({"course": "Tuntematon", "city": "Raseborg"}, "Raasepori", "Uusimaa"),
    ({"course": "Uusi rata, Ilmajoki"}, "Ilmajoki", "Etelä-Pohjanmaa"),
    ({"name": "Masters Tour Raseborg by Kauppa"}, "Raasepori", "Uusimaa"),
    ({"name": "Meikun tiistai V", "city": "FI"}, "Helsinki", "Uusimaa"),
    ({"course": "Backeberg"}, "Maarianhamina", "Ahvenanmaa"),                              # kaupunki "FI": lähin paikkakunta
    ({"name": "Sibeliuksenpuisto 10"}, "", ""),
])
def test_place(kw, town, region):
    row, = rows(pdga("1", **kw))
    assert (row["paikkakunta"], row["maakunta"]) == (town, region)
    assert bool(row["lat"]) == bool(town)


@pytest.mark.parametrize("lon, lat, region", [
    (22.84, 62.79, "Etelä-Pohjanmaa"), (21.62, 63.10, "Pohjanmaa"), (23.13, 63.84, "Keski-Pohjanmaa"), (25.47, 65.01, "Pohjois-Pohjanmaa"),
    (25.75, 62.24, "Keski-Suomi"), (23.76, 61.50, "Pirkanmaa"), (28.19, 61.06, "Etelä-Karjala"), (27.73, 64.22, "Kainuu"),
    (27.03, 68.42, "Lappi"), (19.94, 60.10, "Ahvenanmaa"), (22.96, 59.82, "Uusimaa"), (24.95, 60.05, "Uusimaa"),    # viimeinen on merellä
])
def test_region_from_coordinates(lon, lat, region):
    assert pdga_map.region_at(lon, lat) == region


def test_rows_leave_out_other_kinds_series_rounds_cancelled_and_deleted():
    start = datetime(2027, 5, 1, 9, 30, tzinfo=TZ)
    got = rows(
        pdga("1", "Liiga", start=start, end=start + timedelta(days=90)),
        pdga("2", "Liiga → 3. osakilpailu", start=start, tier="L - PDGA"),
        pdga("3", "Avoimet", start=start),
        pdga("4", "Avoimet → Kierros 1", start=start),
        pdga("5", "Avoimet → Kierros 2", "Ahonkylä Disc Golf", start=start + timedelta(days=1)),
        pdga("6", "PERUTTU Kesäkisa", start=start), pdga("7", "Poistettu", start=start),
        pdga("8", "Osakilpailu", city="Luleå", start=start),
        pdga("9", "Vanha", start=datetime(2025, 12, 30, 0, 0, tzinfo=TZ)),
        comp("10", "Viikkarit", start=start), gone={"7"})
    assert [(r["metrix_id"], r["nimi"], r["taso"]) for r in got] == [
        ("2", "Liiga: 3. osakilpailu", "PDGA-liiga"), ("3", "Avoimet", "C-tier")]
    # Loppupäivä ja paikka kierroksilta, kun pääkisalla niitä ei ole
    assert (got[1]["pvm"], got[1]["loppu_pvm"], got[1]["kello"], got[1]["paikkakunta"]) == ("2027-05-01", "2027-05-02", "09:30", "Ilmajoki")
    assert set(got[0]) == set(site_sync.COLUMNS[site_sync.PDGA])


def test_registration_times():
    opens = datetime(2027, 1, 7, 18, 0, tzinfo=TZ)
    a, b, c = rows(pdga("1", registration_status="Registration open until 4/1/27 23:00", reg_closes_at=opens),
                   pdga("2", registration_status="Registration open"), pdga("3", reg_opens_at=opens))
    keys = ("ilmo_auki", "ilmo_alkaa", "ilmo_paattyy")
    assert [a[k] for k in keys] == ["TRUE", "", "2027-04-01 23:00"]
    assert [b[k] for k in keys] == ["TRUE", "", ""]
    assert [c[k] for k in keys] == ["", "2027-01-07 18:00", ""]


# ------------------------------------------------------------------ #
# Vienti taulukkoon
# ------------------------------------------------------------------ #
class Http:
    def __init__(self):
        self.calls, self.fail = 0, False

    async def get_text(self, url, **kw):
        self.calls += 1
        if self.fail:
            raise FetchError("ei vastaa")
        return COURSES


async def save(db, now, *ids):
    await db.upsert_competitions([Competition(
        id=i, name=f"Kisa {i}", url=f"https://discgolfmetrix.com/{i}", kind=Kind.PDGA, tier="C - PDGA",
        start_at=NOW + timedelta(days=20), course="Ahonkylä Disc Golf") for i in ids], now)
    await db.set_setting(LAST_PDGA_FETCH_KEY, now.isoformat())


async def test_export_creates_tab_and_fetches_courses_once_a_month(cog, sheets):  # noqa: F811
    http = cog.bot.http_client = Http()
    del sheets.tabs[site_sync.PDGA]
    assert "ei muutettu" in (await cog.sync("pdga"))["pdga"] and http.calls == 0         # tyhjä tietokanta
    await save(cog.db, NOW, "1", "2")
    http.fail = True
    assert "ratalistaa ei saatu" in (await cog.sync("pdga"))["pdga"] and site_sync.PDGA not in sheets.tabs
    http.fail = False
    await cog.sync("pdga")
    assert http.calls == 1                                                               # uusi yritys vasta seuraavana päivänä
    cog.bot.now = lambda: NOW + timedelta(days=1)
    assert (await cog.sync("pdga"))["pdga"] == "2 kisaa viety."
    assert [(r["metrix_id"], r["paikkakunta"], r["lat"]) for r in sheets.dicts(site_sync.PDGA)] == [
        ("1", "Ilmajoki", 62.7601), ("2", "Ilmajoki", 62.7601)]
    assert (await cog.sync("pdga"))["pdga"] == "2 kisaa, ei muutoksia." and http.calls == 2
    cog.bot.now = lambda: NOW + timedelta(days=32)                                       # vanha lista kelpaa, jos haku ei onnistu
    await cog.db.upsert_competitions([Competition(id="3", name="Kisa 3", url="", kind=Kind.PDGA, start_at=NOW + timedelta(days=60))], NOW)
    http.fail = True
    assert "viety" in (await cog.sync("pdga"))["pdga"] and http.calls == 3


async def test_competition_deleted_from_metrix_leaves_after_three_days(cog, sheets):  # noqa: F811
    cog.bot.http_client = Http()
    await save(cog.db, NOW, "1", "2")
    for days, ids in ((2, ["1", "2"]), (4, ["1"])):
        await save(cog.db, NOW + timedelta(days=days), "1")
        await cog.sync("pdga")
        assert [r["metrix_id"] for r in sheets.dicts(site_sync.PDGA)] == ids


async def test_failed_pdga_list_does_not_remove_competitions(cog, sheets):  # noqa: F811
    cog.bot.http_client = Http()
    await save(cog.db, NOW, "1", "2")
    await cog.db.upsert_competitions([Competition(                                       # vain toinen lähde vastasi
        id="1", name="Kisa 1", url="", kind=Kind.PDGA, start_at=NOW + timedelta(days=20))], NOW + timedelta(days=6))
    await cog.sync("pdga")
    assert len(sheets.dicts(site_sync.PDGA)) == 2


async def test_missing_header_row_is_written_again(cog, sheets):  # noqa: F811
    cog.bot.http_client = Http()
    await save(cog.db, NOW, "1", "2")
    await cog.sync("pdga")
    before = sheets.dicts(site_sync.PDGA)
    del sheets.tabs[site_sync.PDGA][0]
    await cog.sync("pdga")
    assert sheets.dicts(site_sync.PDGA) == before and len(before) == 2


@pytest.mark.parametrize("failing, saved", [("sfl", False), ("suomi", True)])
async def test_pdga_fetch_time_only_when_pdga_list_was_received(db, monkeypatch, failing, saved):
    async def fetch_source(http, source, *args):
        if source.key == failing:
            raise FetchError("ei vastaa")
        return [Competition(id=source.key, name="Kisa", url="", kind=Kind.PDGA, start_at=NOW + timedelta(days=5))]
    monkeypatch.setattr(metrix_lists, "fetch_source", fetch_source)
    bot = SimpleNamespace(config=Config.load(require_token=False), db=db, http_client=None, now=lambda: NOW)
    jobs = Jobs(bot)
    monkeypatch.setattr(jobs, "update_end_dates", lambda *a: asyncio.sleep(0))
    await jobs.update_competitions(pause=0)
    assert bool(await db.get_setting(LAST_PDGA_FETCH_KEY)) is saved
