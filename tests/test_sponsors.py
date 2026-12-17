"""Yhteistyökumppanit eli väyläisännät: kansio, nimet, haku, tekstit ja tarinat."""
from __future__ import annotations

import dataclasses
import io
import json
from types import SimpleNamespace

from PIL import Image, ImageDraw

from lakeusbot import sponsors, sponsor_stories, stories
from lakeusbot.sponsors import Sponsor

BRAND = stories.Brand("Lakeus Disc Golf")


def _logo(path, color=(0, 90, 160, 255), size=(400, 160), alpha=True, bg=None):
    img = Image.new("RGBA", size, bg or ((0, 0, 0, 0) if alpha else (255, 255, 255, 255)))
    ImageDraw.Draw(img).ellipse([40, 40, size[0] - 40, size[1] - 40], fill=color)
    img.save(path)


def test_parse_filename():
    assert sponsors.parse_filename("vayla_3_POP Pankki Lakeus.png") == (3, "POP Pankki Lakeus")
    assert sponsors.parse_filename("väylä_12_palon_katsastus_oy.jpg") == (12, "Palon Katsastus Oy")
    assert sponsors.parse_filename("VAYLA-6-STARK.jpeg") == (6, "STARK")
    assert sponsors.parse_filename("vayla 1 ilmajoki.png") == (1, "Ilmajoki")
    assert sponsors.parse_filename("vayla_3_PopPankkiLakeus.png") == (3, "Pop Pankki Lakeus")
    assert sponsors.parse_filename("vayla_4_hautalaService.png") == (4, "Hautala Service")
    assert sponsors.parse_filename("vayla_10_JuhaYlinen_pysty.png") == (10, "Juha Ylinen")
    assert sponsors.parse_filename("POP_LOGO.png") is None
    assert sponsors.parse_filename("vayla_3.png") is None


def test_missing_folder_is_empty(tmp_path):
    folder = sponsors.load_sponsors(tmp_path / "ei-ole")
    assert folder.sponsors == [] and folder.exists is False


def test_load_sponsors(tmp_path):
    for name in ("vayla_3_POP Pankki Lakeus.png", "vayla_1_ilmajoki.png", "vayla_10_Grillisepät.png"):
        _logo(tmp_path / name)
    _logo(tmp_path / "vayla_3_toinen.png")                     # samalla väylällä kaksi isäntää
    (tmp_path / "vayla_4_logo.ai").write_text("ai")
    (tmp_path / "vayla_1_ilmajoki.pdf").write_text("pdf")                # PNG on jo: ei huomautusta
    _logo(tmp_path / "vayla_1_ilmajoki_pysty.png")                       # saman logon versio: ei huomautusta
    (tmp_path / "desktop.ini").write_text("x")
    (tmp_path / ".drive.json").write_text("{}")
    (tmp_path / "muistiinpano.txt").write_text("x")
    folder = sponsors.load_sponsors(tmp_path)
    assert [(s.hole, s.name) for s in folder.sponsors] == [(1, "Ilmajoki"), (3, "POP Pankki Lakeus"),
                                                            (3, "Toinen"), (10, "Grillisepät")]
    problems = folder.problems()
    assert "vayla_4_logo.ai" in problems and "toinen" not in problems and "muistiinpano.txt" in problems
    assert "desktop.ini" not in problems and "ilmajoki" not in problems
    assert folder.sponsors[0].logo.endswith("vayla_1_ilmajoki.png")


def test_find_and_pick():
    items = [Sponsor(1, "Ilmajoki", "a"), Sponsor(3, "POP Pankki Lakeus", "b"), Sponsor(8, "Palon Katsastus Oy", "c")]
    assert sponsors.find_sponsor(items, "POP Pankki Lakeus", 3).hole == 3
    assert sponsors.find_sponsor(items, "Länsi/Palon Katsastus").hole == 8        # osa nimestä riittää
    assert sponsors.find_sponsor(items, "Tuntematon", 1).hole == 1                 # väylän numerolla
    assert sponsors.find_sponsor(items, "Tuntematon") is None
    assert sponsors.pick(items).hole == 1                                           # esittelyvuoro alkaa alusta
    assert sponsors.pick(items, last=3).hole == 8                                   # vanha tallennusmuoto
    assert sponsors.pick(items, last="8").hole == 1                                 # kierto alkaa alusta
    two = items + [Sponsor(8, "Lännen Autokatsastus", "d")]
    assert sponsors.pick(two, last=sponsors.rotation_key(two[2])).name == "Lännen Autokatsastus"   # sama väylä
    assert sponsors.pick(two, last=sponsors.rotation_key(two[3])).hole == 1
    assert sponsors.pick(items, "#3").hole == 3 and sponsors.pick(items, "pop pankki").hole == 3
    assert sponsors.pick(items, "5") is None and sponsors.pick([]) is None


