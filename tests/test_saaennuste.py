"""Sääennusteen laajennus: vuoden ennätykset, kalenteripäivät, sanonnat, viikko- ja viikonloppuennuste."""
from __future__ import annotations

import itertools
import json
import random
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image

from lakeusbot import sayings, stories
from lakeusbot import weather_stats as ws
from lakeusbot.services import weather
from lakeusbot.services.weather import DayForecast, Observation
from lakeusbot.weekly_report import weather_sentence

from .conftest import TZ


def _el(t: datetime, name: str, value) -> str:
    return (f"<BsWfs:BsWfsElement><BsWfs:Time>{t.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</BsWfs:Time>"
            f"<BsWfs:ParameterName>{name}</BsWfs:ParameterName>"
            f"<BsWfs:ParameterValue>{value}</BsWfs:ParameterValue></BsWfs:BsWfsElement>")


def _xml(elements: list[str]) -> str:
    return ('<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" '
            'xmlns:BsWfs="http://xml.fmi.fi/schema/wfs/2.0">'
            + "".join(f"<wfs:member>{e}</wfs:member>" for e in elements) + "</wfs:FeatureCollection>")


# --------------------------------------------------------------------------- #
# Ennätysrivi
# --------------------------------------------------------------------------- #
def _history(n: int = 60, year: int = 2026) -> list[ws.DayValues]:
    start = date(year, 1, 1)
    return [ws.DayValues(start + timedelta(days=i), tmin=-10.0 - (i == 5) * 15, tmax=5.0 + (i == 40) * 10,
                         wind=6.0 + (i == 20) * 4.2, rain=2.0 + (i == 30) * 18.8) for i in range(n)]


def test_record_line_types_and_margins():
    hist = _history()
    day = date(2026, 3, 10)
    assert ws.record_line(ws.DayValues(day, wind=10.8), hist) == \
        "Ennusteen mukaan vuoden tuulisin päivä: tuulta 10,8 m/s (edellinen 10,2 m/s 21.1.)."
    assert ws.record_line(ws.DayValues(day, wind=10.4), hist) == ""            # alle 0,3 m/s marginaalin
    assert ws.record_line(ws.DayValues(day, tmin=-25.6), hist) == \
        "Ennusteen mukaan vuoden kylmin päivä: −25,6 °C (edellinen −25,0 °C 6.1.)."
    assert ws.record_line(ws.DayValues(day, tmin=-25.4), hist) == ""
    assert ws.record_line(ws.DayValues(day, tmax=15.6), hist) == \
        "Ennusteen mukaan vuoden lämpimin päivä: +15,6 °C (edellinen +15,0 °C 10.2.)."
    assert ws.record_line(ws.DayValues(day, rain=23.0), hist) == \
        "Ennusteen mukaan vuoden sateisin päivä: sadetta 23,0 mm (edellinen 20,8 mm 31.1.)."
    # ensimmäinen osuma riittää: tuulisin ennen kylmintä
    assert "tuulisin" in ws.record_line(ws.DayValues(day, tmin=-30, wind=12), hist)


def test_record_line_needs_enough_days_of_this_year():
    assert ws.record_line(ws.DayValues(date(2026, 2, 1), wind=20), _history(30)) == ""      # alle 45 päivää
    last_year = _history(300, 2025)
    assert ws.record_line(ws.DayValues(date(2026, 1, 20), wind=20), last_year) == ""        # vain kuluva vuosi
    hist = _history(60)
    assert ws.record_line(ws.DayValues(date(2026, 1, 30), wind=10.8), hist) == ""          # vain aiemmat päivät


def test_small_rain_is_not_a_record():
    hist = [ws.DayValues(date(2026, 1, 1) + timedelta(days=i), rain=0.0) for i in range(60)]
    assert ws.record_line(ws.DayValues(date(2026, 3, 10), rain=4.0), hist) == ""            # alle 5 mm


def test_day_values_requires_hours():
    v = ws.day_values(date(2026, 5, 1), [1.0] * 17, [3.0] * 18, [-1.0] * 18 + [0.4, 1.2])
    assert v.tmin is None and v.wind == 3.0 and v.rain == 1.6
    assert ws.day_values(date(2026, 5, 1), [1.0] * 18, [], None).rain is None


