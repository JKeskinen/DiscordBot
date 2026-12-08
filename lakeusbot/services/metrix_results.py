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

Metrix antaa tulokset vain noin vuoden ajalta: vanhemmista kisoista rajapinta
palauttaa virheen. Siksi botti tallentaa tulokset omaan arkistoonsa (db.py, archive_results).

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


def _holes_played(result: dict[str, Any]) -> int:
    """Montako väylää pelaaja on heittänyt."""
    holes = result.get("PlayerResults") or []
    return sum(1 for h in holes if isinstance(h, dict) and h.get("Result") not in (None, ""))


def _played(result: dict[str, Any]) -> bool:
    """True, jos pelaaja on heittänyt vähintään yhden väylän."""
    return _holes_played(result) > 0


def _par(tracks: list[Any]) -> int | None:
    """Radan par väylien pareista (None, jos jokin par puuttuu)."""
    pars = [t.get("Par") for t in tracks if isinstance(t, dict)]
    try:
        return sum(int(p) for p in pars) if pars else None
    except (TypeError, ValueError):
        return None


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
            holes=_holes_played(r),
        )
        for r in played
    ]
    tracks = [t for t in comp.get("Tracks") or [] if isinstance(t, dict)]
    return CompetitionResults(
        competition_id=str(comp.get("ID") or ""),
        name=html.unescape(comp.get("Name") or ""),
        rows=rows,
        handicap=_parse_handicap(comp.get("WeeklyHC") or []),
        date=str(comp.get("Date") or ""),
        time=str(comp.get("Time") or ""),
        course=html.unescape(str(comp.get("CourseName") or "")).replace("&rarr;", "→"),
        course_id=str(comp.get("CourseID") or ""),
        holes=len(tracks),
        par=_par(tracks),
        metrix_type=str(comp.get("Type") or ""),
    )


def sub_competition_ids(text: str) -> list[str]:
    """Monikierroksisen kisan kierrosten (tai sarjan osakisojen) numerot, esim. seuranmestaruuden kierrokset."""
    data = json.loads(text)
    comp = data.get("Competition") if isinstance(data, dict) else None
    subs = (comp or {}).get("SubCompetitions") or []
    return [str(c.get("ID")) for c in subs if isinstance(c, dict) and c.get("ID")]


async def fetch_results(http: HttpClient, competition_id: str) -> CompetitionResults | None:
    return parse_results_json(await http.get_text(API_URL.format(id=competition_id)))


async def fetch_results_with_rounds(http: HttpClient, competition_id: str) -> tuple[CompetitionResults | None, list[str]]:
    """(tulokset, kierrosten numerot). Kierrokset arkistoidaan erikseen (rataennätys lasketaan kierroksista)."""
    text = await http.get_text(API_URL.format(id=competition_id))
    return parse_results_json(text), sub_competition_ids(text)
