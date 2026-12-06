"""Kisojen tulokset Metrixin avoimesta rajapinnasta.

Metrix tarjoaa tulokset JSON-muodossa osoitteessa
`https://discgolfmetrix.com/api.php?content=result&id=<kisan id>`.

Vastauksen rakenne (lyhennettynä):

    {"Competition": {
        "ID": 3523248, "Name": "FGK viikkarit 2026 &rarr; vko 1", "Date": "2026-01-03",
        "Results": [
            {"UserID": "23665", "Name": "...", "ClassName": "Avoin",
             "Sum": 53, "Diff": -3, "Place": 1, "DNF": null,
             "PlayerResults": [{"Result": "3", ...}, ...]},
            ...
        ],
        "WeeklyHC": [...],          # tasoitustulokset, jos kisa on HC-kisa
        "SubCompetitions": [...]    # monikierroksisen kisan kierrokset
    }}

Ennen kuin kierros on pelattu, `PlayerResults` sisältää tyhjiä listoja ja
kaikilla on `Sum` 0. Silloin kisalla ei vielä ole tuloksia.
"""
from __future__ import annotations

import html
import json
from typing import Any

from ..models import CompetitionResults, HandicapRow, ResultRow
from .http import HttpClient

API_URL = "https://discgolfmetrix.com/api.php?content=result&id={id}"


def _played(result: dict[str, Any]) -> bool:
    """True, jos pelaaja on heittänyt vähintään yhden väylän."""
    holes = result.get("PlayerResults") or []
    return any(isinstance(h, dict) and h.get("Result") not in (None, "") for h in holes)


def _diff_text(value: Any) -> str:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return ""
    return "E" if n == 0 else f"{n:+d}"


def _parse_handicap(items: list[Any]) -> list[HandicapRow]:
    """WeeklyHC-listan rivit. Kenttien nimet vaihtelevat, joten luetaan varovasti."""
    rows: list[HandicapRow] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = item.get("Name") or item.get("PlayerName") or ""
        if not name:
            continue
        place = item.get("Place") or item.get("Position")
        rows.append(
            HandicapRow(
                place=int(place) if str(place or "").isdigit() else None,
                name=html.unescape(str(name)),
                metrix_rating=str(item.get("Rating") or item.get("MetrixRating") or ""),
                score_rating=str(item.get("ScoreRating") or item.get("RoundRating") or ""),
                change=str(item.get("Change") or item.get("RatingChange") or ""),
            )
        )
    rows.sort(key=lambda r: (r.place or 999, r.name))
    return rows


def parse_results_json(text: str) -> CompetitionResults | None:
    """Palauttaa tulokset tai None, jos kisaa ei ole vielä pelattu."""
    data = json.loads(text)
    comp = data.get("Competition") if isinstance(data, dict) else None
    if not comp:
        return None
    raw = [r for r in comp.get("Results") or [] if isinstance(r, dict)]
    played = [r for r in raw if _played(r) and not r.get("DNF")]
    if not played:
        return None
    rows = [
        ResultRow(
            place=int(r["Place"]) if str(r.get("Place") or "").isdigit() else None,
            name=html.unescape(r.get("Name") or ""),
            class_name=html.unescape(r.get("ClassName") or ""),
            total=str(r.get("Sum") or ""),
            to_par=_diff_text(r.get("Diff")),
            metrix_id=str(r.get("UserID") or ""),
        )
        for r in played
    ]
    return CompetitionResults(
        competition_id=str(comp.get("ID") or ""),
        name=html.unescape(comp.get("Name") or ""),
        rows=rows,
        handicap=_parse_handicap(comp.get("WeeklyHC") or []),
        date=str(comp.get("Date") or ""),
        time=str(comp.get("Time") or ""),
        course=html.unescape(str(comp.get("CourseName") or "")).replace("&rarr;", "→"),
    )


async def fetch_results(http: HttpClient, competition_id: str) -> CompetitionResults | None:
    return parse_results_json(await http.get_text(API_URL.format(id=competition_id)))