# --------------------------------------------------------------------------- #
# Kalenteripäivät
# --------------------------------------------------------------------------- #
def test_seasons_match_almanac():
    # Ilmatieteen laitos / almanakka: 2026 kevätpäiväntasaus 20.3. 16.46, talvipäivänseisaus 21.12. 22.50 (Suomen aikaa)
    assert ws.season_start(2026, 3).astimezone(TZ).strftime("%d.%m. %H.%M") == "20.03. 16.45"
    assert ws.season_start(2026, 12).astimezone(TZ).strftime("%d.%m. %H.%M") == "21.12. 22.50"
    assert ws.season_start(2025, 3).astimezone(TZ).strftime("%d.%m. %H") == "20.03. 11"


@pytest.mark.parametrize("day,keys", [
    (date(2026, 12, 21), ["lyhyin_paiva"]), (date(2026, 6, 21), ["pisin_paiva"]),
    (date(2026, 3, 20), ["kevatpaivantasaus"]), (date(2026, 9, 23), ["syyspaivantasaus"]),
    (date(2026, 3, 28), ["kesaaika_huomenna"]), (date(2026, 3, 29), ["kesaaika_tanaan"]),
    (date(2026, 10, 24), ["talviaika_huomenna"]), (date(2026, 10, 25), ["talviaika_tanaan"]),
    (date(2026, 12, 22), []), (date(2026, 7, 1), []),
])
def test_calendar_keys(day, keys):
    assert ws.calendar_keys(day, TZ) == keys


def test_daylight_text_stays_on_one_line():
    text = ws.daylight_text(date(2026, 12, 21), 62.79, 22.84, TZ)
    assert text == "4\u00a0h\u00a049\u00a0min"
    probe = stories.ImageDraw.Draw(Image.new("RGB", (10, 10)))
    lines = stories._wrap(probe, f"Tänään on vuoden lyhyin päivä, valoisaa {text}.", stories._font(32, True), 500, 3)
    assert any(f"{text}." in line for line in lines)


# --------------------------------------------------------------------------- #
# Sanonnat
# --------------------------------------------------------------------------- #
def test_default_sayings_file_is_valid():
    s = sayings.load(sayings.DEFAULT_FILE)
    assert s.errors == []
    assert len(s.names) == 8 and ("Pekka Pouta", "Pekka Poutaa") in s.names
    assert set(s.calendar) == set(ws.CALENDAR_KEYS)
    assert all("hehku" not in line.lower() for line in s.sayings + s.templates + list(s.calendar.values()))
    assert "Glow-kiekot" in s.calendar["lyhyin_paiva"]


def test_sayings_errors_are_reported_and_skipped():
    s = sayings.parse("ennen osiota\n[pohjat]\nIlman nimeä\nHei {nimi}\n[sanonnat]\nVäärä {x}\nOk rivi\n"
                      "[kalenteri]\nlyhyin_paiva | {valoisaa}\nvaara_avain | x\n[outo]\n" + "[sanonnat]\n" + "a" * 201)
    assert s.sayings == ["Ok rivi"] and s.calendar == {"lyhyin_paiva": "{valoisaa}"}
    assert s.templates == []                                   # meteorologeja ei ole
    text = " | ".join(s.errors)
    for part in ("rivi 1", "rivi 3", "rivi 6", "rivi 10", "tuntematon osio", "yli 200", "[meteorologit]"):
        assert part in text


def test_missing_file_is_created_from_default(tmp_path):
    path = tmp_path / "data" / "saasanonnat.txt"
    s = sayings.load(path)
    assert path.read_text(encoding="utf-8") == sayings.DEFAULT_FILE.read_text(encoding="utf-8")
    assert s.sayings and not s.errors


