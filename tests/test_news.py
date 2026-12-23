"""/uutinen: tekstin siistiminen, taulukon rivi, napit ja kuvan vienti (news.py, cogs/news.py, news_images.py)."""
from __future__ import annotations

import asyncio
import base64
import io
from types import SimpleNamespace

import pytest
from aiohttp import web
from PIL import Image

from lakeusbot import news
from lakeusbot.cogs import news as news_cog
from lakeusbot.services import news_images, site_sync
from tests.test_site import NOW, cog, comp, results, sheets, wait  # noqa: F401 - fixturet

REPORTS = site_sync.REPORTS


# ------------------------------------------------------------------ #
# Teksti
# ------------------------------------------------------------------ #
def test_social_post_becomes_news_text():
    text = "Talkoot la 12.12. 🥏 klo 10!\r\nViikkarit #11 ja **kahvia** #frisbeegolf #Ahonkylä\n\n\n👏\nTulos −10 (51) ✅ [ohje](https://a.fi/x)"
    assert news.clean_text(text) == "Talkoot la 12.12. klo 10!\nViikkarit #11 ja kahvia\n\nTulos −10 (51) [ohje](https://a.fi/x)"


def test_summary_is_first_paragraph_without_addresses():
    assert news.summary("Katso [ohje](https://a.fi/x).\n\nToinen") == "Katso ohje."
    long = news.summary("sana " * 100)
    assert len(long) <= 301 and long.endswith("sana…")


@pytest.mark.parametrize("text, expected", [
    ("Soita 040 123 4567", "puhelinnumero"), ("Soita +358401234567", "puhelinnumero"),
    ("matti@posti.fi", "sähköposti"), ("Kiitos @matti", "@-merkintä"), ("Katso https://a.fi/x", "ei ole sivulla linkki"),
])
def test_warnings(text, expected):
    assert any(expected in w for w in news.warnings("Otsikko", text))


@pytest.mark.parametrize("text", [
    "info@lakeusdiscgolf.com", "−10 (51) 8.9.2026 klo 18.00", "[tulokset](https://discgolfmetrix.com/3777017)",
    "MobilePay 95397", "Y-tunnus 3314803-6", "2026-09-08", "0 1 2 birdietä",
])
def test_no_false_warnings(text):
    assert news.warnings("Otsikko", text) == []


def test_unknown_day_keeps_old_and_tells():
    draft = news.Draft.new(NOW)
    draft.fill("Otsikko", "Teksti", "huomenna")
    assert draft.day == "2026-12-23" and "ei tunnistettu" in draft.notes[0]
    draft.fill("Otsikko", "Teksti", "1.2.2027")
    assert draft.day == "2027-02-01" and not draft.notes


# ------------------------------------------------------------------ #
# Komento ja napit
# ------------------------------------------------------------------ #
class Inter:
    """Discordin vuorovaikutus: kirjaa vastaukset ja estää kahdesti vastaamisen kuten Discord."""

    def __init__(self):
        self.modal = self.text = self.embed = self.view = None
        self.done, self.steps = False, []
        self.response = SimpleNamespace(is_done=lambda: self.done, send_message=self._first, edit_message=self._first,
                                        send_modal=self._modal, defer=self._defer)
        self.followup = SimpleNamespace(send=self._show)

    def _mark(self):
        assert not self.done, "vuorovaikutukseen vastattiin kahdesti"
        self.done = True

    async def _defer(self, **kw):
        self._mark()

    async def _modal(self, modal):
        self._mark()
        self.modal = modal

    async def _first(self, content=None, **kw):
        self._mark()
        await self._show(content, **kw)

    async def _show(self, content=None, *, embed=None, view=None, files=(), attachments=(), ephemeral=True):
        assert ephemeral
        self.text, self.embed, self.view = content, embed, view
        self.steps.append(content)

    async def edit_original_response(self, **kw):
        assert self.done
        await self._show(**kw)


@pytest.fixture
async def newsbot(cog):  # noqa: F811
    cog.bot.get_cog = {"Site": cog, "News": None}.get
    return news_cog.News(cog.bot)


