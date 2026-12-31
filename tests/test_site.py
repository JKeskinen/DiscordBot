"""Uuden nettisivuston tiedot (site_data.py, services/site_sync.py, cogs/site.py).

Google Sheets on tässä paikallinen palvelin, joka toimii kuten oikea rajapinta niiltä osin kuin botti
sitä käyttää: rajallinen rivimäärä, rivin lopun tyhjät solut pois vastauksesta ja kaikki alueet yhdellä kutsulla.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import aiohttp
import pytest
from aiohttp import web

from lakeusbot import found_discs as fd
from lakeusbot import site_data
from lakeusbot.cogs import site as site_cog
from lakeusbot.config import Config
from lakeusbot.db import CompRow, Database
from lakeusbot.models import Competition, CompetitionResults, Kind, ResultRow
from lakeusbot.records import RecordRound
from lakeusbot.services import site_sync
from lakeusbot.services.fgr import CourseStatus
from lakeusbot.services.weather import Forecast
from lakeusbot.sponsors import Sponsor, by_hole
from lakeusbot.visitors import Day
from lakeusbot.weekly_report import Host, build_report

TZ = ZoneInfo("Europe/Helsinki")
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=TZ)


class FakeSheets:
    def __init__(self, rows: int = 1000):
        self.tabs = {tab: [list(cols)] for tab, cols in site_sync.COLUMNS.items()}
        self.rows = dict.fromkeys(self.tabs, rows)
        self.writes: list[dict] = []
        self.fail = 0

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self.handle)
        return app

    def _put(self, tab: str, row: int, col: int, values: list[list]) -> None:
        sheet = self.tabs[tab]
        assert row + len(values) - 1 <= self.rows[tab], "exceeds grid limits"
        for i, cells in enumerate(values):
            while len(sheet) < row + i:
                sheet.append([])
            line = sheet[row + i - 1]
            for j, v in enumerate(cells):
                line += [""] * (col + j + 1 - len(line))
                line[col + j] = v

    async def handle(self, request: web.Request) -> web.Response:
        if self.fail:
            return web.json_response({"error": {"message": "The caller does not have permission"}}, status=self.fail)
        path = unquote(request.raw_path.split("?")[0]).split("/ID", 1)[1]
        body = await request.json() if request.can_read_body else None
        if request.method == "GET" and path.startswith("/values/"):
            out = []
            for line in self.tabs[path.removeprefix("/values/")]:
                line = list(line)
                while line and line[-1] == "":
                    line.pop()
                out.append(line)
            while out and not out[-1]:
                out.pop()
            return web.json_response({"values": out} if out else {})
        if request.method == "GET":
            return web.json_response({"sheets": [
                {"properties": {"sheetId": i, "title": t, "gridProperties": {"rowCount": self.rows[t]}}}
                for i, t in enumerate(self.tabs)]})
        if path == ":batchUpdate":
            for r in body["requests"]:
                if "deleteDimension" in r:
                    where = r["deleteDimension"]["range"]
                    tab, start, end = list(self.tabs)[where["sheetId"]], where["startIndex"], where["endIndex"]
                    assert where["dimension"] == "ROWS" and 1 <= start < end <= self.rows[tab]
                    self.rows[tab] -= end - start
                    assert self.rows[tab] > 1, "Google ei salli kaikkien rivien poistoa"
                    del self.tabs[tab][start:end]
                    continue
                if "addSheet" in r:
                    new = r["addSheet"]["properties"]
                    assert new["title"] not in self.tabs
                    self.tabs[new["title"]], self.rows[new["title"]] = [], new["gridProperties"]["rowCount"]
                    continue
                self.rows[list(self.tabs)[r["appendDimension"]["sheetId"]]] += r["appendDimension"]["length"]
            return web.json_response({})
        if path == "/values:batchUpdate":
            assert body["valueInputOption"] == "RAW"
            self.writes.append(body)
            for d in body["data"]:
                tab, col, row = re.fullmatch(r"(\w+)!([A-Z])(\d+)", d["range"]).groups()
                self._put(tab, int(row), ord(col) - 65, d["values"])
            return web.json_response({})
        tab = re.fullmatch(r"/values/(\w+)!A1:append", path).group(1)
        assert request.query["valueInputOption"] == "RAW"
        self.writes.append(body)
        self.rows[tab] += len(body["values"])
        self._put(tab, len(self.tabs[tab]) + 1, 0, body["values"])
        return web.json_response({})

    def dicts(self, tab: str) -> list[dict]:
        head, *rows = self.tabs[tab]
        return [dict(zip(head, r)) for r in rows if any(c != "" for c in r)]


@pytest.fixture
async def sheets(monkeypatch, tmp_path):
    fake = FakeSheets()
    runner = web.AppRunner(fake.app())
    await runner.setup()
    server = web.TCPSite(runner, "127.0.0.1", 0)
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    monkeypatch.setattr(site_sync, "API", f"http://127.0.0.1:{port}")

    async def token(self):
        return "testi"
    monkeypatch.setattr(site_sync.SiteSheet, "_token", token)
    key = tmp_path / "avain.json"
    key.write_text("{}")
    async with aiohttp.ClientSession() as session:
        fake.session, fake.key = session, str(key)
        fake.client = site_sync.SiteSheet(session, "ID", str(key))
        yield fake
    await runner.cleanup()


def comp(cid, name="Ahonkylän viikkarit → Ahonkylän viikkarit #1", kind=Kind.VIIKKOKISA, tier="Weekly",
         course="Ahonkylä Disc Golf → NEW 2026", region="Etelä-Pohjanmaa", start=NOW + timedelta(days=3), end=None, **kw):
    return CompRow(**{**dict(
        id=cid, name=name, url=f"https://discgolfmetrix.com/{cid}", tier=tier, kind=kind, series="", start_at=start,
        end_at=end, date_raw="", course=course, region=region, city="Ilmajoki", players=None, registration_status="",
        reg_opens_at=None, reg_closes_at=None, max_players=72, registered=None, tjing_url=""), **kw})


# ------------------------------------------------------------------ #
# Sisältö
# ------------------------------------------------------------------ #
def test_disc_rows_leak_no_personal_data():
    catalog = [("Innova Champion Discs", "Destroyer")]
    texts = ["Innova Destroyer sininen, nimi Matti Meikäläinen 040 123 4567, väylä 7",
             "takana lukee Matti Meikäläinen, matti@posti.fi"]
    discs = [{"id": i, "found_at": NOW, "reporter_id": "99887766", "claimed_by": "5544", **vars(fd.parse(t, catalog))}
             for i, t in enumerate(texts, 1)]
    rows = site_data.disc_rows(discs, TZ)
    assert rows[0] == {"kiekko_id": "1", "pvm": "2026-12-23", "valmistaja_malli": "Innova Champion Discs Destroyer",
                       "vari": "sininen", "vayla": "7", "tila": "Noudettavissa"}
    assert rows[1]["valmistaja_malli"] == "Kiekko"
    text = json.dumps(rows, ensure_ascii=False).lower()
    for secret in ("matti", "meikäläinen", "040", "123 4567", "posti.fi", "99887766", "5544"):
        assert secret not in text


def test_competition_rows():
    groups = {
        "koti": [comp("2", registered=20, players=5)],
        "isot": [comp("1", "Nokia Open 2027", Kind.PDGA, "A - PDGA", "Nokia DGP",
                      start=datetime(2026, 12, 22, 0, 0, tzinfo=TZ), end=datetime(2026, 12, 24, 0, 0, tzinfo=TZ))],
        "pdga": [comp("3", start=NOW - timedelta(days=2))],          # mennyt pois
    }
    rows = site_data.competition_rows(groups, {"2": NOW, "1": NOW}, NOW.date())
    assert [r["metrix_id"] for r in rows] == ["1", "2"]
    assert (rows[0]["pvm"], rows[0]["loppu_pvm"], rows[0]["kello"], rows[0]["paivitetty"]) == (
        "2026-12-22", "2026-12-24", "", "")                           # määrä ei tiedossa: ei päivitysaikaa
    assert rows[1] == {
        "metrix_id": "2", "pvm": "2026-12-26", "loppu_pvm": "", "kello": "12:00", "nimi": "Ahonkylän viikkarit #1",
        "kategoria": "koti_viikkarit", "rata": "Ahonkylä Disc Golf", "ilmoittautuneet": 20, "maksimi": 72,
        "paivitetty": "2026-12-23 12:00", "metrix_url": "https://discgolfmetrix.com/2"}


def test_status_values():
    assert site_data.course_values(CourseStatus(False, "talvikausi", "talvi")) == {
        "rata_tila": "kiinni", "rata_tila_syy": "Talvikausi"}
    assert site_data.course_values(CourseStatus(True)) == {"rata_tila": "auki", "rata_tila_syy": ""}
    fc = Forecast("Ilmajoki", temperature=17.6, wind=4.2, symbol=2)
    assert site_data.weather_values(fc, NOW) == {
        "saa_teksti": "Puolipilvistä, +18 °C, tuuli 4 m/s", "saa_lampotila": "+18 °C", "saa_paivitetty": "23.12. klo 12:00"}
    assert site_data.weather_values(Forecast("Ilmajoki", temperature=-0.2), NOW)["saa_lampotila"] == "0 °C"
    assert set(site_data.weather_values(None, NOW).values()) == {""}
    record = RecordRound("46755", 50, -11, "elias rajala", "", "2026-09-08")
    assert site_data.record_values(record)["rataennatys_tulos"] == "−11 (50)"


def test_visitor_rows():
    days = [Day(date(2026, 7, 4) + timedelta(days=i), (v,) + (0.0,) * 23) for i, v in enumerate((195, 10.5, 30, 40))]
    rows = site_data.visitor_rows(days, NOW.date())
    assert [(r["jakso"], r["label"], r["kavijat"], r["ennatys"]) for r in rows] == [
        ("kpi", "Vuosi 2026", 276, False), ("kpi", "Heinäkuu 2026", 276, True), ("kpi", "Viikko 27/2026", 206, True),
        ("kpi", "La 4.7.2026", 195, True), ("viikko", "vko 27", 206, True), ("viikko", "vko 28", 70, False)]
    assert site_data.visitor_rows([], NOW.date()) == []


def results():
    rows = [ResultRow(p, n, c, t, d) for p, n, c, t, d in (
        (1, "Aleksi Koivisto", "Gold RPA", "58", "-3"), (2, "Tomi Mäkelä", "Gold RPA", "60", "-1"),
        (1, "Ville Virtanen", "Rating0 ILMAINEN", "71", "10"))]
    return CompetitionResults("2", "Viikkokisat → Ahonkylän viikkarit #11 ISÄNTÄNÄ: LAKKA", rows)


def test_report_row():
    row, hosts = comp("2"), [Host("Lakka", 18)]
    text = build_report(results(), row.start_at, row.url, hosts, None, NOW + timedelta(days=9),
                        record="Uusi rataennätys! Aleksi Koivisto −3 (58). Onnittelut!")
    r = site_data.report_row(row, results(), text, hosts)
    assert set(r) == set(site_sync.COLUMNS[site_sync.REPORTS])
    assert (r["id"], r["otsikko"], r["isanta"]) == ("metrix_2", "Ahonkylän viikkarit #11", "Lakka (väylä 18)")
    assert r["tiivistelma"] == ("Kiitos kaikille 3 pelaajalle! Uusi rataennätys! Aleksi Koivisto −3 (58). Onnittelut! "
                                "Isäntänä toimi Lakka.")
    assert "Gold RPA" not in r["teksti"] and "Seuraava" not in r["teksti"] and "Kiitos tuesta!" in r["teksti"]
    assert json.loads(r["tulokset_json"])[0] == {
        "luokka": "Gold RPA", "pelaajia": 2, "top3": ["1. Aleksi Koivisto −3 (58)", "2. Tomi Mäkelä −1 (60)"], "huomio": ""}


# ------------------------------------------------------------------ #
# Taulukko
# ------------------------------------------------------------------ #
async def test_replace_clears_old_rows_in_one_write(sheets):
    tab = site_sync.DISCS
    rows = [{"kiekko_id": str(i), "pvm": "2026-12-01", "tila": "Noudettavissa"} for i in range(5)]
    assert await sheets.client.replace(tab, rows)
    assert not await sheets.client.replace(tab, rows)        # sama sisältö: ei kirjoitusta
    assert len(sheets.writes) == 1
    assert await sheets.client.replace(tab, rows[:2])
    assert len(sheets.writes) == 2 and len(sheets.writes[1]["data"]) == 1
    assert [r["kiekko_id"] for r in sheets.dicts(tab)] == ["0", "1"]
    assert await sheets.client.replace(tab, []) and sheets.dicts(tab) == []


async def test_replace_grows_small_sheet_and_follows_column_order(sheets):
    tab = site_sync.DISCS
    sheets.rows[tab] = 3
    sheets.tabs[tab] = [["tila", "oma sarake", "vayla", "vari", "valmistaja_malli", "pvm", "kiekko_id"]]
    await sheets.client.replace(tab, [{"kiekko_id": str(i), "vari": "=1+1"} for i in range(10)])
    assert [r["kiekko_id"] for r in sheets.dicts(tab)] == [str(i) for i in range(10)]
    assert sheets.dicts(tab)[0]["vari"] == "=1+1"


async def test_status_keeps_board_rows(sheets):
    sheets.tabs[site_sync.STATUS] += [["jasenmaksu_aikuinen", "27 €", "", "hallitus", ""], ["rata_tila", "auki", "x", "bot", "s"],
                                      ["saa_teksti", "oma", "", "hallitus", ""]]
    n = await sheets.client.sync_status({"rata_tila": "kiinni", "saa_teksti": "botti", "rata_tila_syy": "Talvikausi"}, "nyt")
    rows = {r["avain"]: r for r in sheets.dicts(site_sync.STATUS)}
    assert n == 2 and rows["saa_teksti"]["arvo"] == "oma" and rows["jasenmaksu_aikuinen"]["arvo"] == "27 €"
    assert rows["rata_tila"] == {"avain": "rata_tila", "arvo": "kiinni", "paivitetty": "nyt", "lahde": "bot", "kuvaus": "s"}
    assert rows["rata_tila_syy"]["lahde"] == "bot"


async def test_report_upsert_keeps_board_choices(sheets):
    base = {"id": "metrix_2", "otsikko": "A", "kuvat": "", "julkaistu": "TRUE"}
    sheets.tabs[site_sync.REPORTS].append(["uutinen_1", "", "uutinen", "Vanha uutinen"])
    assert await sheets.client.upsert_report(base) == "lisätty"
    row = sheets.tabs[site_sync.REPORTS][2]
    head = sheets.tabs[site_sync.REPORTS][0]
    row[head.index("julkaistu")], row[head.index("kuvat")] = "FALSE", "a.jpg"
    assert await sheets.client.upsert_report({**base, "otsikko": "B"}) == "päivitetty"
    rows = sheets.dicts(site_sync.REPORTS)
    assert len(rows) == 2 and rows[0]["otsikko"] == "Vanha uutinen"
    assert (rows[1]["otsikko"], rows[1]["julkaistu"], rows[1]["kuvat"]) == ("B", "FALSE", "a.jpg")


async def test_sponsors_touch_only_two_columns(sheets):
    sheets.tabs[site_sync.HOLES] = [["vayla", "par", "isanta", "logo_tiedosto", "kuvaus_2027"]] + [
        [h, 3, "Vanha" if h == 5 else "", "", "teksti"] for h in range(1, 19)]
    cells = site_data.sponsor_cells(by_hole([Sponsor(12, "Palon Katsastus", "d/vayla_12_Palon.png"),
                                             Sponsor(12, "Lännen Autokatsastus", "d/vayla_12_Lännen.png")]))
    assert await sheets.client.sync_sponsors(cells) == 2
    rows = {r["vayla"]: r for r in sheets.dicts(site_sync.HOLES)}
    assert rows[5]["isanta"] == "" and rows[5]["kuvaus_2027"] == "teksti" and rows[5]["par"] == 3
    assert rows[12]["isanta"] == "Palon Katsastus ja Lännen Autokatsastus"
    assert rows[12]["logo_tiedosto"] == "vayla_12_Palon.png|vayla_12_Lännen.png"
    assert await sheets.client.sync_sponsors(cells) == 0


async def test_errors_are_clear(sheets):
    sheets.tabs[site_sync.DISCS] = [["kiekko_id"]]
    with pytest.raises(site_sync.SiteSyncError, match="puuttuu sarakkeita: pvm"):
        await sheets.client.replace(site_sync.DISCS, [])
    sheets.fail = 403
    with pytest.raises(site_sync.SiteSyncError, match="jaettu palvelutilille"):
        await sheets.client.read(site_sync.DISCS)


# ------------------------------------------------------------------ #
# Cog
# ------------------------------------------------------------------ #
class FakeSocial:
    status, course = CourseStatus(False, "talvikausi", "talvi"), SimpleNamespace(slug="ahonkyla-discgolf")

    async def course_status(self):
        return self.status, self.course

    async def forecast(self, course):
        return None

    async def sponsor_folder(self):
        return SimpleNamespace(sponsors=[], holes=[])


@pytest.fixture
async def cog(sheets):
    db = Database(":memory:", TZ)
    await db.open()
    cogs = {"Social": FakeSocial()}
    config = replace(Config.load(require_token=False), site_sheet_id="ID", google_service_account_file=sheets.key)
    bot = SimpleNamespace(config=config, db=db,
                          _session=sheets.session, now=lambda: NOW, get_cog=cogs.get)
    cogs["Site"] = site_cog.Site(bot)
    yield cogs["Site"]
    await db.close()


async def wait(cog):
    while cog._tasks:
        await asyncio.gather(*cog._tasks)


async def test_unknown_course_status_is_not_published(cog, sheets):
    social = cog.bot.get_cog("Social")
    await cog.sync("tila")
    social.status, social.course = CourseStatus(True), None       # frisbeegolfradat.fi ei vastannut
    assert "ei saatu" in (await cog.sync("tila"))["tila"]
    rows = {r["avain"]: r["arvo"] for r in sheets.dicts(site_sync.STATUS)}
    assert rows["rata_tila"] == "kiinni"
    social.course = SimpleNamespace(slug="")                     # vastaus tuli, mutta ilman radan tietoja
    assert "ei saatu" in (await cog.sync("tila"))["tila"]
    social.status = CourseStatus(True, source="ylläpitäjä")
    await cog.sync("tila")
    assert {r["avain"]: r["arvo"] for r in sheets.dicts(site_sync.STATUS)}["rata_tila"] == "auki"


async def test_empty_database_does_not_clear_competitions(cog, sheets):
    sheets.tabs[site_sync.COMPETITIONS].append(["1", "2027-01-01"])
    assert "ei muutettu" in (await cog.sync("kisat"))["kisat"]
    assert len(sheets.dicts(site_sync.COMPETITIONS)) == 1
    # Kisoja on, mutta ei seuran ryhmissä (hiljainen talvi): vanhat kisat eivät jää sivulle
    await cog.db.upsert_competitions([Competition(
        id="9", name="Mukkulan viikkarit", url="https://discgolfmetrix.com/9", kind=Kind.VIIKKOKISA, tier="Weekly",
        start_at=NOW + timedelta(days=1), course="Mukkula", region="Päijät-Häme")], NOW)
    await cog.sync("kisat")
    assert sheets.dicts(site_sync.COMPETITIONS) == []


async def test_manual_competitions_are_kept_until_played(cog, sheets):
    tab = site_sync.COMPETITIONS
    sheets.tabs[tab] = [[*site_sync.COLUMNS[tab], "oma"],
                        ["", 46511, "", 0.75, "Viikkarien avaus", "koti", "Ahonkylä", "", 72, "", "", "muistio"],  # 4.5.2027 klo 18
                        ["sm-2027", "2027-06-05", "2027-06-06", "", "SM-osakilpailu", "isot"],
                        ["suunnitelma", "2026-12-22", "2026-12-23", "", "Vielä käynnissä", "isot"],
                        ["", "22.12.2026", "", "", "Mennyt", "koti"],
                        ["", "kesällä", "", "", "Päivä auki", "koti"],
                        [111, "2027-01-01", "", "", "Vanha Metrix-kisa", "koti"], ["222", "2027-01-01", "", "", "Toinen", "koti"]]
    await cog.db.upsert_competitions([Competition(
        id="9", name="Ahonkylän viikkarit", url="https://discgolfmetrix.com/9", kind=Kind.VIIKKOKISA, tier="Weekly",
        start_at=NOW + timedelta(days=1), course="Ahonkylä Disc Golf", region="Etelä-Pohjanmaa")], NOW)
    await cog.sync("kisat")
    rows = sheets.dicts(tab)
    assert [r["nimi"] for r in rows] == ["Vielä käynnissä", "Ahonkylän viikkarit", "Viikkarien avaus", "SM-osakilpailu", "Päivä auki"]
    assert (rows[2]["pvm"], rows[2]["kello"], rows[2]["maksimi"], rows[2]["oma"]) == ("2027-05-04", "18:00", 72, "muistio")
    assert "ei muutoksia" in (await cog.sync("kisat"))["kisat"] and len(sheets.writes) == 1


def test_manual_competition_with_odd_dates_is_kept():
    def merge(pvm, loppu_pvm="", kello=""):
        return site_data.merge_competitions([], [{"metrix_id": "", "nimi": "Kisa", "pvm": pvm, "loppu_pvm": loppu_pvm,
                                                  "kello": kello, "paivitetty": ""}], NOW.date())
    assert merge(2027)[0]["pvm"] == "2027" and merge(20270504)[0]["pvm"] == "20270504"
    assert merge("2027-05-04", kello=18)[0]["kello"] == "18"
    assert merge("2027-06-05", "2026-06-06")                 # loppupäivän kirjoitusvirhe ei poista kisaa
    assert merge("2026-12-22", "24.12.")                     # loppupäivää ei tunnisteta
    assert merge("2026-12-23") and not merge("2026-12-22")


async def test_header_twice_is_an_error_and_unnamed_column_moves_with_row(sheets):
    tab = site_sync.DISCS
    sheets.tabs[tab][0].append("")
    sheets.tabs[tab].append(["b"] + [""] * 5 + ["muistio b"])
    await sheets.client.replace(tab, [{"kiekko_id": "a"}], merge=lambda old: [{"kiekko_id": "a"}, *old])
    assert [r[6] for r in sheets.tabs[tab][1:]] == ["", "muistio b"]
    sheets.tabs[tab][0] += ["vari"]
    with pytest.raises(site_sync.SiteSyncError, match="kahdesti: vari"):
        await sheets.client.replace(tab, [])


async def test_report_waits_in_queue_until_google_answers(cog, sheets):
    sheets.fail = 503
    await cog.add_report(comp("2"), results(), "Otsikko\n\nKiitos kaikille!", [])
    await wait(cog)
    assert len(await cog._pending()) == 1
    sheets.fail = 0
    assert "lisätty" in (await cog.sync("raportit"))["raportit"]
    assert await cog._pending() == [] and sheets.dicts(site_sync.REPORTS)[0]["id"] == "metrix_2"


async def test_report_is_queued_when_key_is_missing(cog, sheets):
    key, cog.sheet.key_file = cog.sheet.key_file, "puuttuu.json"
    await cog.add_report(comp("2"), results(), "Otsikko\n\nKiitos kaikille!", [])
    assert len(await cog._pending()) == 1 and not cog._tasks
    cog.sheet.key_file = key
    await cog.sync("raportit")
    assert sheets.dicts(site_sync.REPORTS)[0]["id"] == "metrix_2"


async def test_found_disc_goes_to_site_and_leaves_when_returned(cog, sheets):
    from lakeusbot.cogs.found_discs import FoundDiscs

    cog.bot.channel_id = lambda key: asyncio.sleep(0)
    discs = FoundDiscs(cog.bot)
    disc_id, _ = await discs.report("punainen, nimi Matti, väylä 3", [], None)
    await wait(cog)
    assert [(r["vari"], r["vayla"]) for r in sheets.dicts(site_sync.DISCS)] == [("punainen", "3")]

    async def edit_message(**kw):
        pass
    inter = SimpleNamespace(
        user=SimpleNamespace(guild_permissions=SimpleNamespace(manage_guild=True)),
        message=SimpleNamespace(embeds=[SimpleNamespace(title=f"Löytökiekko #{disc_id}: Kiekko")]),
        response=SimpleNamespace(edit_message=edit_message))
    await discs.view.returned.callback(inter)
    await wait(cog)
    assert sheets.dicts(site_sync.DISCS) == []


async def test_visitors_once_a_day_and_once_in_winter(cog, sheets):
    reads = []

    async def days():
        reads.append(1)
        return [Day(date(2026, 9, 30), (14.0,) + (0.0,) * 23)]
    visitors = SimpleNamespace(configured=True, days=days)
    old = cog.bot.get_cog
    cog.bot.get_cog = lambda name: visitors if name == "Visitors" else old(name)
    for now in (datetime(2026, 10, 31, 9, tzinfo=TZ), datetime(2026, 10, 31, 12, tzinfo=TZ), datetime(2026, 11, 1, 9, tzinfo=TZ),
                datetime(2026, 11, 7, 9, tzinfo=TZ), datetime(2026, 11, 8, 9, tzinfo=TZ),
                datetime(2027, 1, 5, 9, tzinfo=TZ), datetime(2027, 4, 1, 9, tzinfo=TZ)):
        cog.bot.now = lambda now=now: now
        await cog.sync("kavijat")
    assert len(reads) == 4                                        # 31.10., 1.11., 7.11. ja 1.4.
    await cog.sync("kavijat", force=True)
    assert len(reads) == 5


async def test_not_configured_is_silent(cog):
    cog.sheet.sheet_id = ""
    await cog.add_report(comp("2"), results(), "x", [])
    cog.kick("tila")
    assert await cog.sync() == {} and not cog._tasks and await cog._pending() == []
    assert "SITE_SHEET_ID" in await cog.refresh_text()


async def test_news_names_tab_is_created_then_only_read(cog, sheets):
    from lakeusbot import news_rules

    del sheets.tabs[site_sync.NAMES]
    assert "11 nimeä" in (await cog.sync("nimet"))["nimet"]
    assert [(r["nimi"], r["uutisoidaan"]) for r in sheets.dicts(site_sync.NAMES)] == news_rules.DEFAULT
    sheets.tabs[site_sync.NAMES] += [["Iltarinki", "Ei"], ["", ""], ["Puuttuu arvo", "ehkä"]]
    before, writes = [list(r) for r in sheets.tabs[site_sync.NAMES]], len(sheets.writes)
    assert "12 nimeä luettu. 1 riviä ohitettu" in (await cog.sync("nimet"))["nimet"]
    assert sheets.tabs[site_sync.NAMES] == before and len(sheets.writes) == writes
    assert (await news_rules.load(cog.db)).blocked("Parran iltarinki")
    del sheets.tabs[site_sync.NAMES][1:]
    assert "tyhjä" in (await cog.sync("nimet"))["nimet"]
    assert (await news_rules.load(cog.db)).names == tuple(news_rules.DEFAULT)
    sheets.tabs[site_sync.NAMES][:] = [["oma rivi", "ei"]]        # otsikkorivi poistettu: riviä ei korvata
    assert "epäonnistui" in (await cog.sync("nimet"))["nimet"]
    assert sheets.tabs[site_sync.NAMES] == [["oma rivi", "ei"]]
