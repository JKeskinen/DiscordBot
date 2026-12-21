"""Seuran pistekisa, onnittelut ja Instagram-tarinat."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from PIL import Image

from lakeusbot import formatting as fmt
from lakeusbot import stories
from lakeusbot.cogs.social import course_matches
from lakeusbot.db import ClassInfo, CompRow
from lakeusbot.models import Kind
from lakeusbot.scoring import ClubResult, period_start, points_for, standings
from lakeusbot.services import fgr
from lakeusbot.services.weather import Forecast, parse_forecast

from .conftest import TZ, sample

BRAND = stories.Brand("Lakeus Disc Golf")


def result(mid, name, place, kind=Kind.VIIKKOKISA, comp="c1", cls="MA3", played_at=None) -> ClubResult:
    return ClubResult(mid, name, comp, f"Kisa {comp}", kind, cls, place, "-3", played_at)


# ------------------------------------------------------------------ #
# Pisteytys
# ------------------------------------------------------------------ #
def test_points():
    assert points_for(1, Kind.VIIKKOKISA) == 6
    assert points_for(3, Kind.PARIKISA) == 3
    assert points_for(7, Kind.VIIKKOKISA) == 1
    assert points_for(None, Kind.VIIKKOKISA) == 1
    assert points_for(1, Kind.PDGA) == 12


def test_standings_order():
    table = standings([
        result("a", "Aino", 1), result("b", "Bertta", 7), result("b", "Bertta", 2, comp="c2"),
        result("c", "Cecilia", 1, comp="c2"),
    ])
    # Aino 6, Cecilia 6 (yhtä monta voittoa -> nimen mukaan), Bertta 1 + 4 = 5
    assert [(s.name, s.points) for s in table] == [("Aino", 6), ("Cecilia", 6), ("Bertta", 5)]
    assert table[2].played == 2 and table[2].podiums == 1


def test_period_start(now):
    since, label = period_start("viikko", now)
    assert since.weekday() == 0 and since <= now and label == "viikko 49"
    assert period_start("kuukausi", now) == (datetime(2026, 12, 1, tzinfo=TZ), "joulukuu 2026")
    assert period_start("kausi", now)[0] == datetime(2026, 1, 1, tzinfo=TZ)


# ------------------------------------------------------------------ #
# Tietokanta
# ------------------------------------------------------------------ #
async def test_club_results(db, now):
    ts = int(now.timestamp())
    r = result("111", "Aino", 1, played_at=ts)
    assert await db.add_club_result(r) is True
    assert await db.add_club_result(r) is False          # sama tulos vain kerran
    await db.add_club_result(result("111", "Aino", 5, comp="old", played_at=ts - 60 * 86400))
    got = await db.club_results_between(now - timedelta(days=7), None)
    assert [g.competition_id for g in got] == ["c1"]

    await db.set_player(42, metrix="111")
    assert await db.discord_ids_for(["111", "999"]) == {"111": "42"}


def test_highlight_texts():
    """Voitto ja holari pieninä viesteinä (Juho 20.12.2026): osakisan nimi, paikka, päivä ja linkki."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from lakeusbot.db import CompRow
    row = CompRow(id="3700001", name="KINKKUKISA 2026 → Kauhajoen kinkkukisa", url="https://discgolfmetrix.com/3700001",
                  tier="", kind=Kind.VIIKKOKISA, series="", start_at=datetime(2026, 12, 20, 10, tzinfo=ZoneInfo("Europe/Helsinki")),
                  end_at=None, date_raw="", course="", region="Etelä-Pohjanmaa", city="Kauhajoki", players=None,
                  registration_status="", reg_opens_at=None, reg_closes_at=None, max_players=None, registered=None,
                  tjing_url="")
    ace = fmt.highlight_text(row, "Matti Meikäläinen", aces=[7])
    assert ace == ("Upea holari väylällä 7! Matti Meikäläinen, Kauhajoen kinkkukisa, Kauhajoki su 20.12.2026\n"
                   "<https://discgolfmetrix.com/3700001>")
    win = fmt.highlight_text(row, "Maija Esimerkki", won_class="MA3", mention="<@42>")
    assert win.startswith("Upea voitto! Maija Esimerkki <@42> voitti luokan MA3: Kauhajoen kinkkukisa, Kauhajoki su 20.12.2026")
    assert "→" not in ace + win
    assert fmt.highlight_text(row, "A", aces=[3, 7]).startswith("Upea holari väylillä 3 ja 7! A,")


# ------------------------------------------------------------------ #
# Tarinat
# ------------------------------------------------------------------ #
def _size(data: bytes) -> tuple[int, int]:
    import io

    return Image.open(io.BytesIO(data)).size


def _comp(i: int, start: datetime) -> CompRow:
    return CompRow(
        str(i), f"Ahonkylän viikkari #{i}", f"https://discgolfmetrix.com/{i}", "Weekly", Kind.VIIKKOKISA, "",
        start, None, "", "Ahonkylä Disc Golf → Kevät 2024", "Etelä-Pohjanmaa", "Ilmajoki", None, "",
        None, None, 40, 12, "", [ClassInfo("MA3", "", None, 5)],
    )


def test_upcoming_story(now):
    comps = [_comp(i, now + timedelta(days=i)) for i in range(1, 7)]
    story = stories.upcoming_story(BRAND, "Ahonkylä Disc Golf", comps)
    assert _size(story.data) == (1080, 1920)
    assert story.caption.count("Ilmoittaudu:") == stories.MAX_UPCOMING
    assert "https://discgolfmetrix.com/1" in story.caption


