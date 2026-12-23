"""Kisauutisten luonnokset: faktat, tarkistus, Claude-kutsu (jäljitelty palvelin), hinta, jono ja napit."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from aiohttp import web

from lakeusbot import news, news_facts
from lakeusbot.cogs import news as news_cog
from lakeusbot.cogs import news_drafts
from lakeusbot.services import site_sync
from tests.test_news import Inter, write
from tests.test_site import NOW, cog, comp, sheets  # noqa: F401 - fixturet

REPORTS = site_sync.REPORTS
PARS = [3] * 18
ONE, TWO = "5001", "5002"


def player(name, cls, over, uid, dnf=None):
    """over = {väylä: tulos suhteessa pariin}"""
    holes = [{"Result": str(3 + over.get(i, 0))} for i in range(1, 19)]
    total = sum(int(h["Result"]) for h in holes)
    return {"UserID": uid, "Name": name, "ClassName": cls, "PlayerResults": holes, "Sum": total, "Diff": total - 54, "DNF": dnf}


def metrix(cid, name, players, subs=(), course="Ahonkylä Disc Golf &rarr; NEW 2026", day="2026-12-19", kind="8"):
    for p in players:
        p["Place"] = 1 + sum(o["Sum"] < p["Sum"] for o in players if o["ClassName"] == p["ClassName"])
    return json.dumps({"Competition": {
        "ID": cid, "Name": name, "Type": kind, "Date": day, "Time": "10:00:00", "CourseName": course, "CourseID": "1", "Comment": "",
        "Tracks": [{"Number": str(i), "Par": "3"} for i in range(1, 19)], "Results": players,
        "SubCompetitions": [{"ID": s} for s in subs]}})


def first():
    return metrix(ONE, "Testikisa &rarr; Kierros 1", [
        player("Matti Kotomäki", "Avoin", {1: -1, 2: -1}, "1"), player("Teppo Virtanen", "Avoin", {1: -1, 2: -1, 3: -1, 4: -1, 5: 1}, "2"),
        player("Ville Aho", "Alle900", {1: 1, 7: -2}, "3"), player("Olli Poissa", "Avoin", {}, "4", dnf="2")])


def second():
    return metrix(TWO, "Testikisa &rarr; Kierros 2", [
        player("Matti Kotomäki", "Avoin", {1: -1, 2: -1}, "1"), player("Teppo Virtanen", "Avoin", {1: 1}, "2"),
        player("Ville Aho", "Alle900", {}, "3")])


def facts(record=""):
    return news_facts.build([first(), second()], "Testikisa", "Ahonkylä Disc Golf, Ilmajoki", NOW.date(), record)


TITLE = "Matti Kotomäki nousi voittoon"
GOOD = ("Matti Kotomäki voitti Testikisan avoimen luokan lauantaina 19.12. Ahonkylässä. Kotomäen tulos oli −4 (104), kaksi heittoa "
        "parempi kuin Teppo Virtasella.\n\nVirtanen johti avauskierroksen jälkeen yhdellä heitolla ja teki neljä birdietä.\n\n"
        "Ville Aho voitti alle 900 -luokan. Väylä 7 tuotti Aholle holarin.")


# ------------------------------------------------------------------ #
# Faktat ja tarkistus
# ------------------------------------------------------------------ #
def test_facts_from_two_rounds():
    data = facts().data
    assert (data["kisa"], data["päivä"], data["kierroksia"], data["tuloksen saaneita"]) == ("Testikisa", "lauantai 19.12.2026", 2, 3)
    top = data["luokat"][0]
    assert (top["luokka"], top["pelaajia"], top["voittoero"]) == ("Avoin", 2, "2 heittoa")
    assert top["tilanne 1. kierroksen jälkeen"]["kärjessä"] == ["Teppo Virtanen"]
    assert top["tilanne 1. kierroksen jälkeen"]["muut"] == ["Matti Kotomäki −2 (52), kärkeen 1 heitto"]
    assert [(r["sija"], r["nimi"], r["tulos"]) for r in top["tulokset"]] == [
        (1, "Matti Kotomäki", "−4 (104)"), (2, "Teppo Virtanen", "−2 (106)")]
    assert data["holarit"] == [{"nimi": "Ville Aho", "väylä": 7, "kierros": 1}]
    assert "Poissa" not in json.dumps(data, ensure_ascii=False)


def test_doubles_and_shared_win():
    text = metrix(ONE, "Viikkokisat &rarr; Ahonkylän parikisat #1", [
        player("Matti Kotomäki, Teppo Virtanen", "Avoin", {1: -1}, None), player("Ville Aho, Olli Oja", "Avoin", {2: -1}, None)], kind="6")
    data = news_facts.build([text], "Viikkokisat → Ahonkylän parikisat #1", today=NOW.date()).data
    assert data["pelimuoto"] == "parikisa" and data["luokat"][0]["pareja"] == 2 and "jaettu" in data["luokat"][0]["huomaa"]
    assert data["luokat"][0]["tulokset"][0]["nimi"] == "Matti Kotomäki ja Teppo Virtanen"


def test_unfinished_competition_is_refused():
    going = json.loads(metrix(ONE, "A", [player("Matti Kotomäki", "Avoin", {}, "1")], day=NOW.date().isoformat()))
    going["Competition"]["Results"][0]["PlayerResults"][17] = []
    with pytest.raises(news_facts.NewsFactsError, match="kesken"):
        news_facts.build([json.dumps(going)], "A", today=NOW.date())
    with pytest.raises(news_facts.NewsFactsError, match="ei ole vielä tuloksia"):
        news_facts.build([metrix(ONE, "A", [])], "A", today=NOW.date())


def test_correct_text_passes():
    assert news_facts.check(TITLE, GOOD, facts()) == []


@pytest.mark.parametrize("old, new, expected", [
    ("−4 (104)", "−4 (105)", "−4 (105)"), ("−4 (104)", "−3 (104)", "−3 (104)"),
    ("Teppo Virtasella", "Teppo Kotomäellä", "ei ole tuloksissa"), ("Ville Aho", "Ville Lahtinen", "Lahtinen"),
    ("kaksi heittoa", "viisi heittoa", "viisi heittoa"), ("kaksi heittoa", "kaksitoista heittoa", "kaksitoista"),
    ("holarin.", "holarin. Kisassa pelasi 18 pelaajaa.", "18 pelaajaa"), ("neljä birdietä", "kuusi birdietä", "kuusi birdietä"),
    ("19.12.", "18.12.", "kisapäivä"), ("lauantaina", "sunnuntaina", "sunnuntaina"), ("Väylä 7", "Väylä 77", "77"),
    ("Ahonkylässä", "Kurikassa", "Kurikassa"), ("voitti Testikisan", "voitti upeasti Testikisan", "tyyliohjeeseen"),
    ("holarin", "rataennätyksen", "ennätys"), ("holarin.", "holarin!", "huutomerkki"),
    ("holarin", "holarin ensimmäistä kertaa", "ei voi tarkistaa"),
])
def test_wrong_facts_are_found(old, new, expected):
    assert old in GOOD
    assert any(expected in p for p in news_facts.check(TITLE, GOOD.replace(old, new, 1), facts()))


def test_record_and_ace_only_when_they_happened():
    assert news_facts.check(TITLE, GOOD.replace("holarin", "rataennätyksen"), facts("uusi: Ville Aho −1 (53)")) == []
    other = news_facts.build([second()], "Testikisa", today=NOW.date())
    assert any("holari" in p for p in news_facts.check("Holari", "Kisa pelattiin.", other))


@pytest.mark.parametrize("name, tier, course, official", [
    ("Viikkokisat → Ahonkylän viikkarit #11 ISÄNTÄNÄ: LAKKA", "Weekly", "Ahonkylä Disc Golf → NEW 2026", True),
    ("Viikkokisat → Ahonkylän Parikisat", "Double", "Ahonkylä Disc Golf → NEW 2026", True),
    ("Ahonkylä Open 2026", "C - PDGA", "Ahonkylä Disc Golf → NEW 2026", True),
    ("Lakeus Disc Golf ry SEURANMESTARUUSKISAT", "Weekly", "Ahonkylä Disc Golf → NEW 2026", True),
    ("Lakeus Disc Golf ry SEURANMESTARUUSKISAT → Kierros 1", "Weekly", "Ahonkylä Disc Golf → NEW 2026", False),
    ("Ahonkylä Open 2026 → Kierros 2", "C - PDGA", "Ahonkylä Disc Golf → NEW 2026", False),
    ("Pappa ja Pertti Pohjanmaalla", "", "Ahonkylä Disc Golf → NEW 2026", False),
    ("Harjoituskierros", "Training", "Ahonkylä Disc Golf → NEW 2026", False),
    ("VOTE DG Kesäreissu → Ahonkylä", "", "Ahonkylä Disc Golf → NEW 2026", False),
    ("Lakeus DG:n Fundraiser - Miiro Innanen - Junnu SM-Kisat", "Weekly", "Ahonkylä Disc Golf → NEW 2026", False),
    ("Lakeus Disc Golf ry → SEURANMESTARUUSKISAT 2027", "", "Ahonkylä Disc Golf → NEW 2026", True),
    ("Kaverien Ahonkylän viikkarit", "", "Ahonkylä Disc Golf → NEW 2026", False),
    ("Kurikan viikkarit", "Weekly", "Mietaan Kierros", False), ("Kurikka Open", "C - PDGA", "Mietaan Kierros", False),
])
def test_only_official_home_competitions(name, tier, course, official):
    assert news_drafts.is_official(comp("1", name, tier=tier, course=course), "Ahonkylä Disc Golf") is official


# ------------------------------------------------------------------ #
# Claude-kutsu ja ylläpidon kanava
# ------------------------------------------------------------------ #
class FakeClaude:
    def __init__(self):
        self.answers, self.requests = [], []

    async def handle(self, request):
        assert request.path == "/v1/messages" and "avain" in request.headers["Authorization"]
        self.requests.append(await request.json())
        answer = self.answers.pop(0) if self.answers else (TITLE, GOOD)
        if isinstance(answer, int):
            return web.json_response({"type": "error", "error": {"type": "api_error", "message": "credit balance is too low"}}, status=answer)
        stop = "end_turn"
        if isinstance(answer, str):
            stop, answer = answer, ("", "")
        return web.json_response({
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_reason": stop, "stop_sequence": None,
            "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                        {"type": "text", "text": json.dumps({"otsikko": answer[0], "teksti": answer[1]})}],
            "usage": {"input_tokens": 5000, "output_tokens": 2000}})


class Channel:
    def __init__(self):
        self.sent, self.fail = [], False

    async def send(self, content=None, embed=None, view=None):
        if self.fail:
            raise ConnectionResetError
        self.sent.append(SimpleNamespace(id=900 + len(self.sent), content=content, embed=embed, view=view))
        return self.sent[-1]


class PublicInter(Inter):
    """Napin painallus ylläpidon kanavalla."""

    def __init__(self, message, admin=True):
        super().__init__()
        self.message, self.user = message, SimpleNamespace(guild_permissions=SimpleNamespace(manage_guild=admin))


@pytest.fixture
async def drafts(cog, aiohttp_server_like, monkeypatch):  # noqa: F811
    bot, claude = cog.bot, FakeClaude()
    url = await aiohttp_server_like(claude.handle)
    bot.config = replace(bot.config, anthropic_api_key="avain", news_budget_usd=5.0)
    pages = {ONE: first(), TWO: second(), "5000": metrix("5000", "Testikisa", [], (ONE, TWO))}

    async def get_text(address):
        return pages[address.rsplit("=", 1)[1]]

    async def no_wait(_):
        pass
    monkeypatch.setattr(news_drafts.asyncio, "sleep", no_wait)
    channel, notes = Channel(), []

    async def channel_id(key):
        return 1

    async def send_to(key, content):
        notes.append(content)
    bot.http_client = SimpleNamespace(get_text=get_text)
    bot.channel_id, bot.get_channel, bot.send_to = channel_id, lambda _: channel, send_to
    d = news_drafts.NewsDrafts(bot)
    d.writer = news_drafts.NewsWriter("avain", base_url=url)
    cogs = {"Site": cog, "NewsDrafts": d}
    bot.get_cog = cogs.get
    cogs["News"] = news_cog.News(bot)
    d.claude, d.channel, d.notes = claude, channel, notes
    return d


@pytest.fixture
async def aiohttp_server_like():
    runners = []

    async def start(handler):
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        runners.append(runner)
        return f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    yield start
    for runner in runners:
        await runner.cleanup()


def official(cid="5000"):
    return comp(cid, "Lakeus Disc Golf ry SEURANMESTARUUSKISAT")


async def queued(d, row=None):
    await d.add(row or official())
    while d._tasks:
        await news_drafts.asyncio.gather(*d._tasks)


async def press(d, button, message, **kw):
    inter = PublicInter(message, **kw)
    if await d.view.interaction_check(inter):
        await button.callback(inter)
    return inter


async def test_draft_is_posted_and_published(drafts, sheets):  # noqa: F811
    await queued(drafts)
    message, = drafts.channel.sent
    assert message.embed.title == TITLE and message.embed.description.endswith("Lähde: [Metrix](https://discgolfmetrix.com/5000)")
    assert not message.embed.fields and "hinta 0,06 $, tänä vuonna 0,06 $" in message.embed.footer.text
    request, = drafts.claude.requests
    assert request["model"] == "claude-opus-5-6" and request["output_config"]["effort"] == "medium" and request["max_tokens"] == 5000
    assert "Uutisten tyyliohje" in request["system"] and "Teppo Virtanen" in request["messages"][0]["content"]
    assert sheets.dicts(REPORTS) == []                                 # mitään ei mene sivulle ilman hyväksyntää
    done = await press(drafts, drafts.view.publish, message)
    row, = sheets.dicts(REPORTS)
    assert (row["id"], row["pvm"], row["tyyppi"], row["otsikko"]) == ("uutinen_metrix_5000", "2026-12-19", "uutinen", TITLE)
    assert done.steps[0] == "Viedään sivulle…" and "/uutiset/#uutinen_metrix_5000" in done.text
    assert "jo käsitelty" in (await press(drafts, drafts.view.publish, message)).text
    await queued(drafts)
    assert len(drafts.channel.sent) == 1                               # samasta kisasta vain yksi luonnos


async def test_unofficial_competition_costs_nothing(drafts):
    await queued(drafts, comp("5000", "Pappa ja Pertti Pohjanmaalla", tier=""))
    assert not drafts.claude.requests and not drafts.channel.sent


async def test_errors_are_fixed_once_and_the_rest_shown(drafts):
    wrong = GOOD.replace("−4 (104)", "−5 (103)")
    drafts.claude.answers = [(TITLE, wrong), (TITLE, GOOD)]
    await queued(drafts)
    assert not drafts.channel.sent[0].embed.fields and "−5 (103)" in drafts.claude.requests[1]["messages"][0]["content"]
    assert await drafts.spent() == pytest.approx(0.12)
    drafts.claude.answers = [(TITLE, wrong), (TITLE, wrong)]
    draft = await drafts.write("5000")
    assert len(drafts.claude.requests) == 4 and "−5 (103)" in draft.checks[0]
    draft.fill(TITLE, "Uusi teksti", "19.12.2026")
    assert draft.checks[0] == news.EDITED


async def test_edit_reject_and_restart(drafts, sheets):  # noqa: F811
    await queued(drafts)
    await queued(drafts, official("5001"))
    message, other = drafts.channel.sent
    again = news_drafts.NewsDrafts(drafts.bot)                         # botti käynnistyi uudelleen
    await again.load()
    modal = (await press(again, again.view.edit, message)).modal
    shown = await write(None, modal, TITLE, "Korjattu teksti.", "19.12.2026")
    assert shown.embed.description == "Korjattu teksti."
    late = (await press(again, again.view.edit, message)).modal
    await press(again, again.view.publish, message)
    assert sheets.dicts(REPORTS)[0]["teksti"] == "Korjattu teksti."
    assert "ei tallennettu" in (await write(None, late, TITLE, "Myöhässä", "19.12.2026")).text
    assert "hylätty" in (await press(again, again.view.reject, other)).text and again.open == {}
    assert len(sheets.dicts(REPORTS)) == 1


async def test_only_admin_can_press(drafts, sheets):  # noqa: F811
    await queued(drafts)
    assert "Vain ylläpito" in (await press(drafts, drafts.view.publish, drafts.channel.sent[0], admin=False)).text
    assert sheets.dicts(REPORTS) == []


async def test_budget_stops_calls(drafts):
    await drafts._pay(4.9, drafts.bot.now().year)
    with pytest.raises(news_drafts.NewsWriterError, match="vuosikatto 5"):
        await drafts.write("5000")
    assert not drafts.claude.requests


async def test_failures_are_retried_and_told(drafts):
    drafts.claude.answers = [400] * news_drafts.MAX_TRIES
    await queued(drafts)
    assert not drafts.notes and len(drafts.queue) == 1
    for _ in range(news_drafts.MAX_TRIES - 1):
        await drafts.work()
    assert drafts.queue == [] and "Tarkista saldo" in drafts.notes[0] and "/uutinen kisa:5000" in drafts.notes[0]


async def test_finished_text_is_not_bought_again(drafts):
    drafts.channel.fail = True
    await queued(drafts)
    drafts.channel.fail = False
    await drafts.work()
    assert len(drafts.claude.requests) == 1 and len(drafts.channel.sent) == 1 and drafts.queue == []


async def test_cut_answer_is_paid_but_not_used(drafts):
    drafts.claude.answers = ["max_tokens"]
    with pytest.raises(news_drafts.NewsWriterError, match="max_tokens"):
        await drafts.write("5000")
    assert await drafts.spent() == pytest.approx(0.06)


async def test_command_makes_draft_from_link(drafts, sheets):  # noqa: F811
    cog_, inter = drafts.bot.get_cog("News"), Inter()
    await cog_.uutinen.callback(cog_, inter, kisa="https://discgolfmetrix.com/5000")
    assert inter.embed.title == TITLE and inter.view.publish.label == "Julkaise"
    done = Inter()
    await inter.view.publish.callback(done)
    assert sheets.dicts(REPORTS)[0]["id"] == "uutinen_metrix_5000"
    again = Inter()
    await cog_.uutinen.callback(cog_, again, kisa="5000")
    assert "on jo uutinen" in again.embed.fields[0].value
    bad = Inter()
    await cog_.uutinen.callback(cog_, bad, kisa="https://muu.fi/5000")
    assert "Metrix-linkki" in bad.text


async def test_without_key_nothing_happens(drafts):
    drafts.writer = news_drafts.NewsWriter("")
    await queued(drafts)
    assert not drafts.queue
    with pytest.raises(news_drafts.NewsWriterError, match="ANTHROPIC_API_KEY"):
        await drafts.write("5000")


# ------------------------------------------------------------------ #
# Tarkistuksessa löytyneet tapaukset
# ------------------------------------------------------------------ #
def test_leader_who_quit_later_is_in_the_standing():
    quit_ = json.loads(second())
    quit_["Competition"]["Results"][1]["DNF"] = "1"                     # Virtanen johti 1. kierroksen jälkeen
    f = news_facts.build([first(), json.dumps(quit_)], "Testikisa", today=NOW.date())
    top = f.data["luokat"][0]
    assert top["tilanne 1. kierroksen jälkeen"]["kärjessä"] == ["Teppo Virtanen (ei pelannut kisaa loppuun)"]
    assert [r["nimi"] for r in top["tulokset"]] == ["Matti Kotomäki"]
    assert news_facts.check("Kotomäki voitti", "Teppo Virtanen johti avauskierroksen jälkeen tuloksella −3 (51).", f) == []


@pytest.mark.parametrize("name, word", [("Kangas", "Kankaan"), ("Hautakangas", "Hautakankaalle"), ("Virtanen", "Virtasen"),
                                        ("Kotomäki", "Kotomäen"), ("Aho", "Ahon"), ("Saviniemi", "Saviniemeä")])
def test_name_forms(name, word):
    assert news_facts._is_form(name, word)


@pytest.mark.parametrize("extra", ["Holari syntyi väylällä 7. Se oli kisan ainoa.", "Matti Kotomäki oli neljä heittoa alle parin."])
def test_no_false_alarms(extra):
    assert news_facts.check(TITLE, f"{GOOD}\n\n{extra}", facts()) == []


async def test_price_is_reserved_until_known(drafts, monkeypatch):
    seen = []

    async def lost(*args):
        seen.append(await drafts.spent())
        raise news_drafts.asyncio.CancelledError
    monkeypatch.setattr(drafts.writer, "write", lost)
    with pytest.raises(news_drafts.asyncio.CancelledError):
        await drafts.write("5000")
    assert seen == [0.15] and await drafts.spent() == 0.15             # botti sammui kesken: varaus jää


async def test_unreachable_claude_costs_nothing_and_huge_request_is_refused(drafts):
    drafts.writer = news_drafts.NewsWriter("avain", base_url="http://127.0.0.1:9")
    with pytest.raises(news_drafts.NewsWriterError, match="ei saatu yhteyttä"):
        await drafts.write("5000")
    assert await drafts.spent() == pytest.approx(0)
    with pytest.raises(news_drafts.NewsWriterError, match="liikaa pelaajia"):
        await drafts._call({"x": "a" * 30_000}, [])
    assert await drafts.spent() == pytest.approx(0)


async def test_buttons_stay_if_connection_breaks_during_publish(drafts, sheets):  # noqa: F811
    await queued(drafts)
    message = drafts.channel.sent[0]

    class Broken(PublicInter):
        async def _show(self, content=None, **kw):
            assert kw.get("view", "ei muutu") is not None              # nappeja ei poisteta ennen vientiä
            raise ConnectionResetError
    with pytest.raises(ConnectionResetError):
        await drafts.view.publish.callback(Broken(message))
    assert sheets.dicts(REPORTS) == [] and not drafts.busy
    await press(drafts, drafts.view.publish, message)
    assert len(sheets.dicts(REPORTS)) == 1


async def test_year_changes_during_call(drafts, monkeypatch):
    async def write(*args):
        monkeypatch.setattr(drafts.bot, "now", lambda: NOW.replace(year=NOW.year + 1))
        return news_drafts.Article("a", "b", 0.06)
    monkeypatch.setattr(drafts.writer, "write", write)
    await drafts._call({}, [])
    assert json.loads(await drafts.db.get_setting(news_drafts.COST_KEY)) == {str(NOW.year): 0.06}


def test_par_counts_and_three_part_names():
    f = facts()
    f.players[0].pars = {13}
    who = " ".join(f.players[0].names[0].split())
    assert news_facts.check("Kisa pelattiin", f"{who} pelasi kierroksella 13 paria.", f) == []
    assert any("14 paria" in p for p in news_facts.check("Kisa pelattiin", f"{who} pelasi kierroksella 14 paria.", f))
    f.players[0].names = ["Hapsu Matti Kotomäki"]
    assert news_facts.check("Kisa pelattiin", "Voittaja oli Hapsu Matti Kotomäki.", f) == []


def test_preview_tells_when_text_is_cut():
    from lakeusbot import news
    from lakeusbot.cogs.news import preview
    d = news.Draft(id="x", title="Otsikko", text="a" * 4200, day="2026-09-19", kind="uutinen")
    assert "vain sen alku" in preview(d, "luonnos").fields[-1].value
