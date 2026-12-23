from datetime import date, datetime
from zoneinfo import ZoneInfo

from lakeusbot.dates import date_fi, day_month, fmt_short, parse_date_range
from lakeusbot.names import player_name


def test_finnish_dates():
    assert date_fi("2026-09-08") == "8.9.2026"
    assert date_fi(date(2022, 11, 6)) == "6.11.2022"
    assert date_fi("ei päivä") == "ei päivä"
    assert day_month(date(2026, 12, 5)) == "5.12."
    assert fmt_short(datetime(2026, 12, 5, 12)) == "la 5.12."
    assert fmt_short(None) == "?" and fmt_short(None, missing="") == ""


def test_player_name():
    assert player_name("olavi koivunen") == "Olavi Koivunen"
    assert player_name("MÄKI-MANTILA NINA") == "Mäki-Mantila Nina"
    assert player_name("Janne  Sinisalmi") == "Janne Sinisalmi"


def test_shotgun_start():
    """Kisalistan yhteislähtö "Golf start" päivän perässä (Ahonkylän viikkarit #6/2026)."""
    tz = ZoneInfo("Europe/Helsinki")
    assert parse_date_range("7/21/26 18:00 Golf start", tz) == (datetime(2026, 7, 21, 18, tzinfo=tz), None)
    assert parse_date_range("7/18/26  Golf start", tz) == (datetime(2026, 7, 18, tzinfo=tz), None)
    assert parse_date_range("7/18/26 10:00 Golf start - 7/19/26", tz) == (
        datetime(2026, 7, 18, 10, tzinfo=tz), datetime(2026, 7, 19, tzinfo=tz))
    assert parse_date_range("7/18/26 joskus", tz) == (None, None)
