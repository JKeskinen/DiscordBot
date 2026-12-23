"""Kisauutisen faktat Metrixin tuloksista ja valmiin tekstin tarkistus niitä vastaan.

`build` laskee tuloksista kaiken, mitä uutisessa saa kertoa (sijat, erot, tilanne kierrosten välissä, birdiet,
holarit). Kirjoittaja (services/news_writer.py) saa vain nämä tiedot, ja `check` vertaa valmiin tekstin samoihin
lukuihin ja nimiin. Tarkistus ei ymmärrä lauseiden merkitystä, joten ihminen hyväksyy uutisen aina.
"""
from __future__ import annotations

import html
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from .names import comp_name, player_name
from .services.metrix_results import _dnf, _holes_played, combine_rounds, in_progress, parse_results_json
from .tulos import par_value, score_text
from .weekly_report import clean_class, parse_hosts

TOP = 5                       # näin monta parasta luokasta kirjoittajalle
DOUBLES = ("6",)              # Metrixin kisatyyppi: parikisa
DAYS = ("maanantai", "tiistai", "keskiviikko", "torstai", "perjantai", "lauantai", "sunnuntai")


class NewsFactsError(Exception):
    """Kisasta ei voi tehdä uutista. Teksti näytetään ylläpitäjälle."""


@dataclass
class Player:
    """Pelaaja tai pari: kaikki luvut, jotka tekstissä saa liittää häneen."""

    names: list[str]
    scores: set[tuple[int, int]] = field(default_factory=set)     # (parin suhteen, heitot): kierrokset ja yhteistulos
    birdies: set[int] = field(default_factory=set)
    bogeys: set[int] = field(default_factory=set)
    pars: set[int] = field(default_factory=set)
    margins: set[int] = field(default_factory=set)               # oman luokan erot kärkeen ja seuraavaan (yhteinen)


@dataclass
class Facts:
    data: dict                                                    # kirjoittajalle annettavat tiedot
    title: str
    day: str                                                      # 2026-09-19
    players: list[Player] = field(default_factory=list)
    has_ace: bool = False
    has_record: bool = False


def _holes(raw: dict, tracks: list[dict]) -> Counter:
    """Väylien määrät tuloksen mukaan: -1 = birdie, 0 = par, 1 = bogi."""
    out: Counter = Counter()
    for hole, track in zip(raw.get("PlayerResults") or [], tracks):
        try:
            out[int(hole["Result"]) - int(track["Par"])] += 1
        except (KeyError, TypeError, ValueError):
            continue                          # heittämätön väylä on tyhjä lista
    return out


def _round_stats(count: Counter) -> dict:
    stats = {"eaglet tai paremmat": sum(n for d, n in count.items() if d <= -2), "birdiet": count[-1],
             "parit": count[0], "bogit": count[1], "bogia huonommat": sum(n for d, n in count.items() if d >= 2)}
    stats["väyliä yli parin"] = stats["bogit"] + stats["bogia huonommat"]
    return stats


def _throws(n: int) -> str:
    return "1 heitto" if n == 1 else f"{n} heittoa"


def _standing(rows: list[tuple[str, int, int]], margins: set[int]) -> dict:
    """Luokan tilanne kierroksen jälkeen. rows = (nimi, heitot, parin suhteen)."""
    rows = sorted(rows, key=lambda r: r[1])
    best = rows[0][1]
    margins.update(r[1] - best for r in [r for r in rows if r[1] > best][:TOP])
    out = {"kärjessä": [n for n, total, _ in rows if total == best], "kärjen tulos": score_text(str(best), str(rows[0][2])),
           "muut": [f"{n} {score_text(str(t), str(d))}, kärkeen {_throws(t - best)}" for n, t, d in rows if t > best][:TOP]}
    return out


