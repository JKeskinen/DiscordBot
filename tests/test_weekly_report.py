"""Kotiradan viikkarin raportti (weekly_report.py): Ahonkylän viikkarit #11, 20.9.2026."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from lakeusbot.models import CompetitionResults, ResultRow
from lakeusbot.services.metrix_competition import page_lines
from lakeusbot.services.weather import Observation, parse_observation
from lakeusbot.names import pretty_name
from lakeusbot.weekly_report import (
    Host,
    battle_note,
    class_reports,
    build_report,
    clean_class,
    clean_title,
    parse_hosts,
    split_message,
    weather_sentence,
)

TZ = ZoneInfo("Europe/Helsinki")
NAME = "Ahonkylän viikkarit #11 ISÄNTÄNÄ: POP PANKKI LAKEUS"


def r(place, name, cls, total, par):
    return ResultRow(place, name, cls, total=str(total), to_par=par)


RESULTS = CompetitionResults("3796390", NAME, [
    r(1, "Aleksi Koivisto", "Gold RPA", 58, "-3"), r(2, "Aaron Koivisto", "Gold RPA", 60, "-1"),
    r(2, "Tomi Mäkelä", "Gold RPA", 60, "-1"),
    r(1, "Johannes Hakala", "White RAD <935", 62, "+1"), r(2, "Jani Toivonen", "White RAD <935", 64, "+3"),
    r(3, "Miikka Vuorenmaa", "White RAD <935", 65, "+4"), r(4, "Neljäs", "White RAD <935", 70, "+9"),
    r(1, "Pekka Huhtanen", "Rating0 ILMAINEN", 71, "+10"), r(2, "Anssi Korpela", "Rating0 ILMAINEN", 72, "+11"),
    r(3, "Nina Mäki-Mantila", "Rating0 ILMAINEN", 93, "+32"),
])


def test_report_matches_model():
    hosts = parse_hosts("Ahonkylän viikkokisat SUNNUNTAINA klo 14:00.\nISÄNTÄ: VÄYLÄ 3 - POP PANKKI LAKEUS\n", NAME)
    text = build_report(RESULTS, datetime(2026, 9, 20, 14, tzinfo=TZ), "https://discgolfmetrix.com/3796390", hosts,
                        Observation(14.2, 3.1, 0.0), datetime(2026, 9, 27, 14, tzinfo=TZ))
    assert text == """Ahonkylän viikkarit #11 su 20.9. – tulokset

Kiitos kaikille 10 pelaajalle! Keli suosi: +14 astetta, poutaa ja heikkoa tuulta (3 m/s).

Gold RPA (3 pelaajaa)
1. Aleksi Koivisto −3 (58)
T2. Aaron Koivisto −1 (60)
T2. Tomi Mäkelä −1 (60)
Tiukka kärkikamppailu: kolme parasta kahden heiton sisällä.

White RAD <935 (4 pelaajaa)
1. Johannes Hakala +1 (62)
2. Jani Toivonen +3 (64)
3. Miikka Vuorenmaa +4 (65)
Tiukka kärkikamppailu: kolme parasta kolmen heiton sisällä.

Rating0 (3 pelaajaa)
1. Pekka Huhtanen +10 (71)
2. Anssi Korpela +11 (72)
3. Nina Mäki-Mantila +32 (93)
Voitto ratkesi yhdellä heitolla.

Viikkarin isäntänä toimi POP Pankki Lakeus (väylä 3). Kiitos tuesta!