def test_event_story():
    story = stories.event_story(BRAND, "Ahonkylän talkoot", "la 12.12. klo 10", "Ahonkylä", "Kahvia tarjolla.")
    assert _size(story.data) == (1080, 1920)
    assert story.caption.startswith("📣 Ahonkylän talkoot") and "📍 Ahonkylä" in story.caption


def test_greeting_texts():
    nice = Forecast("Seinäjoki", temperature=8, wind=3, symbol=1)
    g = stories.greeting_texts("Ahonkylä", False, nice, None, ["Honkakylä"], reason="talvikausi",
                               sun=("09.44", "14.56", "12.56"))
    assert g.nice and (g.title, g.sub) == ("Hyvä keli kiekoille!", "Poutaa ja tyyntä")   # kiinni: ei "tervetuloa"
    assert g.list_title == "Suuntaa lähiradoille heittämään:"          # ei enää "rata on kiinni" -riviä
    assert g.items == ("Ahonkylä (SULJETTU)", "Honkakylä") and g.sun == ("09.44", "14.56", "12.56")
    g = stories.greeting_texts("Ahonkylä", True, nice, None, ["Honkakylä"], next_comp="Viikkari",
                               daylight="Aurinko laskee 15.02, joten aloita heitot 13.02", sun=("09.40", "15.02", "13.02"))
    assert g.nice and g.title == "Loistava keli kiekoille!" and g.items == ("Viikkari",)
    caption = stories.greeting_caption(BRAND, g)
    assert "Aloita kierros viimeistään klo 13.02" in caption


def test_weather_levels():
    """Kelin tasot (Juho 8.12.2026): case 1 loistava, 2 epävakaa, 3 paska keli, 4 myrsky ja välitasot."""
    from lakeusbot.services.weather import Hour, WeatherLimits

    def level(temp, wind, symbol, **lim):
        return Forecast("x", temperature=temp, wind=wind, symbol=symbol).level(WeatherLimits(**lim) if lim else None)

    def day(symbols, temp=8.0, wind=3.0):
        hours = [Hour(h, temp, wind, s, 0.5 if s not in (1, 2, 3) else 0.0) for h, s in zip(range(9, 19), symbols)]
        return Forecast("x", temperature=temp, wind=wind, hours=hours, span=(9, 18)).level()

    assert level(22, 2, 1) == "taydellinen"
    assert level(22, 2, 2) == "loistava"               # puolipilvistä: ei täydellinen
    assert level(-3, 2, 1) == "loistava"
    assert level(-12, 2, 1) == "pakkanen"
    assert level(32, 2, 1) == "helle"
    assert level(5, 6, 3) == "tuulinen"
    assert level(5, 9, 3) == "paska"                   # tuulista
    assert level(5, 2, 92) == "sumu"
    assert level(-3, 3, 52) == "lumi"
    assert level(1, 3, 72) == "paska"                  # räntää
    assert level(1, 3, 22) == "paska"                  # kylmä sade
    assert level(10, 12, 1) == "myrsky" and level(20, 2, 63) == "myrsky"
    assert level(-16, 1, 1) is None                    # liian kylmä
    assert level(-16, 1, 1, min_temp=-20) == "pakkanen"
    assert day([2, 2, 21, 21, 2, 2, 3, 3, 3, 3]) == "epavakaa"       # kuuroja osan päivää
    assert day([31, 31, 31, 32, 32, 3, 3, 3, 31, 31]) == "paska"    # sadetta suurimman osan päivää

    texts = {k: stories.OPEN_TEXTS[k] for k in ("loistava", "epavakaa", "paska", "myrsky")}
    assert texts["epavakaa"][1] == "Varaudu sateen vaaraan"
    assert texts["paska"] == ("Keli on asennekysymys", "Muista pukeutua oikein")
    assert not any("sontsa" in t for pair in stories.OPEN_TEXTS.values() for t in pair)
    storm = stories.greeting_texts("Ahonkylä", False, Forecast("x", 5, 14, 0, 1), None, ["Honkakylä"],
                                   sun=("09.44", "14.56", "12.56"))
    assert storm.nice and storm.title == "Älä lähde radalle" and not storm.items and not storm.sun
    assert not stories.greeting_texts("Ahonkylä", True, Forecast("x", -20, 2, 0, 1), None, []).nice


def test_sunset():
    from datetime import date

    from lakeusbot.services.sun import daylight_note, sunset

    s = sunset(date(2026, 12, 5), 62.79, 22.84, TZ)
    assert 14 * 60 + 50 <= s.hour * 60 + s.minute <= 15 * 60 + 10                       # noin klo 15 Seinäjoella
    s = sunset(date(2026, 6, 21), 62.79, 22.84, TZ)
    assert s.hour in (23, 0)
    note = daylight_note(date(2026, 12, 5), 62.79, 22.84, TZ)
    assert note.startswith("Aurinko laskee ") and ", joten aloita heitot 1" in note
    assert sunset(date(2026, 6, 21), 69.9, 27.0, TZ) is None                            # yötön yö Utsjoella
    from lakeusbot.services.sun import sun_times
    rise, down, start = sun_times(date(2026, 12, 8), 62.79, 22.84, TZ)
    assert "09.30" <= rise <= "10.00" and "14.45" <= down <= "15.10" and start < down
    assert sun_times(date(2026, 6, 21), 69.9, 27.0, TZ) == ("", "", "")