async def write(nb, modal, title, text, day="23.12.2026", lead=None, host=None):
    inter = Inter()
    for item, value in ((modal.headline, title), (modal.body, text), (modal.day, day),
                        (modal.host, (modal.host.default or "") if host is None else host),
                        (modal.lead, (modal.lead.default or "") if lead is None else lead)):
        item._value = value
    await modal.on_submit(inter)
    return inter


async def start(nb, **kw):
    inter = Inter()
    await nb.uutinen.callback(nb, inter, **kw)
    return inter


async def press(button, inter=None):
    inter = inter or Inter()
    await button.callback(inter)
    return inter


def labels(view):
    return [b.label for b in view.children]


async def test_new_news_is_published_only_after_press(newsbot, sheets):  # noqa: F811
    first = await write(newsbot, (await start(newsbot)).modal, "Talkoot 12.1.", "Tule mukaan. 🥏\n\nKahvia tarjolla.")
    assert labels(first.view) == ["Julkaise", "Muokkaa", "Peruuta"] and sheets.dicts(REPORTS) == []
    again = await press(first.view.edit)
    assert again.modal.body.default == "Tule mukaan.\n\nKahvia tarjolla."
    second = await write(newsbot, again.modal, "Talkoot 13.1.", again.modal.body.default, "24.12.2026")
    done = await press(second.view.publish)
    row, = sheets.dicts(REPORTS)
    assert (row["otsikko"], row["pvm"], row["tyyppi"], row["julkaistu"]) == ("Talkoot 13.1.", "2026-12-24", "uutinen", "TRUE")
    assert row["tiivistelma"] == "Tule mukaan." and row["teksti"] == "Tule mukaan.\n\nKahvia tarjolla."
    assert done.text.startswith(f"Uutinen on viety sivulle: https://www.lakeusdiscgolf.com/uutiset/#{row['id']}")


async def test_host_of_weekly_news(newsbot, sheets):  # noqa: F811
    shown = await write(newsbot, (await start(newsbot)).modal, "Viikkarit", "Teksti", host="Grillisepät")
    assert ("Väyläisäntä", "Grillisepät") in [(f.name, f.value) for f in shown.embed.fields]
    await press(shown.view.publish)
    row, = sheets.dicts(REPORTS)
    assert row["isanta"] == "Grillisepät"
    edit = await press((await start(newsbot, muokkaa=row["id"])).view.edit)
    assert edit.modal.host.default == "Grillisepät"
    fixed = await write(newsbot, edit.modal, "Viikkarit", "Teksti", host="")
    assert fixed.view.draft.changes() == {"isanta": ""}


async def test_double_press_and_cancel(newsbot, sheets):  # noqa: F811
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B")
    shown.view.draft.busy = True                                  # vienti käynnissä: mikään nappi ei tee mitään
    inter = Inter()
    assert not await shown.view.interaction_check(inter) and "viedään jo" in inter.text
    shown.view.draft.busy = False
    assert await shown.view.interaction_check(Inter())
    assert "Peruttu" in (await press(shown.view.cancel)).text and sheets.dicts(REPORTS) == []


async def test_edit_hide_and_restore_keep_other_fields(newsbot, sheets):  # noqa: F811
    head = [*site_sync.COLUMNS[REPORTS], "oma"]
    sheets.tabs[REPORTS] = [head, ["vanha", 46371, "uutinen", "Otsikko", "Tiivis", "Teksti", "assets/a.jpg", "[]", "Isäntä",
                                   "https://discgolfmetrix.com/1", True, "muistio"]]
    names = [c.name for c in await newsbot._suggest(Inter(), "otsi")]
    assert names == ["15.12.2026 Otsikko"]
    shown = await start(newsbot, muokkaa="vanha")
    assert labels(shown.view) == ["Tallenna muutokset", "Muokkaa", "Poista kuva", "Piilota sivulta", "Poista uutinen", "Peruuta"]
    assert shown.view.publish.disabled and shown.embed.image.url == "https://www.lakeusdiscgolf.com/assets/a.jpg"
    modal = (await press(shown.view.edit)).modal
    fixed = await write(newsbot, modal, "Otsikko", "Uusi teksti", modal.day.default)
    assert not fixed.view.publish.disabled
    await press(fixed.view.publish)
    row, = sheets.dicts(REPORTS)
    assert row == {"id": "vanha", "pvm": 46371, "tyyppi": "uutinen", "otsikko": "Otsikko", "tiivistelma": "Tiivis",
                   "teksti": "Uusi teksti", "kuvat": "assets/a.jpg", "tulokset_json": "[]", "isanta": "Isäntä",
                   "metrix_url": "https://discgolfmetrix.com/1", "julkaistu": True, "oma": "muistio"}
    assert "piilotettu" in (await press((await start(newsbot, muokkaa="vanha")).view.visibility)).text
    assert sheets.dicts(REPORTS)[0]["julkaistu"] == "FALSE"
    assert [c.name for c in await newsbot._suggest(Inter(), "")] == ["(piilotettu) 15.12.2026 Otsikko"]
    hidden = await start(newsbot, muokkaa="vanha")
    assert "Palauta sivulle" in labels(hidden.view)
    no_image = await press(hidden.view.no_image)
    assert "yhä piilotettu" in (await press(no_image.view.publish)).text and sheets.dicts(REPORTS)[0]["kuvat"] == ""
    await press((await start(newsbot, muokkaa="vanha")).view.visibility)
    assert sheets.dicts(REPORTS)[0]["julkaistu"] == "TRUE" and sheets.dicts(REPORTS)[0]["teksti"] == "Uusi teksti"