def test_weekend_line_rotation_names_and_combos():
    s = sayings.load(sayings.DEFAULT_FILE)
    state, lines = None, []
    rng = random.Random(3)
    for _ in range(60):
        line, state = sayings.weekend_line(s, state, rng)
        lines.append(line)
    assert all(a != b for a, b in itertools.pairwise(lines))                    # ei samaa kahdesti peräkkäin
    assert all("{" not in line for line in lines)
    combos = [i for i, line in enumerate(lines, 1) if line.startswith(s.combos[0] + " ") and line not in s.sayings]
    assert combos == list(range(4, 61, 4))                                  # joka neljäs on yhdistelmä
    plain = [line for i, line in enumerate(lines, 1) if i % 4]
    pool = len(s.templates) + len(s.sayings)
    # kaikki käytetään ennen toistoa (yhdistelmän jatko lasketaan käytetyksi, joten kierros voi olla lyhyempi)
    first = plain[:pool - (len(s.combos) - 1)]
    assert len(set(first)) == len(first)
    names = [n for line in lines for n, p in s.names if n in line or p in line]
    assert len(set(names[:len(s.names)])) == len(s.names)                   # meteorologit kiertävät
    assert "Kerttu Kotakorpea" in "".join(lines) and "Föhriä" in "".join(lines)
    assert json.loads(state)["count"] == 60


def test_weekend_line_no_back_to_back_combos_or_hattuvakio():
    s = sayings.load(sayings.DEFAULT_FILE)
    opener = s.combos[0]
    for seed in range(100):
        rng, state, prev, prev_combo = random.Random(seed), None, "", ""
        for i in range(1, 121):
            line, state = sayings.weekend_line(s, state, rng)
            assert line != prev
            assert not (line.startswith(opener) and prev.startswith(opener)), (seed, i)   # ei hattuvakiota peräkkäin
            if i % 4 == 0:
                assert line != prev_combo, (seed, i)                    # sama yhdistelmä ei kahdesti peräkkäin
                prev_combo = line
            prev = line


def test_calendar_line_fills_daylight():
    s = sayings.load(sayings.DEFAULT_FILE)
    assert sayings.calendar_line(s, ["lyhyin_paiva"], "4\u00a0h\u00a049\u00a0min") == \
        "Tänään on vuoden lyhyin päivä, valoisaa 4\u00a0h\u00a049\u00a0min. Glow-kiekot mukaan."
    assert sayings.calendar_line(s, ["lyhyin_paiva"], "") == ""
    assert sayings.calendar_line(s, ["kesaaika_tanaan"]).startswith("Kellot siirtyivät yöllä tunnilla eteenpäin.")


# --------------------------------------------------------------------------- #
# Monen päivän ennuste
# --------------------------------------------------------------------------- #
def _forecast_xml(start: datetime, hours: int, sym=lambda t: 3, temp=lambda t: 1.0, wind=lambda t: 3.0,
                  rain=lambda t: 0.0) -> str:
    els = []
    for i in range(hours):
        t = start + timedelta(hours=i)
        els += [_el(t, "Temperature", temp(t)), _el(t, "WindSpeedMS", wind(t)), _el(t, "Precipitation1h", rain(t)),
                _el(t, "WeatherSymbol3", sym(t))]
    return _xml(els)


def test_day_forecasts_from_hours():
    start = datetime(2026, 12, 25, 0, tzinfo=TZ)
    xml = _forecast_xml(start, 72, sym=lambda t: 32 if t.day == 26 and 12 <= t.hour <= 15 else 2,
                        temp=lambda t: -2 + t.hour / 6, wind=lambda t: 7.0 if t.day == 25 and t.hour == 3 else 3.0,
                        rain=lambda t: 1.0 if t.day == 26 and 12 <= t.hour <= 15 else 0.0)
    by_day = weather.parse_hours(xml, TZ)
    days = weather.day_forecasts(by_day, [date(2026, 12, d) for d in (25, 26, 27, 28)], "Seinäjoki")
    assert [d.day.day for d in days] == [25, 26, 27]                          # 28. päivälle ei ole tunteja
    fri, sat, sun = days
    assert fri.wind == 3.0                                                    # tuuli vain klo 9–21 (yöllä 7 m/s)
    assert fri.tmin == -2.0 and round(fri.tmax, 2) == round(-2 + 23 / 6, 2)   # lämpötila koko vuorokaudelta
    assert sat.precipitation == 4.0 and sat.weather_word == "sadetta" and sat.wet
    assert stories.day_line(sat) == "La 26.12. −2…+2 °C, tuulta 3 m/s, sadetta 4 mm"
    assert stories.day_line(sun) == "Su 27.12. −2…+2 °C, tuulta 3 m/s, puolipilvistä"
    assert stories.best_text(days) == "Parhaat heittopäivät: perjantai ja sunnuntai."


