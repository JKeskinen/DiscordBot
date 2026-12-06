"""Kotiradan kävijälaskuri (visitors.py, cogs/visitors.py).

Esimerkkidata tests/samples/kavijalaskuri_gviz.txt on Ahonkylän laskurin kausi 2026
(13.6.–30.9.) Googlen gviz-muodossa: päivämäärä ja tunneittaiset ohitukset.
"""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from lakeusbot.stories import Brand, visitors_story
from lakeusbot.visitors import (
    Day,
    VisitorError,
    busiest_day,
    count,
    month_report,
    num,
    parse_gviz,
    place_forms,
    previous_month,
    previous_week,
    status_text,
    total,
    week_report,
)
from tests.conftest import sample

TZ = ZoneInfo("Europe/Helsinki")
COURSE = "Ahonkylä Disc Golf"


@pytest.fixture(scope="module")
def days() -> list[Day]:
    return parse_gviz(sample("kavijalaskuri_gviz.txt"))


def test_parse_gviz(days):
    assert (days[0].day, days[-1].day, len(days)) == (date(2026, 6, 13), date(2026, 9, 30), 103)
    assert len(days[0].hours) == 24
    assert num(total(days)) == "9 222"              # sama kuin taulukon kauden summa
    record = busiest_day(days)
    assert (record.day, count(record.visitors)) == (date(2026, 7, 4), 195)


def test_parse_gviz_errors():
    with pytest.raises(VisitorError):
        parse_gviz("<html>Kirjaudu sisään</html>")
    with pytest.raises(VisitorError):
        parse_gviz('google.visualization.Query.setResponse({"status":"error","errors":[{"reason":"access_denied"}]});')


def test_rounding_and_names():
    assert (count(12.5), count(12.4), num(1068)) == (13, 12, "1 068")
    assert place_forms(COURSE) == ("Ahonkylän", "Ahonkylässä")
    assert previous_week(date(2026, 7, 6)) == (date(2026, 6, 29), date(2026, 7, 5))
    assert previous_month(date(2027, 1, 1)) == (2026, 12)


def test_week_report(days):
    report = week_report(days, date(2026, 6, 29), COURSE)
    assert report.text == (
        "Ahonkylän radan viikko 27\n"
        "Radalla kävi 1 025 kävijää.\n"
        "Vilkkain päivä: lauantai 4.7., 195 kävijää.\n"
        "Vilkkain hetki: klo 20–21.\n"
        "Edellisellä viikolla 982 kävijää.\n"
        "Kiitos kaikille radalla kävineille!"
    )
    assert [label for label, _ in report.bars] == ["ma", "ti", "ke", "to", "pe", "la", "su"]


def test_week_record_and_quiet_week():
    # Kaksi viikkoa: toinen on ennätys. Hiljainen viikko (alle 20) ei tee raporttia.
    def day(d, n):
        return Day(d, tuple([0.0] * 18 + [float(n)] + [0.0] * 5))
    data = [day(date(2026, 6, 1), 30), day(date(2026, 6, 8), 50), day(date(2026, 6, 15), 5)]
    assert "Uusi viikkoennätys!" in week_report(data, date(2026, 6, 8)).lines
    assert "Vilkkain hetki: klo 18–19." in week_report(data, date(2026, 6, 8)).lines
    assert week_report(data, date(2026, 6, 15)) is None
    assert week_report(data, date(2026, 12, 7)) is None


def test_month_report(days):
    report = month_report(days, 2026, 7, COURSE)
    assert report.text.splitlines() == [
        "Ahonkylän rata, heinäkuu 2026",
        "Kuukauden aikana radalla kävi 3 323 kävijää, keskimäärin 107 päivässä.",
        "Kesäkuussa kävijöitä oli 2 631.",
        "Vilkkain päivä: lauantai 4.7., 195 kävijää.",
        "Suosituin viikonpäivä: keskiviikko.",
        "Vilkkain kellonaika: klo 20–21.",
        "Kaudella 2026 tähän mennessä 5 954 kävijää.",
        "Uusi kuukausiennätys!",
        "Kiitos, että pelaatte Ahonkylässä!",
    ]
    assert report.bars[0][0] == "vko 27"
    # Kesäkuu on kauden ensimmäinen kuukausi: ei edellistä kuukautta eikä kauden summaa erikseen
    june = month_report(days, 2026, 6, COURSE).text
    assert "Toukokuussa" not in june and "Kaudella" not in june
    assert month_report(days, 2026, 11, COURSE) is None