async def test_news_waits_in_queue_when_google_is_down(newsbot, sheets):  # noqa: F811
    sheets.fail = 503
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B")
    assert "jonossa" in (await press(shown.view.publish)).text
    assert await newsbot._suggest(Inter(), "") == []
    assert "vastasi 503" in (await start(newsbot, muokkaa="x")).text
    sheets.fail = 0
    await newsbot.site.sync("raportit")
    assert [r["otsikko"] for r in sheets.dicts(REPORTS)] == ["A"]


async def test_hidden_report_stays_hidden_when_published_again(newsbot, sheets):  # noqa: F811
    site = newsbot.site
    await site.add_report(comp("2"), results(), "Otsikko\n\nVanha", [])
    await wait(site)
    sheets.fail = 503                                       # piilotus jää jonoon, ja raportti julkaistaan uudelleen
    await site.save_news("metrix_2", {"julkaistu": "FALSE"})
    await site.add_report(comp("2"), results(), "Otsikko\n\nUusi", [])
    await wait(site)
    sheets.fail = 0
    await site.sync("raportit")
    row, = sheets.dicts(REPORTS)
    assert (row["julkaistu"], row["teksti"]) == ("FALSE", "Uusi")


async def test_edit_of_waiting_report_keeps_its_results(newsbot, sheets):  # noqa: F811
    site = newsbot.site
    sheets.fail = 503
    await site.add_report(comp("2"), results(), "Otsikko\n\nVanha", [])
    await wait(site)
    await site.save_news("metrix_2", {"teksti": "Korjattu"})
    sheets.fail = 0
    await site.sync("raportit")
    row, = sheets.dicts(REPORTS)
    assert row["teksti"] == "Korjattu" and "luokka" in row["tulokset_json"] and row["julkaistu"] == "TRUE"


# ------------------------------------------------------------------ #
# Poisto ja sama uutinen kahdesti
# ------------------------------------------------------------------ #
def add_rows(sheets, *ids, title="Ennätys", text="Teksti"):  # noqa: F811
    head = sheets.tabs[REPORTS][0]
    for i in ids:
        row = {"id": i, "pvm": "2026-09-08", "tyyppi": "uutinen", "otsikko": title, "teksti": text, "julkaistu": "TRUE"}
        sheets.tabs[REPORTS].append([row.get(c, "") for c in head])


async def test_delete_needs_confirmation_and_removes_only_that_row(newsbot, sheets):  # noqa: F811
    add_rows(sheets, "a", "poistettava", "b", "poistettava", "c")          # sama id kahdesti: molemmat pois
    shown = await start(newsbot, muokkaa="poistettava")
    asked = await press(shown.view.delete)
    assert "pysyvästi" in asked.text and labels(asked.view) == ["Poista pysyvästi", "Takaisin"]
    back = await press(asked.view.back)
    assert "Poista uutinen" in labels(back.view) and len(sheets.dicts(REPORTS)) == 5
    done = await press((await press(back.view.delete)).view.confirm)
    assert done.steps[0] == "Poistetaan…" and done.text.startswith("Uutinen on poistettu: Ennätys\nMuutos näkyy")
    assert done.view is None and [r["id"] for r in sheets.dicts(REPORTS)] == ["a", "b", "c"]
    assert [c.value for c in await newsbot._suggest(Inter(), "")] == ["a", "b", "c"]
    await back.view.on_timeout()                                           # vanha ajastin ei korvaa viestiä
    assert done.view is None and "ei löytynyt" in (await start(newsbot, muokkaa="poistettava")).text