def test_greeting_video_frames():
    g = stories.greeting_texts("Ahonkylä", False, Forecast("x", 8, 3, 0, 1), None, ["Honkakylä", "Kalajärvi"], footer="lähde: x")
    frames = list(stories.greeting_frames(BRAND, g, seconds=1, fps=4))
    assert len(frames) == 4 and frames[0].size == (1080, 1920)
    data, ext = stories.encode_video(iter(frames), fps=4)
    assert ext in ("mp4", "gif") and len(data) > 1000
    assert "lähde: x" in stories.greeting_caption(BRAND, g)


def test_photo_background(tmp_path):
    Image.new("RGB", (1600, 1200), (250, 250, 250)).save(tmp_path / "rata.jpg")
    (tmp_path / "muistiinpano.txt").write_text("ei kuva")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    assert brand.photos == (str(tmp_path / "rata.jpg"),)
    img = stories._canvas(brand)
    assert img.size == (1080, 1920)
    assert max(img.getpixel((540, 1000))) < 120      # valkoinen kuva tummennettu tekstin alle
    frames = list(stories.greeting_frames(brand, stories.Greeting("Otsikko", "ala"), seconds=1, fps=2))
    assert len(frames) == 2 and frames[1].size == (1080, 1920)      # zoomaus ei muuta kokoa
    assert stories.find_photos("") == ()


def test_own_template(tmp_path):
    Image.new("RGB", (1080, 1920), (10, 80, 160)).save(tmp_path / "pohja.png")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", "", str(tmp_path / "pohja.png"))
    img = stories._canvas(brand)
    assert img.getpixel((540, 200)) == (10, 80, 160)        # pohja sellaisenaan, ei logoa eikä tummennusta
    assert stories.Brand.from_config("x", "", "", "", str(tmp_path / "puuttuu.png")).template == ""


def test_forecast_url_latlon():
    from lakeusbot.services.weather import forecast_url

    assert "latlon=62.7500%2C22.6200" in forecast_url("Seinäjoki", (62.75, 22.62))
    assert "place=Sein" in forecast_url("Seinäjoki")


def test_weather_effects():
    from lakeusbot.weather_fx import SKIES, WeatherEffect, sky_for_symbol

    assert [sky_for_symbol(s) for s in (1, 2, 3, 32, 52, 92, None)] == [
        "aurinko", "puolipilvi", "pilvi", "sade", "lumi", "sumu", "puolipilvi"]
    for sky in SKIES:
        layer = WeatherEffect(sky).layer(1.5)
        assert layer.size == (1080, 1920) and layer.mode == "RGBA"
        assert layer.getchannel("A").getextrema()[1] > 0          # jotain näkyy


def test_greeting_with_photo_timeline(tmp_path):
    Image.new("RGB", (1200, 2000), (240, 240, 240)).save(tmp_path / "rata.jpg")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    g = stories.greeting_texts("Ahonkylä", True, Forecast("x", 8, 3, 0, 1), None, [])
    assert g.sky == "aurinko"
    frames = list(stories.greeting_frames(brand, g, seconds=4, fps=5))
    # Alussa kuva näkyy kirkkaana, lopussa se on tummennettu tekstien alle.
    assert sum(frames[0].getpixel((540, 1000))) > sum(frames[-1].getpixel((540, 1000))) + 200


def test_course_matches():
    assert course_matches("Ahonkylä Disc Golf → Kevät 2024", "Ahonkylä Disc Golf")
    assert not course_matches("Joupin frisbeegolfrata", "Ahonkylä Disc Golf")
    assert not course_matches("Mikä tahansa", "")


# ------------------------------------------------------------------ #
# Sää ja frisbeegolfradat.fi
# ------------------------------------------------------------------ #
def test_parse_forecast(now):
    fc = parse_forecast(sample("fmi_forecast.xml"), "Seinäjoki", now, TZ)
    # Vain klo 9–18: 21:n sadetta ja 7:n pakkasta ei lasketa
    assert fc.temperature == 7.2 and fc.wind == 6.1
    assert fc.symbol == 3 and fc.is_dry
    assert fc.summary == "+7 °C, tuulta 6 m/s"
    assert fc.day_course


def test_fgr_status():
    course = fgr.parse_course(sample("fgr_course.json"))
    assert course.name == "Ahonkylän frisbeegolfrata" and course.holes == 18 and course.winter == "2"
    closures = fgr.parse_closures(sample("fgr_news.json"))
    assert closures == ["Metsätyöt väylillä 3-7"]
    assert fgr.decide_status(course, closures, date(2026, 6, 1)).reason == "Metsätyöt väylillä 3-7"
    assert fgr.decide_status(course, [], date(2026, 12, 4)) == fgr.CourseStatus(False, "talvikausi", "talvi")
    assert fgr.decide_status(course, [], date(2026, 6, 1)).is_open


def test_fgr_nearby():
    courses = fgr.parse_course_list(sample("fgr_courses.json"))
    home = courses[0]
    winter = [c.slug for c in fgr.pick_nearby(home, courses, date(2026, 12, 4))]
    # Talvella talvipelattavat ensin, kotirata ja suljetut pois
    assert winter[:2] == ["ahonkyla-discgolf-puttirata", "honkakylan-frisbeegolfrata"]
    assert "ahonkyla-discgolf" not in winter and "suljettu-rata" not in winter
    summer = [c.slug for c in fgr.pick_nearby(home, courses, date(2026, 6, 1))]
    assert summer[0] == "ahonkyla-discgolf-puttirata"       # lähin
    assert courses[2].label == "Frisbeegolf Kalajärvi (Seinäjoki)"


