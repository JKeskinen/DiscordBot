"""Päivämäärien jäsennys ja muotoilu.

Metrix näyttää päivämäärät amerikkalaisessa muodossa (KK/PP/VV), esimerkiksi
`12/5/26 12:00` = 5.12.2026 klo 12. Pistemuoto (`5.12.2026`) tulkitaan
suomalaisittain (PP.KK.VVVV).
"""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

_FORMATS = (
    "%m/%d/%y %H:%M",
    "%m/%d/%y",
    "%m/%d/%Y %H:%M",
    "%m/%d/%Y",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
    "%d.%m.%y %H:%M",
    "%d.%m.%y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%b %d, %Y",  # PDGA: "Dec 22, 2025"
)
_OFFSET_RE = re.compile(r"\s*[+-]\d{2}:\d{2}$")  # Metrix lisää joskus aikavyöhykkeen, esim. "+02:00"

# Yhteislähdön merkintä kisalistan päivän perässä: "7/21/26 18:00 Golf start"
_SHOTGUN_RE = re.compile(r"\s*\b(?:golf|shotgun)\s+start\s*$", re.IGNORECASE)

WEEKDAYS = ("ma", "ti", "ke", "to", "pe", "la", "su")   # ainoa viikonpäivälista, käytä tätä


def parse_datetime(text: str, tz: ZoneInfo) -> datetime | None:
    """Muuttaa tekstin aikaleimaksi tai palauttaa None, jos muoto on tuntematon."""
    text = _OFFSET_RE.sub("", " ".join((text or "").split()))
    if not text:
        return None
    for fmt in _FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


# Käyttäjän kirjoittama määräaika: "31.12.2026 klo 20:00", "31.12. klo 20", "to 31.12.26"
_DEADLINE_RE = re.compile(
    r"(?:(?:ma|ti|ke|to|pe|la|su)\s+)?(\d{1,2})\.\s*(\d{1,2})(?:\.\s*(\d{4})|\.(\d{2}))?\.?"
    r"(?:,?\s+(?:klo\s*)?(\d{1,2})(?:[.:](\d{2}))?)?", re.IGNORECASE)


def parse_deadline(text: str, now: datetime, default_hour: int) -> datetime | None:
    """Määräaika suomalaisessa muodossa. Ilman vuotta seuraava sellainen päivä, ilman kellonaikaa klo default_hour."""
    m = _DEADLINE_RE.fullmatch(" ".join((text or "").split()))
    if not m:
        return None
    day, month, year, short_year, hour, minute = (int(g) if g else None for g in m.groups())
    if short_year is not None:
        year = 2000 + short_year
    for y in (year,) if year else (now.year, now.year + 1):
        try:
            at = datetime(y, month, day, default_hour if hour is None else hour, minute or 0, tzinfo=now.tzinfo)
            at = datetime.fromtimestamp(at.timestamp(), now.tzinfo)     # kesäaikaan siirryttäessä puuttuva tunti
        except (ValueError, OverflowError, OSError):    # Windowsissa OSError hyvin vanhasta vuodesta
            continue
        if year or at > now:
            return at
    return None


def parse_date_range(text: str, tz: ZoneInfo) -> tuple[datetime | None, datetime | None]:
    """Jäsentää muodon "alku - loppu". Palauttaa (alku, loppu), loppu voi olla None.

    Yhteislähdön merkintä ohitetaan: "7/21/26 18:00 Golf start" -> 21.7.2026 klo 18.
    """
    parts = [_SHOTGUN_RE.sub("", p).strip() for p in re.split(r"\s+-\s+", text or "") if p.strip()]
    if not parts:
        return None, None
    start = parse_datetime(parts[0], tz)
    end = parse_datetime(parts[-1], tz) if len(parts) > 1 else None
    return start, end


def fmt_date(dt: datetime | None, with_time: bool = True) -> str:
    """Suomalainen muoto, esim. "la 5.12.2026 klo 12:00"."""
    if dt is None:
        return "?"
    s = f"{WEEKDAYS[dt.weekday()]} {dt.day}.{dt.month}.{dt.year}"
    if with_time and (dt.hour or dt.minute):
        s += f" klo {dt.hour}:{dt.minute:02d}"
    return s


def fmt_short(dt: date | datetime | None, missing: str = "?") -> str:
    """Lyhyt muoto listoihin, esim. "la 5.12."."""
    if dt is None:
        return missing
    return f"{WEEKDAYS[dt.weekday()]} {day_month(dt)}"


def day_month(d: date | datetime) -> str:
    """5.12."""
    return f"{d.day}.{d.month}."


def date_fi(value: str | date | datetime) -> str:
    """Päivä suomalaisittain: "2026-09-08" (tai date) -> "8.9.2026". Tuntematon teksti palautetaan ennallaan."""
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    return f"{day_month(value)}{value.year}"


def discord_relative(dt: datetime) -> str:
    """Discordin aikaleima, joka näkyy jokaiselle omassa ajassaan (esim. "2 päivän päästä")."""
    return f"<t:{int(dt.timestamp())}:R>"