async def test_last_rows_of_full_sheet_can_be_deleted(newsbot, sheets):  # noqa: F811
    add_rows(sheets, "a")
    sheets.rows[REPORTS] = 2
    assert await newsbot.site.delete_news("a") == "" and sheets.dicts(REPORTS) == []
    assert await newsbot.site.delete_news("a") == ""                       # jo poistettu: ei virhettä


async def test_delete_waits_in_queue_when_google_is_down(newsbot, sheets):  # noqa: F811
    add_rows(sheets, "a", "b")
    shown = await start(newsbot, muokkaa="a")
    site = newsbot.site
    sheets.fail = 503
    await site.save_news("a", {"teksti": "Odottava muutos"})
    done = await press((await press(shown.view.delete)).view.confirm)
    assert "Poisto on jonossa" in done.text
    assert "on poistettu" in await site.save_news("a", {"julkaistu": "FALSE"})     # muutos ei peru poistoa
    sheets.fail = 0
    assert [r["id"] for r in await site.news_rows()] == ["b"]
    await site.sync("raportit")
    assert [r["id"] for r in sheets.dicts(REPORTS)] == ["b"]


async def test_whole_news_can_be_published_again_after_waiting_delete(newsbot, sheets):  # noqa: F811
    add_rows(sheets, "a")
    sheets.fail = 503
    await newsbot.site.delete_news("a")
    draft = news.Draft(id="a", title="Uusi", text="Uusi teksti", day="2026-09-08")
    await newsbot.site.save_news("a", draft.changes())
    sheets.fail = 0
    await newsbot.site.sync("raportit")
    assert [(r["otsikko"], r["teksti"]) for r in sheets.dicts(REPORTS)] == [("Uusi", "Uusi teksti")]


async def test_failed_delete_returns_buttons(newsbot, sheets, monkeypatch):  # noqa: F811
    add_rows(sheets, "a")

    async def broken(_):
        raise RuntimeError
    monkeypatch.setattr(newsbot.site, "delete_news", broken)
    done = await press((await press((await start(newsbot, muokkaa="a")).view.delete)).view.confirm)
    assert "Poista uutinen" in labels(done.view) and "Poisto epäonnistui" in done.embed.fields[-1].value


async def test_same_news_is_noticed_and_told_apart(newsbot, sheets):  # noqa: F811
    source = "Lähde: [Metrix](https://discgolfmetrix.com/3777017)"
    add_rows(sheets, "uutinen_metrix_3777017", "uutinen_20261223_154343", text=source)
    names = [c.name for c in await newsbot._suggest(Inter(), "")]
    assert names == ["8.9.2026 Ennätys (kisasta 3777017)", "8.9.2026 Ennätys (kirjoitettu 23.12. klo 15.43)"]
    for title, text, day, expected in (("ennätys", "Muuta", "8.9.2026", "Sama uutinen on jo sivulla"), ("Muu", source, "9.9.2026", "Uutinen samasta kisasta on jo sivulla"),
                                       ("Ennätys", "Muuta", "9.9.2026", "")):
        opened = await start(newsbot)
        await newsbot._reading
        shown = await write(newsbot, opened.modal, title, text, day)
        embed = str(shown.embed.to_dict())
        assert expected in embed if expected else "on jo sivulla" not in embed
    for i in ("uutinen_metrix_3777017", "uutinen_20261223_154343"):          # poiston jälkeen ei enää huomiota
        await press((await press((await start(newsbot, muokkaa=i)).view.delete)).view.confirm)
    draft = news.Draft(id="x", title="Ennätys", text=source, day="2026-09-08")
    assert "on jo sivulla" not in str(news_cog.NewsEditor(newsbot, draft).embed().to_dict())