def test_forecast_url_has_time_span():
    url = weather.forecast_url("Seinäjoki", None, datetime(2026, 12, 21, 9, tzinfo=TZ),
                               datetime(2026, 12, 27, 23, tzinfo=TZ))
    q = parse_qs(urlparse(url).query)
    assert q["starttime"] == ["2026-12-21T07:00:00Z"] and q["endtime"] == ["2026-12-27T21:00:00Z"]
    assert "starttime" not in weather.forecast_url("Seinäjoki")


def _day(d: date, level: str, wind: float = 3, rain: float = 0.0, sym: int = 2) -> DayForecast:
    return DayForecast(d, -1, 2, wind, rain, sym, level, 24)


def test_best_day_texts():
    fri, sat, sun = date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 27)
    assert stories.best_text([_day(fri, "tuulinen", 6), _day(sat, "loistava"), _day(sun, "paska", sym=32)]) == \
        "Paras heittopäivä: lauantai."
    assert stories.best_text([_day(fri, "paska"), _day(sat, "myrsky"), _day(sun, None)]) == ""
    assert stories.best_text([_day(fri, "loistava"), _day(sat, "loistava"), _day(sun, "loistava")]) == ""
    assert stories.best_text([_day(fri, "loistava", 2), _day(sat, "loistava", 4)]) == "Paras heittopäivä: perjantai."


def test_temp_range():
    assert stories.temp_range(0.2, 2.6) == "0…+3 °C"
    assert stories.temp_range(-2.4, -0.3) == "−2…0 °C"
    assert stories.temp_range(1.1, 1.4) == "+1 °C"
    assert stories.temp_range(-0.5, 0.5) == "−1…+1 °C"                       # puolikkaat nollasta poispäin
    assert stories.temp_range(-0.4, 0.4) == "0 °C"


def test_rounding_half_up_in_day_line():
    d = DayForecast(day=date(2026, 12, 26), tmin=-2.5, tmax=1.5, wind=3.5, precipitation=4.5,
                    symbol=31, level="ok", hours=[])
    line = stories.day_line(d)
    assert "−3…+2 °C" in line and "tuulta 4 m/s" in line and "5 mm" in line


@pytest.mark.parametrize("kind,count", [("viikko", 7), ("viikonloppu", 3)])
def test_forecast_story_renders(kind, count):
    brand = stories.Brand("Lakeus Disc Golf")
    days = [_day(date(2026, 12, 21) + timedelta(days=i), "loistava") for i in range(count)]
    st = stories.forecast_days_story(brand, kind, "Ilmajoki", days, "Ei ole huonoa säätä, on vain väärä vaatetus."
                                     if kind == "viikonloppu" else "", latlon=(62.7568, 22.7086), video=False)
    im = Image.open(__import__("io").BytesIO(st.data))
    assert im.size == (1080, 1920)
    assert st.caption.startswith("Viikon sää Ilmajoella" if kind == "viikko" else "Viikonlopun sää Ilmajoella")
    assert ("väärä vaatetus" in st.caption) == (kind == "viikonloppu")
    assert "Sää: Ilmatieteen laitos" in st.caption


def test_forecast_json_for_saavideo():
    days = [_day(date(2026, 12, 21), "loistava", wind=3.4, sym=71), _day(date(2026, 12, 22), "ok", rain=11, sym=31)]
    data = stories.forecast_json("viikko", "VIIKON SÄÄ", "Ahonkylä", days, "", "", (62.7568, 22.7086))
    assert data["kind"] == "viikko" and data["home"] == {"name": "Ahonkylä", "lat": 62.7568, "lon": 22.7086}
    first = data["days"][0]
    assert first["label"] == "Ma 21.12." and first["symbol"] == "rantaa"          # räntä -> saavideon nimi
    assert first["temp"] == "−1…+2 °C" and first["wind"] == "tuulta 3 m/s"
    assert data["days"][1]["weather"].endswith("11 mm") and data["sources"][0] == "Sää: Ilmatieteen laitos"


def test_saavideo_off_or_missing_uses_python(tmp_path):
    assert stories.saavideo_path("off") == ""
    assert stories.saavideo_path(str(tmp_path / "puuttuu.exe")) == ""


