"""Kisapäivän julkaisut seuran jäsenille: aamun tsemppi ja illan tulokset.

Tiedot tulevat Metrixin seuran aktiivisuussyötteestä (metrix_activity.py). Syötteessä on
jokaisesta jäsenestä rivi jokaiseen kisaan (kierrokseen), johon hän on ilmoittautunut
("pelaa:") tai jonka hän on pelannut ("pelasi kierroksen"). Rivin linkissä on kierroksen
id, jolla tulokset haetaan Metrixin rajapinnasta (metrix_results.py).

Kulku (esim. perjantaina alkava kaksipäiväinen PDGA-kisa):

    pe aamu    "Onnea kisaan!": kaikki tänään alkavat kisat, joihin jäseniä on ilmoittautunut
               (myös viikkarit ja parikisat), paikkakunta ja sääennuste
    pe ilta    päivän tulokset (myös viikkarit). Kaksipäiväinen kisa jatkuu huomenna:
               "Hienoa suorittamista, tästä on hyvä jatkaa!" ja tsempit huomiselle
    la ilta    viimeinen kierros: kisan yhteistulos ja sijoitus luokassa,
               "Hienoa tekemistä kaikilta!" ja palkintosijoille onnittelut ("Onnittelut 2. sijasta
               <nimi>!"). Jos jäseniä oli yksi, nimeä, sijaa ja luokkaa ei toisteta, koska ne näkyvät
               jo tulosrivillä: pelkkä "Onnittelut 2. sijasta!" tai "Hienoa tekemistä!". Seurapisteet kirjataan (jobs.py), mutta niitä
               ei näytetä tarinassa (vain Discordissa: /seura pisteet).

Kisa jatkuu huomenna, jos syötteessä on saman kisan kierros myöhempänä päivänä tai kisan
tietokantarivin päättymispäivä on myöhemmin. Aamun tsemppi tehdään vain kisan ensimmäisenä
päivänä; seuraavien päivien tsempit tulevat edellisen illan tulosten yhteydessä.

Tässä ovat vain puhtaat funktiot (testattavissa ilman verkkoa). Haut ja julkaisu: cogs/competition_day.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from ..models import CompetitionResults, Kind
from .metrix_activity import Activity

ROUND_GAP_DAYS = 4                       # monipäiväisen kisan kierrokset ovat enintään näin monen päivän päässä

MORNING_TITLE = "Onnea kisaan!"
UPCOMING_TITLE = "Seuran jäsenet tulevissa kisoissa"
UPCOMING_CHEER = "Tsempit kisaajille!"
UPCOMING_DAYS = 7
MORNING_CHEER = "Tsemppiä ja hyviä heittoja!"
EVENING_TITLE = "Kisapäivän tuloksia seuran jäseniltä"
CONTINUE_CHEER = "Hienoa suorittamista, tästä on hyvä jatkaa!"
TOMORROW_CHEER = "Tsempit huomisen kierrokselle!"

KIND_LABELS = {Kind.PDGA: "PDGA-kisa", Kind.PARIKISA: "Parikisa", Kind.VIIKKOKISA: "Viikkokisa", Kind.MUU: "Kisa"}


@dataclass
class DayCompetition:
    """Yksi kisa, johon seuran jäseniä osallistuu tiettynä päivänä."""

    name: str                                   # kisan nimi ilman kierrosta
    round_ids: list[str]                        # päivän kierrosten id:t Metrixissä
    round_name: str = ""                        # "Kierros 1", jos kisassa on kierroksia
    start_at: datetime | None = None
    players: dict[str, str] = field(default_factory=dict)   # metrix_id -> nimi
    first_day: bool = True                      # kisan ensimmäinen päivä (aamun tsemppi)
    continues: bool = False                     # kisassa on kierros vielä myöhempänä päivänä
    # Täydennetään tietokannasta (cogs/competition_day.py):
    kind: Kind = Kind.VIIKKOKISA
    city: str = ""
    parent_id: str = ""                         # koko kisan id (yhteistulos), jos tiedossa
    forecast: str = ""                          # "+2 °C, pilvistä, tuulta 4 m/s"

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, "Kisa")


def _round_name(a: Activity) -> str:
    """Kierroksen nimi: tapahtuman viimeinen osa ("… → Round 2" → "Round 2")."""
    head, sep, last = a.event_name.rpartition("→")
    return last.strip() if sep else ""


def competitions_on(activities: list[Activity], day: date) -> list[DayCompetition]:
    """Päivän kisat jäsenineen, aikajärjestyksessä."""
    out: dict[str, DayCompetition] = {}
    for a in sorted(activities, key=lambda a: (a.start_at.timestamp() if a.start_at else 0, a.name)):
        if not a.start_at or a.start_at.date() != day:
            continue
        comp = out.setdefault(a.competition, DayCompetition(a.competition, [], _round_name(a), a.start_at))
        if a.competition_id not in comp.round_ids:
            comp.round_ids.append(a.competition_id)
        comp.players.setdefault(a.metrix_id, a.name)
    for comp in out.values():
        others = [a.start_at.date() for a in activities
                  if a.competition == comp.name and a.start_at and a.start_at.date() != day
                  and abs((a.start_at.date() - day).days) <= ROUND_GAP_DAYS]
        comp.first_day = not any(d < day for d in others)
        comp.continues = any(d > day for d in others)
    return list(out.values())


def split_by_kind(comps: list[DayCompetition]) -> list[tuple[str, list[DayCompetition]]]:
    """PDGA-kisat ja muut kisat (viikkarit, parikisat) omiin videoihinsa: [(ryhmän nimi, kisat)]."""
    pdga = [c for c in comps if c.kind is Kind.PDGA]
    other = [c for c in comps if c.kind is not Kind.PDGA]
    return [(name, group) for name, group in (("PDGA-kisat", pdga), ("Viikkokisat", other)) if group]


def upcoming_competitions(activities: list[Activity], today: date, days: int = UPCOMING_DAYS) -> list[DayCompetition]:
    """Tulevat kisat (tänään ja `days` päivää eteenpäin), joihin jäseniä on ilmoittautunut."""
    registered = [a for a in activities if not a.played]
    out: list[DayCompetition] = []
    for i in range(days + 1):
        out += competitions_on(registered, today + timedelta(days=i))
    return out


# --------------------------------------------------------------------------- #
# Aamu: "Onnea kisaan!"
# --------------------------------------------------------------------------- #
def morning_competitions(comps: list[DayCompetition]) -> list[DayCompetition]:
    """Kisat, joista tehdään aamun tsemppi: vain kisan ensimmäinen päivä."""
    return [c for c in comps if c.first_day]


def info_line(c: DayCompetition) -> str:
    """Kisan tietorivi: "PDGA-kisa · Seinäjoki · +2 °C, pilvistä, tuulta 4 m/s"."""
    return " · ".join(p for p in (c.kind_label, c.city, c.forecast) if p)


WEEKDAYS = ["ma", "ti", "ke", "to", "pe", "la", "su"]


def when_text(c: DayCompetition, with_date: bool = False) -> str:
    """"klo 10:00" tai päivän kanssa "la 12.12. klo 10:00"."""
    if not c.start_at:
        return ""
    clock = f"klo {c.start_at:%H:%M}" if c.start_at.hour or c.start_at.minute else ""
    if not with_date:
        return clock
    d = c.start_at
    return f"{WEEKDAYS[d.weekday()]} {d.day}.{d.month}. {clock}".strip()


def morning_caption(comps: list[DayCompetition], hashtag: str = "", title: str = MORNING_TITLE,
                    cheer: str = MORNING_CHEER, with_date: bool = False, group: str = "") -> str:
    lines = [title, group, ""] if group else [title, ""]
    for c in comps:
        when = when_text(c, with_date)
        lines.append(f"{c.name} {when}".strip())
        lines.append(info_line(c))
        lines += list(c.players.values())
        lines.append("")
    lines.append(f"{cheer} 🥏")
    if hashtag:
        lines += ["", f"#frisbeegolf #discgolf {hashtag}"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Ilta: kierroksen tai koko kisan tulokset (kaikki kisat: PDGA, viikkarit, parikisat)
# --------------------------------------------------------------------------- #
@dataclass
class PlayerLine:
    name: str
    to_par: str
    place: int | None = None
    class_name: str = ""

    @property
    def label(self) -> str:
        """Lopputuloksessa sijoitus ja luokka: "3. Harri Paavola (MA3)"."""
        text = f"{self.place}. {self.name}" if self.place else self.name
        return f"{text} ({self.class_name})" if self.class_name else text


@dataclass
class ResultBlock:
    title: str
    players: list[PlayerLine]
    final: bool                       # True = kisan lopputulos, False = kierros (kisa jatkuu)
    cheers: list[str] = field(default_factory=list)
    congrats: list[str] = field(default_factory=list)


def congrats_line(p: PlayerLine, with_name: bool = True) -> str:
    """Onnittelu palkintosijasta. Luokka ei toistu, koska se näkyy jo tulosrivillä.

    `with_name=False`, kun pelaajia on vain yksi: nimi on juuri yllä tulosrivillä.
    """
    name = f" {p.name}" if with_name else ""
    if p.place == 1:
        return f"Onnittelut luokkavoitosta{name}!" if p.class_name else f"Onnittelut voitosta{name}!"
    return f"Onnittelut {p.place}. sijasta{name}!"


def _par_value(to_par: str) -> int:
    if to_par == "E":
        return 0
    try:
        return int(to_par)
    except ValueError:
        return 999


def result_block(comp: DayCompetition, round_results: CompetitionResults | None,
                 total_results: CompetitionResults | None = None) -> ResultBlock | None:
    """Kisan rivi illan tarinaan. None, jos jäsenillä ei ole vielä tuloksia.

    Kisa jatkuu: kierroksen tulos (suhteessa pariin) ja tsempit huomiselle.
    Viimeinen päivä: yhteistulos ja sijoitus luokassa (`total_results`, muuten kierroksen tulokset).
    """
    final = not comp.continues
    source = (total_results or round_results) if final else round_results
    if source is None:
        return None
    players = [
        PlayerLine(r.name, r.to_par, r.place if final else None, r.class_name if final else "")
        for r in source.rows if r.metrix_id in comp.players
    ]
    if not players:
        return None
    if final:
        players.sort(key=lambda p: (p.place or 999, _par_value(p.to_par), p.name))
        many = len(players) > 1
        congrats = [congrats_line(p, many) for p in players if p.place and p.place <= 3]
        # Yksi pelaaja: onnittelu riittää, ei erillistä "Hienoa tekemistä" samalle ihmiselle.
        cheers = ["Hienoa tekemistä kaikilta!"] if many else ([] if congrats else ["Hienoa tekemistä!"])
    else:
        players.sort(key=lambda p: (_par_value(p.to_par), p.name))
        cheers, congrats = [CONTINUE_CHEER, TOMORROW_CHEER], []
    title = comp.name if final or not comp.round_name else f"{comp.name} · {comp.round_name}"
    return ResultBlock(title, players, final, cheers, congrats)


def missing_results(comp: DayCompetition, round_results: CompetitionResults | None) -> list[str]:
    """Jäsenet, joiden kierroksen tulos puuttuu vielä (kierros kesken)."""
    done = {r.metrix_id for r in round_results.rows} if round_results else set()
    return [name for pid, name in comp.players.items() if pid not in done]


def evening_caption(blocks: list[ResultBlock], hashtag: str = "", group: str = "") -> str:
    lines = [EVENING_TITLE, group, ""] if group else [EVENING_TITLE, ""]
    for b in blocks:
        lines.append(b.title)
        lines += [f"{p.label} {p.to_par}".rstrip() for p in b.players]
        lines += b.cheers
        lines += [f"{c} 🏆" for c in b.congrats]
        lines.append("")
    if hashtag:
        lines += [f"#frisbeegolf #discgolf {hashtag}"]
    return "\n".join(lines).rstrip()


def day_range(day: date) -> tuple[date, date]:
    """Päivät, joilta monipäiväisen kisan pääkisaa etsitään tietokannasta."""
    return day - timedelta(days=ROUND_GAP_DAYS), day + timedelta(days=1)


# --------------------------------------------------------------------------- #
# Seurapisteet syötteestä: päättyneet kisat, joissa jäseniä pelasi
# --------------------------------------------------------------------------- #
POINTS_DAYS = 60                         # näin vanhoista kisoista pisteet kirjataan jälkikäteen


@dataclass
class FinishedEvent:
    """Päättynyt kisa (kaikki kierrokset), jossa seuran jäseniä pelasi."""

    name: str
    round_ids: list[str]                       # kierrokset aikajärjestyksessä
    start_at: datetime
    last_day: date
    players: dict[str, str] = field(default_factory=dict)   # metrix_id -> nimi
    event_name: str = ""                       # syötteen koko nimi (tyypin päättelyyn)


def finished_events(activities: list[Activity], today: date, days: int = POINTS_DAYS) -> list[FinishedEvent]:
    """Pelatut kisat, jotka ovat päättyneet ennen tätä päivää (tulokset valmiit).

    Saman nimiset kierrokset, jotka ovat enintään ROUND_GAP_DAYS päivän päässä toisistaan, ovat
    samaa kisaa. Kisa ei ole päättynyt, jos sillä on vielä kierros tänään tai myöhemmin.
    """
    first_day = today - timedelta(days=days)
    rows = sorted((a for a in activities if a.start_at), key=lambda a: (a.start_at.timestamp(), a.name))
    events: list[FinishedEvent] = []
    open_: dict[str, FinishedEvent] = {}
    for a in rows:
        d = a.start_at.date()
        ev = open_.get(a.competition)
        if ev is None or (d - ev.last_day).days > ROUND_GAP_DAYS:
            ev = FinishedEvent(a.competition, [], a.start_at, d, event_name=a.event_name)
            open_[a.competition] = ev
            events.append(ev)
        ev.last_day = max(ev.last_day, d)
        if a.competition_id not in ev.round_ids:
            ev.round_ids.append(a.competition_id)
        if a.played:
            ev.players.setdefault(a.metrix_id, a.name)
    return [e for e in events if e.players and first_day <= e.last_day < today]