Täydet tulokset: https://discgolfmetrix.com/3796390
Seuraava viikkari su 27.9. klo 14. Tervetuloa!"""
    assert not any(ord(c) > 0x2600 for c in text)       # ei emojeja


def test_no_host_no_thanks():
    plain = CompetitionResults("1", "Ahonkylän viikkarit #12", RESULTS.rows)
    text = build_report(plain)
    assert "isäntä" not in text.lower() and "Seuraava" not in text and "Keli" not in text


def test_hosts():
    assert parse_hosts("", NAME) == [Host("POP Pankki Lakeus")]
    # nimi ja kuvaus: sama isäntä vain kerran, väylän kanssa
    assert parse_hosts(f"{NAME}\nISÄNTÄ: VÄYLÄ 3 - POP PANKKI LAKEUS", NAME) == [Host("POP Pankki Lakeus", 3)]
    many = "ISÄNNÄT:\nVÄYLÄ 3 - POP PANKKI LAKEUS\nVäylä 7 – Kahvila Kiekko Oy\n\nSääntöjä: PDGA"
    assert parse_hosts(many) == [Host("POP Pankki Lakeus", 3), Host("Kahvila Kiekko Oy", 7)]
    text = build_report(RESULTS, hosts=parse_hosts(many))
    assert "Viikkarin isäntinä toimivat POP Pankki Lakeus (väylä 3) ja Kahvila Kiekko Oy (väylä 7). Kiitos tuesta!" in text
    assert parse_hosts("Tervetuloa kaikki!", "Ahonkylän viikkarit #12") == []


def test_names_and_classes():
    assert pretty_name("POP PANKKI LAKEUS") == "POP Pankki Lakeus"
    assert pretty_name("MÄKI-MANTILA KONE OY") == "Mäki-Mantila Kone Oy"
    assert pretty_name("Kahvila Kiekko") == "Kahvila Kiekko"
    assert pretty_name("ILMAJOEN KUNTA") == "Ilmajoen kunta"
    assert clean_title(NAME) == "Ahonkylän viikkarit #11"
    assert clean_title("Ahonkylän viikkarit 2026 &rarr; Ahonkylän viikkarit #11 ISÄNTÄNÄ: X") == "Ahonkylän viikkarit #11"
    assert clean_class("Rating0 ILMAINEN") == "Rating0" and clean_class("Gold RPA") == "Gold RPA"


def test_battle_notes():
    rows = lambda *scores: [r(i + 1, f"P{i}", "A", s, "") for i, s in enumerate(scores)]  # noqa: E731
    assert battle_note(rows(50, 50, 52)) == ""                       # tasan kärjessä: T1 riittää
    assert battle_note(rows(50, 51, 60)) == "Voitto ratkesi yhdellä heitolla."
    assert battle_note(rows(50, 52, 53)) == "Tiukka kärkikamppailu: kolme parasta kolmen heiton sisällä."
    assert battle_note(rows(50, 55, 56)) == "Varma voitto, eroa kakkoseen viisi heittoa."
    assert battle_note(rows(50, 53, 58)) == ""
    assert battle_note(rows(50)) == ""


def test_weather_sentences():
    assert weather_sentence(None) == ""
    assert weather_sentence(Observation(22, 2, 0)) == "Täydellinen keli: +22 astetta, poutaa ja heikkoa tuulta (2 m/s)."
    assert weather_sentence(Observation(8, 4, 2.4)) == "Sää koetteli: sadetta, +8 astetta ja tuulta 4 m/s."
    assert weather_sentence(Observation(-6, 2, 0)) == "Pakkaskeli: −6 astetta, poutaa ja heikkoa tuulta (2 m/s)."
    assert weather_sentence(Observation(10, 9, 0)) == "Tuulinen keli (9 m/s) teki heitoista haastavia: +10 astetta ja poutaa."
    assert weather_sentence(Observation(10, 6, 0)) == "Keli: +10 astetta, poutaa ja tuulta 6 m/s."
    assert weather_sentence(Observation(1, 2, 0)) == "Keli suosi: +1 aste, poutaa ja heikkoa tuulta (2 m/s)."


def test_parse_observation():
    xml = """<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0"
      xmlns:BsWfs="http://xml.fmi.fi/schema/wfs/2.0">
      {}
    </wfs:FeatureCollection>"""
    el = ("<wfs:member><BsWfs:BsWfsElement><BsWfs:Time>2026-09-20T11:00:00Z</BsWfs:Time>"
          "<BsWfs:ParameterName>{}</BsWfs:ParameterName><BsWfs:ParameterValue>{}</BsWfs:ParameterValue>"
          "</BsWfs:BsWfsElement></wfs:member>")
    body = "".join(el.format(n, v) for n, v in [("t2m", 13.8), ("t2m", 14.6), ("ws_10min", 2.1), ("ws_10min", 3.4),
                                                ("r_1h", -1), ("r_1h", "NaN")])
    obs = parse_observation(xml.format(body))
    assert obs == Observation(14.2, 3.4, 0.0) and not obs.rained
    assert parse_observation(xml.format("")) is None


def test_page_lines_keeps_rows():
    html = "<html><body><h1>X</h1><div>Kuvaus<br>ISÄNTÄ: VÄYLÄ 3 - POP PANKKI LAKEUS<br>Hinta 3€</div></body></html>"
    assert parse_hosts(page_lines(html)) == [Host("POP Pankki Lakeus", 3)]


def test_split_message():
    text = "\n\n".join("x" * 800 for _ in range(4))
    parts = split_message(text)
    assert len(parts) == 2 and all(len(p) <= 1900 for p in parts)


def test_host_in_story_image():
    from lakeusbot.stories import _podium_lines
    from lakeusbot.weekly_report import class_reports, host_story_lines

    assert host_story_lines([]) == []
    assert host_story_lines([Host("POP Pankki Lakeus", 3)]) == ["Kiitos väyläisännälle!", "POP Pankki Lakeus (väylä 3)"]
    lines = _podium_lines(class_reports(RESULTS), host_story_lines([Host("POP Pankki Lakeus", 3)]))
    assert lines[-2:] == [("win", "Kiitos väyläisännälle!", ""), ("host", "POP Pankki Lakeus (väylä 3)", "")]
    assert _podium_lines(class_reports(RESULTS))[-1][0] == "player"


def test_pick_weekly_by_day_or_link():
    from lakeusbot.cogs.social import parse_day, row_from_results
    from lakeusbot.services.metrix_results import parse_results_json

    now = datetime(2026, 12, 6, 12, tzinfo=TZ)
    assert parse_day("20.9.2026", now) == datetime(2026, 9, 20, tzinfo=TZ)
    assert parse_day("20.9.", now) == datetime(2026, 9, 20, tzinfo=TZ)
    assert parse_day("24.12.", now) == datetime(2025, 12, 24, tzinfo=TZ)       # tulevaa päivää ei ole pelattu
    assert parse_day("3796390", now) is None and parse_day("31.2.2026", now) is None

    import json
    res = parse_results_json(json.dumps({"Competition": {
        "ID": 3796390, "Name": NAME, "Date": "2026-09-20", "Time": "14:00:00",
        "CourseName": "Ahonkylä Disc Golf &rarr; NEW 2026",
        "Results": [{"Name": "Aleksi Koivisto", "ClassName": "Gold RPA", "Sum": 58, "Diff": -3, "Place": 1,
                     "PlayerResults": [{"Result": "3"}]}]}}))
    row = row_from_results(res, TZ)
    assert row.start_at == datetime(2026, 9, 20, 14, tzinfo=TZ) and row.url == "https://discgolfmetrix.com/3796390"
    assert row.course == "Ahonkylä Disc Golf → NEW 2026"


METRIX_PAGE = """<html><body>
<ul class="sidebar">
 <li><a href="/1"><b>Ahonkylän viikkarit #5 ISÄNTÄNÄ: IDEAPARK</b></a> 7/14/26 18:00</li>
 <li><a href="/2"><b>Ahonkylän viikkarit #8 ISÄNTÄNÄ: LÄNNEN/PALON KATSASTUS</b></a> 8/11/26 18:00</li>
 <li><a href="/3"><b>Ahonkylän viikkarit #10 ISÄNTÄNÄ: Grillisepät</b></a> 9/8/26 18:00</li>
 <li><a href="/4"><b>Ahonkylän viikkarit #11 ISÄNTÄNÄ: POP PANKKI LAKEUS</b></a> 9/20/26 14:00</li>