def test_saavideo_failure_falls_back(monkeypatch, tmp_path):
    exe = tmp_path / "saavideo.exe"
    exe.write_bytes(b"")
    calls = []

    def broken(exe_, data, name):
        calls.append(data["kind"])
        raise RuntimeError("testi")

    monkeypatch.setattr(stories, "render_saavideo", broken)
    monkeypatch.setattr(stories, "render_forecast_days", lambda *a, **k: b"png")
    monkeypatch.setattr(stories, "encode_video", lambda frames, crf=0: (b"mp4", "mp4"))
    monkeypatch.setattr(stories, "forecast_frames", lambda *a, **k: iter(()))
    days = [_day(date(2026, 12, 25) + timedelta(days=i), "loistava") for i in range(3)]
    st = stories.forecast_days_story(stories.Brand("Lakeus Disc Golf"), "viikonloppu", "Ahonkylä", days,
                                     saavideo=str(exe))
    assert calls == ["viikonloppu"] and st.data == b"mp4" and st.still == b"png"


def test_forecast_days_for():
    from lakeusbot.cogs.social import Social

    cog = Social.__new__(Social)
    wed, sat = date(2026, 12, 23), date(2026, 12, 26)
    assert cog.forecast_days_for("viikonloppu", wed) == [date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 27)]
    assert cog.forecast_days_for("viikonloppu", sat) == [sat, date(2026, 12, 27)]
    assert cog.forecast_days_for("viikko", date(2026, 12, 21))[-1] == date(2026, 12, 27)


# --------------------------------------------------------------------------- #
# Havainnot: viikkariraportin sade ja säähistorian täydennys
# --------------------------------------------------------------------------- #
def test_station_without_rain_gauge_does_not_claim_dry():
    t = datetime(2026, 9, 27, 14, tzinfo=TZ)
    xml = _xml([_el(t, "t2m", 12.0), _el(t, "ws_10min", 3.0), _el(t, "r_1h", "NaN")])
    obs = weather.parse_observation(xml)
    assert obs.precipitation is None and not obs.rained
    assert weather_sentence(obs) == "Keli suosi: +12 astetta ja heikkoa tuulta (3 m/s)."
    assert weather_sentence(Observation(12, 3, 0.0)) == "Keli suosi: +12 astetta, poutaa ja heikkoa tuulta (3 m/s)."
    assert weather_sentence(Observation(10, 9, None)) == "Tuulinen keli (9 m/s) teki heitoista haastavia: +10 astetta."


class FakeHttp:
    """Ilmatieteen laitos: tuntihavainnot pyydetylle välille (tarkistaa 168 tunnin rajan)."""

    def __init__(self):
        self.urls: list[str] = []

    async def get_text(self, url: str) -> str:
        self.urls.append(url)
        q = parse_qs(urlparse(url).query)
        start = datetime.fromisoformat(q["starttime"][0].replace("Z", "+00:00"))
        end = datetime.fromisoformat(q["endtime"][0].replace("Z", "+00:00"))
        assert (end - start) <= timedelta(hours=168)
        els, t = [], start
        params = q["parameters"][0]
        while t <= end:
            loc = t.astimezone(TZ)
            if "t2m" in params:
                els += [_el(t, "t2m", -5 + loc.hour / 2), _el(t, "ws_10min", 2 + (loc.day == 10 and loc.month == 2) * 8)]
            if "r_1h" in params:
                els.append(_el(t, "r_1h", 0.5 if loc.hour < 4 else -1))
            t += timedelta(hours=1)
        return _xml(els)


async def test_fill_history_fetches_only_missing_days(db):
    http = FakeHttp()
    now = datetime(2026, 3, 1, 6, tzinfo=TZ)
    saved = await ws.fill_history(http, db, "Seinäjoki", "Kauhava", now, TZ, pause=0)
    assert saved == 59                                                    # 1.1.–28.2.
    rows = await db.weather_days("2026-01-01", "2026-02-28")
    assert len(rows) == 59 and rows[0] == ("2026-01-01", -5.0, 6.5, 2.0, 2.0)
    assert max(r[3] for r in rows) == 10.0 and next(r[0] for r in rows if r[3] == 10.0) == "2026-02-10"
    assert len(http.urls) == 2 * 9                                        # 9 viikon palaa, kaksi asemaa
    http.urls.clear()
    assert await ws.fill_history(http, db, "Seinäjoki", "Kauhava", now, TZ, pause=0) == 0
    assert http.urls == []


