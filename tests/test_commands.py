"""Komentolista pysyy yksinkertaisena: ei päällekkäisiä komentoja, ja /ohje kattaa kaikki."""
from datetime import datetime
from zoneinfo import ZoneInfo

from discord import app_commands

from lakeusbot.cogs.admin import HELP_SECTIONS, Admin
from lakeusbot.cogs.announcement import Announcements
from lakeusbot.cogs.bagtag import Bagtag
from lakeusbot.cogs.calendar import Calendar
from lakeusbot.cogs.club import Club
from lakeusbot.cogs.competition_day import CompetitionDay
from lakeusbot.cogs.competitions import Competitions, time_window
from lakeusbot.cogs.discs import Discs
from lakeusbot.cogs.found_discs import FoundDiscs
from lakeusbot.cogs.players import Players
from lakeusbot.cogs.raffle import Raffles
from lakeusbot.cogs.records import Records
from lakeusbot.cogs.results import Results
from lakeusbot.cogs.social import Social
from lakeusbot.cogs.visitors import Visitors
from lakeusbot.cogs.welcome import Welcome

COGS = [Admin, Announcements, Bagtag, Calendar, Club, CompetitionDay, Competitions, Discs, FoundDiscs, Players, Raffles, Records, Results, Social, Visitors, Welcome]


def all_commands() -> dict[str, list[str]]:
    """Päätason komento → alikomennot (tyhjä lista, jos ei alikomentoja)."""
    tree: dict[str, list[str]] = {}
    for cog in COGS:
        for cmd in cog.__cog_app_commands__:
            assert cmd.name not in tree, f"/{cmd.name} on kahdesti"
            tree[cmd.name] = [c.name for c in cmd.commands] if isinstance(cmd, app_commands.Group) else []
    return tree


def test_command_tree():
    assert all_commands() == {
        "kisat": [], "haku": [], "ilmot": [], "tulokset": [], "kalenteri": [], "edut": [], "rata": [],
        "rataennatys": ["nayta", "aseta", "poista"],
        "bagtag": [],
        "seura": ["tilasto", "pisteet", "jasenet", "lisaa", "poista"],
        "pelaaja": ["profiili", "linkita", "poista"],
        "kiekko": [], "lentonumerot": [], "löysin": [], "löytökiekot": [], "kadonnut": ["ilmoita", "löytyi"],
        "ohje": [], "tila": [], "paivita": [], "asetukset": [], "botti": [], "julkaisu": [], "taustavideo": [], "infopaketti": [],
        "arvonta": [], "tiedote": [],
    }


def test_help_lists_every_command():
    """Jokainen komento mainitaan /ohje-listassa."""
    help_text = " ".join(cmd for _, rows in HELP_SECTIONS for cmd, _ in rows)
    for name in all_commands():
        assert f"/{name}" in help_text, f"/{name} puuttuu /ohje-listasta"


def test_time_window():
    tz = ZoneInfo("Europe/Helsinki")
    wed = datetime(2026, 12, 9, 15, 0, tzinfo=tz)            # keskiviikko
    start, end, label = time_window("tanaan", wed)
    assert (start.day, end.day, label) == (9, 10, "tänään")
    start, end, label = time_window("viikko", wed)
    assert (start.day, end.day, label) == (9, 14, "tällä viikolla")   # ma 14.12. on seuraavan viikon alku
    start, end, label = time_window("14", wed)
    assert (end - wed).days == 14 and label == "seuraavat 14 pv"


# ------------------------------------------------------------------ #
# /kisat ja /ilmot väärennetyllä Discord-vuorovaikutuksella
# ------------------------------------------------------------------ #
class FakeResponse:
    def __init__(self, sent):
        self.sent = sent

    def is_done(self):
        return bool(self.sent)

    async def send_message(self, content=None, *, embed=None, view=None, ephemeral=False):
        self.sent.append(embed)


class FakeInteraction:
    def __init__(self):
        self.sent = []
        self.response = FakeResponse(self.sent)
        self.followup = self.response
        self.user = type("U", (), {"id": 1})()


class FakeBot:
    def __init__(self, db, now):
        self.db, self._now = db, now
        self.config = type("C", (), {"watched_regions": ["Etelä-Pohjanmaa"], "home_region": "Etelä-Pohjanmaa"})()

    def now(self):
        return self._now


def choice(value):
    return app_commands.Choice(name=value, value=value)