async def test_read_that_started_before_delete_is_repeated(newsbot, sheets, monkeypatch):  # noqa: F811
    add_rows(sheets, "a", "b")
    real, go = newsbot.site.news_rows, asyncio.Event()

    async def slow():
        rows = await real()
        await go.wait()
        return rows
    monkeypatch.setattr(newsbot.site, "news_rows", slow)
    reading = asyncio.create_task(newsbot.rows())
    await asyncio.sleep(0.05)
    await newsbot.site.delete_news("a")
    newsbot.forget("a")
    go.set()
    assert [r["id"] for r in await reading] == ["b"] and [r["id"] for r in newsbot.known] == ["b"]


async def test_edit_loses_to_simultaneous_delete(newsbot, sheets):  # noqa: F811
    add_rows(sheets, "a")
    site = newsbot.site
    async with site._lock:                                     # vienti odottaa, ja poisto tulee väliin
        saving = asyncio.create_task(site.save_news("a", {"teksti": "Uusi"}))
        await asyncio.sleep(0.05)
        deleting = asyncio.create_task(site.delete_news("a"))
        await asyncio.sleep(0.05)
    assert "on poistettu" in await saving and await deleting == "" and sheets.dicts(REPORTS) == []


async def test_edit_view_never_warns_of_same_news(newsbot, sheets):  # noqa: F811
    add_rows(sheets, "uutinen_metrix_3777017", "uutinen_20261223_154343")
    assert "Sama uutinen" not in str((await start(newsbot, muokkaa="uutinen_metrix_3777017")).embed.to_dict())


# ------------------------------------------------------------------ #
# Kuvat
# ------------------------------------------------------------------ #
def photo(size=(3000, 2000), orientation=6) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif.get_ifd(0x8825)[2] = (62.0, 45.0, 0.0)              # GPS
    out = io.BytesIO()
    Image.new("RGB", size, "green").save(out, "JPEG", exif=exif)
    return out.getvalue()


def test_image_is_small_upright_and_without_location():
    with Image.open(io.BytesIO(news_images.prepare(photo()))) as image:
        assert image.size == (1067, 1600) and not dict(image.getexif())
    with pytest.raises(news_images.NewsImageError):
        news_images.prepare(b"ei kuva")


@pytest.fixture
async def github(monkeypatch, newsbot, sheets):  # noqa: F811
    files, state = {}, SimpleNamespace(status=0)

    async def put(request):
        assert request.headers["Authorization"] == "Bearer tunnus"
        if state.status:
            return web.json_response({}, status=state.status)
        path, body = request.match_info["path"], await request.json()
        if path in files:
            return web.json_response({"message": "\"sha\" wasn't supplied."}, status=422)
        files[path] = base64.b64decode(body["content"])
        return web.json_response({}, status=201)

    async def get(request):
        return web.json_response({}, status=200 if request.match_info["path"] in files else 404)

    app = web.Application(client_max_size=30_000_000)
    app.router.add_put("/repos/o/kuvat/contents/{path:.+}", put)
    app.router.add_get("/repos/o/kuvat/contents/{path:.+}", get)
    runner = web.AppRunner(app)
    await runner.setup()
    server = web.TCPSite(runner, "127.0.0.1", 0)
    await server.start()
    monkeypatch.setattr(news_images, "API", f"http://127.0.0.1:{server._server.sockets[0].getsockname()[1]}")
    newsbot.images = news_images.NewsImages(sheets.session, "o/kuvat", "tunnus")
    state.files = files
    yield state
    await runner.cleanup()


def attachment(data, content_type="image/jpeg"):
    async def read():
        return data
    return SimpleNamespace(content_type=content_type, size=len(data), read=read)


async def test_image_goes_to_repo_and_row(newsbot, github, sheets):  # noqa: F811
    shown = await write(newsbot, (await start(newsbot, kuva=attachment(photo()))).modal, "A", "B")
    assert shown.embed.image.url == "attachment://kuva.jpg" and github.files == {}
    github.status = 401
    failed = await press(shown.view.publish)
    assert "NEWS_IMAGE_TOKEN" in failed.embed.fields[0].value and sheets.dicts(REPORTS) == []
    github.status = 0
    await press(failed.view.publish)
    path, = github.files
    assert sheets.dicts(REPORTS)[0]["kuvat"] == f"https://raw.githubusercontent.com/o/kuvat/main/{path}"
    same = await newsbot.images.upload(path.removeprefix("uutiset/")[:-13], github.files[path])
    assert same.endswith(path)                               # sama kuva uudelleen ei ole virhe