async def test_weather_note_waits_for_full_history(db, monkeypatch):
    from lakeusbot.cogs import social

    now = datetime(2026, 3, 10, 8, tzinfo=TZ)
    cog = social.Social.__new__(social.Social)
    cfg = SimpleNamespace(timezone=TZ, weather_place="Seinäjoki", weather_rain_place="Kauhava",
                          home_latlon=(62.79, 22.84), weather_sayings=str(sayings.DEFAULT_FILE))
    cog.bot, cog.db = SimpleNamespace(now=lambda: now, config=cfg, http_client=None), db

    async def windy(*_a):
        return ws.DayValues(now.date(), wind=12.0)

    monkeypatch.setattr(social, "today_values", windy)
    await db.save_weather_days([(f"2026-01-{d:02d}", -5, 1, 6, 1) for d in range(1, 31)])
    assert await cog.weather_note(now) == ""                              # historia vajaa: ei väärää ennätystä
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range((now.date() - date(2026, 1, 1)).days)]
    await db.save_weather_days([(d.isoformat(), -5, 1, 6, 1) for d in days])
    assert await cog.weather_note(now) == \
        "Ennusteen mukaan vuoden tuulisin päivä: tuulta 12,0 m/s (edellinen 6,0 m/s 1.1.)."


async def test_holiday_and_cold_days_send_note_once(db, monkeypatch):
    from lakeusbot.cogs import social

    now = datetime(2026, 12, 7, 8, tzinfo=TZ)
    sent = []

    async def send_to(channel, content=None, files=None):
        sent.append((channel, content))
        return True

    async def note(_now=None):
        return "Ennusteen mukaan vuoden kylmin päivä: −30,0 °C (edellinen −27,3 °C 13.2.)."

    async def too_cold():
        return None, False

    async def no_holiday(_day=None):
        return None

    cog = social.Social.__new__(social.Social)
    cog.bot, cog.db = SimpleNamespace(now=lambda: now, send_to=send_to), db
    cog.build_greeting, cog.build_holiday, cog.weather_note = too_cold, no_holiday, note
    assert not await cog.post_greeting_if_nice(now)
    await cog.post_weather_note(now)
    assert sent == [("social", "Ennusteen mukaan vuoden kylmin päivä: −30,0 °C (edellinen −27,3 °C 13.2.).")]


def test_greeting_caption_has_note():
    g = stories.Greeting("Otsikko", "Ala", note="Tänään on kevätpäiväntasaus.")
    assert "Tänään on kevätpäiväntasaus." in stories.greeting_caption(stories.Brand("Lakeus"), g)


async def test_forecast_posts_once_on_schedule(db):
    from lakeusbot.cogs import social

    times = [datetime(2026, 12, 21, 8, 50, tzinfo=TZ), datetime(2026, 12, 21, 9, 5, tzinfo=TZ),
             datetime(2026, 12, 21, 9, 20, tzinfo=TZ), datetime(2026, 12, 21, 10, 5, tzinfo=TZ),
             datetime(2026, 12, 23, 17, 0, tzinfo=TZ), datetime(2026, 12, 23, 20, 0, tzinfo=TZ)]
    posted = []
    cog = social.Social.__new__(social.Social)
    cfg = SimpleNamespace(week_forecast_hour=9, weekend_forecast_hour=17)
    clock = iter(times)
    cog.bot, cog.db = SimpleNamespace(config=cfg, now=lambda: current), db

    async def post(kind, now):
        posted.append((kind, now.hour))
        await db.set_setting(social.FORECAST_LAST_KEYS[kind], now.date().isoformat())
        return True

    cog.post_forecast = post
    for current in clock:
        await social.Social.forecast_posts.coro(cog)
    assert posted == [("viikko", 9), ("viikonloppu", 17)]


def test_schedule_lists_forecasts():
    from lakeusbot.cogs import social

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=SimpleNamespace(greeting_hour=8, club_week_hour=20, sponsor_hour=-1, sponsor_days=(2,),
                                                     week_forecast_hour=9, weekend_forecast_hour=17))
    entries = dict(cog.schedule(datetime(2026, 12, 21, 10, tzinfo=TZ)))
    assert entries["Viikkoennuste (ma)"] == datetime(2026, 12, 28, 9, tzinfo=TZ)
    assert entries["Viikonloppuennuste (ke)"] == datetime(2026, 12, 23, 17, tzinfo=TZ)