def build(texts: list[str], name: str, home: str = "", today: date | None = None, record: str = "") -> Facts:
    """Faktat yhden kierroksen tai kaikkien kierrosten vastauksista (Metrixin api.php, JSON).

    `home` = kotiradan nimi ja kunta, kun kisa pelattiin siellä. `record` = kisassa syntynyt rataennätys.
    """
    rounds = [parse_results_json(t) for t in texts]
    if not rounds or None in rounds:
        raise NewsFactsError("Kisalla ei ole vielä tuloksia Metrixissä.")
    if any(in_progress(r, today) for r in rounds):
        raise NewsFactsError("Kisa on vielä kesken Metrixissä.")
    raw = [json.loads(t)["Competition"] for t in texts]
    total = rounds[0] if len(rounds) == 1 else combine_rounds(rounds, name=name)
    key = lambda metrix_id, who: metrix_id or who                 # noqa: E731 - sama avain kuin combine_rounds
    holes: list[dict[str, Counter]] = []
    for comp in raw:
        tracks = [t for t in comp.get("Tracks") or [] if isinstance(t, dict)]
        holes.append({key(str(r.get("UserID") or ""), html.unescape(r.get("Name") or "")): _holes(r, tracks)
                      for r in comp.get("Results") or [] if _holes_played(r) and not _dnf(r)})
    by_round = [{key(r.metrix_id, r.name): r for r in res.rows} for res in rounds]

    day = rounds[0].date
    title = comp_name(name, drop_round=True)
    facts = Facts({}, title, day)
    classed = [r for r in total.rows if r.class_name] or total.rows          # luokaton pelaaja ei ole sijoilla mukana
    ranked = [r for r in classed if r.place is not None and r.total.isdigit()]
    if not ranked:
        raise NewsFactsError("Kisan tuloksissa ei ole sijoituksia.")
    full = {}
    by_key: dict[str, Player] = {}
    classes = []
    aces = []
    for cls in dict.fromkeys(r.class_name for r in ranked):
        rows = sorted((r for r in ranked if r.class_name == cls), key=lambda r: (r.place, int(r.total)))
        shown = []
        margins: set[int] = set()
        for r in rows:
            who = key(r.metrix_id, r.name)
            people = [player_name(n) for n in r.name.split(",") if n.strip()]
            label = " ja ".join(people)
            full[who] = label
            player = by_key[who] = Player(people, {(par_value(r.to_par), int(r.total))}, margins=margins)
            item = {"sija": r.place, "nimi": label, "tulos": score_text(r.total, r.to_par)}
            played = []
            for n, res in enumerate(by_round):
                if who not in res:
                    continue
                stats = _round_stats(holes[n].get(who, Counter()))
                player.scores.add((par_value(res[who].to_par), int(res[who].total)))
                player.birdies.add(stats["birdiet"])
                player.bogeys.add(stats["bogit"])
                player.pars.add(stats["parit"])
                played.append({"kierros": n + 1, "tulos": score_text(res[who].total, res[who].to_par), **stats})
                aces += [{"nimi": label, "väylä": hole, **({"kierros": n + 1} if len(rounds) > 1 else {})}
                         for hole in sorted(set(res[who].aces))]
            if len(played) == 1:
                item |= {k: v for k, v in played[0].items() if k not in ("kierros", "tulos")}
            else:
                item["kierrokset"] = played
                for field_, stat in ((player.birdies, "birdiet"), (player.bogeys, "bogit"), (player.pars, "parit")):
                    field_.add(sum(p[stat] for p in played))
            facts.players.append(player)
            if len(shown) < TOP or r.place <= 3:
                shown.append(item)
        winners = [r for r in rows if r.place == 1]
        best = int(rows[0].total)
        out = {"luokka": clean_class(cls) or "Kaikki", "pelaajia" if total.metrix_type not in DOUBLES else "pareja": len(rows)}
        if len(winners) > 1:
            out["huomaa"] = "Ykkössija on jaettu. Mahdollinen uusinta ei näy tiedoissa."
        elif len(rows) > 1:
            margin = int(rows[1].total) - best
            out["voittoero"] = _throws(margin) if margin else "samat heitot, voittaja ratkesi uusinnassa tai muulla säännöllä"
            margins.add(margin)
        else:
            out["huomaa"] = "Luokan ainoa pelaaja."
        margins.update(int(r.total) - best for r in rows[:TOP])
        margins.update(int(b.total) - int(a.total) for a, b in zip(rows[:TOP], rows[1:TOP]))
        for n in range(1, len(rounds)):
            sums = []                         # mukana myös pelaaja, joka keskeytti myöhemmin
            for who, r in by_round[n - 1].items():
                got = [res.get(who) for res in by_round[:n]]
                if r.class_name != cls or None in got:
                    continue
                if who not in full:
                    people = [player_name(p) for p in r.name.split(",") if p.strip()]
                    full[who] = " ja ".join(people) + " (ei pelannut kisaa loppuun)"
                    by_key[who] = Player(people, margins=margins)
                    facts.players.append(by_key[who])
                sums.append((full[who], sum(int(g.total) for g in got), sum(par_value(g.to_par) for g in got)))
                by_key[who].scores.update((par_value(g.to_par), int(g.total)) for g in got)
            out[f"tilanne {n}. kierroksen jälkeen"] = _standing(sums, margins)
        margins.discard(0)
        out["tulokset"] = shown
        classes.append(out)
    facts.has_ace, facts.has_record = bool(aces), bool(record)
    when = date.fromisoformat(day)
    comment = html.unescape(str(raw[0].get("Comment") or ""))
    hosts = parse_hosts(re.sub(r"<br\s*/?>", "\n", comment), name)
    facts.data = {
        "kisa": title, "päivä": f"{DAYS[when.weekday()]} {when.day}.{when.month}.{when.year}",
        "rata": home or total.course.split("→")[0].strip(), "väyliä kierroksella": total.holes, "kierroksen par": rounds[0].par,
        "kierroksia": len(rounds), "pelimuoto": "parikisa" if total.metrix_type in DOUBLES else "henkilökohtainen",
        "tuloksen saaneita" if total.metrix_type not in DOUBLES else "tuloksen saaneita pareja": len(ranked), "luokat": classes,
        "holarit": aces, "rataennätys": record or "ei uutta ennätystä",
        **({"väyläisäntä": " ja ".join(h.text for h in hosts)} if hosts else {}),
    }
    return facts


