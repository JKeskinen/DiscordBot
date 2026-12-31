"""Kisojen päivät kalentereihin ja nettisivulle: loppupäivät, sarjat, lohkot ja hakujakso."""
import json
from datetime import timedelta

import pytest

from lakeusbot import jobs as jobs_module
from lakeusbot.calendar_sync import event_body, load_groups
from lakeusbot.complist import drop_event_rounds, is_series
from lakeusbot.models import Kind
from lakeusbot.services.http import FetchError
from lakeusbot.services.metrix_lists import build_sources
from lakeusbot.services.metrix_results import parse_end_date

from .test_announcements import make_jobs
from .test_db import comp


def answer(first, last):
    return json.dumps({"Competition": {"TourDateStart": first, "TourDateEnd": last}})


def pdga(id_, name, start, end=None, tier="A - PDGA", region="Varsinais-Suomi"):
    c = comp(id_, name, start, kind=Kind.PDGA, region=region)
    c.tier, c.end_at = tier, end
    return c


def test_parse_end_date():
    assert parse_end_date(answer("2026-07-17", "2026-07-19")).isoformat() == "2026-07-19"
    assert parse_end_date(answer("2026-07-21", "2026-07-21")) is None
    assert parse_end_date(answer(None, None)) is None
    with pytest.raises(ValueError):                  # virheilmoitus ei tarkoita yhden päivän kisaa
        parse_end_date('{"Competition": null, "Errors": ["Competition not found"]}')


def test_home_region_covers_season():
    sources = {s.key: s for s in build_sources("FI", ["Etelä-Pohjanmaa", "Pohjanmaa"], 365, 60, 14, "Etelä-Pohjanmaa")}
    assert sources["alue:Etelä-Pohjanmaa"].days == 365 and sources["alue:Pohjanmaa"].days == 60


