"""Kotiradan viikkarin raportti: sama teksti Facebook-sivulle, Instagramiin ja Discordiin.

Raportissa on:
    - otsikko, esim. "Ahonkylän viikkarit #11 su 20.9. – tulokset"
    - kiitos pelaajille, osallistujamäärä ja millainen sää kisan aikana oli
      (Ilmatieteen laitoksen havainnot, services/weather.py: fetch_observation)
    - jokaisen luokan kolme parasta: luokka otsikkona ja sen alla sijoitus, nimi ja tulos.
      Jaetut sijat merkitään T1, T2, T3. Lopussa voi olla kamppailurivi (ks. battle_note).
    - kiitos väyläisännälle, jos kisan tiedoissa on isäntä (ks. parse_hosts)
    - linkki täysiin tuloksiin ja seuraava viikkari

Teksteissä ei ole emojeja. Botti julkaisee raportin seuran Facebook-sivulle, ja sieltä sen
voi jakaa ryhmään käsin (Meta poisti ryhmien rajapinnan vuonna 2024).

Esimerkki:

    Ahonkylän viikkarit #11 su 20.9. – tulokset

    Kiitos kaikille 21 pelaajalle! Keli suosi: +14 astetta, poutaa ja heikkoa tuulta (3 m/s).

    Gold RPA (3 pelaajaa)
    1. Aleksi Koivisto 58 (−3)
    T2. Aaron Koivisto 60 (−1)
    T2. Tomi Mäkelä 60 (−1)
    ...
    Rataennätys: −10 (51), Elias Rajala, Ahonkylän viikkarit #10, 8.9.2026

    Viikkarin isäntänä toimi POP Pankki Lakeus (väylä 3). Kiitos tuesta!

    Täydet tulokset: https://discgolfmetrix.com/3796390
    Seuraava viikkari su 27.9. klo 14. Tervetuloa!
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import CompetitionResults, ResultRow
    from .services.weather import Observation

WEEKDAYS = ("ma", "ti", "ke", "to", "pe", "la", "su")

# Sanat, jotka jätetään pois luokan nimestä (hintatieto ei kuulu tuloksiin), esim. "Rating0 ILMAINEN".
CLASS_DROP_WORDS = ("ilmainen",)

# Kamppailurivien rajat (heittoja)
CLOSE_SPREAD = 3      # kolme parasta enintään näin monen heiton sisällä = tiukka kärkikamppailu
CLEAR_MARGIN = 5      # voitto vähintään näin monella heitolla = varma voitto

# Säärivin rajat
CALM_WIND = 5.0       # tätä heikompi tuuli on "heikkoa tuulta"
WINDY = 8.0           # tätä kovempi tuuli on "tuulinen keli"
PERFECT_TEMP = 20.0   # vähintään tämä, pouta ja heikko tuuli = täydellinen keli

MAX_HOST_LEN = 60     # pidempi teksti ei ole isännän nimi (esim. kappale kuvauksesta)

NUMBER_WORDS = {1: "yksi", 2: "kaksi", 3: "kolme", 4: "neljä", 5: "viisi", 6: "kuusi", 7: "seitsemän",
                8: "kahdeksan", 9: "yhdeksän", 10: "kymmenen"}
GENITIVE_WORDS = {1: "yhden", 2: "kahden", 3: "kolmen"}


# --------------------------------------------------------------------------- #
# Väyläisännät
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Host:
    """Väyläisäntä eli kisan tukija, esim. POP Pankki Lakeus väylällä 3."""

    name: str
    hole: int | None = None

    @property
    def text(self) -> str:
        return f"{self.name} (väylä {self.hole})" if self.hole else self.name


# "ISÄNTÄ: VÄYLÄ 3 - POP PANKKI LAKEUS", "Väyläisäntä: väylä 7 – Yritys Oy", "ISÄNNÄT:"
# Kuvauksen otsikko "ISÄNTÄ:" tai "ISÄNNÄT:". "ISÄNTÄNÄ:" ei kelpaa: se on kisojen nimissä, ja kisasivun
# sivupalkissa on sarjan muiden viikkarien nimet (niiden isännät ovat kauden isäntiä, ks. season_hosts).
_HOST_LABEL_RE = re.compile(r"\b(?:väylä)?(?:isäntä|isännät)\b\s*:", re.I)
_HOLE_RE = re.compile(r"^\s*väylä\s*(\d{1,2})\s*[-–:.,]?\s*(.+?)\s*$", re.I)
# Kisan nimen loppu: "Ahonkylän viikkarit #11 ISÄNTÄNÄ: POP PANKKI LAKEUS"
_NAME_HOST_RE = re.compile(r"\s*[-–|,]?\s*\b(?:isäntänä|isäntinä|isäntä)\b\s*:?\s*(.*)$", re.I)
# Sivupalkin rivi: "Ahonkylän viikkarit #5 ISÄNTÄNÄ: IDEAPARK 7/14/26 18:00"
_LIST_HOST_RE = re.compile(r"#\s*\d+\s+(?:isäntänä|isäntinä)\s*:?\s*(.+?)(?:\s+\d{1,2}/\d{1,2}/\d{2,4}.*)?$", re.I)


def season_hosts(lines: list[str], exclude: list[Host] | None = None) -> list[str]:
    """Kauden isännät viikkarien nimistä, esim. "Ahonkylän viikkarit #5 ISÄNTÄNÄ: IDEAPARK 7/14/26 18:00".

    `lines` = kisasivun rivit (sivupalkissa on sarjan viikkarit) ja/tai tietokannan kisojen nimet.
    Palauttaa siistityt nimet ensiesiintymisjärjestyksessä, ilman `exclude`-isäntiä (viikon isäntä).
    """
    skip = {h.name.lower() for h in exclude or []}
    out: list[str] = []
    for line in lines:
        m = _LIST_HOST_RE.search(line.strip())
        if not m:
            continue
        name = pretty_name(m.group(1).strip(" -–:"))
        if name and len(name) <= MAX_HOST_LEN and name.lower() not in skip and name.lower() not in map(str.lower, out):
            out.append(name)
    return out


def parse_hosts(description: str = "", competition_name: str = "") -> list[Host]:
    """Väyläisännät kisan kuvauksesta, tai jos siellä ei ole, kisan nimestä.

    Kuvauksessa isäntä on muodossa "ISÄNTÄ: VÄYLÄ 3 - POP PANKKI LAKEUS". Jos otsikkorivillä
    ("ISÄNNÄT:") ei ole nimeä, luetaan seuraavat "VÄYLÄ n - nimi" -rivit. Isäntää ei ole = [].
    """
    hosts: list[Host] = []
    lines = [line.strip() for line in description.splitlines()]
    for i, line in enumerate(lines):
        m = _HOST_LABEL_RE.search(line)
        if not m:
            continue
        rest = line[m.end():].strip()
        if rest:
            hosts.append(_host(rest))
            continue
        for following in lines[i + 1:i + 10]:      # otsikko omalla rivillään, nimet seuraavilla
            if not following:
                if hosts:
                    break
                continue
            hole = _HOLE_RE.match(following)
            if not hole:
                break
            hosts.append(Host(pretty_name(hole.group(2)), int(hole.group(1))))
    if not hosts and competition_name:
        m = _NAME_HOST_RE.search(competition_name)
        if m and m.group(1).strip():
            hosts.append(_host(m.group(1)))
    # Sama isäntä voi löytyä kahdesti (kisan nimestä ilman väylää ja kuvauksesta väylän kanssa).
    unique: dict[str, Host] = {}
    for h in hosts:
        if not h.name or len(h.name) > MAX_HOST_LEN:
            continue
        key = h.name.lower()
        if key not in unique or (h.hole and not unique[key].hole):
            unique[key] = h
    return list(unique.values())


def _host(text: str) -> Host:
    m = _HOLE_RE.match(text)
    if m:
        return Host(pretty_name(m.group(2)), int(m.group(1)))
    return Host(pretty_name(text.strip(" -–:")))


def pretty_name(name: str) -> str:
    """ISOILLA kirjoitettu nimi siistiksi: "POP PANKKI LAKEUS" -> "POP Pankki Lakeus".

    Lyhenteet (enintään 3 kirjainta, esim. POP, KTM) jäävät isoiksi, yhtiömuodot kirjoitetaan
    tavalliseen tapaan (Oy, Ab, ry). Jos nimessä on jo pieniä kirjaimia, se jätetään ennalleen.
    """
    name = " ".join(name.split())
    if any(c.islower() for c in name):
        return name
    forms = {"OY": "Oy", "OYJ": "Oyj", "AB": "Ab", "RY": "ry", "KY": "Ky", "TMI": "Tmi",
             "KUNTA": "kunta", "KAUPUNKI": "kaupunki", "SEURAKUNTA": "seurakunta"}

    def word(w: str) -> str:
        if w in forms:
            return forms[w]
        letters = [c for c in w if c.isalpha()]
        if 0 < len(letters) <= 3:
            return w
        return "-".join("/".join(q[:1].upper() + q[1:].lower() for q in p.split("/")) for p in w.split("-"))

    return " ".join(word(w) for w in name.split(" "))


# --------------------------------------------------------------------------- #
# Otsikko ja luokat
# --------------------------------------------------------------------------- #
def clean_title(name: str) -> str:
    """Kisan nimi ilman isäntää ja sarjan nimeä: "Ahonkylän viikkarit #11"."""
    name = name.replace("&rarr;", "→")
    parts = [p.strip() for p in name.split("→") if p.strip()]
    title = parts[-1] if parts else name
    if len(title) < 8 and len(parts) > 1:           # esim. "Kierros 1": pidetään sarjan nimi mukana
        title = " ".join(parts[-2:])
    return _NAME_HOST_RE.sub("", title).strip(" -–|,") or title


def clean_class(name: str) -> str:
    """Luokan nimi ilman hintatietoa: "Rating0 ILMAINEN" -> "Rating0"."""
    words = [w for w in name.split() if w.lower() not in CLASS_DROP_WORDS]
    return " ".join(words) or name


def date_text(when: datetime) -> str:
    """"su 20.9."."""
    return f"{WEEKDAYS[when.weekday()]} {when.day}.{when.month}."


def time_text(when: datetime) -> str:
    """"klo 14" tai "klo 17.30"."""
    return f"klo {when.hour}" + (f".{when.minute:02d}" if when.minute else "")


@dataclass
class Placing:
    label: str            # "1", "T2"
    name: str
    total: str            # heittojen summa, esim. "58"
    to_par: str           # esim. "-3"

    @property
    def text(self) -> str:
        return f"{self.label}. {self.name} {score_text(self.total, self.to_par)}".rstrip()


@dataclass
class ClassReport:
    name: str
    players: int
    placings: list[Placing] = field(default_factory=list)
    note: str = ""        # kamppailurivi, tyhjä = ei riviä


def score_text(total: str, to_par: str) -> str:
    """"58 (−3)". Miinusmerkki typografisena viivana."""
    par = to_par.replace("-", "−") if to_par else ""
    if total and par:
        return f"{total} ({par})"
    return total or par


def place_labels(rows: list["ResultRow"]) -> list[str]:
    """Sijat tekstinä. Jaettu sija merkitään T-kirjaimella: [1, 2, 2] -> ["1", "T2", "T2"]."""
    counts: dict[int | None, int] = {}
    for r in rows:
        counts[r.place] = counts.get(r.place, 0) + 1
    return [("T" if counts[r.place] > 1 else "") + str(r.place) for r in rows]


def _strokes(row: "ResultRow") -> int | None:
    try:
        return int(row.total)
    except (TypeError, ValueError):
        return None


def battle_note(rows: list["ResultRow"]) -> str:
    """Kamppailurivi luokan kärjestä. `rows` = luokan pelaajat sijoitusjärjestyksessä.

    - kärki on tasan: ei riviä (T1 kertoo sen jo)
    - voitto yhdellä heitolla: "Voitto ratkesi yhdellä heitolla."
    - kolme parasta enintään kolmen heiton sisällä: "Tiukka kärkikamppailu: ..."
    - voitto vähintään viidellä heitolla: "Varma voitto, eroa kakkoseen viisi heittoa."
    """
    scores = [s for s in (_strokes(r) for r in rows) if s is not None]
    if len(scores) < 2:
        return ""
    margin = scores[1] - scores[0]
    if margin <= 0:
        return ""
    if margin == 1:
        return "Voitto ratkesi yhdellä heitolla."
    if len(scores) >= 3 and scores[2] - scores[0] <= CLOSE_SPREAD:
        return f"Tiukka kärkikamppailu: kolme parasta {GENITIVE_WORDS[scores[2] - scores[0]]} heiton sisällä."
    if margin >= CLEAR_MARGIN:
        return f"Varma voitto, eroa kakkoseen {NUMBER_WORDS.get(margin, str(margin))} heittoa."
    return ""


def class_reports(results: "CompetitionResults", top: int = 3) -> list[ClassReport]:
    """Luokat Metrixin järjestyksessä: osallistujamäärä, kolme parasta (tasasijat mukaan) ja kamppailurivi."""
    by_class: dict[str, list["ResultRow"]] = {}
    for row in results.rows:
        by_class.setdefault(row.class_name or "Kaikki", []).append(row)
    out = []
    for class_name, rows in by_class.items():
        ranked = sorted((r for r in rows if r.place is not None), key=lambda r: (r.place, r.name))
        podium = [r for r in ranked if r.place <= top]
        labels = place_labels(podium)
        out.append(ClassReport(
            name=clean_class(class_name),
            players=len(rows),
            placings=[Placing(lbl, r.name, r.total, r.to_par) for lbl, r in zip(labels, podium)],
            note=battle_note(ranked),
        ))
    return out


# --------------------------------------------------------------------------- #
# Sää
# --------------------------------------------------------------------------- #
def _degrees(t: float) -> str:
    n = round(t)
    sign = "+" if n > 0 else ("−" if n < 0 else "")
    return f"{sign}{abs(n)} {'aste' if abs(n) == 1 else 'astetta'}"


def weather_sentence(obs: "Observation | None") -> str:
    """Millainen sää kisan aikana oli, menneessä aikamuodossa. Ilman havaintoja tyhjä."""
    if obs is None or obs.temperature is None:
        return ""
    temp = _degrees(obs.temperature)
    wind = obs.wind
    snow = obs.temperature < 1
    if obs.rained:
        rain = "lumisadetta" if snow else "sadetta"
        wind_part = f" ja tuulta {round(wind)} m/s" if wind is not None else ""
        return f"Sää koetteli: {rain}, {temp}{wind_part}."
    if wind is not None and wind >= WINDY:
        return f"Tuulinen keli ({round(wind)} m/s) teki heitoista haastavia: {temp} ja poutaa."
    calm = wind is None or wind < CALM_WIND
    wind_part = f"heikkoa tuulta ({round(wind)} m/s)" if wind is not None and calm else (
        f"tuulta {round(wind)} m/s" if wind is not None else "")
    weather = ", ".join(p for p in (temp, "poutaa") if p) + (f" ja {wind_part}" if wind_part else "")
    if obs.temperature < 0:
        return f"Pakkaskeli: {weather}."
    if calm and obs.temperature >= PERFECT_TEMP:
        return f"Täydellinen keli: {weather}."
    if calm:
        return f"Keli suosi: {weather}."
    return f"Keli: {weather}."


# --------------------------------------------------------------------------- #
# Koko raportti
# --------------------------------------------------------------------------- #
def host_story_lines(hosts: list[Host]) -> list[str]:
    """Kiitos tulostarinan kuvaan omille riveilleen: ["Kiitos väyläisännälle!", "POP Pankki Lakeus (väylä 3)"]."""
    if not hosts:
        return []
    return ["Kiitos väyläisännälle!" if len(hosts) == 1 else "Kiitos väyläisännille!"] + [h.text for h in hosts]


def players_text(n: int) -> str:
    return f"{n} {'pelaaja' if n == 1 else 'pelaajaa'}"


def build_report(results: "CompetitionResults", when: datetime | None = None, url: str = "",
                 hosts: list[Host] | None = None, weather: "Observation | None" = None,
                 next_when: datetime | None = None, name: str = "", season: list[str] | None = None,
                 record: str = "") -> str:
    """Viikkariraportti tekstinä (ilman emojeja ja hashtageja).

    `record` on rataennätysrivi (records.RecordNews.line), esim. "Rataennätys: −10 (51), …"
    tai "Uusi rataennätys! … Onnittelut!". Uusi ennätys tulee heti kiitosrivin jälkeen,
    voimassa oleva ennätys luokkien jälkeen.
    """
    title = clean_title(name or results.name)
    head = f"{title} {date_text(when)} – tulokset" if when else f"{title} – tulokset"
    total = len(results.rows)
    thanks = f"Kiitos kaikille {total} pelaajalle!"
    if sentence := weather_sentence(weather):
        thanks += " " + sentence
    lines = [head, "", thanks]
    if record.startswith("Rataennätys:"):
        tail_record, record = record, ""
    else:
        tail_record = ""
    if record:
        lines += ["", record]
    for c in class_reports(results):
        lines += ["", f"{c.name} ({players_text(c.players)})"]
        lines += [p.text for p in c.placings]
        if c.note:
            lines.append(c.note)
    if tail_record:
        lines += ["", tail_record]
    if hosts:
        if len(hosts) == 1:
            lines += ["", f"Viikkarin isäntänä toimi {hosts[0].text}. Kiitos tuesta!"]
        else:
            names = ", ".join(h.text for h in hosts[:-1]) + f" ja {hosts[-1].text}"
            lines += ["", f"Viikkarin isäntinä toimivat {names}. Kiitos tuesta!"]
    if season:
        lines += ["", "Menossa mukana:", ", ".join(season)]
    tail = []
    if url:
        tail.append(f"Täydet tulokset: {url}")
    if next_when:
        tail.append(f"Seuraava viikkari {date_text(next_when)} {time_text(next_when)}. Tervetuloa!")
    if tail:
        lines += [""] + tail
    return "\n".join(lines)


def split_message(text: str, limit: int = 1900) -> list[str]:
    """Pitkä teksti Discordin viesteiksi kappaleiden rajalta (Discordin raja on 2000 merkkiä)."""
    parts: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        current = block[:limit]
    if current:
        parts.append(current)
    return parts
