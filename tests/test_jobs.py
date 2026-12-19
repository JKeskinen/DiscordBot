"""Klo 21:30 tulosajo ja seuran jäsenlistan haku (/paivita results ja /paivita club) ilman verkkoa."""
from datetime import timedelta
from types import SimpleNamespace

from lakeusbot import jobs as jobs_module
from lakeusbot.models import CompetitionResults, ResultRow
from lakeusbot.services.http import FetchError

from .test_announcements import make_jobs
from .test_db import comp


async def no_sleep(_seconds):
    return None


def results(comp_id="1"):
    return CompetitionResults(comp_id, "Muun seuran viikkari", rows=[
        ResultRow(1, "Aa Aa", "Avoin", "55", "-6", "m1", 18),
        ResultRow(2, "Bb Bb", "Avoin", "58", "-3", "m2", 18),
    ], date="2026-12-03", holes=18, par=61)


def prepare(jobs, bot, monkeypatch, fetch):
    bot.http_client = None
    bot.rated = []

    async def rating_history(metrix_id):
        bot.rated.append(metrix_id)
        return []

    bot.metrix = SimpleNamespace(configured=False, fetch_rating_history=rating_history)
    monkeypatch.setattr(jobs_module, "fetch_results_with_rounds", fetch)
    monkeypatch.setattr(jobs_module.asyncio, "sleep", no_sleep)


async def test_results_run_posts_once(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([comp("1", "Muun seuran viikkari", now - timedelta(days=1))], now)
    await db.add_club_member("m1", "Aa Aa", now)
    calls = []

    async def fetch(_client, comp_id):
        calls.append(comp_id)
        return results(comp_id), []

    prepare(jobs, bot, monkeypatch, fetch)
    assert await jobs.update_results() == 1
    keys = [k for k, _ in bot.sent]
    assert "weekly" in keys            # kotimaakunnan viikkarin tulokset
    assert "results" in keys           # seuran pelaajan palkintosija onnitellaan
    assert bot.rated == ["m1"]         # rating haetaan vain pelanneille seuran jäsenille
    # Toinen ajo ei hae eikä julkaise samaa kisaa uudelleen (ei roskapostia).
    bot.sent.clear()
    assert await jobs.update_results() == 0
    assert calls == ["1"] and bot.sent == []


async def test_results_run_failed_fetch_posts_nothing(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([comp("1", "Muun seuran viikkari", now - timedelta(days=1))], now)

    async def fetch(_client, _comp_id):
        raise FetchError("ei yhteyttä")

    prepare(jobs, bot, monkeypatch, fetch)
    assert await jobs.update_results() == 0
    assert bot.sent == []
    assert await jobs.update_results() == 0          # tarkistettu juuri: ei uutta hakua samana päivänä
    later = now + timedelta(days=1)                   # seuraavana päivänä yritetään uudelleen
    assert [r.id for r in await db.needs_results(later, bot.config.watched_regions)] == ["1"]


async def test_club_members_update(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch, METRIX_CLUB_ID="2047", CLUB_EXCLUDE_MEMBERS="252094")
    bot.http_client, bot.metrix = None, None
    seen = {}

    async def fetch(_client, club_id, account=None, exclude=frozenset()):
        seen["exclude"] = exclude
        return [("1", "Aa"), ("2", "Bb")]

    monkeypatch.setattr(jobs_module, "fetch_club_members", fetch)
    assert await jobs.update_club_members() == 2
    assert seen["exclude"] == frozenset({"252094"})              # botin oma tunnus ei ole jäsen
    assert await db.get_setting("club.metrix_members") == "1,2"
    assert await jobs.update_club_members() == 0                 # samat jäsenet: ei uusia

    async def empty(*_args, **_kwargs):
        return []

    monkeypatch.setattr(jobs_module, "fetch_club_members", empty)
    assert await jobs.update_club_members() == 0
    assert await db.get_setting("club.metrix_members") == "1,2"  # epäonnistunut haku ei tyhjennä listaa


async def test_round_of_multi_round_event_does_not_swap_bagtags(db, now, monkeypatch):
    """KINKKUKISA 2026: kierros oli kisalistalla omana kisanaan, ja tagit vaihtuivat 1. kierroksen tuloksella."""
    from lakeusbot import bagtag
    jobs, bot = make_jobs(db, now, monkeypatch)
    names = {"11": "KINKKUKISA 2026 → Kierros 1", "12": "KINKKUKISA 2026 → 2. Kierros"}
    await db.upsert_competitions([comp(i, n, now - timedelta(days=1, hours=int(i) - 11)) for i, n in names.items()], now)
    await db.set_setting(bagtag.MEMBERS_KEY, "m1,m2")

    async def fetch(_client, comp_id):
        res = results(comp_id)
        res.name = names[comp_id]
        return res, []

    prepare(jobs, bot, monkeypatch, fetch)
    assert await jobs.update_results() == 2
    assert await db.bagtags(2026) == [] and not await db.bagtag_processed("11")


async def test_weekly_series_named_kierros_is_a_normal_competition(db, now, monkeypatch):
    """Viikkosarjan osakisa "Sarja → 5. Kierros" ei ole monikierroksisen kisan kierros: kaikki kuten ennenkin."""
    from lakeusbot import bagtag
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([comp("21", "Marttilan ledikisat 2026-2027 → 5. Kierros", now - timedelta(days=1))], now)
    await db.add_club_member("m1", "Aa Aa", now)
    await db.set_setting(bagtag.MEMBERS_KEY, "m1,m2")

    async def fetch(_client, comp_id):
        res = results(comp_id)
        res.name = "Marttilan ledikisat 2026-2027 → 5. Kierros"
        return res, []

    prepare(jobs, bot, monkeypatch, fetch)
    assert await jobs.update_results() == 1
    assert await db.count_club_results() == 1 and await db.get_results("21") is not None
    assert "results" in [k for k, _ in bot.sent]          # onnittelu palkintosijasta
    assert [t for t, *_ in await db.bagtags(2026)] == [1, 2] and await db.bagtag_processed("21")


async def test_round_row_posts_and_records_nothing(db, now, monkeypatch):
    """Kierros omana kisanaan: ei seurapisteitä, onnitteluja eikä tulosjulkaisua (vain arkisto)."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    names = {"11": "KINKKUKISA 2026 → Kierros 1", "12": "KINKKUKISA 2026 → 2. Kierros"}
    await db.upsert_competitions([comp(i, n, now - timedelta(days=1, hours=int(i) - 11)) for i, n in names.items()], now)
    await db.add_club_member("m1", "Aa Aa", now)

    async def fetch(_client, comp_id):
        res = results(comp_id)
        res.name = names[comp_id]
        return res, []

    prepare(jobs, bot, monkeypatch, fetch)
    assert await jobs.update_results() == 2
    assert bot.sent == [] and await db.count_club_results() == 0
    assert await db.is_archived("11") and await db.is_archived("12")
