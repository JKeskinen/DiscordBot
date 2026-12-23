"""Suomen radat ja niiden koordinaatit Metrixistä (yksi haku, noin 2 Mt).

    https://discgolfmetrix.com/api.php?content=courses_list&country_code=FI

Vastauksessa X on leveysaste ja Y pituusaste. Osa koordinaateista on virheellisiä: Suomen ulkopuoliset jätetään pois.
"""
from __future__ import annotations

import html
import json

from .http import HttpClient

COURSES_URL = "https://discgolfmetrix.com/api.php?content=courses_list&country_code=FI"
LON, LAT = (19.0, 32.0), (59.0, 70.5)


def parse_courses(text: str) -> list[list]:
    """[[nimi, lon, lat, kaupunki, onko päärata], …]. Heittää ValueErrorin, jos vastaus ei ole ratalista."""
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("courses"), list):
        raise ValueError("Metrixin vastaus ei ole ratalista")
    out = []
    for c in data["courses"]:
        try:
            lat, lon = float(c["X"]), float(c["Y"])
        except (KeyError, TypeError, ValueError):
            continue
        if LON[0] < lon < LON[1] and LAT[0] < lat < LAT[1]:
            out.append([" ".join(html.unescape(c.get("Fullname") or "").split()), round(lon, 4), round(lat, 4),
                        html.unescape(c.get("City") or "").strip(), not c.get("ParentID")])
    if not out:
        raise ValueError("Metrixin ratalista on tyhjä")
    return out


async def fetch_courses(http: HttpClient) -> list[list]:
    return parse_courses(await http.get_text(COURSES_URL, timeout=60))
