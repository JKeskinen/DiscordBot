"""Rataennätykset ja tulosarkiston säännöt.

Rataennätys pidetään layoutittain (Metrixin layoutin numero, esim. 46755 = Ahonkylä NEW 2026).
Ennätykseen hyväksytään vain kisakierrokset (päätös 8.12.2026):

    - viikkarit (yksilökisat; parikisat eivät kelpaa)
    - seuranmestaruuskisat
    - SFL:n alaiset kisat eli PDGA-kisat

Höntsäkierrokset, muiden seurojen kiertueet ja muut tapahtumat eivät kelpaa, vaikka ne
olisi pelattu Metrixissä kisana. Siksi viikkari ja seuranmestaruus tunnistetaan kisan
nimestä (RECORD_COMPETITIONS asetukset.env:ssä) ja PDGA-kisa kisatyypistä.

Kierroksen pitää olla täysi (kaikki väylät heitetty). Pienin heittomäärä voittaa. Tasatulos
kirjataan tasoitukseksi, ja ennätyksen haltijana pysyy se, joka teki tuloksen ensin.

Tulokset kerrotaan aina ensisijaisesti parin suhteen ja heittomäärä suluissa: "−10 (51)".
"""
from __future__ import annotations

from dataclasses import dataclass
from .dates import date_fi
from .models import Kind
from .names import ROUND_RE, player_name
from .tulos import par_text, score   # noqa: F401 - muut moduulit käyttävät records.par_text/score

# Metrixin kisatyypit (api.php: Competition.Type), joita tarvitaan kertahaussa, kun kisaa
# ei ole botin kisalistassa: 6 = parikisa, 10–13 = PDGA-kisa (C, B, A, L).
METRIX_TYPE_PRACTICE = "1"          # harjoituskierros (kisalistalla "Training")
METRIX_TYPE_GENERAL = {"", "2"}     # tyyppi puuttuu tai järjestäjä ei ole valinnut sitä
METRIX_TYPE_DOUBLES = {"6"}
METRIX_TYPE_PDGA = {"10", "11", "12", "13"}


def is_practice(metrix_type: str, name: str) -> bool:
    """Onko kierros Metrixin harjoituskierros? Oletusnimi ratkaisee, kun tyyppi ei ole tiedossa.

    Muut nimet (treenit, heittelyt ym.): news_rules.py.
    """
    return metrix_type == METRIX_TYPE_PRACTICE or (
        metrix_type in METRIX_TYPE_GENERAL and "harjoituskierro" in (name or "").lower())


def kind_from_metrix_type(metrix_type: str, name: str) -> Kind:
    """Kisan tyyppi Metrixin tyyppinumerosta (kun kisaa ei ole kisalistassa)."""
    if metrix_type in METRIX_TYPE_PDGA:
        return Kind.PDGA
    if metrix_type in METRIX_TYPE_DOUBLES:
        return Kind.PARIKISA
    from .services.metrix_lists import classify   # vältetään kehäviittaus
    kind = classify("", name, "")
    return Kind.VIIKKOKISA if kind is Kind.PDGA else kind


def record_eligible(kind: Kind, name: str, course_id: str, layouts: tuple[str, ...],
                    name_patterns: tuple[str, ...]) -> bool:
    """Kelpaako kisan kierros rataennätykseen (ks. moduulin kuvaus)."""
    if not course_id or course_id not in layouts:
        return False
    if kind is Kind.PDGA:
        return True
    if kind is Kind.PARIKISA:
        return False
    low = (name or "").lower()
    return any(p.lower() in low for p in name_patterns if p)


_ROUND_RE = ROUND_RE   # "Kierros 1", "2. Kierros" (names.py)