async def test_bad_image_does_not_lose_text(newsbot, github):
    shown = await write(newsbot, (await start(newsbot, kuva=attachment(b"x"))).modal, "A", "B")
    assert "ei voitu avata" in shown.embed.fields[0].value and shown.embed.description == "B"


async def test_image_needs_settings_and_image_type(newsbot, github):
    assert "olla kuva" in (await start(newsbot, kuva=attachment(b"x", "video/mp4"))).text
    newsbot.images = news_images.NewsImages(None, "", "")
    assert "ei ole vielä käytössä" in (await start(newsbot, kuva=attachment(b"x"))).text


# ------------------------------------------------------------------ #
# Tarkistuksessa löytyneet tapaukset
# ------------------------------------------------------------------ #
@pytest.mark.parametrize("text, expected", [
    ("Tule🥏mukaan ⏰ klo 10 ▶", "Tule mukaan klo 10"), ("2✕3 väylää", "2✕3 väylää"),
    ("Tervetuloa #Ahonkylä radalle", "Tervetuloa Ahonkylä radalle"), ("Tervetuloa #talkoisiin.", "Tervetuloa talkoisiin."),
    ("Nähdään #Lakeus-Open #a#b", "Nähdään"), ("Hienoa 🥏.", "Hienoa."), ("−10 (51) → voitto", "−10 (51) → voitto"),
])
def test_clean_line(text, expected):
    assert news.clean_line(text) == expected


def test_text_does_not_grow():
    text = "\n".join(["x" * 73] * 54)
    assert news.clean_text(text) == text
    assert news.clean_text("- a\n- b\n\n\n\nc") == "- a\n- b\n\nc"


@pytest.mark.parametrize("text", ["(040) 123 4567", "040/1234567", "040.123.4567", "puh.0401234567", "00358401234567",
                                  "+358 (0)40 123 4567", "+46 70 123 45 67", "040\u00a0123\u00a04567", "040–1234567"])
def test_phone_formats(text):
    assert any("puhelinnumero" in w for w in news.warnings("A", f"Soita {text}."))


def test_other_warnings():
    assert news.warnings("A", "Talkoot klo 0900 1000 ja 09.12.2026 klo 09.00") == []
    assert news.warnings("A", "Katso www.a.fi") and news.warnings("A", "Katso Https://a.fi") and news.warnings("A", "(@matti)")


async def test_own_lead_is_kept_until_changed(newsbot, sheets):  # noqa: F811
    sheets.tabs[REPORTS].append(["v", "2026-09-08", "viikkari", "O", "Eka. Uusi rataennätys.", "Eka.\n\nToka.", "a.jpg|b.jpg",
                                 "", "", "", "TRUE"])
    shown = await start(newsbot, muokkaa="v")
    assert "Poista kuvat (2)" in labels(shown.view)
    fixed = await write(newsbot, (await press(shown.view.edit)).modal, "O", "Eka!\n\nToka.", "8.9.2026")
    await press(fixed.view.publish)
    assert sheets.dicts(REPORTS)[0]["tiivistelma"] == "Eka. Uusi rataennätys."
    again = await start(newsbot, muokkaa="v")
    cleared = await write(newsbot, (await press(again.view.edit)).modal, "O", "Eka!\n\nToka.", "8.9.2026", lead="")
    await press(cleared.view.publish)
    assert sheets.dicts(REPORTS)[0]["tiivistelma"] == "Eka!"


async def test_buttons_work_after_long_edit(newsbot, sheets):  # noqa: F811
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B")
    modal = (await press(shown.view.edit)).modal
    shown.view.stop()                                       # napit vanhenivat, kun lomake oli auki
    fresh = await write(newsbot, modal, "A", "Uusi")
    assert fresh.view is not shown.view and not fresh.view.is_finished()
    done = await press(fresh.view.publish)
    assert done.steps[0] == "Viedään sivulle…" and sheets.dicts(REPORTS)[0]["teksti"] == "Uusi"


