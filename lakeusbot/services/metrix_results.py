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

import asyncio
import html
import json
from datetime import date
from typing import Any

from ..models import CompetitionResults, HandicapRow, ResultRow
from ..records import is_practice
from .http import HttpClient

API_URL = "https://discgolfmetrix.com/api.php?content=result&id={id}"
MAX_ROUNDS = 6           # yhteistulos lasketaan, jos kierroksia on enintään näin monta (sarjoja ei lasketa)
ROUND_GAP_DAYS = 4       # kierrokset ovat enintään näin monen päivän päässä toisistaan (muuten kyse on sarjasta)


def _holes_played(result: dict[str, Any]) -> int:
    """Montako väylää pelaaja on heittänyt."""
    holes = result.get("PlayerResults") or []
    return sum(1 for h in holes if isinstance(h, dict) and h.get("Result") not in (None, ""))


def _aces(result: dict[str, Any], tracks: list[Any]) -> list[int]:
    """Väylät, joilla pelaaja heitti holarin (väylän tulos 1). Väylän numero radan tiedoista."""
    out = []
    for i, h in enumerate(result.get("PlayerResults") or []):
        if isinstance(h, dict) and str(h.get("Result") or "").strip() == "1":
            track = tracks[i] if i < len(tracks) and isinstance(tracks[i], dict) else {}
            number = str(track.get("Number") or "").strip()
            out.append(int(number) if number.isdigit() else i + 1)
    return out


