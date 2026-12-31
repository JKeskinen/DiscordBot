"""Kisapäivän julkaisut: aamun tsemppi ja illan PDGA-tulokset."""
from datetime import date
from zoneinfo import ZoneInfo

from lakeusbot.cogs.competition_day import discord_text
from lakeusbot.models import CompetitionResults, Kind, ResultRow
from lakeusbot.services.competition_day import (
    CONTINUE_CHEER,
    TOMORROW_CHEER,
    competitions_on,
    evening_caption,
    missing_results,
    morning_caption,
    morning_competitions,
    result_block,
)
from lakeusbot.services.metrix_activity import parse_activity
from lakeusbot.stories import Brand, competition_evening_story, competition_morning_story

from .test_club_week import row

TZ = ZoneInfo("Europe/Helsinki")
FRI, SAT = date(2026, 12, 11), date(2026, 12, 12)

PAGE = "<table>" + "".join([
    # Kaksipäiväinen PDGA-kisa: kierros 1 perjantaina, kierros 2 lauantaina
    row(1, "Harri Paavola", "Lakeus Open &rarr; Kierros 1", 701, "pelaa:", "11.12.2026 10:00"),
    row(2, "Janne Sinisalmi", "Lakeus Open &rarr; Kierros 1", 701, "pelaa:", "11.12.2026 10:00"),
    row(1, "Harri Paavola", "Lakeus Open &rarr; Kierros 2", 702, "pelaa:", "12.12.2026 10:00"),
    row(2, "Janne Sinisalmi", "Lakeus Open &rarr; Kierros 2", 702, "pelaa:", "12.12.2026 10:00"),
    # Viikkari perjantaina
    row(3, "Touko Sinisalmi", "FGK viikkarit &rarr; vko 50", 703, "pelaa:", "11.12.2026 18:00"),
]) + "</table>"


def results(comp_id, *rows):
    return CompetitionResults(comp_id, "Lakeus Open", [ResultRow(*r) for r in rows])


def test_competitions_on_first_day_and_continues():
    acts = parse_activity(PAGE, TZ)
    fri = {c.name: c for c in competitions_on(acts, FRI)}
    assert set(fri) == {"Lakeus Open", "FGK viikkarit"}
    open_ = fri["Lakeus Open"]
    assert open_.round_ids == ["701"] and open_.round_name == "Kierros 1"
    assert open_.first_day and open_.continues
    assert list(open_.players.values()) == ["Harri Paavola", "Janne Sinisalmi"]

    sat = competitions_on(acts, SAT)
    assert [c.name for c in sat] == ["Lakeus Open"]
    assert not sat[0].first_day and not sat[0].continues
    assert morning_competitions(sat) == []          # lauantain tsempit tulivat perjantai-iltana


def test_morning_caption_lists_players_and_forecast():
    comps = competitions_on(parse_activity(PAGE, TZ), FRI)
    comps[0].kind, comps[0].city, comps[0].forecast = Kind.PDGA, "Seinäjoki", "-3 °C, pilvistä"
    text = morning_caption(comps)
    assert text.startswith("Onnea kisaan!")
    assert "Lakeus Open klo 10:00" in text
    assert "PDGA-kisa · Seinäjoki · -3 °C, pilvistä" in text
    assert "Touko Sinisalmi" in text


def test_round_result_when_competition_continues():
    comp = competitions_on(parse_activity(PAGE, TZ), FRI)[0]
    res = results("701", (2, "Janne Sinisalmi", "MA3", "58", "+4", "2"), (5, "Harri Paavola", "MA3", "56", "+2", "1"),
                  (1, "Muu Pelaaja", "MA3", "50", "-4", "99"))
    block = result_block(comp, res)
    assert not block.final
    assert block.title == "Lakeus Open · Kierros 1"
    assert [(p.label, p.to_par) for p in block.players] == [("Harri Paavola", "+2"), ("Janne Sinisalmi", "+4")]
    assert block.cheers == [CONTINUE_CHEER, TOMORROW_CHEER]
    assert block.congrats == []


def test_final_result_uses_total_and_congratulates_podium():
    comp = competitions_on(parse_activity(PAGE, TZ), SAT)[0]
    total = results("700", (1, "Harri Paavola", "MA3", "110", "+2", "1"), (7, "Janne Sinisalmi", "MA3", "118", "+10", "2"))
    block = result_block(comp, results("702"), total)
    assert block.final
    assert [p.label for p in block.players] == ["1. Harri Paavola (MA3)", "7. Janne Sinisalmi (MA3)"]
    assert block.cheers == ["Hienoa tekemistä kaikilta!"]
    assert block.congrats == ["Onnittelut luokkavoitosta Harri Paavola!"]


