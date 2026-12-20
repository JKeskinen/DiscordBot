"""Kisahaun aikataulu ja tekstimuotoiset kisailmoitukset (ei Discordia, ei verkkoa)."""
from datetime import timedelta
from types import SimpleNamespace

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


def test_fetch_days_config(monkeypatch):
    monkeypatch.setenv("DB_PATH", ":memory:")
    assert Config.load(env_file="/nonexistent", require_token=False).fetch_days == (1, 4)   # ti ja pe
    monkeypatch.setenv("FETCH_DAYS", "ma, Torstai, 6, xyz")
    assert Config.load(env_file="/nonexistent", require_token=False).fetch_days == (0, 3, 6)


async def test_is_fetch_day(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    assert now.weekday() == 4 and jobs.is_fetch_day()          # pe 4.12.2026
    bot.clock = now + timedelta(days=1)
    assert not jobs.is_fetch_day()                              # la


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
