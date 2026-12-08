"""Auringonlasku ilman verkkoa (NOAA:n yksinkertaistettu laskukaava, tarkkuus noin minuutti).

Kelitervehdys kertoo, milloin aurinko laskee ja milloin viimeistään kannattaa aloittaa
kierros (kierros kestää noin 2 h): "Aurinko laskee 15.02, joten aloita heitot 13.02".
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone, tzinfo


def sunset(day: date, lat: float, lng: float, tz: tzinfo, rise: bool = False) -> datetime | None:
    """Auringonlaskun (rise=True: nousun) aika paikallista aikaa. None, jos aurinko ei laske tai ei nouse."""
    n = day.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)                       # vuoden kulma (radiaaneina)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                       - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    cos_ha = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1 <= cos_ha <= 1:
        return None
    ha = math.degrees(math.acos(cos_ha))
    minutes = 720 - 4 * (lng + (ha if rise else -ha)) - eqtime   # aika UTC-minuutteina keskiyöstä
    utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=minutes)
    return utc.astimezone(tz)


def daylight_note(day: date, lat: float, lng: float, tz: tzinfo, round_hours: float = 2) -> str:
    """"Aurinko laskee 19.47, joten aloita heitot 17.47". Tyhjä, jos laskua ei ole."""
    s = sunset(day, lat, lng, tz)
    if s is None:
        return ""
    start = s - timedelta(hours=round_hours)
    return f"Aurinko laskee {s:%H.%M}, joten aloita heitot {start:%H.%M}"


def sunrise(day: date, lat: float, lng: float, tz: tzinfo) -> datetime | None:
    """Auringonnousun aika paikallista aikaa. None kaamoksessa ja yöttömänä yönä."""
    return sunset(day, lat, lng, tz, rise=True)


def sun_times(day: date, lat: float, lng: float, tz: tzinfo, round_hours: float = 2) -> tuple[str, str, str]:
    """(nousu, lasku, aloita kierros viimeistään) muodossa "HH.MM". Tyhjät, jos aurinko ei nouse tai laske."""
    up, down = sunrise(day, lat, lng, tz), sunset(day, lat, lng, tz)
    if up is None or down is None:
        return "", "", ""
    return f"{up:%H.%M}", f"{down:%H.%M}", f"{down - timedelta(hours=round_hours):%H.%M}"