async def test_kisat_time_type_and_class(db, now):
    from datetime import timedelta

    from lakeusbot.models import Competition, CompetitionDetails, Kind
    from lakeusbot.services.metrix_competition import ClassInfo

    def comp(id_, days, kind=Kind.VIIKKOKISA, region="Etelä-Pohjanmaa"):
        return Competition(id=id_, name=f"Kisa {id_}", url=f"https://discgolfmetrix.com/{id_}", kind=kind,
                           start_at=now + timedelta(days=days, hours=2), region=region, city="Seinäjoki", course="Joupiska")

    await db.upsert_competitions([
        comp("1", 0), comp("2", 1, kind=Kind.PDGA, region="Uusimaa"), comp("3", 20, kind=Kind.PDGA), comp("4", 2, region="Uusimaa"),
    ], now)
    await db.save_details("3", CompetitionDetails(max_players=72, registered=70), [ClassInfo("MA3", "Mixed Amateur 3", 900, 10)], now)
    cog = Competitions(FakeBot(db, now))

    async def run(**kw):
        inter = FakeInteraction()
        await cog.kisat.callback(cog, inter, **kw)
        return inter.sent[0].description or ""

    today = await run(aika=choice("tanaan"))
    assert "Kisa 1" in today and "Kisa 2" not in today
    default = await run()                                  # 2 vk: PDGA koko Suomesta, muut lähialueelta
    assert "Kisa 2" in default and "Kisa 4" not in default and "Kisa 3" not in default
    assert "Kisa 4" in await run(alue=choice("suomi"))     # koko Suomi
    assert "Kisa 3" in await run(luokka="ma3")             # luokkahaku katsoo 3 kk eteenpäin
    assert "Kisa 3" not in await run(luokka="ma3", aika=choice("14"))

    inter = FakeInteraction()
    await cog.ilmot.callback(cog, inter)
    assert any("Paikat vähissä" in f.name for f in inter.sent[0].fields)


# ------------------------------------------------------------------ #
# Ajastukset: ulkoisia palveluja ei kysellä toistuvasti
# ------------------------------------------------------------------ #
async def test_evening_feed_fetched_at_most_twice(db):
    """Illan tulostarina: syöte haetaan klo 21 ja kerran klo 23, ei 15 min välein."""
    from types import SimpleNamespace

    from lakeusbot.cogs.competition_day import CompetitionDay

    tz = ZoneInfo("Europe/Helsinki")
    calls = []
    cog = CompetitionDay.__new__(CompetitionDay)
    cog.db = db
    clock = {"now": None}
    cog.bot = SimpleNamespace(config=SimpleNamespace(comp_morning_hour=-1, comp_evening_hour=21), now=lambda: clock["now"])

    async def post_evening(now):
        calls.append(now.strftime("%H:%M"))
        return False   # kierros kesken: ei julkaistu

    cog.post_evening = post_evening
    for hh, mm in [(20, 45), (21, 0), (21, 15), (21, 30), (22, 45), (23, 0), (23, 15), (23, 45)]:
        clock["now"] = datetime(2026, 6, 6, hh, mm, tzinfo=tz)
        await CompetitionDay.tick.coro(cog)
    assert calls == ["21:00", "23:00"]


async def test_visitor_sheet_read_hourly_until_published(db):
    """Taulukko luetaan raporttitunnista alkaen kerran tunnissa, kunnes päivän raportit on julkaistu."""
    from types import SimpleNamespace

    from lakeusbot.cogs.visitors import Visitors

    tz = ZoneInfo("Europe/Helsinki")
    reads = []
    cog = Visitors.__new__(Visitors)
    cog.db = db
    clock = {"now": None}
    cog.bot = SimpleNamespace(config=SimpleNamespace(visitor_report_hour=10), now=lambda: clock["now"])

    async def days():
        reads.append(clock["now"].strftime("%H:%M"))
        return []

    async def post_week(now, days_, late):
        return False

    cog.days, cog.post_week, cog.post_month = days, post_week, post_week
    for hh, mm in [(9, 45), (10, 0), (10, 15), (11, 0), (12, 0), (12, 30), (13, 0)]:
        clock["now"] = datetime(2026, 6, 1, hh, mm, tzinfo=tz)   # maanantai ja kuun 1.
        await Visitors.report_tick.coro(cog)
    assert reads == ["10:00", "11:00", "12:00", "13:00"]
    # Kun viikko- ja kuukausiraportti on julkaistu, taulukkoa ei enää lueta.
    from lakeusbot.cogs.visitors import LAST_MONTH_KEY, LAST_WEEK_KEY
    await db.set_setting(LAST_WEEK_KEY, "2026-05-25")
    await db.set_setting(LAST_MONTH_KEY, "2026-05")
    clock["now"] = datetime(2026, 6, 1, 14, 0, tzinfo=tz)
    await Visitors.report_tick.coro(cog)
    assert reads == ["10:00", "11:00", "12:00", "13:00"]


async def test_visitor_reports_paused_in_winter(db):
    """Talvitauko: marras–maaliskuussa kävijätaulukkoa ei lueta eikä raportteja tehdä."""
    from types import SimpleNamespace

    from lakeusbot.cogs.visitors import Visitors

    reads = []
    cog = Visitors.__new__(Visitors)
    cog.db = db
    clock = {"now": None}
    cog.bot = SimpleNamespace(config=SimpleNamespace(visitor_report_hour=10), now=lambda: clock["now"])

    async def days():
        reads.append(clock["now"].date())
        return []

    async def post(now, days_, late):
        return False

    cog.days, cog.post_week, cog.post_month = days, post, post
    tz = ZoneInfo("Europe/Helsinki")
    for d in (datetime(2026, 12, 7, 10, tzinfo=tz), datetime(2027, 3, 1, 10, tzinfo=tz), datetime(2027, 4, 5, 10, tzinfo=tz)):
        clock["now"] = d
        await Visitors.report_tick.coro(cog)
    assert [r.month for r in reads] == [4]


def test_help_fits_discord_limits():
    """Discord hylkää koko /ohje-vastauksen, jos yhdenkin osion teksti on yli 1024 merkkiä."""
    for title, rows in HELP_SECTIONS:
        assert len("\n".join(f"`{c}` – {d}" for c, d in rows)) <= 1024, title