def test_forecast_hours(now):
    fc = parse_forecast(sample("fmi_forecast.xml"), "Seinäjoki", now, TZ)
    hours = fc.hours_at()
    assert [h.hour for h in hours] == [10, 13, 16]           # lähin tunti klo 9, 12, 15 kohdalle; klo 18 puuttuu
    assert all(h.temperature is not None for h in hours)
    g = stories.greeting_texts("Ahonkylä", False, fc, None, ["Honkakylä"])
    assert g.hours == tuple(hours)
    _, layers = stories._greeting_layers(BRAND, g)
    assert len(layers) == 6                                   # otsikko, ala, sää, päivän kulku, lähiradat, tuntiennuste


def test_source_logos(tmp_path):
    Image.new("RGBA", (300, 100), (255, 255, 255, 255)).save(tmp_path / "fmi.png")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "", "", "", "", "",
                                      f"fmi={tmp_path / 'fmi.png'},fgr={tmp_path / 'puuttuu.png'}")
    assert brand.source_logos == (("fmi", str(tmp_path / "fmi.png")),)
    g = stories.Greeting("Otsikko", "ala", sources=(("fmi", "sää: Ilmatieteen laitos"), ("fgr", "lähde: x")))
    base, _ = stories._greeting_layers(brand, g)
    row = base.crop((0, stories.FOOTER_Y - 8, stories.WIDTH, stories.FOOTER_Y + 30)).getchannel("A")
    assert row.getbbox() is not None                      # logo ja teksti näkyvät alareunassa



def test_seasonal_photos_and_sun(tmp_path):
    (tmp_path / "kesa").mkdir()
    (tmp_path / "talvi").mkdir()
    Image.new("RGB", (100, 100)).save(tmp_path / "kesa" / "kesa.png")
    Image.new("RGB", (100, 100)).save(tmp_path / "talvi" / "talvi.jpg")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "", "", str(tmp_path / "kesa"), "", "", "",
                                      str(tmp_path / "talvi"), "talvi.jpg=0.76,0.38; huono=x;kesa.png=2,0")
    assert stories._pick_photo(brand, date(2026, 12, 4)).endswith("talvi.jpg")
    assert stories._pick_photo(brand, date(2026, 6, 1)).endswith("kesa.png")
    assert brand.sun_for(str(tmp_path / "talvi" / "talvi.jpg")) == (0.76, 0.38)
    assert brand.sun_for(str(tmp_path / "kesa" / "kesa.png")) is None          # 2 ei ole välillä 0–1
    only_summer = stories.Brand.from_config("x", "", "", str(tmp_path / "kesa"))
    assert stories._pick_photo(only_summer, date(2026, 12, 4)).endswith("kesa.png")


def test_next_hours_for_video(now):
    fc = parse_forecast(sample("fmi_forecast.xml"), "Seinäjoki", now, TZ)
    # Tuntiennuste koko päivältä (myös klo 21), mutta päivän yhteenveto vain klo 9–18
    assert [h.hour for h in fc.hours] == [7, 10, 13, 16, 21] and fc.temperature == 7.2
    assert fc.hours[-1].precipitation == 0.4
    # Klo 12: seuraavat ajat 13, 15, 17, 19, 21 (lähin tunti tunnin sisältä)
    assert [h.hour for h in fc.next_hours(now)] == [13, 16, 21]
    assert [h.hour for h in fc.next_hours()] == [10, 13, 16]          # ilman kellonaikaa aamusta klo 9
    g = stories.greeting_texts("Ahonkylä", False, fc, None, [], now=now)
    assert [h.hour for h in g.hours] == [13, 16, 21] and g.temperature == 7.2


def test_weather_icon_and_photo_effects():
    from lakeusbot.weather_fx import SKIES, Particles, SkyClouds, grade, icon, sky_mask

    for sky in SKIES:
        im = icon(sky, 1.0, size=76)
        assert im.size == (76, 76) and im.getchannel("A").getextrema()[1] > 0
    photo = Image.new("RGB", (1080, 1920), (60, 90, 40))
    photo.paste((90, 150, 230), (0, 0, 1080, 700))                    # sininen taivas yläosassa
    mask = sky_mask(photo)
    assert mask.getpixel((540, 300)) == 255 and mask.getpixel((540, 1500)) == 0
    layer = SkyClouds("pilvi").layer(2.0, mask)
    assert layer.getpixel((540, 1500))[3] == 0                        # pilvet vain taivaalla (puiden takana)
    assert layer.getpixel((540, 300))[3] > 0
    assert grade(photo, "lumi").getpixel((540, 1500)) != photo.getpixel((540, 1500))
    frame = Image.new("RGBA", (1080, 1920), (0, 0, 0, 255))
    Particles("lumi").draw(frame, 1.0)
    assert frame.convert("L").getextrema()[1] > 100                   # hiutaleita näkyy