async def test_end_dates_from_api(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    start = (now + timedelta(days=30)).replace(hour=8, minute=0)
    listed = [pdga("1", "Pro Tour → #3 Turku", start), pdga("2", "Cup", start, tier="C - PDGA"),
              pdga("3", "Cup → Round 1", start), comp("4", "Turun viikkari", start, region="Varsinais-Suomi"),
              pdga("5", "Listalla loppu", start, start + timedelta(days=1))]
    await db.upsert_competitions(listed, now)
    asked, last = [], start.date() + timedelta(days=2)

    class Http:
        async def get_text(self, url):
            asked.append(url.rpartition("=")[2])
            if asked[-1] == "2":
                raise FetchError("ei vastaa")
            return answer(start.date().isoformat(), last.isoformat())

    async def no_sleep(_):
        pass

    bot.http_client = Http()
    monkeypatch.setattr(jobs_module.asyncio, "sleep", no_sleep)
    assert await jobs.update_end_dates() == 1
    assert asked == ["1", "2"]                       # kalenterin kisa ensin; ei kierroksia, viikkareita eikä tunnettuja
    assert (await db.get_competition("1")).end_at.date() == last

    await db.upsert_competitions(listed, now)        # seuraava listahaku ilman loppupäivää ei poista sitä
    assert (await db.get_competition("1")).end_at.date() == last
    asked.clear()
    await jobs.update_end_dates()
    assert asked == ["2"]                            # epäonnistunut yritetään uudelleen, haettua ei
    listed[0].start_at = start + timedelta(days=7)   # siirretty kisa: vanha loppupäivä ei päde
    await db.upsert_competitions(listed, now)
    assert (await db.get_competition("1")).end_at is None
    bot.clock = now + timedelta(days=15)
    assert {r.id for r in await db.needs_end(now, now + timedelta(days=60), bot.clock - timedelta(days=14))} >= {"1", "2"}


async def test_series_and_pools(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    day = (now + timedelta(days=200)).replace(hour=9, minute=0)
    series = pdga("1", "Pro Tour", day - timedelta(days=50), day + timedelta(days=60))
    stage = pdga("2", "Pro Tour → #3 Turku", day, (day + timedelta(days=2)).replace(hour=0))
    rows = [series, stage, pdga("3", "Pro Tour → #3 Turku → Lohko A", day), pdga("4", "Pro Tour → #3 Turku → Lohko A → Kierros 2", day + timedelta(days=1)),
            pdga("5", "Pro Tour → #4 Helsinki", day + timedelta(days=30)),
            comp("6", "Viikkokisat", day, region="Etelä-Pohjanmaa"), comp("7", "Viikkokisat → 1. Kierros", day),
            comp("8", "Uusimaan kisa", day, region="Uusimaa")]
    rows[5].end_at = day + timedelta(days=90)
    await db.upsert_competitions(rows, now)
    groups, total = await load_groups(db, bot.config, now, now)
    assert total == 8 and is_series(series) and not is_series(stage)
    assert [r.id for r in groups["isot"]] == ["2", "5"] and [r.id for r in groups["viikkarit"]] == ["7"]
    listed = drop_event_rounds(await db.upcoming(now, now + timedelta(days=365)))
    assert {r.id for r in listed} == {"1", "2", "5", "6", "7", "8"}
    body = event_body(groups["isot"][0])             # kaikki kolme päivää, alkamisaika kuvauksessa
    assert body["start"] == {"date": day.date().isoformat()}
    assert body["end"] == {"date": (day.date() + timedelta(days=3)).isoformat()}
    assert body["description"].startswith("Alkaa klo 09.00\n")


@pytest.mark.usefixtures("all_as_home")
async def test_far_weeklies_are_announced_later(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([comp("1", "Lähiviikkari", now + timedelta(days=5)),
                                  comp("2", "Kevätviikkari", now + timedelta(days=120)),
                                  pdga("3", "Kesän kisa", now + timedelta(days=200))], now)
    assert await jobs.announce_new_competitions() == 2
    assert "Kevätviikkari" not in str(bot.sent)
    bot.sent.clear()
    bot.clock = now + timedelta(days=56)             # vielä yli 60 päivän päässä
    assert await jobs.announce_new_competitions() == 0
    bot.clock = now + timedelta(days=60)
    assert await jobs.announce_new_competitions() == 1 and "Kevätviikkari" in str(bot.sent)


async def test_pools_are_not_announced_after_main(db, now, monkeypatch):
    """Lohkot lisätään Metrixiin vasta lähellä kisaa: pääkisa on jo ilmoitettu, joten niistä ei ilmoiteta."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    day = now + timedelta(days=20)
    await db.upsert_competitions([pdga("1", "Tour", now - timedelta(days=5), now + timedelta(days=90)),
                                  pdga("2", "Tour → #3 Turku", day)], now, mark_announced=True)
    await db.upsert_competitions([pdga("3", "Tour → #3 Turku → Lohko A", day), pdga("4", "Tour → #4 Helsinki", day)], now)
    assert await jobs.announce_new_competitions() == 1
    assert "Helsinki" in str(bot.sent) and "Lohko" not in str(bot.sent) and await db.unannounced() == []


async def test_running_event_rounds_stay_out(db, now, monkeypatch):
    """Eilen alkaneen kisan tämän päivän kierros ei tule kalenteriin omana kisanaan."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    main = pdga("1", "SM", now - timedelta(days=2), now + timedelta(days=1))
    await db.upsert_competitions([main, pdga("2", "SM → Lohko A", now + timedelta(hours=1)),
                                  pdga("3", "SM → Lohko A → 3. Kierros", now + timedelta(hours=1)),
                                  pdga("4", "Toinen", now + timedelta(days=3))], now)
    groups, total = await load_groups(db, bot.config, now - timedelta(days=1), now)
    assert [r.id for r in groups["isot"]] == ["4"] and total == 3


@pytest.mark.usefixtures("all_as_home")
async def test_far_rounds_of_same_day_are_announced(db, now, monkeypatch):
    """Ilmoitusraja ei osu saman päivän kierrosten väliin (kisa vain kierroksina)."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    day = now + timedelta(days=61)
    await db.upsert_competitions([comp("1", "Parikisa → Kierros 1", day - timedelta(hours=1)),
                                  comp("2", "Parikisa → Kierros 2", day + timedelta(hours=1))], now)
    assert await jobs.announce_new_competitions() == 1 and await db.unannounced() == []


async def test_end_dates_stop_when_metrix_is_down(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)

    async def no_sleep(_):
        pass

    monkeypatch.setattr(jobs_module.asyncio, "sleep", no_sleep)
    await db.upsert_competitions([pdga(str(i), f"Kisa {i}", now + timedelta(days=i)) for i in range(1, 20)], now)
    calls = []

    class Http:
        async def get_text(self, url):
            calls.append(url)
            raise FetchError("ei vastaa")

    bot.http_client = Http()
    assert await jobs.update_end_dates() == 0 and len(calls) == jobs_module.ENDS_MAX_FAILURES


async def test_own_rounds_at_home_course_stay_out(db, now, monkeypatch):
    """Porukan oma kierros kotiradalla (ei tyyppiä Metrixissä) ei tule kalenteriin eikä nettisivulle."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    rows = [comp("1", "Aamun virkku", now + timedelta(days=5)), comp("2", "Ahonkylän viikkarit #1", now + timedelta(days=6)),
            comp("3", "Aamun virkku → Kierros 1", now + timedelta(days=5))]
    for r in rows:
        r.course, r.tier = bot.config.home_course, ""
    rows[2].tier = "Weekly"
    await db.upsert_competitions(rows, now)
    groups, total = await load_groups(db, bot.config, now, now)
    assert [r.id for r in groups["koti"]] == ["2"] and total == 3