async def test_forecast_uses_home_course_location(db, monkeypatch):
    from lakeusbot.cogs import social

    seen = {}

    async def fake_hours(http, place, start, end, tz, latlon=None):
        seen["latlon"] = latlon
        day = date(2026, 12, 21)
        return {day + timedelta(days=i): [weather.Hour(h, 0.0, 3.0, 2) for h in range(24)] for i in range(7)}

    async def fake_run(fn, *args):
        return args

    monkeypatch.setattr(social, "fetch_hours", fake_hours)
    monkeypatch.setattr(social.render, "run", fake_run)
    monkeypatch.setattr(social.Social, "brand", None)
    cog = social.Social.__new__(social.Social)
    cfg = SimpleNamespace(timezone=TZ, weather_place="Ilmajoki", home_course="Ahonkylä Disc Golf",
                          home_latlon=(62.7568, 22.7086), weather_limits=None)
    cog.bot = SimpleNamespace(config=cfg, now=lambda: datetime(2026, 12, 21, 9, tzinfo=TZ), http_client=None)
    cog.db = db
    args, reason, _ = await social.Social.build_forecast(cog, "viikko")
    assert reason == "" and seen["latlon"] == (62.7568, 22.7086) and args[2] == "Ahonkylä"
    assert stories.forecast_title("viikko", args[2]) == "VIIKON SÄÄ"
    assert stories.forecast_caption_title("viikko", args[2]) == "Viikon sää Ahonkylässä"
    assert stories.forecast_title("viikonloppu") == "VIIKONLOPUN SÄÄ"


def test_default_home_is_ahonkyla(monkeypatch):
    from lakeusbot import config
    assert config.Config.__dataclass_fields__["home_latlon"].default == (62.7568, 22.7086)
    assert config.Config.__dataclass_fields__["weather_place"].default == "Ilmajoki"


def test_map_data_and_home_pin_position():
    from lakeusbot import forecast_map as fm
    data = fm.load()
    assert len(data["municipalities"]) == 18 and len(data["towns"]) == 18
    proj = fm.Projection((40, 500, 1040, 1100))
    sx, sy = proj(*data["towns"]["Seinäjoki"])
    ix, iy = proj(*data["towns"]["Ilmajoki"])
    ax, ay = proj(22.7086, 62.7568)                         # Ahonkylä (Metrix)
    assert ix < ax < sx and sy < ay < iy                      # Seinäjoen ja Ilmajoen välissä
    assert ((ax - sx) ** 2 + (ay - sy) ** 2) < ((ax - ix) ** 2 + (ay - iy) ** 2)   # lähempänä Seinäjokea
    for lon, lat in data["towns"].values():
        x, y = proj(lon, lat)
        assert 40 <= x <= 1040 and 500 <= y <= 1100


def test_forecast_video_frames_animate_and_end_complete():
    brand = stories.Brand("Lakeus Disc Golf")
    days = [_day(date(2026, 12, 21) + timedelta(days=i), "loistava") for i in range(7)]
    title = stories.forecast_title("viikko", "Ahonkylä")
    frames = list(stories.forecast_frames(brand, title, days, latlon=(62.7568, 22.7086), place="Ahonkylä", fps=2))
    assert len(frames) == stories.FORECAST_SECONDS * 2
    assert all(f.size == (1080, 1920) for f in frames)
    first, last = frames[0], frames[-1]
    lay = stories._forecast_layout(brand, title, days, "", "")
    _, x, y, cw, ch = lay.cards[-1]
    box = (x + 10, y + 10, x + cw - 10, y + ch - 10)
    assert first.crop(box).getextrema() != last.crop(box).getextrema()       # viimeinen kortti tulee esiin
    still = Image.open(__import__("io").BytesIO(stories.render_forecast_days(
        brand, title, days, latlon=(62.7568, 22.7086), place="Ahonkylä"))).convert("RGB")
    assert still.size == (1080, 1920)
    assert still.crop(box).getextrema() == last.crop(box).getextrema() or still.crop(box).getbbox()


