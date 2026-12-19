"""Seuran aktiivisuussyöte Metrixistä ja viikon tulosten kokoaminen.

Syöte https://discgolfmetrix.com/?u=club_activity&id=<seura> näkyy vain kirjautuneelle
(botin Metrix-tili, METRIX_EMAIL/METRIX_PASSWORD). Siinä on seuran jäsenten kierrokset:

    <tr data-name="Pelaaja" data-eventname="Kisa → Kierros">
        <a href="https://discgolfmetrix.com/player/123">Pelaaja</a> pelasi kierroksen: +8 | …
        <a href="https://discgolfmetrix.com/3797077">…</a> <span class="competition-date">5.12.2026 12:00</span>

Tulevat kisat näkyvät muodossa "pelaa:" (ilmoittautunut, ei vielä tulosta).
Sama taulukko on sivulla kahdesti (mobiili- ja tietokonenäkymä), joten rivit yhdistetään.

Viikon tulokset -tarinaa varten kierrokset ryhmitellään kisoittain. Sijoitus luokassa
(voittajan onnittelua varten) haetaan kisan tuloksista (metrix_results.py).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..models import CompetitionResults
from ..dates import fmt_short
from ..tulos import par_value

ACTIVITY_URL = "https://discgolfmetrix.com/?u=club_activity&id={id}"


@dataclass(frozen=True)
class Activity:
    """Yksi rivi syötteessä: pelaaja ja kisa (kierros)."""

    metrix_id: str
    name: str
    competition_id: str
    event_name: str               # "Kisa → Kierros"
    played: bool                  # True = kierros pelattu, False = ilmoittautunut
    to_par: str = ""              # esim. "+8", "-3", "E"
    start_at: datetime | None = None

    @property
    def competition(self) -> str:
        """Kisan nimi ilman kierrosta.

        "FGK viikkarit 2026 → vko 1" → "FGK viikkarit 2026"
        "Karvalakki tour → Korsholm open 2026 → Round 2" → "Korsholm open 2026" (sarjan osakilpailu)
        """
        parts = [p.strip() for p in self.event_name.split("→")]
        name = parts[-2] if len(parts) >= 3 else parts[0]
        return name or self.event_name


def _date(text: str, tz: ZoneInfo | None) -> datetime | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2}))?", text)
    if not m:
        return None
    d, mo, y, h, mi = m.groups()
    return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), tzinfo=tz)


def parse_activity(text: str, tz: ZoneInfo | None = None) -> list[Activity]:
    soup = BeautifulSoup(text, "html.parser")
    out: list[Activity] = []
    seen: set[tuple[str, str]] = set()
    for tr in soup.select("tr[data-eventname]"):
        player = tr.find("a", href=re.compile(r"/player/\d+"))
        comp = None
        for a in tr.find_all("a", href=True):   # kisan linkki: discgolfmetrix.com/<kisan id>
            if m := re.search(r"^(?:https?://discgolfmetrix\.com)?/(\d+)(?:$|[?#&])", a["href"]):
                comp = m.group(1)
                break
        if not player or not comp:
            continue
        metrix_id = re.search(r"/player/(\d+)", player["href"]).group(1)
        if (metrix_id, comp) in seen:
            continue
        seen.add((metrix_id, comp))
        row_text = tr.get_text(" ", strip=True)
        played = "pelasi" in row_text.lower()
        to_par = ""
        if played and (m := re.search(r"pelasi[^:]*:\s*([+\-−]?\d+|E)\b", row_text, re.I)):
            to_par = m.group(1).replace("−", "-")
            if to_par != "E" and not to_par.startswith(("+", "-")):
                to_par = "E" if to_par == "0" else f"+{to_par}"
        date_el = tr.select_one(".competition-date")
        out.append(Activity(
            metrix_id=metrix_id,
            name=html.unescape(tr.get("data-name") or player.get_text(" ", strip=True)),
            competition_id=comp,
            event_name=html.unescape(tr.get("data-eventname") or ""),
            played=played,
            to_par=to_par,
            start_at=_date(date_el.get_text(" ", strip=True) if date_el else row_text, tz),
        ))
    return out


# --------------------------------------------------------------------------- #
# Viikon tulokset
# --------------------------------------------------------------------------- #
@dataclass
class PlayerResult:
    name: str
    to_par: str
    place: int | None = None
    class_name: str = ""

    @property
    def won(self) -> bool:
        """Oman luokan voitto (Metrix antaa sijoituksen luokittain)."""
        return self.place == 1

    @property
    def label(self) -> str:
        """Sijoitus ja luokka, jos tiedossa: "3. Harri Paavola (MA3)"."""
        text = f"{self.place}. {self.name}" if self.place else self.name
        return f"{text} ({self.class_name})" if self.class_name else text


@dataclass
class CompetitionBlock:
    name: str
    players: list[PlayerResult] = field(default_factory=list)
    day: datetime | None = None          # kisapäivä (sama kisa eri päivinä = eri lohkot)

    @property
    def date_text(self) -> str:
        """"la 28.11." """
        return fmt_short(self.day, missing="")


def week_start(now: datetime) -> datetime:
    """Kuluvan viikon maanantai klo 0."""
    monday = now - timedelta(days=now.weekday())
    return monday.replace(hour=0, minute=0, second=0, microsecond=0)


def played_between(activities: list[Activity], start: datetime, end: datetime) -> list[Activity]:
    return [a for a in activities if a.played and a.start_at and start <= a.start_at <= end]


def build_week(activities: list[Activity], results: dict[str, CompetitionResults | None]) -> list[CompetitionBlock]:
    """Ryhmittelee viikon kierrokset kisoittain. `results`: kisan id -> tulokset (sijoitusta varten).

    Saman päivän kierrokset ("Kisa → Kierros 1", "Kisa → 2. Kierros") ovat yksi lohko, ja
    jokaisella pelaajalla on yksi rivi: yhteistulos ja sijoitus kierrosten summasta (Metrix ei aina
    anna pääkisalle yhteistulosta). Jos jonkin kierroksen tulokset puuttuvat, tulos lasketaan
    syötteen kierrostuloksista ilman sijoitusta.
    """
    from ..records import is_round
    from .metrix_results import combine_rounds

    groups: dict[tuple, list[Activity]] = {}
    for a in sorted(activities, key=lambda a: (a.start_at.timestamp() if a.start_at else 0, a.name)):
        day = a.start_at.date() if a.start_at else None
        key = (a.competition, day)
        groups.setdefault(key, []).append(a)
    blocks: list[CompetitionBlock] = []
    for acts in groups.values():
        round_ids = list(dict.fromkeys(a.competition_id for a in acts))
        if len(round_ids) > 1 and all(is_round(a.event_name) for a in acts):   # saman päivän kierrokset
            rounds = [results.get(rid) for rid in round_ids]
            res = combine_rounds(rounds) if None not in rounds else None
        else:
            res = results.get(round_ids[0])
        block = CompetitionBlock(acts[0].competition, day=acts[-1].start_at)
        seen: dict[str, list[Activity]] = {}
        for a in acts:
            seen.setdefault(a.metrix_id or a.name, []).append(a)
        for played in seen.values():
            a = played[0]
            row = next((r for r in res.rows if r.metrix_id == a.metrix_id), None) if res else None
            if row and row.to_par:
                to_par = row.to_par
            elif len(played) == 1:
                to_par = a.to_par
            else:                                # kierrosten tulokset syötteestä yhteen
                values = [par_value(p.to_par) for p in played]
                to_par = "" if 999 in values else ("E" if sum(values) == 0 else f"{sum(values):+d}")
            block.players.append(PlayerResult(
                name=a.name, to_par=to_par,
                place=row.place if row else None,
                class_name=row.class_name if row else "",
            ))
        block.players.sort(key=lambda p: (par_value(p.to_par), p.name))
        blocks.append(block)
    return blocks


def winners(blocks: list[CompetitionBlock]) -> list[str]:
    """Onnittelurivit luokkansa voittaneille, luokka mainittuna (Juhon päätös 5.12.2026)."""
    out: list[str] = []
    for b in blocks:
        for p in b.players:
            if not p.won:
                continue
            line = (f"Onnittelut luokkavoitosta ({p.class_name}) {p.name}!" if p.class_name
                    else f"Onnittelut voitosta {p.name}!")
            if line not in out:
                out.append(line)
    return out
