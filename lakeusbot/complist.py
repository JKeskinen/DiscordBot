"""Kisalistojen yhteiset säännöt (Discordin listat, ilmoitukset, kalenterit, /kisat).

- `drop_event_rounds`: monikierroksisen kisan kierrokset ("Kinkkukisa → Round 1") ja lohkot
  ("Pro Tour → #3 Turku → Lohko A") jätetään listoista pois, kun pääkisa on samassa listassa.
  Pääkisan rivi riittää.
- `is_series`: sarjan pääkisa (esim. "Pro Tour" 22.5.–11.9.), ei yksittäinen tapahtuma.
- `kind_label`: kisan tyyppi aina suomeksi (PDGA-kisalla PDGA-luokka, esim. "PDGA C-tier").
- `is_home_weekly`: kotiradan viikko- tai parikisa (HOME_COURSE).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Iterable

from .models import Kind
from .names import ROUND_RE, name_parts

if TYPE_CHECKING:
    from .db import CompRow

SERIES_DAYS = 10        # näin pitkä tai pidempi kisa on sarja, jonka osakisat ovat omia kisojaan
ROUND_GAP_DAYS = 3      # pääkisa alkaa enintään näin monta päivää ennen kierrosta (sama kuin kisapäivässä)


def round_base_name(name: str) -> str | None:
    """Kierroksen pääkisan koko nimi, tai None, jos nimi ei ole kierros.

    "Kauhajoen kinkkukisa → Round 1" -> "Kauhajoen kinkkukisa"
    """
    parts = name_parts(name)
    if len(parts) < 2 or not ROUND_RE.match(parts[-1]):
        return None
    return " → ".join(parts[:-1])


def is_series(row: "CompRow") -> bool:
    """Onko kisa sarjan pääkisa? Metrixin kisalista antaa sarjalle aina loppupäivän."""
    return bool(row.start_at and row.end_at) and (row.end_at.date() - row.start_at.date()).days >= SERIES_DAYS


def drop_event_rounds(rows: Iterable["CompRow"], also: Iterable["CompRow"] = ()) -> list["CompRow"]:
    """Jättää pois kierrokset ja lohkot, joiden pääkisa on listalla (tai `also`-riveissä).

    Sarjan osakisat ("Sarja → 5. Kierros", "Pro Tour → #3 Turku") jäävät listalle: sarja ei ole
    niiden pääkisa, eikä myöskään kisa, joka ei osu samoille päiville.
    """
    rows = list(rows)
    mains: dict[str, list["CompRow"]] = {}
    for r in [*rows, *also]:
        if round_base_name(r.name) is None and not is_series(r):
            mains.setdefault(" → ".join(name_parts(r.name)), []).append(r)
    out = []
    kept_rounds: set[tuple] = set()      # (pääkisa, päivä): saman päivän kierroksista vain ensimmäinen
    for r in rows:
        base = round_base_name(r.name)
        if base and any(_near(m.start_at, r.start_at) for m in mains.get(base, [])):
            continue
        parts = name_parts(r.name)
        if any(_covers(m, r) for i in range(1, len(parts)) for m in mains.get(" → ".join(parts[:i]), [])):
            continue
        if base:
            day = (base, r.start_at.date() if r.start_at else None)
            if day in kept_rounds:
                continue                 # pääkisa ei listalla: sama tapahtuma näkyy kerran (1. kierros)
            kept_rounds.add(day)
        out.append(r)
    return out


def drop_rounds_from(rows: Iterable["CompRow"], start: datetime) -> list["CompRow"]:
    """`drop_event_rounds` hetkestä `start` alkaville kisoille.

    `rows` haetaan SERIES_DAYS päivää aiemmasta, jotta jo alkaneen kisan kierrokset tunnistetaan kierroksiksi.
    """
    rows = [r for r in rows if r.start_at is not None]
    return drop_event_rounds([r for r in rows if r.start_at >= start], also=[r for r in rows if r.start_at < start])


def _near(main_start, round_start) -> bool:
    if main_start is None or round_start is None:
        return True
    return main_start.date() - timedelta(days=1) <= round_start.date() <= main_start.date() + timedelta(days=ROUND_GAP_DAYS)


def _covers(main: "CompRow", part: "CompRow") -> bool:
    """Onko osakisa pääkisan päivinä? Päivää aiemmin alkava lohko on samaa kisaa."""
    if main.start_at is None or part.start_at is None:
        return False
    last = max(main.end_at or main.start_at, main.start_at).date()
    return main.start_at.date() - timedelta(days=1) <= part.start_at.date() <= last


def kind_label(row: "CompRow") -> str:
    """Kisan tyyppi suomeksi: PDGA-kisalla luokka ("PDGA C-tier"), muuten "Viikkokisa" tms."""
    if row.kind is Kind.PDGA and row.tier:
        return row.tier
    return row.kind.label


def course_matches(course: str, home: str) -> bool:
    """Onko kisan rata kotirata? Verrataan kotiradan nimen ensimmäiseen sanaan ("Ahonkylä")."""
    key = (home.split() or [""])[0].lower()
    return bool(key) and key in (course or "").lower()


def is_home_weekly(row: "CompRow", home_course: str) -> bool:
    """Kotiradan viikko- tai parikisa."""
    return row.kind in (Kind.VIIKKOKISA, Kind.PARIKISA) and course_matches(row.course, home_course)
