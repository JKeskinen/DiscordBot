"""Kisahaun aikataulu ja tekstimuotoiset kisailmoitukset (ei Discordia, ei verkkoa)."""
from datetime import time, timedelta
from types import SimpleNamespace

import pytest

from lakeusbot import formatting as fmt
from lakeusbot.config import Config
from lakeusbot.jobs import Jobs
from lakeusbot.models import CompetitionDetails, Kind

from .test_db import comp


class FakeBot(SimpleNamespace):
    """Botti, joka tallentaa lähetetyt viestit listaan kanavittain."""

    def __init__(self, config, db, now):
        super().__init__(config=config, db=db, now=lambda: self.clock, clock=now, sent=[])

    async def send_to(self, key, *, content=None, embeds=None, files=None):
        self.sent.append((key, content))
        return True

    def get_cog(self, name):
        return None


def make_jobs(db, now, monkeypatch, **env):
    monkeypatch.setenv("DB_PATH", ":memory:")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config = Config.load(env_file="/nonexistent", require_token=False)
    bot = FakeBot(config, db, now)
    return Jobs(bot), bot


async def set_reg(db, comp_id, opens, now):
    await db.save_details(comp_id, CompetitionDetails(registration_opens_at=opens), [], now)


def test_fetch_and_announce_config(monkeypatch):
    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("FETCH_DAYS", "ti,pe")                   # vanhat asetukset eivät enää vaikuta
    monkeypatch.setenv("FETCH_HOUR", "9")
    config = Config.load(env_file="/nonexistent", require_token=False)
    assert config.fetch_time == time(3, 0) and config.announce_days == (1, 4)
    monkeypatch.setenv("ANNOUNCE_DAYS", "ma, Torstai, 6, xyz")
    monkeypatch.setenv("FETCH_TIME", "04:15")
    config = Config.load(env_file="/nonexistent", require_token=False)
    assert config.fetch_time == time(4, 15) and config.announce_days == (0, 3, 6)
    monkeypatch.setenv("FETCH_TIME", "yöllä")
    assert Config.load(env_file="/nonexistent", require_token=False).fetch_time == time(3, 0)


