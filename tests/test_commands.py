"""Komentolista pysyy yksinkertaisena: ei päällekkäisiä komentoja, ja /ohje kattaa kaikki."""
from datetime import datetime
from zoneinfo import ZoneInfo

from discord import app_commands

from lakeusbot.cogs.admin import HELP_SECTIONS, Admin
from lakeusbot.cogs.calendar import Calendar
from lakeusbot.cogs.club import Club
from lakeusbot.cogs.competition_day import CompetitionDay
from lakeusbot.cogs.competitions import Competitions, time_window
from lakeusbot.cogs.discs import Discs
from lakeusbot.cogs.found_discs import FoundDiscs
from lakeusbot.cogs.players import Players
from lakeusbot.cogs.results import Results
from lakeusbot.cogs.social import Social
from lakeusbot.cogs.visitors import Visitors
from lakeusbot.cogs.welcome import Welcome

COGS = [Admin, Calendar, Club, CompetitionDay, Competitions, Discs, FoundDiscs, Players, Results, Social, Visitors, Welcome]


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
        "seura": ["tilasto", "pisteet", "jasenet", "lisaa", "poista"],
        "pelaaja": ["profiili", "linkita", "poista"],
        "kiekko": [], "lentonumerot": [], "löysin": [], "löytökiekot": [], "kadonnut": ["ilmoita", "löytyi"],
        "ohje": [], "tila": [], "paivita": [], "asetukset": [], "julkaisu": [], "taustavideo": [], "infopaketti": [],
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