# --------------------------------------------------------------------------- #
# Tarkistus
# --------------------------------------------------------------------------- #
# "−3 (58)", "+2 (63)", "E (61)"
_PAIR_RE = re.compile(r"(?<![\w(])([−–-]\s?\d+|\+\s?\d+|E|\d+) \((\d+)\)")
_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})?(?!\d)")
_SENTENCE_RE = re.compile(r"(?:(?<=[^\d][.?!:])|(?<=\d{4}\.)|(?<=[^\d.]\d\.)|(?<=[^\d.]\d\d\.)) +|\n+")      # "8.9. viikkarit" ei katkaise
_WORD_RE = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_NUMBER = (r"(\d+|yksi|yhden|yhdellä|yhtä|kaksi|kahden|kahdella|kahta|kolm(?:e|en|ella|ea)|nelj(?:ä|än|ällä|ää)"
           r"|viisi|viiden|viidellä|viittä|kuusi|kuuden|kuudella|kuutta|seitsem(?:än|ällä|ää)|kahdeks(?:an|alla|aa)"
           r"|yhdeks(?:än|ällä|ää)|kymmen(?:en|ellä|tä)|\w+toista)")
_STEMS = {"yks": 1, "yhde": 1, "yht": 1, "kahdeks": 8, "yhdeks": 9, "kaks": 2, "kahd": 2, "kaht": 2, "kolm": 3, "nelj": 4,
          "viis": 5, "viid": 5, "viit": 5, "kuus": 6, "kuud": 6, "kuut": 6, "seits": 7, "kymm": 10}
_UNITS = (("heitto", re.compile(_NUMBER + r" (heit(?:to\w*|o[nl]\w*|oi\w*))\b", re.I)), ("birdie", re.compile(_NUMBER + r" (birdie\w*)", re.I)),
          ("bogi", re.compile(_NUMBER + r" (bogi\w*)", re.I)))
_COUNT_RE = re.compile(_NUMBER + r" (pelaaja\w*|paria?|pari[ln]\w*)\b", re.I)
_PRAISE_RE = re.compile(r"\b(?:upe|huike|mahtav|loistav|hien[oa]|uskomatt|huim|kiito[ks])\w*", re.I)
_CLAIM_RE = re.compile(r"kaikkien aikojen|histori\w+|ensimmäi\w+ kert\w+|ensi kert\w+", re.I)
# Isolla kirjoitetut sanat, jotka eivät tule kisan tiedoista
_KNOWN = "Lakeus Disc Golf ry DG Ahonkylä Ilmajoki Metrix Metrixrating Rating PDGA SFL Best Shot Gold White Red Avoin Naiset E".split()