def test_square_logo_leaves_room_for_map(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGBA", (1000, 1000), (255, 205, 0, 255)).save(logo)
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", str(logo), "")
    days = [_day(date(2026, 12, 21) + timedelta(days=i), "loistava") for i in range(7)]
    for kind, dd, saying in (("viikko", days, ""), ("viikonloppu", days[4:], "x " * 70)):
        lay = stories._forecast_layout(brand, stories.forecast_title(kind, "Ahonkylä"), dd, "Paras heittopäivä: la.",
                                       saying)
        assert lay.box[3] - lay.box[1] >= 400 and lay.box[3] < lay.cards[0][2]


def test_forecast_uses_course_logo_and_brand_fonts(tmp_path):
    logo = tmp_path / "ahonkyla.png"
    Image.new("RGBA", (780, 235), (255, 205, 0, 255)).save(logo)
    brand = stories.Brand.from_config("Lakeus Disc Golf", "#ffcd00", "", "", course_logo=str(logo))
    assert stories._forecast_logo(brand).size == (597, 180)            # kotiradan logo, korkeus rajattu
    assert "Josefin" in stories._bfont("otsikko", 40).getname()[0]
    assert "Lexend" in stories._bfont("teksti", 30).getname()[0]


def _greeting_brand(tmp_path):
    from PIL import Image

    photo = tmp_path / "kesa.png"
    Image.new("RGB", (540, 960), (90, 140, 210)).save(photo)
    logo = tmp_path / "logo.png"
    im = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    im.paste((255, 205, 0, 255), (20, 30, 180, 70))
    im.save(logo)
    return stories.Brand("Lakeus Disc Golf", logo_path=str(logo), photos=(str(photo),), sun_point=(0.5, 0.3),
                         course_logo=str(logo), source_logos=(("fmi", str(logo)),))


def test_greeting_json_for_saavideo(tmp_path):
    from lakeusbot.services.weather import Hour

    brand = _greeting_brand(tmp_path)
    g = stories.Greeting("Pakkasta, mutta poutaa!", "Hanskat taskuun", "−3°, tuulta 3 m/s", "Seuraava kisa:",
                         ("Viikkari su 27.12.",), True, "puolipilvi", hours=(Hour(10, -1.2, 3.0, 71, 0.0),),
                         sources=(("fmi", "Sää: Ilmatieteen laitos"), ("fgr", "frisbeegolfradat.fi")),
                         temperature=-3.0, sun=("09.21", "15.02", "13.02"))
    folder = tmp_path / "kuvat"
    folder.mkdir()
    data = stories.greeting_json(brand, g, brand.photos[0], folder)
    assert data["kind"] == "keli" and data["weather"] == "tuulta 3 m/s" and data["temperature"] == "−3°"
    assert data["hours"][0] == {"label": "klo 10", "symbol": "rantaa", "temp": "−1°", "extra": "3 m/s"}
    assert data["logo"] == {"file": "logo-seura.png", "bbox": [20, 30, 180, 70]}       # kuva kokonaisena + näkyvä alue
    assert data["sources"][0]["logo"]["file"] == "lahde-0.png" and data["sources"][1]["logo"] is None
    assert data["sun"] == [540.0, 576.0] and data["sun_times"] == ["09.21", "15.02", "13.02"]
    for name in ("kuva.jpg", "kuva-savy.jpg", "taivas.png", "logo-seura.png", "logo-rata.png", "lahde-0.png"):
        assert (folder / name).is_file()
    assert not list(folder.glob("*.json"))                 # JSON ei saa olla kuvakansiossa


def test_greeting_saavideo_failure_falls_back(monkeypatch, tmp_path):
    brand = _greeting_brand(tmp_path)
    exe = tmp_path / "saavideo.exe"
    exe.write_bytes(b"")
    calls = []

    def broken(exe_, data, name, media=None):
        calls.append((data["kind"], media is not None))
        raise RuntimeError("testi")

    monkeypatch.setattr(stories, "render_saavideo", broken)
    monkeypatch.setattr(stories, "encode_video", lambda frames, crf=0: (b"mp4", "mp4"))
    monkeypatch.setattr(stories, "greeting_frames", lambda *a, **k: iter(()))
    g = stories.Greeting("Otsikko", "Alarivi", sky="aurinko")
    st = stories.greeting_video(brand, g, saavideo=str(exe))
    assert calls == [("keli", True)] and st.data == b"mp4" and st.filename == "keli.mp4"
    calls.clear()
    stories.greeting_video(brand, g, saavideo="off")             # pois päältä: suoraan Python-piirto
    assert calls == []
