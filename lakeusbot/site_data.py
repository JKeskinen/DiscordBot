"""Uuden nettisivuston taulukon rivit botin tiedoista (SITE_SPEC v2.0, docs/SIVUSTO.md).

Vain sisältö: kirjoitus Google-taulukkoon on tiedostossa services/site_sync.py ja ajastus cogs/site.py:ssä.
Kaikki täällä tehty päätyy julkiselle sivulle. Löytökiekoista viedään siksi vain malli, väri, väylä ja
päivä: vapaassa kuvauksessa voi olla omistajan nimi (Juhon päätös 23.12.2026).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from .calendar_sync import home_kind
from .names import comp_name, name_parts, player_name
from .records import RecordRound
from .sponsors import LOGO_SEP, Sponsor
from .visitors import Day, MONTHS, WEEKDAY_SHORT, busiest_day, count, monthly_totals, season_days, total, weekly_totals
from .weekly_report import class_reports, clean_title

if TYPE_CHECKING:
    from .db import CompRow
    from .models import CompetitionResults
    from .services.fgr import CourseStatus
    from .services.metrix_course import CourseStats
    from .services.weather import Forecast
    from .weekly_report import Host


def stamp(now: datetime) -> str:
    return f"{now:%Y-%m-%d %H:%M}"


# ------------------------------------------------------------------ #
# Tila_ja_Asetukset
# ------------------------------------------------------------------ #
def course_values(status: "CourseStatus") -> dict[str, str]:
    reason = "" if status.is_open else status.reason.strip()
    return {"rata_tila": "auki" if status.is_open else "kiinni", "rata_tila_syy": reason[:1].upper() + reason[1:]}


def weather_values(forecast: "Forecast | None", now: datetime) -> dict[str, str]:
    """Päivän ennuste. Ilman ennustetta (esim. illalla) kaikki tyhjiksi, jolloin sivu piilottaa sään."""
    if forecast is None or forecast.temperature is None:
        return {"saa_teksti": "", "saa_lampotila": "", "saa_paivitetty": ""}
    temp = f"{round(forecast.temperature) + 0:+d} °C".replace("+0 ", "0 ")
    parts = [forecast.description, temp]
    if forecast.wind is not None:
        parts.append(f"tuuli {forecast.wind:.0f} m/s")
    text = ", ".join(p for p in parts if p)
    return {"saa_teksti": text[:1].upper() + text[1:], "saa_lampotila": temp,
            "saa_paivitetty": f"{now.day}.{now.month}. klo {now:%H:%M}"}


def record_values(record: RecordRound | None) -> dict[str, str]:
    if record is None:
        return {"rataennatys_tulos": "", "rataennatys_pelaaja": "", "rataennatys_pvm": ""}
    return {"rataennatys_tulos": record.score, "rataennatys_pelaaja": player_name(record.name),
            "rataennatys_pvm": record.played_on}


def hole_stats_values(stats: "CourseStats", today: date) -> dict[str, str]:
    """Väylätilastot caddiebookiin yhtenä JSON-arvona, sama rakenne kuin sivuston tiedostossa data/vaylatilastot.json."""
    return {"vaylatilastot": json.dumps({
        "paivitetty": today.isoformat(),
        "kierroksia": stats.rounds,
        "par": stats.par,
        "keskitulos": stats.average,
        "par_rating": stats.par_rating,
        "heiton_arvo": stats.throw_value,
        "vaylat": [{"vayla": h.hole, "keskitulos": h.average, "vaikeus": h.difficulty, "birdie": h.birdie, "par": h.par,
                    "bogi": h.bogey, "tupla": h.double} for h in stats.holes],
    })}


# ------------------------------------------------------------------ #
# Kisat
# ------------------------------------------------------------------ #
def competition_rows(groups: dict[str, list["CompRow"]], checked: dict[str, datetime], today: date) -> list[dict]:
    """Tulevat ja käynnissä olevat kisat alkamisjärjestyksessä. `groups` = calendar_sync.split."""
    found = []
    for key, comps in groups.items():
        for c in comps:
            end = c.end_at if c.end_at and c.end_at > c.start_at else c.start_at
            if end.date() < today:
                continue
            seen = checked.get(c.id)
            found.append((c.start_at, c.id, {
                "metrix_id": c.id,
                "pvm": c.start_at.date().isoformat(),
                "loppu_pvm": end.date().isoformat() if end.date() > c.start_at.date() else "",
                "kello": "" if (c.start_at.hour, c.start_at.minute) == (0, 0) else f"{c.start_at:%H:%M}",
                "nimi": " ".join((comp_name(c.name) or c.name).split()),
                "kategoria": home_kind(c) or key if key == "koti" else key,
                "rata": (name_parts(c.course) or [""])[0],
                "ilmoittautuneet": c.signups,
                "maksimi": c.max_players,
                "paivitetty": stamp(seen) if seen and c.signups is not None else "",
                "metrix_url": c.url,
            }))
    return [row for _, _, row in sorted(found, key=lambda x: x[:2])]


def sheet_text(value, fmt: str) -> str:
    """Käsin kirjoitettu päivä tai kellonaika tekstinä. Google antaa päivämääräsolun lukuna: päiviä 30.12.1899:stä.

    Muu luku (esim. vuosi 2027 tai tunti 18) jää sellaisenaan tekstiksi.
    """
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if number and (0 <= value < 1 if fmt == "%H:%M" else 40000 <= value < 60000):      # 40000 = 2009, 60000 = 2064
        return f"{datetime(1899, 12, 30) + timedelta(minutes=round(value * 1440)):{fmt}}"
    return str("" if value is None else value).strip()


def sheet_date(text: str) -> date | None:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def merge_competitions(rows: list[dict], old: list[dict], today: date) -> list[dict]:
    """Botin kisat ja käsin lisätyt tulevat kisat alkamisjärjestyksessä.

    Käsin lisätty = metrix_id on tyhjä tai muu kuin pelkkä numero (Juhon päätös 23.12.2026). Rivi säilyy
    sellaisenaan ja poistuu, kun kisapäivä on mennyt. Jos päivää ei voi tulkita, rivi säilyy, kunnes se poistetaan käsin.
    """
    kept = []
    for row in old:
        comp_id = row.get("metrix_id")
        if isinstance(comp_id, (int, float)) or str(comp_id or "").strip().isdigit():
            continue                                    # botin rivi
        if not any(str(v).strip() for v in row.values()):
            continue
        row = {**row, "pvm": sheet_text(row.get("pvm"), "%Y-%m-%d"),
               "loppu_pvm": sheet_text(row.get("loppu_pvm"), "%Y-%m-%d"), "kello": sheet_text(row.get("kello"), "%H:%M"),
               "paivitetty": sheet_text(row.get("paivitetty"), "%Y-%m-%d %H:%M")}
        dates = [sheet_date(row[name]) for name in ("pvm", "loppu_pvm") if row[name]]
        if not dates or None in dates or max(dates) >= today:
            kept.append(row)
    return sorted(rows + kept, key=lambda r: (sheet_date(r["pvm"]) or date.max, r["kello"].zfill(5)))


# ------------------------------------------------------------------ #
# Loytokiekot
# ------------------------------------------------------------------ #
def disc_rows(discs: list[dict], tz) -> list[dict]:
    """Palauttamattomat kiekot. EI kuvausta, nimeä, kuvaa eikä ilmoittajaa."""
    return [{
        "kiekko_id": str(d["id"]),
        "pvm": d["found_at"].astimezone(tz).date().isoformat() if d.get("found_at") else "",
        "valmistaja_malli": " ".join(p for p in (d.get("manufacturer"), d.get("model")) if p) or "Kiekko",
        "vari": d.get("color") or "",
        "vayla": str(d["hole"]) if d.get("hole") else "",
        "tila": "Noudettavissa",
    } for d in discs]


# ------------------------------------------------------------------ #
# Vaylat
# ------------------------------------------------------------------ #
def sponsor_cells(holes: list[Sponsor]) -> dict[int, dict]:
    """Isännät väylittäin (SponsorFolder.holes). Usean isännän logot erotetaan |-merkillä kuten kuvat."""
    return {s.hole: {"isanta": s.name, "logo_tiedosto": "|".join(Path(p).name for p in s.logo.split(LOGO_SEP))}
            for s in holes}


# ------------------------------------------------------------------ #
# Kavijat
# ------------------------------------------------------------------ #
def visitor_rows(days: list[Day], today: date) -> list[dict]:
    """Viimeisimmän kauden kävijät ja ennätykset sekä kauden viikot. Luvut on jo jaettu kahdella."""
    if not days:
        return []
    year = days[-1].day.year
    season = season_days(days, year)
    weeks = weekly_totals(days)
    best_week = max(weeks, key=lambda w: weeks[w])
    (best_year, best_month), month_total = max(monthly_totals(days).items(), key=lambda kv: kv[1])
    top = busiest_day(days)
    kpi = [
        (f"Vuosi {year}", total(season), False),
        (f"{MONTHS[best_month - 1].capitalize()} {best_year}", month_total, True),
        (f"Viikko {best_week.isocalendar()[1]}/{best_week.isocalendar()[0]}", weeks[best_week], True),
        (f"{WEEKDAY_SHORT[top.day.weekday()].capitalize()} {top.day.day}.{top.day.month}.{top.day.year}", top.visitors, True),
    ]
    rows = [("kpi", *k) for k in kpi]
    rows += [("viikko", f"vko {w.isocalendar()[1]}", v, w == best_week) for w, v in sorted(weekly_totals(season).items())]
    return [{"jakso": kind, "label": label, "kavijat": count(value), "ennatys": record, "paivitetty": today.isoformat()}
            for kind, label, value, record in rows]


# ------------------------------------------------------------------ #
# Raportit
# ------------------------------------------------------------------ #
def report_row(row: "CompRow", results: "CompetitionResults", report: str, hosts: list["Host"]) -> dict:
    """Viikkariraportti (weekly_report.build_report) nettisivun riviksi.

    Tulokset ovat omassa kentässään, joten tekstistä jätetään pois otsikko, luokkien tulokset, linkki
    ja seuraavan viikkarin ajankohta (se vanhenee, ja tulevat kisat ovat sivulla muutenkin).
    """
    classes = class_reports(results)
    skip = tuple(f"{c.name} (" for c in classes) + ("Täydet tulokset:", "Seuraava viikkari")
    paragraphs = [p for p in report.split("\n\n")[1:] if not p.startswith(skip)]
    news = [p for p in paragraphs[1:] if p.endswith("Onnittelut!")]        # uusi tai tasoitettu rataennätys
    summary = paragraphs[:1] + news
    if hosts:
        summary.append(("Isäntänä toimi " if len(hosts) == 1 else "Isäntinä toimivat ")
                       + " ja ".join(h.name for h in hosts) + ".")
    return {
        "id": f"metrix_{row.id}",
        "pvm": row.start_at.date().isoformat() if row.start_at else results.date,
        "tyyppi": "viikkari",
        "otsikko": clean_title(results.name or row.name),
        "tiivistelma": " ".join(summary),
        "teksti": "\n\n".join(paragraphs),
        "kuvat": "",
        "tulokset_json": json.dumps([{"luokka": c.name, "pelaajia": c.players, "top3": [p.text for p in c.placings],
                                      "huomio": c.note} for c in classes], ensure_ascii=False),
        "isanta": ", ".join(h.text for h in hosts),
        "metrix_url": row.url,
        "julkaistu": "TRUE",
    }
