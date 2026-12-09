"""Ajastettujen tehtävien seuraavat ajoajat /tila-komentoa varten.

Jokainen ajastuksia tekevä osa (cog) kertoo schedule()-metodilla, mitä se tekee ja milloin
seuraavan kerran: [(selitys, seuraava ajo tai None = ei käytössä), ...]. Monet tehtävät
tarkistavat kellon 15 minuutin välein, mutta tässä näytetään oikea julkaisu- tai hakuaika.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

Entry = tuple[str, "datetime | None"]


def next_at(now: datetime, hour: int | None, minute: int = 0,
            day_ok: Callable[[date], bool] | None = None, max_days: int = 400) -> datetime | None:
    """Seuraava hetki klo hour.minute (tänään tai myöhemmin), jona day_ok(päivä) on tosi.

    hour None tai < 0 tarkoittaa, että tehtävä ei ole käytössä (palauttaa None)."""
    if hour is None or hour < 0:
        return None
    for i in range(max_days):
        d = now.date() + timedelta(days=i)
        at = now.replace(year=d.year, month=d.month, day=d.day, hour=hour, minute=minute, second=0, microsecond=0)
        if at > now and (day_ok is None or day_ok(d)):
            return at
    return None


def weekdays(*days: int) -> Callable[[date], bool]:
    """Päiväehto viikonpäiville (0 = ma … 6 = su)."""
    return lambda d: d.weekday() in days


def collect(cogs, now: datetime) -> list[Entry]:
    """Kaikkien osien ajastukset seuraavan ajon mukaan järjestettyinä (pois käytöstä olevat lopussa)."""
    out: list[Entry] = []
    for cog in cogs:
        fn = getattr(cog, "schedule", None)
        if callable(fn):
            try:
                out.extend(fn(now))
            except Exception:   # noqa: BLE001 - yksi rikkinäinen osa ei saa kaataa /tila-komentoa
                out.append((f"{type(cog).__name__}: ajastusta ei voitu laskea", None))
    far = now + timedelta(days=10_000)
    return sorted(out, key=lambda e: (e[1] is None, e[1] or far))