def _number(word: str) -> int:
    if word.isdigit():
        return int(word)
    teen = 10 if word.lower().endswith("toista") else 0               # kaksitoista, kahdellatoista
    return teen + next((n for stem, n in sorted(_STEMS.items(), key=lambda s: -len(s[0])) if word.lower().startswith(stem)), 0)


def _is_form(name: str, word: str) -> bool:
    """Onko `word` nimen `name` taivutusmuoto: Kotomäki -> Kotomäen, Virtanen -> Virtasen, Aho -> Ahon."""
    name, word = name.lower(), word.lower()
    if word.startswith(name):
        return len(word) <= len(name) + 6 or word[len(name)] in "-:'’"
    if name.endswith("ki") and word.startswith(name[:-2] + "e"):
        return True
    if name.endswith("kangas") and word.startswith(name[:-3] + "kaa"):      # Hautakankaan
        return True
    keep = len(name) - (3 if name.endswith("nen") else 2 if len(name) > 4 else 1)
    return word[:keep] == name[:keep] and keep >= 2 and len(word) <= len(name) + 6


def _mentioned(text: str, players: list[Player]) -> list[Player]:
    """Pelaajat, joiden sukunimi on tekstissä. Jos sukunimi on monella, etunimi ratkaisee."""
    # "Ahonkylän" ei ole pelaaja Aho
    words = [w for w in _WORD_RE.findall(text) if not any(len(k) > 4 and _is_form(k, w) for k in _KNOWN)]
    found = []
    for p in players:
        for name in p.names:
            first, last = name.split()[0], name.split()[-1]
            if any(_is_form(last, w) and w[0].isupper() for w in words):
                found.append((p, any(_is_form(first, w) for w in words)))
                break
    named = [p for p, first in found if first]
    # Pelkkä sukunimi (toinen maininta) kelpaa, ellei sama sukunimi ole jo koko nimellä mukana
    lasts = {n.split()[-1].lower() for p in named for n in p.names}
    return named + [p for p, first in found if not first and not lasts & {n.split()[-1].lower() for n in p.names}]


def check(title: str, text: str, facts: Facts) -> list[str]:
    """Tekstin kohdat, joita ei löydy kisan tiedoista tai jotka rikkovat tyyliohjetta. Tyhjä = kunnossa."""
    out: list[str] = []
    text = "\n\n".join(p for p in text.split("\n\n") if not p.startswith("Lähde:"))
    plain = _LINK_RE.sub(r"\1", f"{title}.\n\n{text}")
    everyone = facts.players
    counts = {facts.data.get("tuloksen saaneita"), facts.data.get("tuloksen saaneita pareja")}
    counts |= {c.get(k) for c in facts.data["luokat"] for k in ("pelaajia", "pareja")}
    for part in plain.split("\n\n"):
        nearby = _mentioned(part, everyone)
        for sentence in _SENTENCE_RE.split(part):
            here = _mentioned(sentence, everyone)
            who = here + [p for p in nearby if p not in here] or everyone      # "Avauskierros −7 (47)": nimi edellä
            for m in _PAIR_RE.finditer(sentence):
                pair = (par_value(m.group(1).replace(" ", "").replace("–", "-")), int(m.group(2)))
                if not any(pair in p.scores for p in who):
                    out.append(f"Tulos {m.group(0)} ei ole kappaleessa mainitun pelaajan tulos.")
            for unit, regex in _UNITS:
                for m in regex.finditer(sentence):
                    n = _number(m.group(1))
                    if unit == "heitto" and (re.match(r" (?:alle|yli) parin", sentence[m.end():])
                                             or re.search(r"\b(?:alit|ylit)\w+ parin $", sentence[:m.start()], re.I)):
                        if not any(n == abs(diff) for p in who for diff, _ in p.scores):
                            out.append(f"Kohta \"{m.group(0)}\" alle tai yli parin ei täsmää tuloksiin.")
                        continue
                    allowed = {v for p in who for v in {"heitto": p.margins, "birdie": p.birdies, "bogi": p.bogeys}[unit]}
                    if unit == "heitto":
                        allowed |= {total for p in who for _, total in p.scores} | ({1} if facts.has_ace else set())
                    if n not in allowed:
                        out.append(f"Kohta \"{m.group(0)}\" ei täsmää tuloksiin.")
            for m in _COUNT_RE.finditer(sentence):              # "13 paria" on myös väylien määrä
                n = _number(m.group(1))
                pars = {v for p in who for v in p.pars} if m.group(2).lower() == "paria" else set()
                if n >= 10 and n not in counts | pars:          # pienet luvut voivat olla jaettuja sijoja
                    out.append(f"Määrä \"{m.group(0)}\" ei täsmää tuloksiin.")
    out += _check_numbers(_PAIR_RE.sub(" ", plain), facts)
    out += _check_names(plain, facts)
    if not facts.has_ace and re.search(r"holari|hole in one|ykkös(?:en|ellä) väylä", plain, re.I):
        out.append("Tekstissä on holari, mutta tuloksissa ei ole.")
    if not facts.has_record and re.search(r"ennäty", plain, re.I):
        out.append("Tekstissä on ennätys, mutta kisassa ei syntynyt rataennätystä.")
    out += [f"Väitettä \"{m.group(0)}\" ei voi tarkistaa tuloksista." for m in _CLAIM_RE.finditer(plain)]
    out += [f"Sana \"{m.group(0)}\" ei sovi tyyliohjeeseen." for m in _PRAISE_RE.finditer(plain)]
    if "!" in plain:
        out.append("Tekstissä on huutomerkki.")
    return list(dict.fromkeys(out))