def test_captions():
    s = Sponsor(3, "POP Pankki Lakeus", "x")
    text = sponsors.feature_caption(s, "Ahonkylä Disc Golf", "Lakeus Disc Golf", "2025-2027", "#lakeusdiscgolf")
    assert text.startswith("Väyläisäntä 2025–2027: POP Pankki Lakeus") and "väylä 3" in text
    annual = sponsors.annual_caption([Sponsor(1, "Ilmajoki", ""), s], "Ahonkylä Disc Golf", "Lakeus Disc Golf")
    assert "Ilmajoki • POP Pankki Lakeus" in annual and "Väylä 1" not in annual
    weekly = sponsors.weekly_caption(s, "Ahonkylän viikkarit #11 su 20.9.")
    assert weekly.startswith("Tämän viikkokisan isäntänä: POP Pankki Lakeus (väylä 3).")


def test_logo_as_is(tmp_path):
    """Logo sellaisenaan: valkoinen tausta ja tummat värit säilyvät, vain läpinäkyvät reunat rajataan."""
    _logo(tmp_path / "valkoinen-tausta.png", color=(255, 200, 0, 255), alpha=False)
    _logo(tmp_path / "tumma.png", color=(60, 20, 110, 255))
    load = sponsor_stories._load_logo
    white_bg = load(str(tmp_path / "valkoinen-tausta.png"))
    assert white_bg.getpixel((0, 0)) == (255, 255, 255, 255)
    dark = load(str(tmp_path / "tumma.png"))
    assert dark.getpixel((dark.width // 2, dark.height // 2)) == (60, 20, 110, 255)
    assert sponsor_stories._is_dark(dark)                                # tumma logo saa vaalean kortin taakse
    _logo(tmp_path / "keltainen.png", color=(255, 200, 0, 255))
    assert not sponsor_stories._is_dark(load(str(tmp_path / "keltainen.png")))
    card = sponsor_stories._light_card(dark)
    assert card.getpixel((card.width // 2, card.height // 2)) == (60, 20, 110, 255)   # logo sellaisenaan
    assert card.getpixel((card.width // 2, 10)) == (250, 250, 246, 255)


def test_logo_svg_and_pdf(tmp_path):
    svg = tmp_path / "vayla_4_Hautala.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100">'
                   '<rect x="50" y="25" width="100" height="50" fill="#ffffff"/>'
                   '<rect x="80" y="40" width="40" height="20" fill="#cc0000"/></svg>')
    img = sponsor_stories._load_logo(str(svg))
    assert img is not None and img.width > 700                          # piirretty terävänä, reunat rajattu
    assert img.getpixel((5, 5)) == (255, 255, 255, 255)                 # valkoinen laatikko säilyy
    assert img.getpixel((img.width // 2, img.height // 2))[:3] == (204, 0, 0)
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=300)
    page.draw_rect(pymupdf.Rect(100, 100, 200, 150), color=None, fill=(0, 0, 1))
    doc.save(tmp_path / "vayla_5_Ideapark.pdf")
    pdf = sponsor_stories._load_logo(str(tmp_path / "vayla_5_Ideapark.pdf"))
    assert pdf.getpixel((pdf.width // 2, pdf.height // 2))[:3] == (0, 0, 255)
    assert abs(pdf.width / pdf.height - 2) < 0.05                       # tyhjä sivu rajattu pois
    _logo(tmp_path / "vayla_4_Hautala.png")
    found = sponsors.load_sponsors(tmp_path).sponsors
    assert [(s.hole, s.logo.endswith(".png")) for s in found] == [(4, True), (5, False)]


def test_stories_render(tmp_path):
    items = []
    for i in range(1, 10):
        _logo(tmp_path / f"vayla_{i}_isanta{i}.png")
        items.append(Sponsor(i, f"Isäntä {i}", str(tmp_path / f"vayla_{i}_isanta{i}.png")))
    one = sponsor_stories.feature_story(BRAND, items[2], "Ahonkylä Disc Golf", "2025-2027", animate=False)
    assert one.filename == "vaylaisanta-3-isanta-3.png" and one.still == one.data
    assert Image.open(io.BytesIO(one.data)).size == (1080, 1920)
    week = sponsor_stories.weekly_story(BRAND, items[0], "Ahonkylän viikkarit #11", animate=False)
    assert week.filename.startswith("viikkarin-isanta") and "Tämän viikkokisan isäntänä" in week.caption
    annual = sponsor_stories.annual_story(BRAND, items, "Ahonkylä Disc Golf", animate=False)
    assert annual.filename == "vaylaisannat.png" and "Isäntä 8 • Isäntä 9" in annual.caption
    # rikkinäinen logo ei kaada tarinaa
    (tmp_path / "rikki.png").write_bytes(b"ei kuva")
    assert sponsor_stories.feature_story(BRAND, Sponsor(5, "Rikki", str(tmp_path / "rikki.png")), "Rata",
                                         animate=False).data[:4] == b"\x89PNG"


def test_video_frames(tmp_path):
    _logo(tmp_path / "l.png")
    items = sponsor_stories.feature_items(BRAND, Sponsor(1, "A", str(tmp_path / "l.png")), "2025-2027")
    frames = list(sponsor_stories._frames(BRAND, items, None, seconds=4, fps=2))
    assert len(frames) == 8 and frames[0].size == (1080, 1920)
    assert frames[0].tobytes() != frames[-1].tobytes()          # osat tulevat esiin


async def test_drive_sync(tmp_path, monkeypatch):
    from lakeusbot.services import gdrive

    remote = {"a1": ("vayla_1_Ilmajoki.png", b"PNG1", "t1"), "a2": ("vayla_2_Stark.jpg", b"JPG", "t1"),
              "doc": ("Muistio", b"", "t1")}
    sub = {"s1": ("vayla_5_Ideapark.png", b"PNG5", "t1"), "s2": ("sopimus.pdf", b"PDF", "t1")}
    downloads = []

    async def list_files(self, folder_id=None):
        if folder_id == "LOGOT":
            return [{"id": k, "name": n, "modifiedTime": t, "mimeType": "image/png"} for k, (n, _, t) in sub.items()]
        return [{"id": k, "name": n, "modifiedTime": t,
                 "mimeType": "application/vnd.google-apps.document" if k == "doc" else "image/png"}
                for k, (n, _, t) in remote.items()] + [{"id": "LOGOT", "name": "LOGOT",
                                                        "mimeType": "application/vnd.google-apps.folder"}]

    async def download(self, file_id):
        downloads.append(file_id)
        return {**remote, **sub}[file_id][1]

    monkeypatch.setattr(gdrive.DriveFolder, "list_files", list_files)
    monkeypatch.setattr(gdrive.DriveFolder, "download", download)
    drive = gdrive.DriveFolder(None, "kansio", "avain.json")
    target = tmp_path / "isannat"
    (target).mkdir()
    (target / "vayla_9_kasin.png").write_bytes(b"oma")          # käsin lisätty: ei kosketa
    res = await drive.sync_to(target)
    assert sorted(res.downloaded) == ["sopimus.pdf", "vayla_1_Ilmajoki.png", "vayla_2_Stark.jpg",
                                      "vayla_5_Ideapark.png"] and res.skipped == ["Muistio"]   # alikansio mukana
    assert (target / "vayla_1_Ilmajoki.png").read_bytes() == b"PNG1"
    res = await drive.sync_to(target)                              # ei muutoksia: ei latauksia
    assert not res.changed and len(downloads) == 4
    del remote["a2"]
    remote["a1"] = ("vayla_1_Ilmajoki.png", b"PNG2", "t2")
    res = await drive.sync_to(target, sponsors.is_logo_name)       # vain logot: sopimus poistuu kopiosta
    assert res.downloaded == ["vayla_1_Ilmajoki.png"] and sorted(res.removed) == ["sopimus.pdf", "vayla_2_Stark.jpg"]
    assert (target / "vayla_9_kasin.png").exists() and not (target / "vayla_2_Stark.jpg").exists()
    assert set(json.loads((target / ".drive.json").read_text())) == {"vayla_1_Ilmajoki.png", "vayla_5_Ideapark.png"}


async def test_julkaisu_yhteistyo(db, now, tmp_path, monkeypatch):
    """/julkaisu formaatti:Yhteistyö: puuttuva kansio, esittelyvuoro ja viikkarin isäntä."""
    from lakeusbot import render
    from lakeusbot.cogs import social
    from lakeusbot.config import Config
    from lakeusbot.weekly_report import Host

    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("SPONSOR_LOGOS", str(tmp_path / "isannat"))
    config = Config.load(env_file="/nonexistent", require_token=False)
    calls = []

    async def fake_run(fn, *args):
        calls.append((fn.__name__, args))
        return stories.Story(b"x", "x.png", "teksti")

    monkeypatch.setattr(render, "run", fake_run)
    monkeypatch.setattr(social.Social, "brand", property(lambda self: BRAND))
    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=config, now=lambda: now, _session=None)
    cog.db = db
    cog._drive_synced, cog._picked_sponsor = None, None

    got, error = await cog.build_format("yhteistyo")
    assert got == [] and "kansiota ei ole vielä" in error

    (tmp_path / "isannat").mkdir()
    for name in ("vayla_1_Ilmajoki.png", "vayla_3_POP Pankki Lakeus.png"):
        _logo(tmp_path / "isannat" / name)
    got, error = await cog.build_format("yhteistyo")
    assert len(got) == 1 and calls[-1][1][1].hole == 1
    await db.set_setting(social.SPONSOR_LAST_KEY, "1")
    await cog.build_format("yhteistyo")
    assert calls[-1][1][1].hole == 3                                 # esittelyvuoro etenee
    await cog.build_format("yhteistyo", isanta="1")
    assert calls[-1][1][1].hole == 1
    cog.bot.config = dataclasses.replace(config, sponsor_annual="nimet")
    await cog.build_format("yhteistyo_vuosi")
    assert calls[-1][0] == "annual_story" and len(calls[-1][1][1]) == 2
    cog.bot.config = dataclasses.replace(config, sponsor_annual="laatikko")
    await cog.build_format("yhteistyo_vuosi")
    assert calls[-1][0] == "annual_post" and calls[-1][1][4] == "laatikko"

    row = SimpleNamespace(id="1", name="Ahonkylän viikkarit #11 ISÄNTÄNÄ: POP PANKKI LAKEUS", start_at=now, url="")
    res = SimpleNamespace(name=row.name)
    story, _ = await cog.weekly_host_story(row, res, hosts=[Host("POP Pankki Lakeus", 3)])
    assert story is not None and calls[-1][0] == "weekly_story" and calls[-1][1][1].hole == 3
    assert calls[-1][1][2].startswith("Ahonkylän viikkarit #11 ")
    story, reason = await cog.weekly_host_story(row, res, hosts=[Host("Tuntematon Oy", 7)])
    assert story is None and "logoa ei löytynyt" in reason


def test_web_card(tmp_path):
    _logo(tmp_path / "l.png")
    card = sponsor_stories.web_card(BRAND, Sponsor(3, "Pop Pankki Lakeus", str(tmp_path / "l.png")), "2025-2027")
    assert Image.open(io.BytesIO(card.data)).size == (1080, 1350)
    assert card.filename == "vayla_3_pop-pankki-lakeus_nettisivu.png" and "ratakumppanit" in card.caption


async def test_new_sponsor_reminder(db, now, tmp_path, monkeypatch):
    """Uusi logo kansiossa: muistutus ylläpidolle ladata kortti nettisivulle (ensimmäisellä kerralla vain kirjaus)."""
    from lakeusbot import render
    from lakeusbot.cogs import social
    from lakeusbot.config import Config

    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("SPONSOR_LOGOS", str(tmp_path))
    config = Config.load(env_file="/nonexistent", require_token=False)

    async def fake_run(fn, brand, s, period):
        return stories.Story(b"png", f"vayla_{s.hole}.png", "x")

    sent = []

    async def send_to(key, content=None, files=None):
        sent.append((key, content))
        return True

    monkeypatch.setattr(render, "run", fake_run)
    monkeypatch.setattr(social.Social, "brand", property(lambda self: BRAND))
    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=config, now=lambda: now, _session=None, send_to=send_to)
    cog.db = db
    cog._drive_synced = None
    _logo(tmp_path / "vayla_1_Ilmajoki.png")
    assert await cog.check_new_sponsors() == [] and sent == []         # ensimmäinen kerta: kirjataan
    _logo(tmp_path / "vayla_10_JuhaYlinen.png")
    assert await cog.check_new_sponsors() == ["Juha Ylinen"]
    assert sent[0][0] == "admin" and "Ratakumppanit" in sent[0][1]
    assert await cog.check_new_sponsors() == [] and len(sent) == 1     # vain kerran


def test_reel_frames(tmp_path):
    """Reels-video: alussa kuva ja lautapinta, lopussa radan ja seuran logot mustalla."""
    _logo(tmp_path / "l.png")
    _logo(tmp_path / "seura.png", color=(255, 205, 0, 255))
    brand = stories.Brand("Lakeus Disc Golf", logo_path=str(tmp_path / "seura.png"), course_logo=str(tmp_path / "seura.png"))
    frames = list(sponsor_stories.reel_frames(brand, Sponsor(3, "A", str(tmp_path / "l.png")), fps=1))
    assert len(frames) == 9 and frames[0].size == (1080, 1920)
    assert frames[-1].getpixel((5, 5)) == (0, 0, 0)                  # loppukuva mustalla
    assert frames[2].getpixel((5, 1900)) != (0, 0, 0)                 # lautapinta alussa


async def test_reels_saved_to_folder(db, now, tmp_path, monkeypatch):
    from lakeusbot import render
    from lakeusbot.cogs import social
    from lakeusbot.config import Config

    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("SPONSOR_LOGOS", str(tmp_path / "logot"))
    monkeypatch.setenv("SPONSOR_VIDEOS", str(tmp_path / "videot"))
    config = Config.load(env_file="/nonexistent", require_token=False)

    async def fake_run(fn, brand, s):
        return stories.Story(b"mp4", f"reel_{s.hole}.mp4", "teksti")

    monkeypatch.setattr(render, "run", fake_run)
    monkeypatch.setattr(social.Social, "brand", property(lambda self: BRAND))
    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=config, now=lambda: now, _session=None)
    cog.db, cog._drive_synced = db, None
    (tmp_path / "logot").mkdir()
    for name in ("vayla_1_A.png", "vayla_3_B.png"):
        _logo(tmp_path / "logot" / name)
    got, _ = await cog.build_format("yhteistyo_video")
    assert sorted(p.name for p in (tmp_path / "videot").iterdir()) == ["reel_1.mp4", "reel_3.mp4"]
    assert len(got) == 1 and "reel_3.mp4" in got[0].caption


def test_weekly_preview_story(tmp_path):
    """Viikkarin ennakko: ilmoittautuneet / maksimi, vapaat paikat, isäntä, tervetuloa ja linkki saatteessa."""
    _logo(tmp_path / "l.png")
    s = Sponsor(3, "Pop Pankki Lakeus", str(tmp_path / "l.png"))
    story = sponsor_stories.weekly_preview_story(BRAND, "Ahonkylän viikkarit", "su 14.6. klo 18.00", 41, 72, s,
                                                 "https://discgolfmetrix.com/123", animate=False)
    assert Image.open(io.BytesIO(story.data)).size == (1080, 1920)
    assert "ilmoittautuneena: 41, paikkoja vapaana: 31" in story.caption
    assert "(Maksimimäärä kisaajille on 72.)" in story.caption and "discgolfmetrix.com/123" in story.caption
    assert "Pop Pankki Lakeus" in story.caption and "Tervetuloa" in story.caption
    # ilman tietoja (isäntä ja ilmoittautuneet puuttuvat) tarina tehdään silti
    assert sponsor_stories.weekly_preview_story(BRAND, "Viikkari", "", None, None, animate=False).data[:4] == b"\x89PNG"


def test_results_story_with_host_logo(tmp_path):
    """Viikkarin tulostarinassa isännän logo kiitosrivin alla, nimen sijaan vain väylä."""
    from lakeusbot.weekly_report import Host

    _logo(tmp_path / "l.png")
    lines = stories._podium_lines([], ["Kiitos väyläisännälle!", "Väylä 3"], ["Ilmajoen kunta"], str(tmp_path / "l.png"))
    assert ("logo", str(tmp_path / "l.png"), "") in lines and ("host", "Väylä 3", "") in lines
    layer, bands = stories._rows_layer(BRAND, "Tulokset", "", 0, lambda n: lines)
    assert layer.size == (1080, 1920) and len(bands) >= 5
    assert Host("POP Pankki Lakeus", 3).text == "POP Pankki Lakeus (väylä 3)"


async def test_julkaisu_viikkari_ennakko(db, now, tmp_path, monkeypatch):
    from lakeusbot import render
    from lakeusbot.cogs import social
    from lakeusbot.config import Config
    from lakeusbot.weekly_report import Host

    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("SPONSOR_LOGOS", str(tmp_path))
    config = Config.load(env_file="/nonexistent", require_token=False)
    _logo(tmp_path / "vayla_3_PopPankkiLakeus.png")
    calls = []

    async def fake_run(fn, *args):
        calls.append((fn.__name__, args))
        return stories.Story(b"x", "x.png", "teksti")

    row = SimpleNamespace(id="555555", name="Ahonkylän viikkarit #5 ISÄNTÄNÄ: POP PANKKI LAKEUS", start_at=now,
                          url="https://discgolfmetrix.com/555555", registered=41, max_players=72, date_raw="")
    monkeypatch.setattr(render, "run", fake_run)
    monkeypatch.setattr(social.Social, "brand", property(lambda self: BRAND))
    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=config, now=lambda: now, _session=None)
    cog.db = db
    cog._drive_synced, cog._picked_sponsor = None, None

    async def no_rows(days):
        return []
    monkeypatch.setattr(cog, "home_competitions", no_rows)
    got, error = await cog.build_format("viikkari_ennakko")
    assert got == [] and "Tulevaa kotiradan viikkaria" in error

    async def rows(days):
        return [row]

    async def hosts(r, res):
        return [Host("POP Pankki Lakeus", 3)], []
    monkeypatch.setattr(cog, "home_competitions", rows)
    monkeypatch.setattr(cog, "is_home_weekly", lambda r: True)
    monkeypatch.setattr(cog, "weekly_hosts", hosts)
    got, _ = await cog.build_format("viikkari_ennakko")
    name, args = calls[-1]
    assert name == "weekly_preview_story" and args[3:5] == (41, 72) and args[5].hole == 3 and args[6] == row.url
    assert await cog.host_logo([Host("POP Pankki Lakeus", 3)]) == str(tmp_path / "vayla_3_PopPankkiLakeus.png")


def test_name_lines_keep_names_whole():
    names = ["Ilmajoen kunta", "Grillisepat", "POP Pankki Lakeus", "Hautala Service", "Ideapark Seinäjoki",
             "Stark Seinäjoki", "Kaivinkoneurakointi Juha Ylinen", "Palon Katsastus Oy"]
    lines = sponsor_stories.name_lines(names, 64)
    assert [n for line in lines for n in line] == names and len(lines) > 1


def test_annual_with_logo_panel(tmp_path):
    items = []
    for i in (1, 2, 3):
        _logo(tmp_path / f"l{i}.png")
        items.append(Sponsor(i, f"Isäntä {i}", str(tmp_path / f"l{i}.png")))
    items.append(Sponsor(4, "Ei logoa", str(tmp_path / "puuttuu.png")))
    parts = sponsor_stories.annual_items(BRAND, items, "2025-2027", layout="logot")
    assert len([p for p in parts if p.effect == "pop"]) == 3            # puuttuva logo jää pois
    story = sponsor_stories.annual_story(BRAND, items, "Rata", animate=False, layout="logot")
    for layout in ("nimet", "lista", "paneeli"):
        assert sponsor_stories.annual_story(BRAND, items, "Rata", animate=False, layout=layout).data[:4] == b"\x89PNG"
    assert Image.open(io.BytesIO(story.data)).size == (1080, 1920)


def test_recruit_story():
    story = sponsor_stories.recruit_story(BRAND, "info@seura.fi", "www.seura.fi", animate=False)
    assert Image.open(io.BytesIO(story.data)).size == (1080, 1920) and story.filename == "vaylaisannaksi.png"
    assert "info@seura.fi" in story.caption and "Lisätiedot: www.seura.fi" in story.caption
    assert "tuhansille" not in story.caption


def test_annual_light_post(tmp_path):
    items = []
    for i in (1, 12, 12, 18):
        _logo(tmp_path / f"l{i}{len(items)}.png")
        items.append(Sponsor(i, f"Isäntä {len(items)}", str(tmp_path / f"l{i}{len(items)}.png")))
    for variant in sponsor_stories.LIGHT_VARIANTS:
        post = sponsor_stories.annual_post(BRAND, items, "Rata", "2025-2027", variant)
        assert Image.open(io.BytesIO(post.data)).size == (1080, 1350)
        assert post.filename == f"vaylaisannat-{variant}.png" and "Isäntä 2" in post.caption


def test_recruit_video_poster(tmp_path):
    Image.new("RGB", (400, 500), (10, 10, 10)).save(tmp_path / "juliste.png")
    poster = sponsor_stories._poster_img(str(tmp_path / "juliste.png"))
    assert poster.width <= 1200 and sponsor_stories._poster_img(str(tmp_path / "puuttuu.png")) is None
    items = sponsor_stories.recruit_items(BRAND, "info@seura.fi")
    frames = list(sponsor_stories._frames(BRAND, items, None, seconds=6, fps=2, posters=(str(tmp_path / "juliste.png"),)))
    assert len(frames) == 12


def test_black_tail_no_crossfade():
    """Loppu: edellinen häipyy mustaan ennen kuin seuraava tulee esiin (ei päällekkäisiä siirtymiä)."""
    white = Image.new("RGB", (1080, 1920), (255, 255, 255))
    red = Image.new("RGB", (1080, 1920), (255, 0, 0))
    blue = Image.new("RGB", (1080, 1920), (0, 0, 255))
    f = sponsor_stories._black_tail
    hold = 1.0
    assert f(white, 0.0, 1.0, [red, blue], hold) is white
    for step in range(0, 80):
        t = 1.0 + step * 0.05
        px = f(white, t, 1.0, [red, blue], hold).getpixel((0, 0))
        assert not (px[0] > 0 and px[2] > 0 and px[1] == 0)            # punainen ja sininen eivät sekoitu
        assert not (px[1] > 0 and (px[0] < 255 or px[2] < 255) and px[0] != px[1])   # valkoinen ei sekoitu logoihin
    assert f(white, 1.0 + sponsor_stories._tail_length(2, hold), 1.0, [red, blue], hold).getpixel((0, 0)) == (0, 0, 255)


def test_recruit_frames_parts(tmp_path):
    """Osa 1 → osa 2 samalla kuvalla, sitten musta: aallot vain mustissa logo-osissa."""
    Image.new("RGBA", (300, 200), (255, 200, 0, 255)).save(tmp_path / "aalto.png")
    items = sponsor_stories.recruit_items(BRAND, "info@seura.fi", "www.seura.fi")
    frames = list(sponsor_stories.recruit_frames(BRAND, items, None, waves=str(tmp_path / "aalto.png"), seconds=15, fps=2))
    assert len(frames) == 30
    assert frames[2].getpixel((1080 - 20, 1500)) != (255, 200, 0)     # osa 1: ei aaltoja kuvassa
    assert frames[-1].getpixel((1080 - 20, 1500))[0] > 200           # osa 3: aallot mustalla
    assert frames[-1].getpixel((5, 5)) == (0, 0, 0)
    story = sponsor_stories.recruit_story(BRAND, "info@seura.fi", "www.seura.fi", animate=False,
                                          waves=str(tmp_path / "aalto.png"))
    assert story.data[:4] == b"\x89PNG"


def test_shared_hole(tmp_path):
    """Saman väylän isännät yhdessä: nimet "A ja B", logot vierekkäin, otsikko monikossa."""
    _logo(tmp_path / "vayla_12_Palon Katsastus.png", color=(230, 90, 30, 255))
    _logo(tmp_path / "vayla_12_Lännen Autokatsastus.png", color=(0, 120, 110, 255))
    _logo(tmp_path / "vayla_18_Lakka.png")
    folder = sponsors.load_sponsors(tmp_path)
    assert len(folder.sponsors) == 3
    holes = folder.holes
    assert [(s.hole, s.many) for s in holes] == [(12, True), (18, False)]
    assert holes[0].name == "Lännen Autokatsastus ja Palon Katsastus"
    assert sponsors.find_sponsor(holes, "Palon Katsastus", 12) is holes[0]
    assert sponsors.pick(holes, "12") is holes[0]
    one = sponsor_stories._load_logo(folder.sponsors[0].logo)
    both = sponsor_stories._load_logo(holes[0].logo)
    assert both.width > one.width * 1.5 or both.height > one.height * 1.5
    assert sponsors.feature_caption(holes[0], "Rata", "Seura", "2025-2027").startswith("Väyläisännät 2025–2027:")
    story = sponsor_stories.feature_story(BRAND, holes[0], "Rata", "2025-2027", animate=False)
    assert story.data[:4] == b"\x89PNG"
