"""Kisalistojen yhteiset säännöt (Discordin listat, ilmoitukset, kalenterit, /kisat).

- `drop_event_rounds`: monikierroksisen kisan kierrokset ("Kinkkukisa → Round 1") jätetään
  listoista pois, kun pääkisa on samassa listassa. Pääkisan rivi riittää.
- `kind_label`: kisan tyyppi aina suomeksi (PDGA-kisalla PDGA-luokka, esim. "PDGA C-tier").
- `is_home_weekly`: kotiradan viikko- tai parikisa (HOME_COURSE).
"""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Iterable

from .models import Kind
from .names import ROUND_RE, name_parts

if TYPE_CHECKING:
    from .db import CompRow

ROUND_GAP_DAYS = 3      # pääkisa alkaa enintään näin monta päivää ennen kierrosta (sama kuin kisapäivässä)


def round_base_name(name: str) -> str | None:
    """Kierroksen pääkisan koko nimi, tai None, jos nimi ei ole kierros.

    "Kauhajoen kinkkukisa → Round 1" -> "Kauhajoen kinkkukisa"
    """
    parts = name_parts(name)
    if len(parts) < 2 or not ROUND_RE.match(parts[-1]):
        return None
    return " → ".join(parts[:-1])


def drop_event_rounds(rows: Iterable["CompRow"], also: Iterable["CompRow"] = ()) -> list["CompRow"]:
    """Jättää pois kierrosrivit, joiden pääkisa on listalla (tai `also`-riveissä).

    Viikkosarjan osakisa "Sarja → 5. Kierros" jää listalle, koska sarjan pääkisa alkaa kauden
    alussa eikä ole samalla listalla lähipäivinä.
    """
    rows = list(rows)
    mains: dict[str, list] = {}
    for r in [*rows, *also]:
        if round_base_name(r.name) is None:
            mains.setdefault(" → ".join(name_parts(r.name)), []).append(r.start_at)
    out = []
    kept_rounds: set[tuple] = set()      # (pääkisa, päivä): saman päivän kierroksista vain ensimmäinen
    for r in rows:
        base = round_base_name(r.name)
        starts = mains.get(base, []) if base else []
        if base and any(_near(s, r.start_at) for s in starts):
            continue
        if base:
            day = (base, r.start_at.date() if r.start_at else None)
            if day in kept_rounds:
                continue                 # pääkisa ei listalla: sama tapahtuma näkyy kerran (1. kierros)
            kept_rounds.add(day)
        out.append(r)
    return out


def _near(main_start, round_start) -> bool:
    if main_start is None or round_start is None:
        return True
    return main_start.date() - timedelta(days=1) <= round_start.date() <= main_start.date() + timedelta(days=ROUND_GAP_DAYS)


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
