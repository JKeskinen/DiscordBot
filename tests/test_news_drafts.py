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


def claims(**changed):
    """GOOD-tekstin väitteet niin kuin lukija ne poimii. changed: numero=korvaava väite."""
    C, f = news_facts.Claim, facts()
    k, v, a = (f"P{next(i for i, p in enumerate(f.players, 1) if p.names == [n])}" for n in ("Matti Kotomäki", "Teppo Virtanen", "Ville Aho"))
    out = [C("Kotomäki voitti", k, "sija", 0, 1, 0, "L1"), C("tulos oli −4 (104)", k, "tulos", 0, 104, -4),
           C("kaksi heittoa parempi", k, "ero", 0, 2, 0, v), C("Virtanen johti", v, "sija", 1, 1), C("yhdellä heitolla", v, "ero", 1, 1),
           C("neljä birdietä", v, "birdiet", 1, 4), C("Aho voitti", a, "sija", 0, 1, 0, "L2"), C("holarin", a, "holari", 1, 7),
           C("nousi voittoon", k, "sija", 0, 1)]
    for i, change in changed.items():
        out[int(i[1:])] = replace(out[int(i[1:])], **change)
    return out


def check(title, text, f=None, found=None):
    return news_facts.check(title, text, f or facts(), claims() if found is None else found)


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
    assert check(TITLE, GOOD) == []