def test_final_single_player_and_second_place():
    comp = competitions_on(parse_activity(PAGE, TZ), SAT)[0]
    comp.players.pop("2")
    block = result_block(comp, results("702", (2, "Harri Paavola", "MA3", "56", "+2", "1")))
    assert block.cheers == []
    assert block.congrats == ["Onnittelut 2. sijasta!"]
    text = evening_caption([block])
    assert text.count("Harri Paavola") == 1 and text.count("MA3") == 1


def test_final_single_player_without_podium():
    comp = competitions_on(parse_activity(PAGE, TZ), SAT)[0]
    comp.players.pop("2")
    block = result_block(comp, results("702", (5, "Harri Paavola", "MA3", "56", "+2", "1")))
    assert block.cheers == ["Hienoa tekemistä!"]
    assert block.congrats == []


def test_missing_results_and_no_results():
    comp = competitions_on(parse_activity(PAGE, TZ), FRI)[0]
    assert missing_results(comp, None) == ["Harri Paavola", "Janne Sinisalmi"]
    assert missing_results(comp, results("701", (1, "Harri Paavola", "MA3", "56", "+2", "1"))) == ["Janne Sinisalmi"]
    assert result_block(comp, None) is None


def test_stories_render():
    brand = Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", "", "", "", "", "", "")
    comps = competitions_on(parse_activity(PAGE, TZ), FRI)
    morning = competition_morning_story(brand, comps, FRI, animate=False)
    assert morning.data[:4] == b"\x89PNG" and morning.filename == "onnea-kisaan.png"
    block = result_block(comps[0], results("701", (2, "Harri Paavola", "MA3", "56", "+2", "1")))
    evening = competition_evening_story(brand, [block], FRI, animate=False)
    assert evening.data[:4] == b"\x89PNG"
    assert "Tsempit huomisen kierrokselle!" in evening.caption


def test_discord_text():
    assert discord_text("Rivi\n\n#frisbeegolf #discgolf") == "Rivi"


def test_upcoming_competitions_and_story():
    from lakeusbot.services.competition_day import morning_caption, upcoming_competitions, UPCOMING_TITLE, UPCOMING_CHEER

    acts = parse_activity(PAGE, TZ)
    comps = upcoming_competitions(acts, date(2026, 12, 10))
    assert [(c.name, c.start_at.day) for c in comps] == [("Lakeus Open", 11), ("FGK viikkarit", 11), ("Lakeus Open", 12)]
    text = morning_caption(comps, "", UPCOMING_TITLE, UPCOMING_CHEER, with_date=True)
    assert "Lakeus Open pe 11.12. klo 10:00" in text and text.endswith(f"{UPCOMING_CHEER} 🥏")
    from lakeusbot.stories import competition_upcoming_story
    brand = Brand.from_config("Lakeus Disc Golf", "#ffcd00", "")
    assert competition_upcoming_story(brand, comps, date(2026, 12, 10), animate=False).data[:4] == b"\x89PNG"


def test_series_event_name():
    page = "<table>" + row(2, "Janne Sinisalmi", "Karvalakki tour 2026-2027 &rarr; Korsholm open 2026 &rarr; Round 2",
                           800, "pelasi kierroksen: +10", "22.11.2026 08:54") + "</table>"
    comp = competitions_on(parse_activity(page, TZ), date(2026, 11, 22))[0]
    assert comp.name == "Korsholm open 2026" and comp.round_name == "Round 2"


def test_rows_animation(tmp_path):
    """Tulostarinan video: kuva ensin kirkkaana, tekstit tulevat esiin rivi kerrallaan."""
    from PIL import Image

    from lakeusbot import stories

    Image.new("RGB", (1200, 2000), (40, 120, 200)).save(tmp_path / "talvi.jpg")
    brand = Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    comps = competitions_on(parse_activity(PAGE, TZ), FRI)
    layer, bands = stories._rows_layer(brand, "Onnea kisaan!", "pe 11.12.", len(comps),
                                       lambda n: stories._morning_lines(comps[:n]))
    assert len(bands) > 5 and all(y0 < y1 for y0, y1 in bands)
    frames = list(stories._rows_frames(brand, layer, bands, FRI, seconds=8, fps=2))
    assert len(frames) == 16
    first, last = frames[0].convert("RGB"), frames[-1].convert("RGB")
    assert first.getpixel((540, 1000))[2] > 150           # alussa kuva kirkkaana
    assert last.getpixel((540, 1000))[2] < first.getpixel((540, 1000))[2]   # lopussa tummennettu


def test_split_by_kind():
    from lakeusbot.services.competition_day import split_by_kind

    comps = competitions_on(parse_activity(PAGE, TZ), FRI)
    comps[0].kind = Kind.PDGA
    assert [(name, [c.name for c in group]) for name, group in split_by_kind(comps)] == [
        ("PDGA-kisat", ["Lakeus Open"]), ("Viikkokisat", ["FGK viikkarit"])]