def test_status_text(days):
    assert status_text(days, COURSE).splitlines() == [
        "Ahonkylän kävijälaskuri, viimeisin tieto 30.9.2026",
        "Viimeisin päivä (ke 30.9.): 2 kävijää",
        "Viikko 40 (ma 28.9. alkaen): 3 kävijää",
        "Syyskuu: 1 151 kävijää",
        "Kausi 2026: 9 222 kävijää",
        "Ennätyspäivä: la 4.7.2026, 195 kävijää",
    ]
    assert "ei ole vielä tietoja" in status_text([], COURSE)


def test_story(days):
    story = visitors_story(Brand("Lakeus Disc Golf"), week_report(days, date(2026, 6, 29), COURSE), date(2026, 7, 6))
    assert story.data[:4] == b"\x89PNG" and story.still == story.data
    assert story.filename == "kavijat-viikko-27.png"
    assert story.caption.startswith("Ahonkylän radan viikko 27\n") and "#frisbeegolf" in story.caption


def _cog(db, days, now, sent):
    from lakeusbot.cogs import visitors

    async def send_to(channel, content=None, files=None):
        sent.append((channel, content))
        return True

    async def fetch():
        return days

    social = SimpleNamespace(brand=Brand("Lakeus Disc Golf"), can_publish=lambda: False)
    cog = visitors.Visitors.__new__(visitors.Visitors)
    cog.bot = SimpleNamespace(now=lambda: now, send_to=send_to, get_cog=lambda name: social,
                              config=SimpleNamespace(home_course=COURSE, visitor_sheet_id="x", visitor_report_hour=10))
    cog.db = db
    cog.days = fetch
    return cog


async def test_weekly_post_once_to_weather_channel(db, days):
    now = datetime(2026, 7, 6, 10, 0, tzinfo=TZ)
    sent = []
    cog = _cog(db, days, now, sent)
    assert await cog.post_week(now, days)
    assert not await cog.post_week(now, days)          # vain kerran viikossa
    assert len(sent) == 1 and sent[0][0] == "social"
    assert sent[0][1].startswith("Ahonkylän radan viikko 27\nRadalla kävi 1 025 kävijää.")
    assert "#" not in sent[0][1]


async def test_weekly_waits_for_last_day(db, days):
    now = datetime(2026, 7, 6, 10, 0, tzinfo=TZ)
    sent = []
    partial = [d for d in days if d.day <= date(2026, 7, 4)]     # sunnuntain tieto puuttuu vielä
    cog = _cog(db, partial, now, sent)
    assert not await cog.post_week(now, partial, late=False)
    assert await cog.post_week(now, partial, late=True)


async def test_monthly_post(db, days):
    now = datetime(2026, 8, 1, 10, 0, tzinfo=TZ)
    sent = []
    cog = _cog(db, days, now, sent)
    assert await cog.post_month(now, days)
    assert sent[0][1].startswith("Ahonkylän rata, heinäkuu 2026\nKuukauden aikana")
    assert not await cog.post_month(now, days)


async def test_test_story_falls_back_to_latest_data(db, days):
    """Joulukuussa (ei tietoja) testitarina tehdään viimeisimmältä viikolta/kuukaudelta, jolta tietoja on."""
    now = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)
    cog = _cog(db, days, now, [])
    story, _ = await cog.week_story()
    assert story.filename == "kavijat-viikko-38.png"      # viikoilla 39 ja 40 alle 20 kävijää
    story, _ = await cog.month_story()
    assert story.filename == "kavijat-2026-09.png"


def test_season_summary_when_counter_is_off(days):
    """Talvella (viimeisin tieto yli 2 viikkoa vanha) /laskuri näyttää kauden yhteenvedon."""
    from lakeusbot.visitors import season_report

    text = status_text(days, COURSE, date(2026, 12, 6))
    assert text.splitlines()[:3] == [
        "Ahonkylän kävijälaskuri on talvitauolla (viimeisin tieto 30.9.2026).",
        "Kausi 2026: 9 222 kävijää (13.6.–30.9.), keskimäärin 90 päivässä.",
        "Vilkkain kuukausi: heinäkuu, 3 323 kävijää.",
    ]
    assert "Vilkkain viikko: vko 25, 1 068 kävijää." in text
    assert status_text(days, COURSE, date(2026, 10, 5)).startswith("Ahonkylän kävijälaskuri, viimeisin tieto")
    report = season_report(days, 2026, COURSE)
    assert report.text.startswith("Ahonkylän radan kausi 2026\nKaudella radalla kävi 9 222 kävijää (13.6.–30.9.).")
    assert report.text.endswith("Kiitos kaudesta! Nähdään radalla keväällä.")
    assert [b for b, _ in report.bars] == ["kesä", "heinä", "elo", "syys"]
    assert season_report(days, 2025, COURSE) is None