def test_photo_greeting_layout(tmp_path):
    from lakeusbot.services.weather import Hour

    photo = Image.new("RGB", (1350, 2000), (60, 90, 40))
    photo.paste((90, 150, 230), (0, 0, 1350, 800))
    photo.save(tmp_path / "talvi.jpg")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    hours = tuple(Hour(h, -2.0, 1, 3.0) for h in (9, 11, 13, 15, 17))
    g = stories.Greeting("Ahonkylän rata on talvikaudella suljettu", "Lähiradoilla pääsee heittämään.",
                         "-2 °C, selkeää, tuulta 3 m/s", "Suuntaa lähiradoille heittämään:", ("Honkakylä", "Simpsiö"),
                         sky="aurinko", hours=hours, temperature=-2.0)
    frames = list(stories.greeting_frames(brand, g, seconds=9, fps=2))
    assert len(frames) == 18 and frames[-1].size == (1080, 1920)
    # Alussa kuva kirkkaana ilman tekstejä, lopussa sääkuvake (keltainen aurinko) logon alla
    first, last = frames[0], frames[-1]
    assert _yellow(last.crop((300, 300, 560, 560))) and not _yellow(first.crop((300, 300, 560, 560)))


def _yellow(im: Image.Image) -> bool:
    """Onko kuvassa keltaista (seuran väri: R ja G suuria, B pieni)?"""
    from PIL import ImageChops

    r, g, b = im.convert("RGB").split()
    both = ImageChops.multiply(r.point(lambda v: 255 if v > 200 else 0), g.point(lambda v: 255 if v > 160 else 0))
    return ImageChops.multiply(both, b.point(lambda v: 255 if v < 90 else 0)).getbbox() is not None


def test_weather_effect_starts_with_blur(tmp_path):
    """Sääefekti (värisävy, pilvet, lumi) ei näy alussa: kuva on ensin sellaisenaan, efekti tulee sumennuksen kanssa."""
    photo = Image.new("RGB", (1350, 2000), (60, 90, 40))
    photo.paste((90, 150, 230), (0, 0, 1350, 800))
    photo.save(tmp_path / "rata.jpg")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    frames = {sky: list(stories.greeting_frames(brand, stories.Greeting("Otsikko", "ala", sky=sky), seconds=9, fps=1))
              for sky in ("aurinko", "lumi")}
    assert frames["aurinko"][0].tobytes() == frames["lumi"][0].tobytes()       # alussa sama kuva säästä riippumatta
    assert frames["aurinko"][-1].tobytes() != frames["lumi"][-1].tobytes()     # lopussa sää näkyy


def test_julkaisu_command_tree():
    """Kaikki tarinat yhdellä komennolla: /julkaisu formaatti:<…> [kohde]."""
    from lakeusbot.cogs.competition_day import CompetitionDay
    from lakeusbot.cogs.social import FORMAT_CHOICES, TARGET_CHOICES, Social

    assert {c.value for c in FORMAT_CHOICES} == {"aktiivisuus", "tulokset", "viikko", "viikkari", "kisat", "keli", "juhla", "tapahtuma",
                                                     "kausi", "kavijat_viikko", "kavijat_kk", "kavijat_kausi", "yhteistyo",
                                                     "yhteistyo_vuosi", "yhteistyo_viikkari", "yhteistyo_netti", "yhteistyo_video", "viikkari_ennakko", "yhteistyo_haku", "testi",
                                                     "viikkoennuste", "viikonloppuennuste"}
    assert len(FORMAT_CHOICES) <= 25           # Discordin raja valinnoille
    assert [c.value for c in TARGET_CHOICES] == ["esikatselu", "discord", "instagram", "facebook", "molemmat"]
    names = {c.name for c in Social.__cog_app_commands__} | {c.name for c in CompetitionDay.__cog_app_commands__}
    assert "julkaisu" in names and not names & {"tarina", "testitulokset", "testiaktiivisuusjulkaisu"}


def test_course_logo_crossfade(tmp_path, monkeypatch):
    """COURSE_LOGO: videon alussa seuran logo, puolivälin jälkeen radan logo (pehmeä vaihto)."""
    from PIL import Image as Img

    monkeypatch.setenv("VIDEO_CACHE_DIR", str(tmp_path / "taustat"))
    Img.new("RGBA", (340, 100), (255, 0, 0, 255)).save(tmp_path / "seura.png")
    course = Img.new("RGBA", (1000, 1000), (0, 0, 0, 0))
    course.paste(Img.new("RGBA", (360, 100), (0, 255, 0, 255)), (300, 450))
    course.save(tmp_path / "rata.png")
    Img.new("RGB", (600, 1000), (40, 40, 40)).save(tmp_path / "kuva.jpg")
    brand = stories.Brand.from_config("Lakeus", "#ffcd00", str(tmp_path / "seura.png"), str(tmp_path / "kuva.jpg"),
                                      course_logo=str(tmp_path / "rata.png"))
    assert stories._course_logo(brand, stories.PHOTO_LOGO_WIDTH).size[1] < 200      # tyhjät reunat rajattu pois
    frames = list(stories._photo_greeting_frames(brand, stories.Greeting("", ""), str(tmp_path / "kuva.jpg"), 9, 2))
    y = stories.PHOTO_LOGO_Y + 70
    early, late = frames[8].getpixel((540, y)), frames[-1].getpixel((540, y))     # 4 s ja 8,5 s
    assert early[0] > 150 and early[1] < 100                                       # seuran logo (punainen)
    assert late[1] > 150 and late[0] < 100                                         # radan logo (vihreä)


def test_greeting_without_forecast_is_still_posted():
    """Jos säätä ei saada, tervehdys tehdään silti (ilman säätietoja), ei ohiteta kuin huonolla kelillä."""
    g = stories.greeting_texts("Ahonkylä", False, None, None, ["Honkakylä"], reason="talvikausi")
    assert g.nice and g.weather == ""