def test_finished_events_for_points():
    from lakeusbot.services.competition_day import finished_events

    page = "<table>" + "".join([
        row(1, "Harri Paavola", "Lakeus Open &rarr; Kierros 1", 701, "pelasi kierroksen: +2", "11.12.2026 10:00"),
        row(1, "Harri Paavola", "Lakeus Open &rarr; Kierros 2", 702, "pelasi kierroksen: +1", "12.12.2026 10:00"),
        row(3, "Touko Sinisalmi", "FGK viikkarit &rarr; vko 50", 703, "pelasi kierroksen: E", "11.12.2026 18:00"),
        row(3, "Touko Sinisalmi", "FGK viikkarit &rarr; vko 51", 704, "pelasi kierroksen: -1", "18.12.2026 18:00"),
        row(2, "Janne Sinisalmi", "FGK viikkarit &rarr; vko 52", 705, "pelaa:", "25.12.2026 18:00"),
    ]) + "</table>"
    acts = parse_activity(page, TZ)
    # Lauantaina kisa on vielä kesken: mitään ei kirjata
    assert [e.round_ids for e in finished_events(acts, SAT)] == [["703"]]   # Lakeus Open vielä kesken
    evs = finished_events(acts, date(2026, 12, 20))
    assert [(e.name, e.round_ids) for e in evs] == [("Lakeus Open", ["701", "702"]), ("FGK viikkarit", ["703"]),
                                                    ("FGK viikkarit", ["704"])]
    assert evs[0].players == {"1": "Harri Paavola"}
    # Pelkkä ilmoittautuminen ei tuo pisteitä
    assert all(e.round_ids != ["705"] for e in finished_events(acts, date(2026, 12, 30)))


class WeeklyHttp:
    async def get_text(self, url):
        return '{"Competition": {"ID": 900, "Name": "Muu viikkari", "Type": "8"}}'


async def test_sync_points_records_feed_results(db, now):
    """Pisteet kirjataan syötteestä, vaikka kisa ei ole kisalistoilla, eikä toista kertaa."""
    from types import SimpleNamespace
    from unittest.mock import patch

    from lakeusbot.cogs import competition_day as cd
    from lakeusbot.jobs import Jobs

    page = "<table>" + row(3, "Touko Sinisalmi", "Muu viikkari &rarr; vko 48", 900, "pelasi kierroksen: -2",
                           "28.11.2026 18:00") + "</table>"
    acts = parse_activity(page, TZ)
    sent = []

    async def send_to(key, *, content=None, embeds=None, files=None):
        sent.append((key, content))
        return True

    bot = SimpleNamespace(db=db, config=SimpleNamespace(timezone=TZ, club_name="Lakeus", comp_morning_hour=None,
                                                         comp_evening_hour=None),
                          now=lambda: now, metrix=SimpleNamespace(configured=False), send_to=send_to,
                          http_client=WeeklyHttp())
    jobs = Jobs.__new__(Jobs)
    jobs.bot, jobs.db = bot, db
    bot.get_cog = lambda name: jobs if name == "Jobs" else None
    cog = cd.CompetitionDay.__new__(cd.CompetitionDay)
    cog.bot, cog.db = bot, db

    async def fake_results(self, comp_id):
        return CompetitionResults(comp_id, "Muu viikkari", [ResultRow(1, "Touko Sinisalmi", "MA3", "50", "-2", "3")])

    with patch.object(cd.CompetitionDay, "_results", fake_results):
        assert await cog.sync_points(acts, force=True) == 1
        assert await cog.sync_points(acts, force=True) == 0
    [res] = await db.club_results_between(None, None)
    assert (res.name, res.place, res.competition_id) == ("Touko Sinisalmi", 1, "900")
    # Voitosta pieni viesti tuloskanavalle, vain kerran (toinen ajo ei kirjaa uutta tulosta)
    wins = [c for k, c in sent if k == "results" and c and c.startswith("Upea voitto!")]
    assert len(wins) == 1 and "Touko Sinisalmi voitti luokan MA3" in wins[0]