def _dnf(result: dict[str, Any]) -> bool:
    """True, jos pelaaja keskeytti tai ei aloittanut.

    Metrix antaa kentän DNF eri kisoissa eri muodossa: null tai "0" = pelasi loppuun,
    "1" = keskeytti, "2" = ei aloittanut tai sakkokortti. Merkkijono "0" ei siis ole keskeytys.
    """
    return str(result.get("DNF") or "").strip().lower() not in ("", "0", "false")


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
    played = [r for r in raw if _played(r) and not _dnf(r)]
    if not played:
        return None
    tracks = [t for t in comp.get("Tracks") or [] if isinstance(t, dict)]
    rows = [
        ResultRow(
            place=int(r["Place"]) if str(r.get("Place") or "").isdigit() else None,
            name=html.unescape(r.get("Name") or ""),
            class_name=html.unescape(r.get("ClassName") or ""),
            total=str(r.get("Sum") or ""),
            to_par=_diff_text(r.get("Diff")),
            metrix_id=str(r.get("UserID") or ""),
            holes=_holes_played(r),
            aces=_aces(r, comp.get("Tracks") or []),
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
        course_id=str(comp.get("CourseID") or ""),
        holes=len(tracks),
        par=_par(tracks),
        metrix_type=str(comp.get("Type") or ""),
    )


def parse_type(text: str) -> str:
    """Metrixin kisatyyppi numerona ("1" = harjoituskierros). ValueError, jos vastauksessa ei ole kisaa."""
    data = json.loads(text)
    comp = data.get("Competition") if isinstance(data, dict) else None
    if not isinstance(comp, dict):
        raise ValueError("vastauksessa ei ole kisaa")
    return str(comp.get("Type") or "")


def sub_competition_ids(text: str) -> list[str]:
    """Monikierroksisen kisan kierrosten (tai sarjan osakisojen) numerot, esim. seuranmestaruuden kierrokset."""
    data = json.loads(text)
    comp = data.get("Competition") if isinstance(data, dict) else None
    subs = (comp or {}).get("SubCompetitions") or []
    return [str(c.get("ID")) for c in subs if isinstance(c, dict) and c.get("ID")]


def _int(value: str) -> int | None:
    try:
        return int(str(value).strip().replace("−", "-"))
    except (TypeError, ValueError):
        return None


def _to_par(text: str) -> int | None:
    t = (text or "").strip().replace("−", "-")
    return 0 if t in ("E", "0") else _int(t)


def _base_name(name: str) -> str:
    """"KINKKUKISA 2026 → Kierros 1" -> "KINKKUKISA 2026"."""
    return name.split("→")[0].strip() if "→" in name else name


def combine_rounds(rounds: list[CompetitionResults], competition_id: str = "", name: str = "") -> CompetitionResults | None:
    """Monikierroksisen kisan yhteistulos kierrosten tuloksista.

    Metrix ei aina anna pääkisalle yhteistulosta (pääkisan `Results` on tyhjä, tulokset vain
    kierroksittain). Silloin heitot ja tulos suhteessa pariin lasketaan yhteen pelaajittain.
    Sijoitus lasketaan luokittain heittojen summasta, kuten Metrix tekee: tasatulos = jaettu sija.
    Pelaaja, jolta puuttuu kierros, on mukana ilman sijoitusta (keskeyttänyt).
    """
    rounds = [r for r in rounds if r is not None]
    if not rounds:
        return None
    first = rounds[0]
    players: dict[str, list[ResultRow]] = {}
    for res in rounds:
        for row in res.rows:
            players.setdefault(row.metrix_id or row.name, []).append(row)
    rows: list[ResultRow] = []
    for played in players.values():
        totals = [_int(r.total) for r in played]
        pars = [_to_par(r.to_par) for r in played]
        total = sum(t for t in totals if t is not None)
        diff = sum(p for p in pars if p is not None)
        # Kaikki kierrokset täysinä (kierrokset ovat samassa järjestyksessä, kun pelaaja on jokaisessa).
        complete = len(played) == len(rounds) and None not in totals and all(
            not res.holes or r.holes >= res.holes for r, res in zip(played, rounds))
        last = played[-1]
        rows.append(ResultRow(
            place=None, name=last.name, class_name=last.class_name or played[0].class_name,
            total=str(total) if total else "", to_par=_diff_text(diff) if None not in pars else "",
            metrix_id=last.metrix_id, holes=sum(r.holes for r in played),
            aces=[a for r in played for a in r.aces],
        ))
        rows[-1].place = 0 if complete else None   # 0 = sijoitetaan alla
    classes = list(dict.fromkeys(r.class_name for r in rows))
    out: list[ResultRow] = []
    for cls in classes:
        in_class = [r for r in rows if r.class_name == cls]
        ranked = [r for r in in_class if r.place == 0]
        for r in ranked:
            r.place = 1 + sum(1 for o in ranked if int(o.total or 0) < int(r.total or 0))
        out += sorted(ranked, key=lambda r: (r.place, r.name))
        out += sorted((r for r in in_class if r.place is None), key=lambda r: (-r.holes, int(r.total or 0), r.name))
    pars = [r.par for r in rounds]
    return CompetitionResults(
        competition_id=competition_id or first.competition_id,
        name=name or _base_name(first.name),
        rows=out,
        date=first.date,
        time=first.time,
        course=first.course,
        course_id=first.course_id,
        holes=first.holes,
        par=sum(pars) if None not in pars else None,
        metrix_type=first.metrix_type,
        rounds=len(rounds),
    )


def _today() -> date:
    return date.today()


def in_progress(res: CompetitionResults, today: date | None = None) -> bool:
    """Tänään pelattava kierros on kesken: jollakulla on vielä väyliä heittämättä."""
    today = today or _today()
    return res.date == today.isoformat() and bool(res.holes) and any(r.holes < res.holes for r in res.rows)


def _within_days(rounds: list[CompetitionResults], days: int = ROUND_GAP_DAYS) -> bool:
    """True, jos kierrokset on pelattu lähekkäin (kisa eikä sarja). Päivämäärättömät hyväksytään."""
    try:
        dates = [date.fromisoformat(r.date) for r in rounds if r.date]
    except ValueError:
        return False
    return not dates or (max(dates) - min(dates)).days <= days


def parse_end_date(text: str) -> date | None:
    """Kisan viimeinen päivä (TourDateEnd). None, jos sitä ei ole tai kisa on yksipäiväinen.

    ValueError, jos vastauksessa ei ole kisaa (virheilmoitus): silloin loppupäivää ei tiedetä.
    """
    data = json.loads(text)
    comp = data.get("Competition") if isinstance(data, dict) else None
    if not isinstance(comp, dict):
        raise ValueError("vastauksessa ei ole kisaa")
    try:
        first, last = (date.fromisoformat(str(comp.get(key) or "")) for key in ("TourDateStart", "TourDateEnd"))
    except ValueError:
        return None
    return last if last > first else None


async def fetch_end_date(http: HttpClient, competition_id: str) -> date | None:
    """Monipäiväisen kisan viimeinen päivä. Kisalista antaa usein vain alkupäivän."""
    return parse_end_date(await http.get_text(API_URL.format(id=competition_id)))


async def total_from_rounds(http: HttpClient, text: str, competition_id: str, delay: float = 1.0) -> CompetitionResults | None:
    """Pääkisan yhteistulos kierroksista, kun Metrix ei anna sitä (None, jos kierros on vielä pelaamatta)."""
    subs = sub_competition_ids(text)
    if not 1 < len(subs) <= MAX_ROUNDS:
        return None
    data = json.loads(text).get("Competition") or {}
    rounds: list[CompetitionResults] = []
    for rid in subs:
        if delay:
            await asyncio.sleep(delay)
        res = parse_results_json(await http.get_text(API_URL.format(id=rid)))
        if res is None:            # kierros pelaamatta: kisa ei ole vielä valmis
            return None
        if in_progress(res):       # tänään pelattava kierros on vielä kesken: ei vajaata tulosta lopullisena
            return None
        if is_practice(res.metrix_type, res.name):      # kisan harjoituskierros ei kuulu tulokseen
            continue
        rounds.append(res)
    if not _within_days(rounds):
        return None
    total = combine_rounds(rounds, competition_id, html.unescape(str(data.get("Name") or "")))
    if total is not None:
        total.rounds = max(total.rounds, 2)            # yhteistulos, vaikka harjoituskierroksen jälkeen jäi yksi kierros
    if total is not None and data.get("Type"):
        total.metrix_type = str(data["Type"])      # pääkisan oma tyyppi, ei ensimmäisen kierroksen
    return total


async def fetch_results(http: HttpClient, competition_id: str) -> CompetitionResults | None:
    """Kisan tulokset. Monikierroksisessa kisassa yhteistulos (lasketaan kierroksista, jos Metrix ei anna sitä)."""
    text = await http.get_text(API_URL.format(id=competition_id))
    return parse_results_json(text) or await total_from_rounds(http, text, competition_id)


async def fetch_results_with_rounds(http: HttpClient, competition_id: str) -> tuple[CompetitionResults | None, list[str]]:
    """(tulokset, kierrosten numerot). Kierrokset arkistoidaan erikseen (rataennätys lasketaan kierroksista)."""
    text = await http.get_text(API_URL.format(id=competition_id))
    results = parse_results_json(text) or await total_from_rounds(http, text, competition_id)
    return results, sub_competition_ids(text)