async def test_daily_greeting_catches_up_and_retries_hourly(db):
    """Tervehdys tehdään klo GREETING_HOUR … +3 h, uusi yritys enintään kerran tunnissa."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social

    clock = {"now": datetime(2026, 12, 6, 7, 45, tzinfo=TZ)}
    notes = []

    async def send_to(key, content=None, **kw):
        notes.append(key)

    bot = SimpleNamespace(db=db, config=SimpleNamespace(greeting_hour=8), now=lambda: clock["now"], send_to=send_to)
    cog = social.Social.__new__(social.Social)
    cog.bot, cog.db = bot, db
    calls: list[datetime] = []
    results = iter([RuntimeError("sääennuste ei vastaa"), True])

    async def fake_post(now=None):
        calls.append(now)
        r = next(results)
        if isinstance(r, Exception):
            raise r
        await db.set_setting(social.LAST_GREETING_KEY, now.date().isoformat())
        return r

    cog.post_greeting_if_nice = fake_post
    await social.Social.daily_greeting.coro(cog)          # klo 7.45: liian aikaisin
    clock["now"] = datetime(2026, 12, 6, 9, 30, tzinfo=TZ)  # botti käynnistyi vasta 9.30
    await social.Social.daily_greeting.coro(cog)          # epäonnistuu: ylläpito saa ilmoituksen
    clock["now"] = datetime(2026, 12, 6, 9, 45, tzinfo=TZ)
    await social.Social.daily_greeting.coro(cog)          # sama tunti: ei uutta yritystä
    clock["now"] = datetime(2026, 12, 6, 10, 0, tzinfo=TZ)
    await social.Social.daily_greeting.coro(cog)          # seuraava tunti: onnistuu
    assert len(calls) == 2 and notes == ["admin"]


async def test_greeting_skipped_by_weather_only_once(db, monkeypatch):
    from types import SimpleNamespace

    from lakeusbot.cogs import social

    now = datetime(2026, 12, 7, 8, 0, tzinfo=TZ)         # tavallinen päivä (6.12. on juhlapäivä)
    cog = social.Social.__new__(social.Social)
    cog.bot, cog.db = SimpleNamespace(now=lambda: now), db
    built = []

    async def fake_build():
        built.append(1)
        return None, False

    cog.build_greeting = fake_build
    assert not await cog.post_greeting_if_nice(now)
    assert not await cog.post_greeting_if_nice(now)
    assert len(built) == 1


async def test_holiday_replaces_weather_greeting(db):
    """Juhlapäivänä julkaistaan juhlatervehdys kelistä riippumatta, eikä kelitervehdystä tehdä."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social

    now = datetime(2026, 12, 6, 8, 0, tzinfo=TZ)
    sent = []

    async def send_to(channel, content=None, files=None):
        sent.append((channel, content))
        return True

    async def no_weather():
        raise AssertionError("kelitervehdystä ei pidä tehdä juhlapäivänä")

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(now=lambda: now, send_to=send_to,
                              config=SimpleNamespace(holiday_photos="ei-ole", instagram_auto=False, facebook_auto=False,
                                                     club_name="Lakeus",
                                                     club_color="#ffcd00", club_logo="", club_photos="",
                                                     story_template="", club_video="", source_logos="",
                                                     club_photos_winter="", photo_sun="", story_photos="",
                                                     course_logo=""))
    cog.db = db
    cog.build_greeting = no_weather
    story = await cog.build_holiday(now.date())
    cog.build_holiday = lambda day: _done(story)
    assert await cog.post_greeting_if_nice(now)
    assert sent[0][0] == "social" and sent[0][1].startswith("Hyvää itsenäisyyspäivää.\nSuomi 109v")
    assert "#" not in sent[0][1]


async def _done(value):
    return value


async def test_http_session_uses_system_trust_store():
    import ssl

    from lakeusbot.services.http import new_session, ssl_context

    assert isinstance(ssl_context(), ssl.SSLContext)
    async with new_session() as session:
        assert session.connector is not None


def _day(symbols: dict[int, int]) -> Forecast:
    from lakeusbot.services.weather import Hour

    return Forecast("x", hours=[Hour(h, 2.0, 3.0, s, 0.5 if s not in (1, 2, 3) else 0.0) for h, s in sorted(symbols.items())])


def test_day_course_texts():
    sunny_evening_rain = _day({9: 1, 11: 2, 12: 1, 14: 1, 15: 2, 17: 1, 18: 31, 20: 32})
    assert sunny_evening_rain.day_course == "Aamupäivällä, päivällä ja iltapäivällä on aurinkoista, illasta alkaa satamaan."
    assert _day({9: 1, 13: 1, 16: 2, 19: 1}).day_course == "Aurinkoista koko päivän."
    assert _day({9: 3, 13: 1, 16: 1}).day_course == "Aamupäivällä on pilvistä, päivästä alkaen aurinkoista."
    assert _day({9: 31, 13: 3, 16: 3}).day_course == "Aamupäivällä sataa, päivästä alkaen pilvistä."
    assert _day({13: 42, 19: 2}).day_course == "Päivällä sataa lunta, illasta alkaen aurinkoista."
    assert _day({10: 1}).day_course == ""