def is_round(name: str) -> bool:
    """Onko nimi kierroksen muotoa ("X → Kierros 1", "X → 2. Kierros").

    Huom: myös viikkosarjan osakisa voi olla nimeltään "Sarja → 5. Kierros". Onko kyse saman kisan
    kierroksesta, ratkaistaan tietokannasta (jobs.Jobs.is_event_round).
    """
    parts = [p.strip() for p in (name or "").replace("&rarr;", "→").split("→") if p.strip()]
    return len(parts) >= 2 and _ROUND_RE.match(parts[-1]) is not None


def round_base(name: str) -> str:
    """Kierroksen kisan nimi: "KINKKUKISA 2026 → 2. Kierros" -> "KINKKUKISA 2026"."""
    head, sep, _ = (name or "").replace("&rarr;", "→").rpartition("→")
    return head.strip() if sep else (name or "").strip()


def competition_title(name: str) -> str:
    """Kisan nimi tekstiin: "Ahonkylän viikkarit #10", "Ahonkylä Open 2026, kierros 1"."""
    from .weekly_report import clean_title   # vältetään kehäviittaus
    if not name:
        return ""
    parts = [p.strip() for p in name.replace("&rarr;", "→").split("→") if p.strip()]
    if len(parts) >= 2 and (m := _ROUND_RE.match(parts[-1])):
        return f"{clean_title(parts[-2])}, kierros {m.group(1) or m.group(2)}"
    return clean_title(name)


@dataclass(frozen=True)
class RecordRound:
    """Yksi ennätykseen kelpaava kierros (tai käsin syötetty vanha ennätys)."""

    course_id: str
    total: int
    to_par: int
    name: str                 # pelaaja
    competition: str          # kisan nimi
    played_on: str            # ISO-päivä "2026-09-08"
    competition_id: str = ""  # tyhjä, jos ennätys on syötetty käsin
    metrix_id: str = ""

    @property
    def score(self) -> str:
        return score(self.total, self.to_par)

    @property
    def text(self) -> str:
        """−10 (51), Elias Rajala, Ahonkylän viikkarit #10, 8.9.2026"""
        comp = competition_title(self.competition)
        parts = [self.score, player_name(self.name)]
        if comp:
            parts.append(comp)
        parts.append(date_fi(self.played_on))
        return ", ".join(parts)


@dataclass(frozen=True)
class RecordNews:
    """Mitä yksi kisa teki rataennätykselle."""

    current: RecordRound | None       # voimassa oleva ennätys kisan jälkeen
    new: list[RecordRound]            # kisassa tehdyt uudet ennätykset (tasatulokset samassa kisassa)
    tied: list[RecordRound]           # kisassa tasoitetut ennätykset

    @property
    def line(self) -> str:
        """Rivi kisaraporttiin."""
        if self.new:
            names = _join([player_name(r.name) for r in self.new])
            return f"Uusi rataennätys! {names} {self.new[0].score}. Onnittelut!"
        if self.tied:
            names = _join([player_name(r.name) for r in self.tied])
            verb = "tasoitti" if len(self.tied) == 1 else "tasoittivat"
            return f"{names} {verb} rataennätyksen {self.tied[0].score}. Onnittelut!"
        if self.current:
            return f"Rataennätys: {self.current.text}"
        return ""


@dataclass(frozen=True)
class RoundTotal:
    """Pelaajan yhteistulos monikierroksisessa kisassa (yksi kierros = tavallinen kisa)."""

    key: str                  # Metrix-numero, tai nimi pienillä kirjaimilla, jos numeroa ei ole
    name: str
    class_name: str
    total: int | None         # heitot yhteensä
    to_par: int | None        # parin suhteen yhteensä
    complete: bool            # pelasi jokaisen kierroksen kaikki väylät