def test_background_video_is_saved_and_reused(tmp_path, monkeypatch):
    """Taustavideo lasketaan kerran ja tallennetaan; seuraava video lukee sen valmiina."""
    from PIL import Image

    from lakeusbot import stories

    if not stories._ffmpeg():
        return
    monkeypatch.setenv("VIDEO_CACHE_DIR", str(tmp_path / "cache"))
    Image.new("RGB", (600, 1000), (40, 120, 200)).save(tmp_path / "talvi.jpg")
    brand = Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    photo = str(tmp_path / "talvi.jpg")
    first = list(stories.background_frames(brand, photo, "puolipilvi", 1, 4))
    path = stories.background_path(brand, photo, "puolipilvi", 1, 4)
    assert len(first) == 4 and path.is_file()

    def fail(*a, **k):
        raise AssertionError("tausta laskettiin uudelleen")

    monkeypatch.setattr(stories, "_render_background", fail)
    again = list(stories.background_frames(brand, photo, "puolipilvi", 1, 4))
    assert len(again) == 4 and again[0].size == (1080, 1920)
    assert abs(again[0].getpixel((540, 960))[2] - first[0].getpixel((540, 960))[2]) < 12


def test_story_photos_per_kind(tmp_path, monkeypatch):
    """STORY_PHOTOS: aktiivisuustarinalle oma kuva, tulostarinoille oma."""
    from PIL import Image

    from lakeusbot import stories

    for n, c in (("talvi.jpg", (10, 10, 10)), ("taivas.jpg", (0, 0, 250)), ("kori.jpg", (250, 0, 0))):
        Image.new("RGB", (300, 500), c).save(tmp_path / n)
    brand = Brand.from_config("Lakeus", "#ffcd00", "", str(tmp_path / "talvi.jpg"),
                              story_photos=f"aktiivisuus={tmp_path / 'taivas.jpg'},tulokset={tmp_path / 'kori.jpg'},"
                                           f"kisat={tmp_path / 'puuttuu.jpg'}")
    assert dict(brand.story_photos) == {"aktiivisuus": str(tmp_path / "taivas.jpg"), "tulokset": str(tmp_path / "kori.jpg")}
    used = []
    monkeypatch.setattr(stories, "_photo_greeting_frames", lambda b, g, photo, *a, **k: used.append(photo) or iter(()))
    monkeypatch.setattr(stories, "encode_video", lambda frames, **k: (b"", "mp4"))
    comps = competitions_on(parse_activity(PAGE, TZ), FRI)
    stories.competition_upcoming_story(brand, comps, FRI)
    stories.competition_morning_story(brand, comps, FRI)
    assert used == [str(tmp_path / "taivas.jpg"), str(tmp_path / "talvi.jpg")]   # kisat: puuttuva kuva -> kauden kuva


def test_story_photos_folder_and_random(tmp_path):
    from PIL import Image
    from lakeusbot import stories
    (tmp_path / "taivas").mkdir()
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        Image.new("RGB", (10, 10)).save(tmp_path / "taivas" / name)
    brand = stories.Brand.from_config("x", "", "", "", "", "", "", "", "",
                                      story_photos=f"aktiivisuus={tmp_path / 'taivas'}")
    assert len(brand.story_photos) == 3
    picked = {stories._story_photo(brand, "aktiivisuus") for _ in range(60)}
    assert len(picked) > 1                        # kuva vaihtuu julkaisusta toiseen
    assert stories._story_photo(brand, "tulokset") is None    # ei omia eikä kauden kuvia


def test_discord_text_drops_emojis_and_hashtags():
    from lakeusbot.cogs.competition_day import discord_text
    caption = "☀️ Loistava keli tänään!\n🌅 Aurinko laskee 15.02\n\n\n🥏\n#frisbeegolf #lakeus"
    assert discord_text(caption) == "Loistava keli tänään!\nAurinko laskee 15.02"


async def test_warm_backgrounds_skips_greeting_with_saavideo(tmp_path, monkeypatch):
    """Kun saavideo on käytössä, yöllä ei lasketa kelitervehdyksen taustoja (muiden tarinoiden kyllä)."""
    from datetime import datetime
    from types import SimpleNamespace

    from lakeusbot import render
    from lakeusbot.cogs import competition_day as cd

    exe = tmp_path / "saavideo.exe"
    exe.write_bytes(b"")
    calls = []

    async def fake_run(fn, *args):
        calls.append(args[3])           # greeting_limit
        return 0

    class Db:
        def __init__(self):
            self.s = {}

        async def get_setting(self, key):
            return self.s.get(key)

        async def set_setting(self, key, value):
            self.s[key] = value

    monkeypatch.setattr(render, "run", fake_run)
    for setting, expected in ((str(exe), 0), ("off", cd.GREETING_WARM_PER_NIGHT)):
        cog = cd.CompetitionDay.__new__(cd.CompetitionDay)
        social = SimpleNamespace(brand=Brand("Lakeus Disc Golf"))
        cog.db = Db()
        cog.bot = SimpleNamespace(now=lambda: datetime(2026, 12, 22, 23, 30), config=SimpleNamespace(saavideo=setting),
                                  get_cog=lambda name: social)
        await cog.warm_backgrounds()
        assert calls[-1] == expected