def _check_numbers(text: str, facts: Facts) -> list[str]:
    out = []
    day = date.fromisoformat(facts.day)
    for m in _DATE_RE.finditer(text):
        if (int(m.group(1)), int(m.group(2))) != (day.day, day.month) or (m.group(3) and int(m.group(3)) != day.year):
            out.append(f"Päivä {m.group(0)} ei ole kisapäivä.")
    for m in re.finditer(r"\b(?:" + "|".join(d[:-1] if d.endswith("i") else d for d in DAYS) + r")\w*", text, re.I):
        if not m.group(0).lower().startswith(DAYS[day.weekday()].rstrip("i")):
            out.append(f"Viikonpäivä \"{m.group(0)}\" on väärä.")
    rounds, holes, par = facts.data["kierroksia"], facts.data["väyliä kierroksella"], facts.data["kierroksen par"] or 0
    known = {int(n) for n in re.findall(r"\d+", json.dumps(facts.data, ensure_ascii=False))}
    known |= {rounds * holes, rounds * par, day.year}
    known |= {n for p in facts.players for n in (*p.margins, *p.birdies, *p.bogeys, *p.pars, *(total for _, total in p.scores))}
    out += [f"Lukua {n} ei ole kisan tiedoissa." for n in re.findall(r"\d+", _DATE_RE.sub(" ", text)) if int(n) not in known]
    return out


def _check_names(text: str, facts: Facts) -> list[str]:
    out = []
    people = [n for p in facts.players for n in p.names]
    firsts, lasts = {f for n in people for f in n.split()[:-1]}, {n.split()[-1] for n in people}
    known = {w for n in people for w in _WORD_RE.findall(n)} | set(_KNOWN)
    for source in (facts.data["kisa"], facts.data["rata"], facts.data.get("väyläisäntä", ""),
                   *(c["luokka"] for c in facts.data["luokat"])):
        known.update(_WORD_RE.findall(source))
    for sentence in _SENTENCE_RE.split(text):
        words = [(m.group(0), m.start()) for m in _WORD_RE.finditer(sentence)]
        for i, (word, at) in enumerate(words):
            if not word[0].isupper():
                continue
            follows = i + 1 < len(words) and words[i + 1][0][0].isupper() and sentence[at + len(word):words[i + 1][1]] == " "
            if follows:
                last = words[i + 1][0]
                if any(_is_form(f, word) for f in firsts) and any(_is_form(n, last) for n in lasts):
                    if not any(any(_is_form(f, word) for f in n.split()[:-1]) and _is_form(n.split()[-1], last)
                               for n in people):
                        out.append(f"Pelaajaa {word} {last} ei ole tuloksissa.")
                    continue
            if i and not any(_is_form(k, word) for k in known):
                out.append(f"Nimeä {word} ei ole kisan tiedoissa.")
    return out
