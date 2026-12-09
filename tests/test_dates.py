from datetime import date, datetime

from lakeusbot.dates import date_fi, day_month, fmt_short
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
