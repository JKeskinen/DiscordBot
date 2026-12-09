"""Kotiradan kauden kooste (`/julkaisu formaatti:Kausikooste`), kolme videota.

Kooste lasketaan botin tulosarkistosta (archived_competitions + archived_results), vain
kotiradan layouteilta (RECORD_LAYOUTS). Mukaan otetaan vain seuran ja SFL:n kisat
(Juho 8.12.2026); muita kisoja ei mainita lainkaan:

    - viikkarit (kisan nimessä "viikkari" tai "viikkokisat"; parikisat omana rivinään)
    - seuranmestaruus (nimessä "seuranmestaruus")
    - PDGA-kisat eli SFL:n kisat (kisatyyppi)

Monikierroksinen kisa (esim. Ahonkylä Open, seuranmestaruus) on yksi tapahtuma: kierrokset
yhdistetään kisan nimellä, ja lopputulos on kierrosten summa (records.round_totals, sama
sääntö kuin bagtagissa). Sija lasketaan luokan sisällä, ja vain kaikki kierrokset täysinä
pelanneet saavat sijan.

Videot (Juho 9.12.2026, pelaajat esiin, nimet saavat näkyä myös Instagramissa ja Facebookissa):

    1. Kausi luvuin: kisat tyypeittäin, osallistumiset, eri pelaajat, keskimäärin per kisa,
       suurin kisa, vilkkain kuukausi, eri luokkavoittajat
    2. Kauden kärki: TOP5 kierrokset (pelaajan paras), rataennätys ja sen kehitys kaudella,
       TOP5 eniten kisoja, TOP5 palkintosijat (voitot), TOP5 keskiarvosijoitus (väh. MIN_EVENTS kisaa)
    3. Seura: seuranmestarit, suurin ratingin nousija jäsenistä, tiukin voitto,
       paras kierros omaan keskiarvoon nähden, kiitos väyläisännille

Tulokset aina parin suhteen ensin, heitot suluissa: "−10 (51)".
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .dates import date_fi
from .models import Kind
from .names import player_name
from .records import RecordRound, competition_title, current_record, history, round_totals
from .tulos import par_text, rank_texts, score, signed

MIN_EVENTS = 5          # keskiarvosijoitukseen vaaditaan vähintään näin monta yksilökisaa
MIN_ROUNDS = 5          # "paras kierros omaan keskiarvoon" vaatii vähintään näin monta täyttä kierrosta
TOP = 5                 # listoissa näytetään näin monta ...
TOP_MAX = 7             # ... tasatilanteessa enintään näin monta
WEEKLY_WORDS = ("viikkari", "viikkokisat")
CHAMPIONSHIP_WORD = "seuranmestaruus"

VIIKKARI, PARIKISA, PDGA, SM = "viikkari", "parikisa", "pdga", "sm"
CATEGORY_LABELS = {VIIKKARI: ("viikkari", "viikkaria"), PARIKISA: ("parikisa", "parikisaa"),
                   PDGA: ("PDGA-kisa", "PDGA-kisaa"), SM: ("seuranmestaruus", "seuranmestaruus")}
CATEGORY_ROWS = {VIIKKARI: "Viikkarit", PARIKISA: "Parikisat", PDGA: "PDGA-kisat", SM: "Seuranmestaruus"}
MONTHS = ("tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu", "heinäkuu", "elokuu",
          "syyskuu", "lokakuu", "marraskuu", "joulukuu")
VIDEO_TITLES = {1: "Kausi {season} luvuin", 2: "Kauden {season} kärki", 3: "Seura {season}"}
NAME_SEP = "\x1f"       # sama kuin stories.NAME_SEP: isäntien nimet rivitetään vain nimien välistä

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

    @property
    def key(self) -> str:
        return self.metrix_id or player_name(self.name).lower()

    @property
    def full(self) -> bool:
        """Täysi kierros: tulos on ja kaikki väylät heitetty (sama sääntö kuin records.round_totals)."""
        return bool(self.total) and self.to_par is not None and self.comp_holes > 0 and self.holes >= self.comp_holes


@dataclass
class Event:
    """Yksi kisa (yksi tai useampi kierros)."""

    title: str
    category: str
    played_on: str
    rounds: list[str] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)


@dataclass(frozen=True)
class Placed:
    """Pelaajan lopputulos yksilökisassa."""

    key: str
    name: str
    class_name: str
    place: int
    to_par: int
    total: int


@dataclass
class Summary:
    season: int
    course: str
    # 1. Kausi luvuin
    counts: dict[str, int]
    participations: int
    players: int
    per_event: float
    biggest: tuple[str, int] | None                       # (kisa, osallistujia)
    busiest_month: tuple[str, int] | None                 # (kuukausi, kisoja)
    class_winners: int                                    # eri pelaajia, jotka voittivat luokkansa
    # 2. Kauden kärki
    top_rounds: list[tuple[str, int, int, str, str]]      # (nimi, par, heitot, kisa, päivä)
    record: RecordRound | None
    record_steps: list[tuple[RecordRound, bool]]          # ennätyksen kehitys kaudella (kierros, tasoitus)
    most_events: list[tuple[str, int]]                    # (nimi, kisoja)
    most_podiums: list[tuple[str, int, int]]              # (nimi, palkintosijoja, voittoja)
    best_average: list[tuple[str, float, int]]            # (nimi, keskiarvosija, kisoja)
    # 3. Seura
    champions: list[tuple[str, str, int, int]]            # (luokka, nimi, par, heitot)
    riser: tuple[str, float, float] | None                # (nimi, rating kauden alussa, lopussa)
    tightest: tuple[str, str, str, str, str, int] | None  # (kisa, päivä, luokka, voittaja, toinen, ero)
    best_vs_average: tuple[str, int, int, float, str] | None   # (nimi, par, heitot, oma ka, kisa)
    hosts: list[str]

    @property
    def record_this_season(self) -> bool:
        return any(r == self.record for r, _ in self.record_steps)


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
        if r.competition_id not in ev.rounds:
            ev.rounds.append(r.competition_id)
        ev.rows.append(r)
        ev.played_on = min(ev.played_on, r.played_on)
    return sorted(events.values(), key=lambda e: e.played_on)


def standings(ev: Event) -> list[Placed]:
    """Yksilökisan lopputulos luokittain kierrosten summasta (tasatulos jakaa sijan: 1, 1, 3)."""
    raw = [(r.competition_id, r.metrix_id, r.name, r.class_name, r.total, r.to_par, r.holes, r.comp_holes)
           for r in ev.rows]
    by_class: dict[str, list] = defaultdict(list)
    for t in round_totals(raw, ev.rounds):
        if t.complete and t.to_par is not None:
            by_class[t.class_name].append(t)
    out: list[Placed] = []
    for cls, players in by_class.items():
        for t in players:
            place = 1 + sum(1 for o in players if o.to_par < t.to_par)
            out.append(Placed(t.key, player_name(t.name), cls, place, t.to_par, t.total or 0))
    return sorted(out, key=lambda p: (p.class_name, p.place, p.name))


def _participants(ev: Event) -> set[str]:
    """Kisan osallistujat; parikisassa joukkueen nimi jaetaan pelaajiksi."""
    out = set()
    for r in ev.rows:
        if ev.category == PARIKISA and not r.metrix_id:
            out.update(n.strip().lower() for n in _TEAM_SPLIT.split(r.name) if n.strip())
        else:
            out.add(r.key)
    return out


def _top(items: list[tuple], value=lambda it: it[1]) -> list[tuple]:
    """TOP ensimmäistä; tasatilanteessa viimeisen kanssa samat mukaan (enintään TOP_MAX)."""
    if len(items) <= TOP:
        return items
    cut = value(items[TOP - 1])
    out = [it for i, it in enumerate(items) if i < TOP or value(it) == cut]
    return out if len(out) <= TOP_MAX else items[:TOP]


def summarize(season: int, course: str, rows: list[Row], record_rounds: list[RecordRound],
              ratings: dict[str, tuple[str, float | None, float | None]] | None = None,
              hosts: list[str] | None = None) -> Summary:
    """Kauden kooste. `ratings` = {metrix_id: (nimi, rating kauden alussa, lopussa)} seuran jäsenille,
    `hosts` = kauden väyläisännät (weekly_report.season_hosts)."""
    events = group_events(rows)
    counts = {c: 0 for c in CATEGORY_LABELS}
    participations = 0
    everyone: set[str] = set()
    sizes: list[tuple[str, int]] = []
    months: Counter[int] = Counter()
    names: dict[str, str] = {}
    places: dict[str, list[int]] = defaultdict(list)
    attended: dict[str, int] = defaultdict(int)
    podiums: dict[str, int] = defaultdict(int)
    wins: dict[str, int] = defaultdict(int)
    champions: list[tuple[str, str, int, int]] = []
    tight: list[tuple] = []
    best_round: dict[str, tuple[int, int, str, str]] = {}
    own_rounds: dict[str, list[tuple[int, int, str]]] = defaultdict(list)

    for ev in events:
        counts[ev.category] += 1
        who = _participants(ev)
        participations += len(who)
        everyone |= who
        sizes.append((ev.title, len(who)))
        months[int(ev.played_on[5:7])] += 1
        if ev.category == PARIKISA:
            continue
        for key in {r.key for r in ev.rows}:
            attended[key] += 1
        for r in ev.rows:
            names.setdefault(r.key, player_name(r.name))
            if r.full:
                own_rounds[r.key].append((r.to_par, r.total, ev.title))
                if r.key not in best_round or r.to_par < best_round[r.key][0]:
                    best_round[r.key] = (r.to_par, r.total, ev.title, r.played_on)
        table = standings(ev)
        by_class: dict[str, list[Placed]] = defaultdict(list)
        for p in table:
            names[p.key] = p.name
            places[p.key].append(p.place)
            by_class[p.class_name].append(p)
            if p.place <= 3:
                podiums[p.key] += 1
            if p.place == 1:
                wins[p.key] += 1
                if ev.category == SM:
                    champions.append((p.class_name, p.name, p.to_par, p.total))
        for cls, ps in by_class.items():
            first = [p for p in ps if p.place == 1]
            rest = sorted((p.to_par for p in ps if p.place > 1))
            if len(first) == 1 and rest:      # jaettu voitto ei ole "tiukka voitto"
                tight.append((rest[0] - first[0].to_par, -len(ps), ev.played_on, ev.title, cls, first[0].name,
                              next(p.name for p in ps if p.place > 1 and p.to_par == rest[0])))

    # 1. Kausi luvuin
    biggest = max(sizes, key=lambda t: t[1], default=None)
    month = max(months.items(), key=lambda t: (t[1], -t[0]), default=None)

    # 2. Kauden kärki
    top_rounds = sorted(((names[k], par, tot, title, day) for k, (par, tot, title, day) in best_round.items()),
                        key=lambda t: (t[1], t[4], t[0]))
    season_steps = [(r, tie) for r, tie in history(record_rounds) if r.played_on.startswith(f"{season}-")]
    most_events = sorted(((names[k], n) for k, n in attended.items()), key=lambda t: (-t[1], t[0]))
    most_podiums = sorted(((names[k], n, wins.get(k, 0)) for k, n in podiums.items()),
                          key=lambda t: (-t[1], -t[2], t[0]))
    best_average = sorted(((names[k], sum(p) / len(p), len(p)) for k, p in places.items() if len(p) >= MIN_EVENTS),
                          key=lambda t: (t[1], -t[2], t[0]))

    # 3. Seura
    risers = [(n, a, b) for n, a, b in (ratings or {}).values() if a is not None and b is not None and b > a]
    riser = max(risers, key=lambda t: t[2] - t[1], default=None)
    tightest = None
    if tight:
        margin, _, day, title, cls, winner, second = min(tight)
        tightest = (title, day, cls, winner, second, margin)
    candidates = []
    for k, rs in own_rounds.items():
        if len(rs) >= MIN_ROUNDS and min(par for par, _, _ in rs) < sum(par for par, _, _ in rs) / len(rs):
            avg = sum(par for par, _, _ in rs) / len(rs)
            par, tot, title = min(rs, key=lambda t: t[0])
            candidates.append((avg - par, -par, names[k], par, tot, avg, title))
    best_vs = max(candidates, default=None)

    return Summary(
        season=season, course=course, counts=counts, participations=participations, players=len(everyone),
        per_event=participations / len(events) if events else 0.0,
        biggest=biggest, busiest_month=(MONTHS[month[0] - 1], month[1]) if month else None,
        class_winners=len(wins),
        top_rounds=_top(top_rounds, value=lambda it: it[1]), record=current_record(record_rounds),
        record_steps=season_steps, most_events=_top(most_events), most_podiums=_top(most_podiums),
        best_average=best_average[:TOP], champions=sorted(champions, key=lambda c: (c[2], c[0])), riser=riser, tightest=tightest,
        best_vs_average=best_vs[2:] if best_vs else None, hosts=list(hosts or []),
    )


# ------------------------------------------------------------------ #
# Tekstit
# ------------------------------------------------------------------ #
def _dec(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _avg_par(x: float) -> str:
    """Keskiarvo parin suhteen: −1,9 / E / +2,4."""
    return par_text(0) if abs(x) < 0.05 else signed(round(x, 1)).replace(".", ",")


def _rating(x: float) -> str:
    return f"{x:.0f}"


def counts_line(s: Summary) -> str:
    """"11 viikkaria, 4 parikisaa, 1 PDGA-kisa ja seuranmestaruus." """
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


def _ranked(items: list[tuple], *cols: int) -> list[tuple[str, tuple]]:
    """(sija, rivi): tasatulos (sarakkeet `cols`) jakaa sijan, esim. "T1"."""
    return list(zip(rank_texts([tuple(it[c] for c in cols) for it in items]), items))


def _heitto(n: int) -> str:
    return f"{n} heitto" if n == 1 else f"{n} heittoa"


def video_title(s: Summary, video: int) -> str:
    return VIDEO_TITLES[video].format(course=s.course, season=s.season)


def sections(s: Summary) -> list[tuple[int, str, list[str]]]:
    """Kooste tekstinä osioittain: [(video, otsikko, rivit)]. Saatteet ja Discord-teksti."""
    out: list[tuple[int, str, list[str]]] = []
    # 1. Kausi luvuin
    lines = [c] if (c := counts_line(s)) else []
    lines.append(f"Osallistumisia {s.participations}, eri pelaajia {s.players}, "
                 f"keskimäärin {_dec(s.per_event)} pelaajaa kisassa.")
    if s.biggest:
        lines.append(f"Suurin kisa: {s.biggest[0]} ({s.biggest[1]} pelaajaa).")
    if s.busiest_month:
        lines.append(f"Vilkkain kuukausi: {s.busiest_month[0]} ({s.busiest_month[1]} kisaa).")
    if s.class_winners:
        lines.append(f"Eri luokkavoittajia {s.class_winners}.")
    out.append((1, "Kausi luvuin", lines))
    # 2. Kauden kärki
    if s.top_rounds:
        out.append((2, "Kauden parhaat kierrokset", [f"{i}. {score(tot, par)} {n}, {title} {date_fi(day)}"
                                                     for i, (n, par, tot, title, day) in _ranked(s.top_rounds, 1)]))
    if s.record:
        rec = [f"{s.record.score} {player_name(s.record.name)}, {competition_title(s.record.competition)} "
               f"{date_fi(s.record.played_on)}"]
        if len(s.record_steps) > 1:
            rec.append("Kehitys kaudella: " + " → ".join(
                f"{r.score} {player_name(r.name)} {date_fi(r.played_on)}" + (" (tasoitus)" if tie else "")
                for r, tie in s.record_steps))
        out.append((2, "Rataennätys", rec))
    if s.most_events:
        out.append((2, "Eniten kisoja", [f"{i}. {n} {k}" for i, (n, k) in _ranked(s.most_events, 1)]))
    if s.most_podiums:
        out.append((2, "Eniten palkintosijoja (voitot)",
                    [f"{i}. {n} {k} ({w})" for i, (n, k, w) in _ranked(s.most_podiums, 1, 2)]))
    if s.best_average:
        out.append((2, f"Paras keskiarvosijoitus (väh. {MIN_EVENTS} kisaa)",
                    [f"{i}. {n} {_dec(a)} ({k} kisaa)" for i, (n, a, k) in _ranked(s.best_average, 1)]))
    # 3. Seura
    if s.champions:
        out.append((3, f"Seuranmestarit {s.season}",
                    [f"{cls}: {name} {score(tot, par)}" for cls, name, par, tot in s.champions]))
    if s.riser:
        n, a, b = s.riser
        out.append((3, "Suurin ratingin nousu", [f"{n} +{_rating(b - a)} ({_rating(a)} → {_rating(b)})"]))
    if s.tightest:
        title, day, cls, winner, second, margin = s.tightest
        out.append((3, "Tiukin voitto", [f"{winner} voitti luokan {cls} {margin} heiton erolla "
                                         f"({second} toinen), {title} {date_fi(day)}"]))
    if s.best_vs_average:
        n, par, tot, avg, title = s.best_vs_average
        out.append((3, "Paras kierros omaan tasoon nähden",
                    [f"{n} {score(tot, par)}, {title} (oma keskiarvo {_avg_par(avg)})"]))
    if s.hosts:
        out.append((3, "Kiitos väyläisännät", [", ".join(s.hosts)]))
    return out


def caption(s: Summary, hashtag: str = "", video: int | None = None) -> str:
    """Kooste tekstinä (Discord, Instagram- ja Facebook-saate). `video` = vain sen videon osiot."""
    lines = [f"{s.course}: kausi {s.season} – kiitos kaikille!" if video is None else video_title(s, video)]
    for v, title, rows in sections(s):
        if video is None or v == video:
            lines += ["", f"{title}:"] + rows
    if video in (None, 3):
        lines += ["", f"Nähdään kaudella {s.season + 1}!"]
    if hashtag:
        lines += ["", f"#frisbeegolf #discgolf {hashtag}"]
    return "\n".join(lines)


def story_lines(s: Summary, video: int) -> list[tuple[str, str, str]]:
    """Tarinan rivit (stories._rows_layer): 1 kausi luvuin, 2 kauden kärki, 3 seura."""
    lines: list[tuple[str, str, str]] = []

    def block(title: str, rows: list[tuple[str, str, str]]):
        if rows:
            if lines:
                lines.append(("gap", "", ""))
            lines.append(("comp", title, ""))
            lines.extend(rows)

    if video == 1:
        block("Kisat", [("player", CATEGORY_ROWS[cat], str(n)) for cat in (VIIKKARI, PARIKISA, PDGA, SM)
                        if (n := s.counts.get(cat, 0))])
        block("Pelaajat", [("player", "Osallistumisia", str(s.participations)),
                           ("player", "Eri pelaajia", str(s.players)),
                           ("player", "Keskimäärin kisassa", _dec(s.per_event))])
        if s.biggest:
            block("Suurin kisa", [("player", s.biggest[0], f"{s.biggest[1]} pelaajaa")])
        if s.busiest_month:
            block("Vilkkain kuukausi", [("player", s.busiest_month[0].capitalize(), f"{s.busiest_month[1]} kisaa")])
        if s.class_winners:
            block("Luokkavoittajia", [("player", "Eri pelaajia voitti luokkansa", str(s.class_winners))])
    elif video == 2:
        block("Parhaat kierrokset", [("player", f"{i}. {n}", score(tot, par))
                                     for i, (n, par, tot, _, _) in _ranked(s.top_rounds, 1)])
        if s.record:
            rec = [("player", player_name(s.record.name), s.record.score)]
            if len(s.record_steps) > 1:
                rec.append(("info", "Kaudella: " + " → ".join(par_text(r.to_par) for r, _ in s.record_steps), ""))
            block("Rataennätys", rec)
        block("Eniten kisoja", [("player", f"{i}. {n}", str(k)) for i, (n, k) in _ranked(s.most_events, 1)])
        block("Palkintosijat (voitot)", [("player", f"{i}. {n}", f"{k} ({w})")
                                         for i, (n, k, w) in _ranked(s.most_podiums, 1, 2)])
        block("Paras keskiarvosijoitus", [("player", f"{i}. {n}", _dec(a))
                                          for i, (n, a, _) in _ranked(s.best_average, 1)])
    else:
        block(f"Seuranmestarit {s.season}", [("player", f"{cls}: {name}", score(tot, par))
                                             for cls, name, par, tot in s.champions])
        if s.riser:
            n, a, b = s.riser
            block("Suurin ratingin nousu", [("player", n, f"+{_rating(b - a)}"),
                                            ("info", f"{_rating(a)} → {_rating(b)}", "")])
        if s.tightest:
            title, day, cls, winner, second, margin = s.tightest
            block("Tiukin voitto", [("player", f"{winner} ({cls})", _heitto(margin)),
                                    ("info", f"{title} {date_fi(day)}", "")])
        if s.best_vs_average:
            n, par, tot, avg, title = s.best_vs_average
            block("Paras kierros omaan tasoon", [("player", n, score(tot, par)),
                                                 ("info", f"Oma keskiarvo {_avg_par(avg)}", "")])
        if s.hosts:
            lines += [("gap", "", ""), ("host", "Kiitos väyläisännät!", ""), ("season", NAME_SEP.join(s.hosts), "")]
        lines.append(("cheer", f"Nähdään kaudella {s.season + 1}!", ""))
    return lines