</ul>
<h1><b>Ahonkylän viikkokisat SUNNUNTAINA klo 14:00.</b></h1>
<h2><b>ISÄNTÄ:</b></h2>
<h2><b>VÄYLÄ 3 - POP</b> <b>PANKKI</b> <b>LAKEUS</b></h2>
<p><b>Ryhmän numero on lähtöväylä, jolta aloitatte kisan.</b></p>
</body></html>"""


def test_week_host_and_season_hosts_from_metrix_page():
    """Viikon isäntä kuvauksesta; sivupalkin muiden viikkarien isännät ovat kauden muita isäntiä."""
    from lakeusbot.weekly_report import season_hosts

    lines = page_lines(METRIX_PAGE)
    hosts = parse_hosts(lines, NAME)
    assert hosts == [Host("POP Pankki Lakeus", 3)]
    season = season_hosts(lines.splitlines() + ["Ahonkylän viikkarit #5 ISÄNTÄNÄ: IDEAPARK"], exclude=hosts)
    assert season == ["Ideapark", "Lännen/Palon Katsastus", "Grillisepät"]
    text = build_report(RESULTS, hosts=hosts, season=season)
    assert "Viikkarin isäntänä toimi POP Pankki Lakeus (väylä 3). Kiitos tuesta!" in text
    assert "Menossa mukana:\nIdeapark, Lännen/Palon Katsastus, Grillisepät" in text


def test_season_names_not_split():
    from PIL import Image, ImageDraw

    from lakeusbot.stories import _font, _wrap_names

    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    names = ["Ideapark", "Stark Seinäjoki", "Juha Ylinen", "Lännen/Palon Katsastus", "Lakka", "Ilmajoen kunta"]
    lines = _wrap_names(d, names, _font(32), 500)
    assert len(lines) > 1 and any("Lännen/Palon Katsastus" in line for line in lines)
    assert sum(line.count(" · ") + 1 for line in lines) == len(names)


def test_tulokset_command_uses_same_top3_rules():
    # /tulokset: samat luokat ja top 3 kuin viikkariraportissa, jaettu sija T2 ja ± ensin.
    from lakeusbot.formatting import podium_lines
    lines = podium_lines(RESULTS)
    assert "🥇 Aleksi Koivisto −3 (58)" in lines
    assert "🥈 T2 Aaron Koivisto −1 (60)" in lines and "🥈 T2 Tomi Mäkelä −1 (60)" in lines


@pytest.mark.parametrize("text, host", [
    ("Ahonkylän viikkarit kisataan tiistaisin klo 18.00. Tämän viikon isäntänä: Grillisepät", "Grillisepät"),
    ("Ahonkylän parikisat joka kuun viimeinen tiistai! Lähtö klo 18.00 Isäntänä: POP Pankki Lakeus", "POP Pankki Lakeus"),
    ("Tämän viikon isäntänä: Grillisepät. Tervetuloa!", "Grillisepät"),
    ("Kisataan tiistaisin. Isäntänä: Hautala Service Oy.", "Hautala Service Oy"),
    ("Lähtö klo 18 Isäntänä: Lakka", "Lakka"), ("Kisan isäntänä: Lakka", "Lakka"),
    ("Isäntä: väylä 3 - POP Pankki Lakeus.", "POP Pankki Lakeus"),
    ("Ensi viikon isäntänä: Lakka", None), ("Viime viikon isäntänä: Lakka", None),
    ("Ahonkylän viikkarit #5 ISÄNTÄNÄ: IDEAPARK 7/14/26 18:00", None),          # sivupalkin toinen kisa
])
def test_host_from_description_sentence(text, host):
    assert [h.name for h in parse_hosts(text)] == ([host] if host else [])


def test_battle_note_with_unfinished_rounds():
    """Tapaninpäivän heittelyt 26.12.2026 (Metrix 3853879): 4. sijalla 6 väylää ja 25 heittoa, voittajalta puuttuu sija."""
    data = [(None, "27", 9), (2, "28", 9), (3, "31", 9), (4, "25", 6), (5, "21", 4)]
    res = CompetitionResults("3853879", "Tapaninpäivän heittelyt",
                             [ResultRow(p, f"Pelaaja {i}", "", t, "", holes=h) for i, (p, t, h) in enumerate(data)])
    [report] = class_reports(res)
    assert report.note == "" and [p.total for p in report.placings] == ["28", "31"]
    assert battle_note([ResultRow(1, "A", "", "50", holes=18), ResultRow(2, "B", "", "30", holes=9)]) == ""
    assert battle_note([ResultRow(1, "A", "", "50", holes=18), ResultRow(2, "B", "", "52", holes=18),
                        ResultRow(3, "C", "", "30", holes=9)]) == ""


def test_class_without_places_does_not_hide_other_winners():
    from lakeusbot.formatting import podium_lines

    res = CompetitionResults("1", "Viikkarit", [ResultRow(None, "Kesken", "Naiset", "20", "+1", holes=6),
                                                ResultRow(1, "Voittaja", "Avoin", "50", "-4", holes=18)])
    assert len(podium_lines(res)) == 1 and "Voittaja" in podium_lines(res)[0]