def round_totals(rows, round_ids) -> list[RoundTotal]:
    """Kierrosten summa pelaajittain. Yksi sääntö koko botille (bagtag, kauden kooste).

    `rows` = (kierroksen id, metrix_id, nimi, luokka, heitot, parin suhteen, pelatut väylät,
    kierroksen väylät). Täysi tulos vaatii, että jokainen `round_ids`-kierros on pelattu loppuun.
    """
    wanted = set(round_ids)
    per: dict[str, dict] = {}
    for rid, mid, name, cls, total, to_par, holes, comp_holes in rows:
        if rid not in wanted:
            continue
        key = mid or player_name(name).lower()
        p = per.setdefault(key, {"name": name, "class": cls or "", "total": 0, "par": 0, "rounds": set(), "ok": True})
        p["rounds"].add(rid)
        if not total or not comp_holes or holes < comp_holes:
            p["ok"] = False
        p["total"] += total or 0
        p["par"] = None if p["par"] is None or to_par is None else p["par"] + to_par
        p["class"] = p["class"] or cls or ""
    return [RoundTotal(k, p["name"], p["class"], p["total"] or None, p["par"],
                       p["ok"] and p["rounds"] == wanted) for k, p in per.items()]


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" ja {names[-1]}"


def _order(r: RecordRound) -> tuple:
    """Aikajärjestys: päivä, sitten kisa (saman päivän kierrokset kisan numeron mukaan)."""
    return (r.played_on, r.competition_id)


def current_record(rounds: list[RecordRound]) -> RecordRound | None:
    """Voimassa oleva ennätys: pienin tulos, tasatuloksista aikaisin tehty."""
    return min(rounds, key=lambda r: (r.total, *_order(r)), default=None)


def history(rounds: list[RecordRound]) -> list[tuple[RecordRound, bool]]:
    """Ennätyksen kehitys aikajärjestyksessä: (kierros, oliko tasoitus). Uusin viimeisenä."""
    out: list[tuple[RecordRound, bool]] = []
    best: int | None = None
    for r in sorted(rounds, key=lambda r: (*_order(r), r.total, r.name)):
        if best is None or r.total < best:
            best = r.total
            out.append((r, False))
        elif r.total == best:
            out.append((r, True))
    return out


def record_news(rounds: list[RecordRound], competition_id: str) -> RecordNews:
    """Teki kisa uuden ennätyksen, tasoittiko se ennätyksen vai jäikö ennätys ennalleen.

    Verrataan kisan parasta kierrosta parhaaseen ennen kisaa pelattuun kierrokseen, joten
    tulos on sama, vaikka raportti tehtäisiin myöhemmin uudelleen.
    """
    mine = [r for r in rounds if r.competition_id == competition_id]
    if not mine:
        return RecordNews(current_record(rounds), [], [])
    key = _order(mine[0])
    before = [r for r in rounds if r.competition_id != competition_id and _order(r) < key]
    upto = before + mine
    prev = current_record(before)
    best = min(r.total for r in mine)
    top = sorted((r for r in mine if r.total == best), key=lambda r: r.name)
    if prev is None or best < prev.total:
        return RecordNews(current_record(upto), top, [])
    if best == prev.total:
        return RecordNews(current_record(upto), [], top)
    return RecordNews(current_record(upto), [], [])


async def archive(db, config, results, kind: Kind, played_on: str, now) -> RecordNews | None:
    """Tallentaa kisan tulokset arkistoon. Palauttaa ennätysuutisen, jos kisa kelpaa ennätykseen.

    `db` on Database (db.py) ja `config` Config (config.py). Kutsutaan tulosajosta (jobs.py)
    ja kertahakuskriptistä (scripts/hae_tulokset.py).
    """
    eligible = record_eligible(kind, results.name, results.course_id, config.record_layouts,
                               config.record_competitions)
    await db.archive_results(results, kind, played_on, eligible, now)
    if not eligible:
        return None
    return record_news(await db.record_rounds(results.course_id), results.competition_id)


async def news_for(db, competition_id: str) -> RecordNews | None:
    """Ennätysuutinen jo arkistoidulle kisalle (kisaraportti), None jos kisa ei kelpaa ennätykseen."""
    info = await db.archived_info(competition_id)
    if not info or not info[1]:
        return None
    return record_news(await db.record_rounds(info[0]), competition_id)