@pytest.mark.parametrize("old, new, expected", [
    # luku, jota lukija ei poiminut, ei jää hiljaa tarkistamatta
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
    assert any(expected in p for p in check(TITLE, GOOD.replace(old, new, 1)))


@pytest.mark.parametrize("change, expected", [
    ({"_0": {"value": 2}}, "oikea sija on 1, ei jaettu"), ({"_0": {"extra": 1}}, "ei jaettu"), ({"_0": {"other": "L2"}}, "oikea luokka on Avoin"),
    ({"_1": {"value": 105}}, "oikea tulos on −4 (104)"), ({"_1": {"round": 1}}, "(1. kierros) on −2 (52)"),
    ({"_2": {"value": 3}}, "oikea ero on 2"), ({"_3": {"round": 2}}, "oikea sija (2. kierros) on 2, ei jaettu"), ({"_3": {"value": 0}}, "oikea sija (1. kierros) on 1"),
    ({"_4": {"round": 0}}, "oikea ero on 2"), ({"_5": {"round": 2}}, "(2. kierros) on 0"), ({"_5": {"value": 6}}, "(1. kierros) on 4"),
    ({"_5": {"kind": "bogit"}}, "(1. kierros) on 1"), ({"_7": {"value": 8}}, "väylillä 7"), ({"_5": {"kind": "muu"}}, "ei voi tarkistaa"),
    ({"_5": {"target": "P9"}}, "ei voi tarkistaa"), ({"_5": {"target": "?"}}, "ei voi tarkistaa"), ({"_5": {"round": 7}}, "ei voi tarkistaa"),
])
def test_claim_is_compared_to_that_player_and_round(change, expected):
    assert any(expected in p for p in check(TITLE, GOOD, found=claims(**change)))


def test_swapped_players_are_found():
    c = claims()
    k, v = c[0].target, c[3].target
    swap = {k: v, v: k}
    swapped = [replace(x, target=swap.get(x.target, x.target), other=swap.get(x.other, x.other)) for x in c]
    assert len(check(TITLE, GOOD, found=swapped)) >= 5


def test_counts_and_shared_places():
    text = metrix(ONE, "Kisa", [player("Matti Kotomäki", "Avoin", {1: -1}, "1"), player("Teppo Virtanen", "Avoin", {2: -1}, "2"),
                                player("Ville Aho", "Avoin", {}, "3")])
    f = news_facts.build([text], "Kisa", today=NOW.date())
    C = news_facts.Claim
    good = [C("a", "K", "osallistujat", 0, 3), C("b", "L1", "osallistujat", 0, 3), C("c", "L1", "jakajat", 0, 2, 1),
            C("d", "P1", "sija", 0, 1, 1), C("e", "L1", "tulos", 0, 53, -1), C("f", "P1", "parit", 0, 17), C("g", "P3", "ero", 0, 1)]
    assert [news_facts.verify(c, f) for c in good] == [""] * len(good)
    for c in good:
        assert news_facts.verify(replace(c, value=c.value + 1), f), c
    assert news_facts.verify(C("d", "P1", "sija", 0, 1, 0), f)
    text = "Matti Kotomäki jakoi ykkössijan."
    good[3].quote = text
    assert check("Kisa pelattiin", text, f, good[3:4]) == ["Jaetulta 1. sijalta puuttuu Teppo Virtanen."]
    assert check("Kisa pelattiin", text, f, good[2:4]) == []


def test_reader_does_not_see_results():
    listed = news_facts.roster(facts())
    assert "P1 = Matti Kotomäki, Avoin" in listed and "104" not in listed


def test_mentioned_player_without_claim_is_reported():
    assert any("Teppo Virtanen" in p for p in check(TITLE, GOOD, found=[c for c in claims() if claims()[3].target not in (c.target, c.other)]))


def test_record_and_ace_only_when_they_happened():
    text = GOOD.replace("holarin", "rataennätyksen")
    record = claims(_7={"kind": "ennatys", "quote": "rataennätyksen", "value": 1, "round": 0})
    assert check(TITLE, text, facts("uusi: Ville Aho −1 (53)"), record) == []
    assert "tasoitettu" in check(TITLE, text, facts("tasoitettu: Ville Aho −1 (53)"), record)[0]
    other = news_facts.build([second()], "Testikisa", today=NOW.date())
    assert any("holari" in p for p in check("Holari", "Kisa pelattiin.", other, claims()[:1]))
    assert check("Kisa", "Kisa pelattiin.", other, []) == ["Tekstistä ei löytynyt tarkistettavia tietoja."]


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
        self.answers, self.requests, self.readings, self.reads = [], [], [], []

    async def handle(self, request):
        assert request.path == "/v1/messages" and "avain" in request.headers["Authorization"]
        body = await request.json()
        reads = "vaitteet" in body["output_config"]["format"]["schema"]["properties"]
        (self.reads if reads else self.requests).append(body)
        if reads:
            answer = self.readings.pop(0) if self.readings else claims()
        else:
            answer = self.answers.pop(0) if self.answers else (TITLE, GOOD)
        if isinstance(answer, int):
            return web.json_response({"type": "error", "error": {"type": "api_error", "message": "credit balance is too low"}}, status=answer)
        stop = "end_turn"
        if isinstance(answer, str):
            stop, answer = answer, ("", "")
        result = {"otsikko": answer[0], "teksti": answer[1]} if not reads else {"vaitteet": [
            {"lainaus": c.quote, "kohde": c.target, "asia": c.kind, "kierros": c.round, "arvo": c.value, "lisa": c.extra,
             "vertailu": c.other} for c in answer if c]}
        return web.json_response({
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_reason": stop, "stop_sequence": None,
            "content": [{"type": "thinking", "thinking": "", "signature": "x"},
                        {"type": "text", "text": json.dumps(result)}],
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
    assert not message.embed.fields and "9 tietoa tarkistettu Metrixistä, hinta 0,12 $, tänä vuonna 0,12 $" in message.embed.footer.text
    request, = drafts.claude.requests
    assert request["model"] == "claude-opus-5-6" and request["output_config"]["effort"] == "medium" and request["max_tokens"] == 8000
    assert "Uutisten tyyliohje" in request["system"] and "Teppo Virtanen" in request["messages"][0]["content"]
    read, = drafts.claude.reads
    seen = read["system"] + read["messages"][0]["content"]
    assert GOOD in seen and "Teppo Virtanen" in seen and '"tulos"' not in seen     # lukija ei saa oikeita tuloksia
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


async def test_errors_are_fixed_and_the_rest_shown(drafts):
    wrong = claims(_5={"value": 6})
    drafts.claude.readings = [wrong, claims()]
    await queued(drafts)
    message = drafts.claude.requests[1]["messages"][0]["content"]
    assert not drafts.channel.sent[0].embed.fields and "Teppo Virtanen, oikea määrä (1. kierros) on 4" in message
    assert await drafts.spent() == pytest.approx(0.30)     # kirjoitus, luku, korjaus ja luku kahdesti
    drafts.claude.readings = [wrong] * 6                               # kaksi korjausta ei auttanut
    draft = await drafts.write("5000")
    assert len(drafts.claude.requests) == 5 and "on 4" in draft.checks[0] and "tarkistettu" not in draft.price
    draft.fill(TITLE, "Uusi teksti", "19.12.2026")
    assert draft.checks[0] == news.EDITED


async def test_unchecked_draft_is_never_posted(drafts):
    drafts.claude.readings = [500, 500]
    await queued(drafts)
    assert not drafts.channel.sent and len(drafts.queue) == 1
    drafts.claude.readings = ["max_tokens"]                            # yksi epäonnistuminen luetaan uudelleen
    await drafts.work()
    assert len(drafts.channel.sent) == 1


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
    found = [news_facts.Claim("Kotomäki voitti", "P1", "sija", 0, 1), news_facts.Claim("johti", "P2", "sija", 1, 1),
             news_facts.Claim("−3 (51)", "P2", "tulos", 1, 51, -3)]
    assert check("Kotomäki voitti", "Teppo Virtanen johti avauskierroksen jälkeen tuloksella −3 (51).", f, found) == []
    assert news_facts.verify(news_facts.Claim("voitti", "P2", "sija", 0, 1), f)


@pytest.mark.parametrize("name, word", [("Kangas", "Kankaan"), ("Hautakangas", "Hautakankaalle"), ("Virtanen", "Virtasen"),
                                        ("Kotomäki", "Kotomäen"), ("Aho", "Ahon"), ("Saviniemi", "Saviniemeä")])
def test_name_forms(name, word):
    assert news_facts._is_form(name, word)


@pytest.mark.parametrize("extra", ["Ahon holari syntyi väylällä 7. Se oli kisan ainoa.", "Matti Kotomäki oli neljä heittoa alle parin."])
def test_no_false_alarms(extra):
    more = [replace(claims()[7], quote="Ahon holari"), replace(claims()[1], quote="neljä heittoa alle parin")]
    assert check(TITLE, f"{GOOD}\n\n{extra}", found=claims() + more) == []


async def test_price_is_reserved_until_known(drafts, monkeypatch):
    seen = []

    async def lost(*args):
        seen.append(await drafts.spent())
        raise news_drafts.asyncio.CancelledError
    monkeypatch.setattr(drafts.writer, "write", lost)
    with pytest.raises(news_drafts.asyncio.CancelledError):
        await drafts.write("5000")
    assert seen == [0.21] and await drafts.spent() == 0.21             # botti sammui kesken: varaus jää


async def test_unreachable_claude_costs_nothing_and_huge_request_is_refused(drafts):
    drafts.writer = news_drafts.NewsWriter("avain", base_url="http://127.0.0.1:9")
    with pytest.raises(news_drafts.NewsWriterError, match="ei saatu yhteyttä"):
        await drafts.write("5000")
    assert await drafts.spent() == pytest.approx(0)
    with pytest.raises(news_drafts.NewsWriterError, match="liikaa pelaajia"):
        await drafts._call(drafts.writer.write, {"x": "a" * 30_000}, [])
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
    await drafts._call(drafts.writer.write, {}, [])
    assert json.loads(await drafts.db.get_setting(news_drafts.COST_KEY)) == {str(NOW.year): 0.06}


def test_three_part_name():
    f = facts()
    f.players[0].names = ["Hapsu Matti Kotomäki"]
    assert check("Kisa pelattiin", "Voittaja oli Hapsu Matti Kotomäki.", f, [news_facts.Claim("Voittaja", "P1", "sija", 0, 1)]) == []


def test_preview_tells_when_text_is_cut():
    from lakeusbot import news
    from lakeusbot.cogs.news import preview
    d = news.Draft(id="x", title="Otsikko", text="a" * 4200, day="2026-09-19", kind="uutinen")
    assert "vain sen alku" in preview(d, "luonnos").fields[-1].value


@pytest.mark.parametrize("extra, left", [
    ("Virtanen voitti kisan.", ["voitti"]), ("Hän oli viides.", ["viides"]), ("Ero ratkesi heitolla.", ["heitolla"]),
    ("Kierros sujui ilman bogeja.", ["bogeja"]), ("Hänen tuloksensa oli −6.", ["−6"]), ("Birdieitä kertyi 11.", ["Birdieitä", "11"]),
    ("Kolme väylää meni yli parin.", ["yli parin", "Kolme väylää"]), ("Heistä kuusi jäi jälkeen.", ["kuusi"]),
    ("Luokan taso oli tasainen.", []), ("Kahden kierroksen kisa pelattiin toisella radalla.", []),
])
def test_point_without_claim_is_reported(extra, left):
    found = news_facts.uncovered(TITLE, f"{GOOD}\n\n{extra}", facts(), claims())
    assert found == [f'Kohta "{x}" jäi tarkistamatta.' for x in left]


def test_quote_must_be_in_text():
    assert any("birdietä" in p for p in check(TITLE, GOOD, found=claims(_5={"quote": "keksitty lainaus", "target": "P9"})))


def test_shared_place_needs_everyone_in_that_class():
    C = news_facts.Claim
    text = metrix(ONE, "Kisa", [player(n, c, {}, str(i)) for i, (n, c) in enumerate(
        [("Matti Kotomäki", "Avoin"), ("Teppo Virtanen", "Avoin"), ("Ville Aho", "Alle900"), ("Olli Oja", "Alle900")], 1)])
    f = news_facts.build([text], "Kisa", today=NOW.date())
    found = [C("Kotomäki jakoi ykkössijan", "P1", "sija", 0, 1, 1), C("x", "L2", "jakajat", 0, 2, 1)]
    assert "Jaetulta 1. sijalta puuttuu Teppo Virtanen." in check("Kisa pelattiin", "Matti Kotomäki jakoi ykkössijan.", f, found)


def test_long_notes_tell_how_many_are_hidden():
    d = news.Draft(id="x", title="Otsikko", text="Teksti", day="2026-09-19", kind="uutinen", checks=["a" * 150] * 12)
    value = news_cog.preview(d, "luonnos").fields[-1].value
    assert len(value) <= 1024 and "muuta huomiota" in value


async def test_text_is_not_bought_again_when_check_fails(drafts):
    drafts.claude.readings = [500, 500]
    await queued(drafts)
    await drafts.work()
    assert len(drafts.claude.requests) == 1 and len(drafts.channel.sent) == 1


@pytest.mark.parametrize("extra", ["Virtanen voitti kierroksen.", "Aho johti kisaa.", "Aho oli kuudes.", "Viikkarit pelattiin."])
def test_place_words_before_competition_are_not_skipped(extra):
    found = news_facts.uncovered(TITLE, f"{GOOD}\n\n{extra}", facts(), claims())
    assert bool(found) == (not extra.startswith("Viikkarit"))


def test_everyone_in_quote_needs_a_claim():
    text = f"{GOOD}\n\nKotomäki ja Virtanen molemmat jakoivat sijan."
    c = replace(claims()[0], quote="Kotomäki ja Virtanen molemmat jakoivat")
    assert any("Teppo Virtanen" in p for p in news_facts.uncovered(TITLE, text, facts(), claims() + [c]))


async def test_same_competition_twice_at_once(drafts):
    both = await news_drafts.asyncio.gather(drafts.write("5000"), drafts.write("5000"))
    assert [d.title for d in both] == [TITLE, TITLE] and all("hinta 0,12 $" in d.price for d in both)


def test_weekly_news_names_the_competition():
    """Sivu näyttää viikkarijutun Viikkokisat-osiossa, kun tekstissä mainitaan viikkarit tai parikisa."""
    f = facts()
    told = "ei kerrota, että kisa on"
    assert not any(told in p for p in check("Aho voitti", "Konsta Aho voitti.", f))            # seuranmestaruus
    f.title = "Ahonkylän viikkarit #10"
    assert any(told in p for p in check("Aho voitti", "Konsta Aho voitti.", f))
    assert not any(told in p for p in check("Aho voitti", "Konsta Aho voitti viikkareissa.", f))
    assert any(told in p for p in check("Aho voitti", "Konsta Aho voitti.\n\nViikkarit jatkuvat.", f))


def test_host_is_told_early_and_only_when_known():
    f = facts()
    assert any("kisan tiedoissa ei ole" in p for p in check(TITLE, GOOD + " Isäntänä oli Lakka.", f))
    assert not any("äntä" in p for p in check(TITLE, GOOD, f))
    f.hosts = ["POP Pankki Lakeus"]
    late = f"{GOOD}\n\nKisan väyläisäntä oli POP Pankki Lakeus."
    early = GOOD.replace("\n\nVirtanen", " Kisan väyläisäntä oli POP Pankki\nLakeus.\n\nVirtanen", 1)
    assert any("POP Pankki Lakeus pitää mainita" in p for p in check(TITLE, late, f))
    assert not any("pitää mainita" in p for p in check(TITLE, early, f))