def test_play_window_ignores_rain_after_dark():
    """Iltasade pimeän tultua ei muuta kelin tasoa eikä efektiä; valoisan ajan sade muuttaa."""
    day = _day({9: 1, 12: 1, 15: 2, 18: 31, 20: 32})
    play = day.window(9, 15)
    assert play.symbol == 2 and play.level() == "loistava" and play.day_course.endswith("illasta alkaa satamaan.")
    g = stories.greeting_texts("Ahonkylä", True, play, None, [])
    assert g.sky != "sade" and "sontsa" not in g.sub and g.day
    rainy = _day({9: 1, 12: 31, 15: 2}).window(9, 15)
    assert rainy.level() == "paska"                   # +2 °C: kylmä sade
    assert day.window(22, 23) is day


def _greeting_cog(db, clock, send_to, stories_on_instagram=None, publish=None):
    """Kelitervehdyksen testiapuri: väärennetty botti, Instagram ja julkaisu."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social
    from lakeusbot.stories import Story

    builds = []

    async def fake_build():
        builds.append(1)
        return Story(b"mp4", "keli.mp4", "Komia keli"), True

    async def fake_holiday(day=None, upcoming=False):
        return None

    class IG:
        configured = stories_on_instagram is not None

        async def stories_since(self, since):
            if isinstance(stories_on_instagram, Exception):
                raise stories_on_instagram
            return stories_on_instagram

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(now=lambda: clock["now"], send_to=send_to,
                              config=SimpleNamespace(instagram_auto=stories_on_instagram is not None))
    cog.db = db
    cog.build_greeting, cog.build_holiday = fake_build, fake_holiday
    cog.publish_story = publish
    cog.can_publish = lambda auto=True: publish is not None
    cog.__dict__["_ig"] = IG()
    return cog, builds


async def test_greeting_not_repeated_when_instagram_shows_story(db, monkeypatch):
    """Instagram julkaisi tarinan, mutta myöhempi vaihe kaatui: Instagram näyttää tarinan, joten
    uutta yritystä ei tehdä (tänä aamuna tuplat syntyivät juuri näin)."""
    from lakeusbot.cogs import social

    monkeypatch.setattr(social.Social, "instagram", property(lambda self: self.__dict__["_ig"]))
    clock = {"now": datetime(2026, 12, 7, 8, 0, tzinfo=TZ)}
    published, notes = [], []

    async def fake_publish(story, **kw):
        published.append(story.filename)
        return True, []

    async def send_to(key, **kw):
        if key == "social":
            raise RuntimeError("Discord kaatui")
        notes.append(key)

    cog, _ = _greeting_cog(db, clock, send_to, stories_on_instagram=1, publish=fake_publish)
    for hh in (8, 9, 10):
        clock["now"] = datetime(2026, 12, 7, hh, 0, tzinfo=TZ)
        await cog.post_greeting_if_nice(clock["now"])
    assert published == ["keli.mp4"]


async def test_greeting_retried_only_when_instagram_confirms_nothing_went_out(db, monkeypatch):
    from lakeusbot.cogs import social

    monkeypatch.setattr(social.Social, "instagram", property(lambda self: self.__dict__["_ig"]))
    clock = {"now": datetime(2026, 12, 7, 8, 0, tzinfo=TZ)}
    results = iter([(False, []), (True, [])])

    async def failing_then_ok(story, **kw):
        return next(results)

    async def send_to(key, **kw):
        return False

    cog, builds = _greeting_cog(db, clock, send_to, stories_on_instagram=0, publish=failing_then_ok)
    assert not await cog.post_greeting_if_nice(clock["now"])
    clock["now"] = datetime(2026, 12, 7, 9, 0, tzinfo=TZ)
    assert await cog.post_greeting_if_nice(clock["now"])          # Instagramissa ei tarinaa: yritetään
    assert len(builds) == 2


async def test_greeting_not_retried_when_instagram_cannot_be_checked(db, monkeypatch):
    from lakeusbot.cogs import social

    monkeypatch.setattr(social.Social, "instagram", property(lambda self: self.__dict__["_ig"]))
    clock = {"now": datetime(2026, 12, 7, 8, 0, tzinfo=TZ)}

    async def failing(story, **kw):
        return False, []

    async def send_to(key, **kw):
        return False

    for check in (RuntimeError("Meta ei vastaa"), None):       # tarkistus kaatuu / Instagram ei käytössä
        await db.set_setting(social.GREETING_STARTED_KEY, "")
        await db.set_setting(social.LAST_GREETING_KEY, "")
        clock["now"] = datetime(2026, 12, 7, 8, 0, tzinfo=TZ)
        cog, builds = _greeting_cog(db, clock, send_to, stories_on_instagram=check, publish=failing)
        await cog.post_greeting_if_nice(clock["now"])
        clock["now"] = datetime(2026, 12, 7, 9, 0, tzinfo=TZ)
        await cog.post_greeting_if_nice(clock["now"])
        assert len(builds) == 1


async def test_unexpected_instagram_error_does_not_escape(monkeypatch):
    """Odottamaton virhe (esim. aikakatkaisu) Instagramissa ei kaada julkaisua eikä estä Facebookia."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social
    from lakeusbot.stories import Story

    calls = []

    class IG:
        configured = True

        async def publish_story_video(self, video):
            raise TimeoutError()

    class FB:
        configured = True

        async def publish_story(self, data, filename):
            calls.append(filename)

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=SimpleNamespace(instagram_auto=True, facebook_auto=True))
    monkeypatch.setattr(social.Social, "instagram", property(lambda self: IG()))
    monkeypatch.setattr(social.Social, "facebook", property(lambda self: FB()))
    ok, notes = await cog.publish_story(Story(b"mp4", "keli.mp4", "Komia keli"))
    assert ok and calls == ["keli.mp4"]