async def test_night_fetch_is_slow_and_silent(db, now, monkeypatch):
    """Yöhaku: 10 s tauko jokaisen Metrix-haun jälkeen, ei viestejä. Uudet kisat ja vähät paikat ti ja pe klo 10."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    log = []
    card = ('<a class="gridlist" href="/1"><span class="competition-type">C - PDGA</span><h2>Kesän kisa</h2>'
            '<ul class="metadata-list"><li><i class="fi-clock"></i>1/20/27 12:00</li></ul></a>')

    class Http:
        async def get_text(self, url, **kwargs):
            log.append(url)
            return card if "competitions_server" in url else '{"Competition": {}}'

    async def sleep(seconds):
        log.append(seconds)

    bot.http_client = Http()
    monkeypatch.setattr("asyncio.sleep", sleep)
    await db.upsert_competitions([comp("9", "Täyttyvä", now + timedelta(days=9), kind=Kind.PDGA)], now, mark_announced=True)
    await db.save_details("9", CompetitionDetails(registered=95, max_players=100), [], now)
    await jobs.fetch_all()
    assert len(log) >= 8 and [isinstance(x, str) for x in log] == [True, False] * (len(log) // 2)
    assert set(log[1::2]) == {10} and bot.sent == []

    bot.clock = now + timedelta(days=1)                         # la: ei ilmoituspäivä
    await Jobs.morning_announcements.coro(jobs)
    assert bot.sent == []
    bot.clock = now + timedelta(days=4)                         # ti
    await Jobs.morning_announcements.coro(jobs)
    assert [key for key, _ in bot.sent] == ["pdga", "spots"] and "Kesän kisa" in bot.sent[0][1]


async def test_failed_message_is_retried_next_morning(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.set_setting("competitions.last_announce", (now - timedelta(days=3)).isoformat())
    await db.upsert_competitions([comp("1", "Lakeus Open", now + timedelta(days=30), kind=Kind.PDGA)], now)
    send = FakeBot.send_to

    async def fail(self, key, **kwargs):
        return False

    monkeypatch.setattr(FakeBot, "send_to", fail)
    await Jobs.morning_announcements.coro(jobs)
    monkeypatch.setattr(FakeBot, "send_to", send)
    for day in (1, 2):                                          # la: uusi yritys, su: ei enää
        bot.clock = now + timedelta(days=day)
        await Jobs.morning_announcements.coro(jobs)
        assert len(bot.sent) == 1


async def test_opening_found_at_night_is_told_in_the_morning(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    night = (now + timedelta(days=1)).replace(hour=3, minute=5)
    await db.upsert_competitions([comp("1", "Ilta", now + timedelta(days=30), kind=Kind.PDGA),
                                  comp("2", "Yö", now + timedelta(days=31), kind=Kind.PDGA)], now, mark_announced=True)
    await set_reg(db, "1", night - timedelta(hours=5), now)      # aukesi klo 22.05, löytyi vasta yöllä
    await set_reg(db, "2", night + timedelta(minutes=5), now)
    bot.clock = night
    assert await jobs.announce_registrations_open() == 0
    bot.clock = night + timedelta(minutes=10)
    assert await jobs.announce_registrations_open() == 1 and "Yö" in str(bot.sent)     # tiedossa ollut aukeaminen heti
    bot.clock = night.replace(hour=10)
    assert await jobs.announce_registrations_open() == 1 and "Ilta" in str(bot.sent)


async def test_details_are_refreshed_before_announce_days(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    calls = []

    async def lists():
        return 1, 0

    class Http:
        async def get_text(self, url, **kwargs):
            calls.append(url[-1])
            return ""

    async def no_sleep(_):
        return None

    monkeypatch.setattr(jobs, "update_competitions", lists)
    monkeypatch.setattr("asyncio.sleep", no_sleep)
    bot.http_client = Http()
    await db.upsert_competitions([comp("1", "Vanha", now + timedelta(days=30), kind=Kind.PDGA),
                                  comp("2", "Uusi", now + timedelta(days=31), kind=Kind.PDGA)], now, mark_announced=True)
    await db.save_details("1", CompetitionDetails(), [], now)
    for day, asked in ((1, ["2"]), (2, []), (4, ["1", "2"])):    # la, su, ti
        calls.clear()
        bot.clock = now + timedelta(days=day)
        await jobs.fetch_all()
        assert calls == asked


async def test_missed_announce_day(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    assert now.weekday() == 4 and await jobs.is_announce_day()  # pe 4.12.2026
    bot.clock = now + timedelta(days=5)                         # ke
    assert not await jobs.is_announce_day()                     # ei vielä yhtään ilmoitusta
    await db.set_setting("competitions.last_announce", now.isoformat())
    assert await jobs.is_announce_day()                         # ti jäi väliin
    await db.set_setting("competitions.last_announce", (now + timedelta(days=4)).isoformat())
    assert not await jobs.is_announce_day()


async def test_catchup(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    assert await jobs.needs_catchup()                           # ei koskaan haettu
    await db.set_setting("metrix.last_fetch", now.isoformat())
    assert not await jobs.needs_catchup()
    bot.clock = now + timedelta(days=5)
    assert await jobs.needs_catchup()


def test_text_line_format(now):
    row = SimpleNamespace(
        name="Lakeus [Open]", url="https://discgolfmetrix.com/1", city="Seinäjoki", region="Etelä-Pohjanmaa",
        start_at=now + timedelta(days=9), end_at=None, date_raw="", reg_opens_at=None, reg_closes_at=None,
    )
    assert fmt.comp_text_line(row) == "- [Lakeus (Open)](<https://discgolfmetrix.com/1>), Seinäjoki, su 13.12.2026"
    msgs = fmt.text_messages("Otsikko", ["x" * 900] * 5)
    assert len(msgs) == 3 and msgs[0].startswith("**Otsikko**") and all(len(m) <= 2000 for m in msgs)


@pytest.mark.usefixtures("all_as_home")
async def test_new_competitions_text(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([
        comp("1", "Lakeus Open", now + timedelta(days=30), kind=Kind.PDGA, region="Uusimaa", city="Espoo"),
        comp("2", "Tiistaiviikkari", now + timedelta(days=4)),
        comp("3", "Muun maakunnan viikkari", now + timedelta(days=4), region="Pirkanmaa"),
    ], now)
    await set_reg(db, "1", now + timedelta(days=3), now)     # aukeaa viikon sisällä -> näkyy rivillä
    await set_reg(db, "2", now - timedelta(days=1), now)     # jo auki
    assert await jobs.announce_new_competitions() == 2
    texts = dict(bot.sent)
    assert texts["pdga"].startswith("**Uudet kisat**")
    assert texts["pdga"].endswith("\n\nKoko listan voit kysyä botilta komennolla: /kisat tyyppi:PDGA alue:Koko Suomi")
    assert texts["weekly"].endswith("Koko listan voit kysyä botilta komennolla: /kisat tyyppi:Viikkokisat alue:Etelä-Pohjanmaa")
    assert "Lakeus Open](<https://discgolfmetrix.com/1>), Espoo, su 3.1.2027 (ilmoittautuminen alkaa ma 7.12.2026" in texts["pdga"]
    assert "Tiistaiviikkari" in texts["weekly"] and "ilmoittautuminen auki" in texts["weekly"]
    assert "Muun maakunnan" not in " ".join(texts.values())
    # Ilmoitettua kisaa ei muistuteta erikseen, koska rivillä luki jo ilmoittautumisen alku.
    bot.sent.clear()
    assert await jobs.announce_registrations_soon() == 0
    assert await jobs.announce_new_competitions() == 0 and bot.sent == []


async def test_registration_soon_and_open(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([
        comp("1", "Kevät Open", now + timedelta(days=60), kind=Kind.PDGA, city="Kauhava"),
        comp("2", "Syys Open", now + timedelta(days=90), kind=Kind.PDGA, city="Vaasa"),
    ], now, mark_announced=True)
    await set_reg(db, "1", now + timedelta(days=6, hours=6), now)     # aukeaa alle viikon päästä
    await set_reg(db, "2", now + timedelta(days=20), now)             # liian kaukana

    assert await jobs.announce_registrations_soon() == 1
    assert bot.sent == [("pdga", bot.sent[0][1])]
    assert bot.sent[0][1].startswith("**Rekisteröinti aukeaa pian näihin kilpailuihin:**")
    assert "Kevät Open" in bot.sent[0][1] and "avautuu to 10.12.2026 klo 18:00" in bot.sent[0][1]
    assert await jobs.announce_registrations_soon() == 0               # ei toistoa

    bot.sent.clear()
    assert await jobs.announce_registrations_open() == 0               # ei vielä auki
    bot.clock = now + timedelta(days=6, hours=6, minutes=10)
    assert await jobs.announce_registrations_open() == 1
    assert bot.sent[0][1].startswith("**Rekisteröityä voit näihin kilpailuihin:**")
    assert "[Kevät Open](<https://discgolfmetrix.com/1>), Kauhava, " in bot.sent[0][1]
    assert await jobs.announce_registrations_open() == 0