async def test_timeout_removes_buttons(newsbot):
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B")
    await shown.view.on_timeout()
    assert "vanheni" in shown.text and shown.view is None


async def test_empty_news_cannot_be_hidden_or_saved(newsbot, sheets):  # noqa: F811
    sheets.tabs[REPORTS].append(["v", "2026-09-08", "uutinen", "O", "T", "T"])
    shown = await start(newsbot, muokkaa="v")
    empty = await write(newsbot, (await press(shown.view.edit)).modal, "🥏", "🥏")
    assert empty.view.publish.disabled and empty.view.visibility.disabled


async def test_reason_is_told_and_removed_row_does_not_return(newsbot, sheets):  # noqa: F811
    sheets.tabs[REPORTS].append(["v", "2026-09-08", "uutinen", "O", "T", "T", "", "", "", "", "TRUE"])
    shown = await start(newsbot, muokkaa="v")
    fixed = await write(newsbot, (await press(shown.view.edit)).modal, "O", "Uusi")
    del sheets.tabs[REPORTS][1]
    assert "on poistettu, joten" in (await press(fixed.view.publish)).text
    assert sheets.dicts(REPORTS) == [] and await newsbot.site._pending() == []
    sheets.tabs[REPORTS][0].remove("isanta")
    new = await write(newsbot, (await start(newsbot)).modal, "A", "B")
    text = (await press(new.view.publish)).text
    assert "puuttuu sarakkeita: isanta" in text and "jonossa" in text


def test_image_comment_is_removed():
    out = io.BytesIO()
    Image.new("RGB", (50, 50)).save(out, "JPEG", comment=b"Kuvaaja 040 1234567")
    assert b"040" not in news_images.prepare(out.getvalue())


async def test_network_error_keeps_text(newsbot, github):
    async def read():
        raise TimeoutError
    kuva = SimpleNamespace(content_type="image/jpeg", size=1, read=read)
    shown = await write(newsbot, (await start(newsbot, kuva=kuva)).modal, "A", "B")
    assert "ei saatu haettua" in shown.embed.fields[0].value and shown.embed.description == "B"


@pytest.mark.parametrize("text", ["Avoinna 09.30–15.00", "08.30-10.00 ilmo", "Lähdöt 09.00/10.00/11.00", "09.00 10.30 12.00"])
def test_opening_hours_are_not_a_phone(text):
    assert news.warnings("A", text) == []


def test_flag_emoji_leaves_nothing():
    assert news.clean_line("Voitto \U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F kotiin") == "Voitto kotiin"


async def test_network_error_does_not_lock_buttons(newsbot, sheets):  # noqa: F811
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B")

    class Broken(Inter):
        async def _show(self, *args, **kwargs):
            raise ConnectionResetError

    for button in (shown.view.publish, shown.view.no_image, shown.view.cancel):
        with pytest.raises(ConnectionResetError):
            await press(button, Broken())
        assert not shown.view.is_finished() and await shown.view.interaction_check(Inter())
    await press(shown.view.publish)
    assert sheets.dicts(REPORTS)[0]["teksti"] == "B"


async def test_lead_is_checked(newsbot):
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B", lead="Soita 040 123 4567")
    assert any("puhelinnumero" in f.value for f in shown.embed.fields)


async def test_form_sent_after_publish_returns_text(newsbot, sheets):  # noqa: F811
    shown = await write(newsbot, (await start(newsbot)).modal, "A", "B")
    modal = (await press(shown.view.edit)).modal
    fresh = await write(newsbot, (await press(shown.view.edit)).modal, "A", "C")
    await press(fresh.view.publish)
    late = await write(newsbot, modal, "A", "D")
    assert "ei tallennettu" in late.text and late.embed.description == "D"
    assert sheets.dicts(REPORTS)[0]["teksti"] == "C"


async def test_removed_row_is_told_when_another_sync_handles_it(newsbot, sheets):  # noqa: F811
    site, real = newsbot.site, newsbot.site.sync

    async def sync(*parts, **kwargs):
        await real("raportit")                    # toinen vienti ehtii ensin
        return await real(*parts, **kwargs)
    site.sync = sync
    assert "on poistettu, joten" in await site.save_news("poissa", {"julkaistu": "FALSE"})