def test_added_photos(tmp_path):
    """/taustavideo: kuva tallentuu käytön mukaiseen kansioon ja tulee mukaan tarinoiden kuviin."""
    import io as _io

    from PIL import Image as Img

    buf = _io.BytesIO()
    Img.new("RGB", (4000, 3000), (10, 120, 40)).save(buf, "PNG")
    brand = stories.Brand.from_config("Lakeus", "#ffcd00", "")
    summer = stories.save_added_photo(buf.getvalue(), "kesa", base=tmp_path)
    result = stories.save_added_photo(buf.getvalue(), "tulokset", base=tmp_path, now=datetime(2026, 12, 7, 12, 0))
    assert summer.endswith(".jpg") and max(Img.open(summer).size) == stories.ADDED_PHOTO_MAX
    added = stories.with_added_photos(brand, base=tmp_path)
    assert added.photos == (summer,) and added.photos_winter == ()
    assert added.story_photos == (("tulokset", result),)
    with pytest.raises(Exception):
        stories.save_added_photo(b"ei kuva", "kesa", base=tmp_path)


def test_pack_names_keeps_forecast_room():
    """Pitkä lähiratalista pakataan useamman radan riveille, jotta tuntiennuste mahtuu."""
    from PIL import Image, ImageDraw

    from lakeusbot import stories

    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    names = ["Ahonkylä Puttirata", "Honkakylä (Seinäjoki)", "Kaupinkangas (Kauhava)", "Simpsiö (Lapua)",
             "Säläisjärvi (Jurva)"]
    width = stories.WIDTH - 2 * stories.MARGIN
    lines = stories._pack_names(probe, names, stories._font(34), width)
    assert len(lines) < len(names)
    assert " · ".join(lines) == " · ".join(names)
    assert all(probe.textlength(t, font=stories._font(34)) <= width for t in lines)


def test_greeting_prefers_ready_background(tmp_path, monkeypatch):
    """Kelitervehdys arpoo kuvan niistä, joiden 15 s tausta on jo valmiina päivän säälle."""
    monkeypatch.setenv("VIDEO_CACHE_DIR", str(tmp_path / "taustat"))
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        Image.new("RGB", (400, 700), (90, 90, 90)).save(tmp_path / name)
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", str(tmp_path))
    winter = date(2026, 12, 8)
    ready = stories.background_path(brand, str(tmp_path / "b.jpg"), "lumi", stories.GREETING_SECONDS, stories.VIDEO_FPS)
    ready.parent.mkdir(parents=True)
    ready.write_bytes(b"x")
    pick = stories._pick_greeting_photo
    assert {pick(brand, "lumi", stories.GREETING_SECONDS, stories.VIDEO_FPS, winter) for _ in range(20)} == {str(tmp_path / "b.jpg")}
    assert len({pick(brand, "aurinko", stories.GREETING_SECONDS, stories.VIDEO_FPS, winter) for _ in range(40)}) > 1


def test_warm_greeting_backgrounds_limited(tmp_path, monkeypatch):
    """Yöllä lasketaan 15 s tervehdystaustoja enintään greeting_limit kappaletta, yleisin sää ensin."""
    monkeypatch.setenv("VIDEO_CACHE_DIR", str(tmp_path / "taustat"))
    Image.new("RGB", (400, 700)).save(tmp_path / "a.jpg")
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", photos_winter=str(tmp_path))
    calls = []
    monkeypatch.setattr(stories, "render_backgrounds", lambda b, p, skies: calls.append(skies) or 0)
    stories.warm_backgrounds(brand, date(2026, 12, 8), greeting_limit=2)
    assert calls == [("puolipilvi",), ("pilvi",), ("puolipilvi",)]   # tarinatausta, sitten 2 kelitaustaa
    assert stories.GREETING_SECONDS == stories.ROWS_SECONDS == stories.VIDEO_SECONDS == 15


def test_icon_frames_are_saved_and_reused(tmp_path, monkeypatch):
    from lakeusbot import weather_fx

    monkeypatch.setenv("ICON_CACHE_DIR", str(tmp_path / "ikonit"))
    first = weather_fx.icon_frame("sade", 1.0, (255, 205, 0), 76)
    files = list((tmp_path / "ikonit").rglob("*.png"))
    assert len(files) == 1 and first.size == (76, 76)
    called = []
    monkeypatch.setattr(weather_fx, "icon", lambda *a: called.append(a))
    again = weather_fx.icon_frame("sade", 1.0, (255, 205, 0), 76)
    assert not called and again.tobytes() == first.tobytes()


def test_paste_f_subpixel_matches_and_reuses():
    from lakeusbot.weather_fx import paste_f

    im = Image.new("RGBA", (300, 40), (0, 0, 0, 0))
    im.paste((255, 255, 255, 255), (100, 10, 140, 30))
    a = Image.new("RGBA", (300, 80), (0, 0, 0, 255))
    b = Image.new("RGBA", (300, 80), (0, 0, 0, 255))
    paste_f(a, im, 0.5, 10.25)
    paste_f(b, im, 0.5, 10.25)          # toinen kerta välimuistista
    assert a.tobytes() == b.tobytes()
    assert a.getpixel((120, 30))[0] == 255 and a.getpixel((10, 30))[0] == 0
    c = Image.new("RGBA", (300, 80), (0, 0, 0, 255))
    paste_f(c, im, 3.999, 7)             # pyöristyy kokonaislukuun
    assert c.getpixel((104, 17))[0] == 255
