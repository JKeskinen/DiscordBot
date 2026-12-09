"""Kotiradan kauden kooste (`/julkaisu formaatti:Kausikooste`).

Kooste lasketaan botin tulosarkistosta (archived_competitions + archived_results), vain
kotiradan layouteilta (RECORD_LAYOUTS). Mukaan otetaan vain seuran ja SFL:n kisat
(Juho 8.12.2026); muita kisoja ei mainita lainkaan:

    - viikkarit (kisan nimessä "viikkari" tai "viikkokisat"; parikisat omana rivinään)
    - seuranmestaruus (nimessä "seuranmestaruus")
    - PDGA-kisat eli SFL:n kisat (kisatyyppi)

Monikierroksinen kisa (esim. Ahonkylä Open, seuranmestaruus) on yksi tapahtuma: kierrokset
yhdistetään kisan nimellä, ja lopputulos on kierrosten summa parin suhteen. Sijoitus
lasketaan luokan sisällä, ja vain kaikki kierrokset pelanneet saavat sijan.

Nostot (Juho 9.12.2026: "Voisi pelaajia hieman nostaa esiin", nimet saavat näkyä myös
Instagramissa ja Facebookissa):

    - rataennätys (± parista ensin, heitot suluissa)
    - seuranmestarit luokittain
    - paras keskiarvosijoitus (suorat sijat luokasta riippumatta, vähintään MIN_EVENTS kisaa)
    - ahkerimmat (eniten yksilökisoja)
    - eniten luokkavoittoja
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from .models import Kind
from .records import RecordRound, competition_title, par_text, player_name

MIN_EVENTS = 5          # keskiarvosijoitukseen vaaditaan vähintään näin monta yksilökisaa
TOP = 3                 # nostoissa näytetään näin monta (tasatilanteessa enemmän)
WEEKLY_WORDS = ("viikkari", "viikkokisat")
CHAMPIONSHIP_WORD = "seuranmestaruus"

VIIKKARI, PARIKISA, PDGA, SM = "viikkari", "parikisa", "pdga", "sm"
CATEGORY_LABELS = {VIIKKARI: ("viikkari", "viikkaria"), PARIKISA: ("parikisa", "parikisaa"),
                   PDGA: ("PDGA-kisa", "PDGA-kisaa"), SM: ("seuranmestaruus", "seuranmestaruus")}

_ROUND_SUFFIX = re.compile(r",\s*kierros\s*\d+$", re.I)
_TEAM_SPLIT = re.compile(r"\s+(?:\+|&|ja)\s+|\s*/\s*")


@dataclass(frozen=True)
class Row:
    """Yksi pelaajan kierros arkistosta."""

    competition_id: str
    competition: str
    played_on: str
    kind: Kind
    comp_holes: int
    metrix_id: str
    name: str
    class_name: str
    total: int | None
    to_par: int | None
    holes: int


@dataclass
class Event:
    """Yksi kisa (yksi tai useampi kierros)."""

    title: str
    category: str
    played_on: str
    rounds: set[str] = field(default_factory=set)
    rows: list[Row] = field(default_factory=list)


@dataclass
class Summary:
    season: int
    course: str
    counts: dict[str, int]
    participations: int
    players: int
    record: RecordRound | None
    record_this_season: bool
    champions: list[tuple[str, str, int]]          # (luokka, nimi, tulos parin suhteen)
    best_average: list[tuple[str, float, int]]     # (nimi, keskiarvosija, kisoja)
    most_active: list[tuple[str, int]]             # (nimi, kisoja)
    most_wins: list[tuple[str, int]]               # (nimi, luokkavoittoja)


def category(kind: Kind, name: str) -> str | None:
    """Kisan luokka koosteeseen, tai None, jos kisaa ei mainita (muiden järjestämät kisat)."""
    low = (name or "").lower()
    if kind is Kind.PDGA:
        return PDGA
    if CHAMPIONSHIP_WORD in low:
        return SM
    if any(w in low for w in WEEKLY_WORDS):
        return PARIKISA if kind is Kind.PARIKISA else VIIKKARI
    return None


def event_title(name: str) -> str:
    """Kisan nimi ilman kierrosta: "Ahonkylä Open 2026, kierros 1" -> "Ahonkylä Open 2026"."""
    return _ROUND_SUFFIX.sub("", competition_title(name)).strip()


def group_events(rows: list[Row]) -> list[Event]:
    events: dict[tuple[str, str], Event] = {}
    for r in rows:
        cat = category(r.kind, r.competition)
        if cat is None:
            continue
        title = event_title(r.competition)
        ev = events.setdefault((cat, title), Event(title, cat, r.played_on))
        ev.rounds.add(r.competition_id)
        ev.rows.append(r)
        ev.played_on = min(ev.played_on, r.played_on)
    return sorted(events.values(), key=lambda e: e.played_on)


def _key(r: Row) -> str:
    return r.metrix_id or player_name(r.name).lower()


def standings(ev: Event) -> list[tuple[str, str, str, int, int]]:
    """Yksilökisan lopputulos: (avain, nimi, luokka, sija, tulos parin suhteen).

    Sija lasketaan luokan sisällä kierrosten summasta; vain kaikki kierrokset täysinä
    pelanneet saavat sijan. Tasatulos jakaa sijan (1, 1, 3).
    """
    per: dict[tuple[str, str], dict] = {}
    for r in ev.rows:
        p = per.setdefault((_key(r), r.class_name), {"name": player_name(r.name), "rounds": {}})
        complete = r.to_par is not None and r.total and (not r.comp_holes or r.holes == r.comp_holes)
        p["rounds"][r.competition_id] = r.to_par if complete else None
    by_class: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
    for (key, cls), p in per.items():
        scores = [p["rounds"].get(cid) for cid in ev.rounds]
        if all(s is not None for s in scores):
            by_class[cls].append((key, p["name"], sum(scores)))
    out = []
    for cls, players in by_class.items():
        players.sort(key=lambda t: t[2])
        for i, (key, name, score) in enumerate(players):
            place = 1 + sum(1 for _, _, s in players if s < score)
            out.append((key, name, cls, place, score))
    return out


def _participants(ev: Event) -> set[str]:
    out = set()
    for r in ev.rows:
        if ev.category == PARIKISA and not r.metrix_id:
            out.update(n.strip().lower() for n in _TEAM_SPLIT.split(r.name) if n.strip())
        else:
            out.add(_key(r))
    return out


def _top(items: list[tuple], n: int = TOP) -> list[tuple]:
    """n ensimmäistä; tasatilanteessa viimeisen kanssa samat mukaan."""
    if len(items) <= n:
        return items
    cut = items[n - 1][1]
    return [it for i, it in enumerate(items) if i < n or it[1] == cut]


def summarize(season: int, course: str, rows: list[Row], record_rounds: list[RecordRound]) -> Summary:
    events = group_events(rows)
    counts = {c: 0 for c in CATEGORY_LABELS}
    participations = 0
    everyone: set[str] = set()
    places: dict[str, list[int]] = defaultdict(list)
    names: dict[str, str] = {}
    wins: dict[str, int] = defaultdict(int)
    champions: list[tuple[str, str, int]] = []
    for ev in events:
        counts[ev.category] += 1
        who = _participants(ev)
        participations += len(who)
        everyone |= who
        if ev.category == PARIKISA:
            continue
        table = standings(ev)
        for key, name, cls, place, score in table:
            places[key].append(place)
            names[key] = name
            if place == 1:
                wins[key] += 1
                if ev.category == SM:
                    champions.append((cls, name, score))
    season_rounds = [r for r in record_rounds if r.played_on.startswith(f"{season}-")]
    from .records import current_record
    record = current_record(record_rounds)
    best_average = sorted(((names[k], sum(p) / len(p), len(p)) for k, p in places.items() if len(p) >= MIN_EVENTS),
                          key=lambda t: (t[1], -t[2], t[0]))
    most_active = sorted(((names[k], len(p)) for k, p in places.items()), key=lambda t: (-t[1], t[0]))
    most_wins = sorted(((names[k], n) for k, n in wins.items()), key=lambda t: (-t[1], t[0]))
    return Summary(
        season=season, course=course, counts=counts, participations=participations, players=len(everyone),
        record=record, record_this_season=record is not None and record in season_rounds,
        champions=champions, best_average=best_average[:5],
        most_active=_top(most_active), most_wins=_top([w for w in most_wins if w[1] > 1] or most_wins),
    )


# ------------------------------------------------------------------ #
# Tekstit
# ------------------------------------------------------------------ #
def _avg(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def counts_line(s: Summary) -> str:
    parts = []
    for cat in (VIIKKARI, PARIKISA, PDGA, SM):
        n = s.counts.get(cat, 0)
        if n:
            label = CATEGORY_LABELS[cat][0 if n == 1 else 1]
            parts.append(label if cat == SM else f"{n} {label}")
    if not parts:
        return ""
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " ja " + parts[-1]
    return text[0].upper() + text[1:] + "."


def caption(s: Summary, hashtag: str = "") -> str:
    """Koko kooste tekstinä (Discord, Instagram- ja Facebook-saate)."""
    lines = [f"{s.course}: kausi {s.season} – kiitos kaikille!", ""]
    if c := counts_line(s):
        lines.append(c)
    lines.append(f"Osallistumisia {s.participations}, eri pelaajia {s.players}.")
    if s.record:
        lines += ["", f"Rataennätys: {s.record.text}"]
    if s.champions:
        lines += ["", f"Seuranmestarit {s.season}:"]
        lines += [f"{cls}: {name} {par_text(score)}" for cls, name, score in s.champions]
    if s.best_average:
        lines += ["", f"Paras keskiarvosijoitus (väh. {MIN_EVENTS} kisaa):"]
        lines += [f"{i}. {n} {_avg(a)} ({k} kisaa)" for i, (n, a, k) in enumerate(s.best_average, 1)]
    if s.most_active:
        lines += ["", "Ahkerimmat:"] + [f"{n} {k} kisaa" for n, k in s.most_active]
    if s.most_wins:
        lines += ["", "Eniten luokkavoittoja:"] + [f"{n} {k}" for n, k in s.most_wins]
    lines += ["", f"Nähdään kaudella {s.season + 1}!"]
    if hashtag:
        lines += ["", f"#frisbeegolf #discgolf {hashtag}"]
    return "\n".join(lines)


def story_lines_course(s: Summary) -> list[tuple[str, str, str]]:
    """Tarina 1: kausi luvuin, rataennätys ja seuranmestarit."""
    lines: list[tuple[str, str, str]] = []
    if c := counts_line(s):
        lines.append(("info", c, ""))
    lines.append(("info", f"Osallistumisia {s.participations}, eri pelaajia {s.players}", ""))
    if s.record:
        r = s.record
        lines += [("gap", "", ""), ("comp", "Rataennätys", r.score), ("player", player_name(r.name), "")]
    if s.champions:
        lines += [("gap", "", ""), ("comp", f"Seuranmestarit {s.season}", "")]
        lines += [("player", f"{cls}: {name}", par_text(score)) for cls, name, score in s.champions]
    return lines


def story_lines_players(s: Summary) -> list[tuple[str, str, str]]:
    """Tarina 2: pelaajat esiin."""
    lines: list[tuple[str, str, str]] = []
    if s.best_average:
        lines.append(("comp", "Paras keskiarvosijoitus", ""))
        lines += [("player", f"{i}. {n}", _avg(a)) for i, (n, a, _) in enumerate(s.best_average, 1)]
        lines.append(("gap", "", ""))
    if s.most_active:
        lines.append(("comp", "Ahkerimmat", ""))
        lines += [("player", n, f"{k} kisaa") for n, k in s.most_active]
        lines.append(("gap", "", ""))
    if s.most_wins:
        lines.append(("comp", "Eniten luokkavoittoja", ""))
        lines += [("player", n, str(k)) for n, k in s.most_wins]
        lines.append(("gap", "", ""))
    lines.append(("cheer", f"Nähdään kaudella {s.season + 1}!", ""))
    return lines
