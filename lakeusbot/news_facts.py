"""Kisauutisen faktat Metrixin tuloksista ja valmiin tekstin tarkistus niitä vastaan.

`build` laskee tuloksista kaiken, mitä uutisessa saa kertoa (sijat, erot, tilanne kierrosten välissä, birdiet,
holarit). Kirjoittaja (services/news_writer.py) saa vain nämä tiedot. Valmiista tekstistä erillinen lukija, joka ei näe
tuloksia, poimii väitteet: kenestä, miltä kierrokselta ja mikä luku. `check` vertaa ne juuri sen pelaajan tuloksiin.
"""
from __future__ import annotations

import html
import json
import re
from collections import Counter
from dataclasses import dataclass, field, replace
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
    """Pelaaja tai pari ja kaikki hänestä tarkistettavat luvut."""

    names: list[str]
    cls: str = ""
    # Tilanne kierroksen n jälkeen: (sija, heitot, parin suhteen). 0 = lopputulos, puuttuu keskeyttäneeltä.
    stages: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    rounds: dict[int, tuple[int, int, dict]] = field(default_factory=dict)      # n: (heitot, parin suhteen, väylätilasto)
    aces: set[tuple[int, int]] = field(default_factory=set)                     # (kierros, väylä)

    @property
    def label(self) -> str:
        return " ja ".join(self.names)


@dataclass
class Facts:
    data: dict                                                    # kirjoittajalle annettavat tiedot
    title: str
    day: str                                                      # 2026-09-19
    players: list[Player] = field(default_factory=list)
    has_ace: bool = False
    has_record: bool = False
    hosts: list[str] = field(default_factory=list)                # väyläisäntien nimet
    host: str = ""                                                # sivun kenttään isanta, väylä mukana jos se tiedetään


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


def _standing(rows: list[tuple[str, int, int]]) -> dict:
    """Luokan tilanne kierroksen jälkeen. rows = (nimi, heitot, parin suhteen)."""
    rows = sorted(rows, key=lambda r: r[1])
    best = rows[0][1]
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
        for r in rows:
            who = key(r.metrix_id, r.name)
            people = [player_name(n) for n in r.name.split(",") if n.strip()]
            label = " ja ".join(people)
            full[who] = label
            player = by_key[who] = Player(people, cls, {0: (r.place, int(r.total), par_value(r.to_par))})
            item = {"sija": r.place, "nimi": label, "tulos": score_text(r.total, r.to_par)}
            played = []
            for n, res in enumerate(by_round):
                if who not in res:
                    continue
                stats = _round_stats(holes[n].get(who, Counter()))
                player.rounds[n + 1] = (int(res[who].total), par_value(res[who].to_par), stats)
                player.aces |= {(n + 1, hole) for hole in res[who].aces}
                played.append({"kierros": n + 1, "tulos": score_text(res[who].total, res[who].to_par), **stats})
                aces += [{"nimi": label, "väylä": hole, **({"kierros": n + 1} if len(rounds) > 1 else {})}
                         for hole in sorted(set(res[who].aces))]
            if len(played) == 1:
                item |= {k: v for k, v in played[0].items() if k not in ("kierros", "tulos")}
            else:
                item["kierrokset"] = played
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
        else:
            out["huomaa"] = "Luokan ainoa pelaaja."
        for n in range(1, len(rounds)):
            sums = []                         # mukana myös pelaaja, joka keskeytti myöhemmin
            for who, r in by_round[n - 1].items():
                got = [res.get(who) for res in by_round[:n]]
                if r.class_name != cls or None in got:
                    continue
                if who not in full:
                    people = [player_name(p) for p in r.name.split(",") if p.strip()]
                    full[who] = " ja ".join(people) + " (ei pelannut kisaa loppuun)"
                    by_key[who] = Player(people, cls)
                    facts.players.append(by_key[who])
                if 0 not in by_key[who].stages:
                    for i, g in enumerate(got, 1):
                        if i not in by_key[who].rounds:
                            stats = _round_stats(holes[i - 1].get(who, Counter()))
                            by_key[who].rounds[i] = (int(g.total), par_value(g.to_par), stats)
                            by_key[who].aces |= {(i, hole) for hole in g.aces}
                            aces += [{"nimi": full[who], "väylä": hole, "kierros": i} for hole in sorted(set(g.aces))]
                sums.append((who, sum(int(g.total) for g in got), sum(par_value(g.to_par) for g in got)))
            for who, total_, diff in sums:
                by_key[who].stages[n] = (1 + sum(s[1] < total_ for s in sums), total_, diff)
            out[f"tilanne {n}. kierroksen jälkeen"] = _standing([(full[who], *rest) for who, *rest in sums])
        out["tulokset"] = shown
        classes.append(out)
    facts.players.sort(key=lambda p: p.label)         # tunnus P1 ei kerro sijoitusta
    facts.has_ace, facts.has_record = bool(aces), bool(record)
    when = date.fromisoformat(day)
    comment = html.unescape(str(raw[0].get("Comment") or ""))
    hosts = parse_hosts(re.sub(r"<br\s*/?>", "\n", comment), name)
    facts.hosts, facts.host = [h.name for h in hosts], ", ".join(h.text for h in hosts)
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
_BARE_RE = re.compile(r"(?<![\w(.])(?<!\+ )(?<!väylä )(?<!väylällä )(?<!alle )(?<!rating )[−+]?\d{1,3}(?![\w+)]|\.\d|\.? \(|\. )(?! (?:väyl|heit|birdie|bogi|eagle|par|pelaaj|kierro))", re.I)
_PAIR_RE = re.compile(r"(?<![\w(])([−–-]\s?\d+|\+\s?\d+|E|\d+) \((\d+)\)")
_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})?(?!\d)")
_SENTENCE_RE = re.compile(r"(?:(?<=[^\d][.?!:])|(?<=\d{4}\.)|(?<=[^\d.]\d\.)|(?<=[^\d.]\d\d\.)) +|\n+")      # "8.9. viikkarit" ei katkaise
_WORD_RE = re.compile(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_NUMBER = (r"(\d+|yksi|yhden|yhdellä|yhtä|kaksi|kahden|kahdella|kahta|kolm(?:e|en|ella|ea)|nelj(?:ä|än|ällä|ää)"
           r"|viisi|viiden|viidellä|viittä|kuusi|kuuden|kuudella|kuutta|seitsem(?:än|ällä|ää)|kahdeks(?:an|alla|aa)"
           r"|yhdeks(?:än|ällä|ää)|kymmen(?:en|ellä|tä)|\w+toista)")
_HOLES_RE = re.compile(_NUMBER + r" väyl\w+", re.I)
_WORD_NUMBER_RE = re.compile(r"\b" + _NUMBER.replace(r"\d+|", "").replace("|yhtä|", "|") + r"\b(?! (?:kierro|luok|kisa|osakilp|muu|kerta|kesken|väyl|heit|birdie|bogi|eagle"
                             r"|paria|pareja|pelaaj|kilpailijaa))", re.I)
_STEMS = {"yks": 1, "yhde": 1, "yht": 1, "kahdeks": 8, "yhdeks": 9, "kaks": 2, "kahd": 2, "kaht": 2, "kolm": 3, "nelj": 4,
          "viis": 5, "viid": 5, "viit": 5, "kuus": 6, "kuud": 6, "kuut": 6, "seits": 7, "kymm": 10}
# Kohdat, joista lukijan pitää poimia väite: (säännöllinen lauseke, kelpaavat asiat). Ryhmä 1 = luku, jos se on tekstissä.
_OPTIONAL = "(?:" + _NUMBER + " )?"
_POINTS = (
    (re.compile(_OPTIONAL + r"\bheit(?:t?o|toa|toon|tojen|ton|olla|on|oilla)\b", re.I), ("ero", "tulos", "yhteistulos", "holari")),
    (re.compile(_OPTIONAL + r"\bbirdie\w*", re.I), ("birdiet",)),
    (re.compile(_OPTIONAL + r"\bbog[ie]\w*", re.I), ("bogit", "huonommat")),
    (re.compile(_OPTIONAL + r"\beagle\w*", re.I), ("eaglet",)),
    (re.compile(_OPTIONAL + r"\bpar(?:ia|eja)\b", re.I), ("parit", "osallistujat", "jakajat")),
    (re.compile(_OPTIONAL + r"\b(?:pelaajaa|pelaajan|kilpailijaa)\b", re.I), ("osallistujat", "jakajat")),
    (re.compile(r"\b(?:yli|alle) parin\b", re.I), ("yli_parin", "tulos", "yhteistulos", "birdiet", "bogit")),
    (re.compile(r"\bainoa pelaaja|\bainoa pari\b", re.I), ("osallistujat", "jakajat")),
    (re.compile(r"\b(?:holari\w*|hole in one)", re.I), ("holari",)),
    (re.compile(r"\b\w*ennäty\w*", re.I), ("ennatys",)),
    (re.compile(r"\b(?:voit(?:ti|to(?!tulo)|on|olla|taja|ta[jn]|okse|iv)\w*|johti|johtivat|johto\w*|johdossa|johtanut|kär(?:ki|ke|je)\w*|ykkö\w+|kakko\w+"
                r"|kolmo\w+|(?:ensimmäi|toi[ns]e|kolma|neljän|viide[ns]|kuude[ns]|seitsemä[ns]|kahdeksa[ns]|yhdeksä[ns]|kymmene[ns])\w*"
                r"(?= sij| (?:oli|jäi|tuli)\b)|toise(?:ksi|na)|toinen|kolman(?:neksi|tena)|kolmas|neljäs|viides|kuudes|seitsemäs|kahdeksas|yhdeksäs|kymmenes"
                r"|(?:neljän|viiden|kuuden|seitsemän|kahdeksan|yhdeksän|kymmenen)(?:neksi|tenä|tena)"
                r"|sijoittu\w+|sijalla|vei|veivät|jakoi\w*|jakaa|jakoon|jaettu\w*|tasoissa|tasan)\b", re.I), ("sija", "jakajat", "ero")),
)
_ORDINAL_RE = re.compile(r"ensimm|toi[ns]|kolma|nelj|viide|kuud|seits|kahdeks|yhdeks|kymm", re.I)
# Virkkeen alussa isolla: "Luokan" ei ole pelaaja Luoma
_COMMON_RE = re.compile(r"(?:viikk|viimei|luok|kärki|kärje|viisi|viide|takana|johto|johdo|jaet|jako|väyl|kierr|tulo[sk]|voitt|toinen|toise|kolma"
                        r"|kolme|nelj|kaksi|kahde|kisa|kisoi|parik|pariki|molem|sama|myös|avaus)", re.I)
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
    if len(name) < 3:                    # "E" ja "ry" luokissa ja nimissä
        return word == name
    if word.startswith(name):
        return len(word) <= len(name) + 6 or word[len(name)] in "-:'’"
    if name.endswith("ki") and word.startswith(name[:-2] + "e"):
        return True
    if name.endswith("kangas") and word.startswith(name[:-3] + "kaa"):      # Hautakankaan
        return True
    keep = len(name) - (3 if name.endswith("nen") else 2 if len(name) > 4 else 1)
    return word[:keep] == name[:keep] and keep >= 2 and len(word) <= len(name) + 6


def _mentioned(text: str, player: Player, known: set[str]) -> bool:
    """Onko pelaaja tekstissä koko nimellä tai sukunimellä, joka ei ole kenenkään jo tarkistetun (known) nimi."""
    words = _WORD_RE.findall(text)
    for name in player.names:
        first, last = name.split()[0], name.split()[-1]
        for before, word in zip(["", *words], words):
            # "Ahonkylän" ei ole pelaaja Aho
            if word[0].isupper() and _is_form(last, word) and not _COMMON_RE.match(word) and not any(len(k) > 4 and _is_form(k, word) for k in _KNOWN):
                if before and _is_form(first, before) or not any(_is_form(k, word) for k in known):
                    return True
    return False


# --------------------------------------------------------------------------- #
# Väitteet: tekstistä luetut luvut ja sijat (services/news_writer.py: read) verrataan juuri sen pelaajan tietoihin
# --------------------------------------------------------------------------- #
STATS = {"birdiet": "birdiet", "bogit": "bogit", "parit": "parit", "eaglet": "eaglet tai paremmat", "yli_parin": "väyliä yli parin",
         "huonommat": "bogia huonommat"}
KINDS = ("tulos", "yhteistulos", "sija", "ero", *STATS, "holari", "ennatys", "osallistujat", "jakajat", "muu")


@dataclass
class Claim:
    quote: str
    target: str                   # P1 = pelaaja tai pari, L1 = luokka, K = koko kisa
    kind: str                     # KINDS
    round: int = 0                # 0 = koko kisa
    value: int = 0
    extra: int = 0                # tulos ja yhteistulos: parin suhteen, sija: 1 = jaettu, jakajat: sija
    other: str = ""               # ero: keneen verrataan, sija: luokka, jonka teksti mainitsee


def roster(facts: Facts) -> str:
    """Pelaajat ja luokat tunnuksineen lukijalle. Aakkosissa ja ilman tuloksia, jotta lukija ei voi arvata niitä."""
    classes = _classes(facts)
    names = {c: clean_class(c) or "Kaikki" for c in classes}
    return "\n".join([f"L{i} = luokka {names[c]}" for i, c in enumerate(classes, 1)]
                     + [f"P{i} = {p.label}, {names[p.cls]}" for i, p in enumerate(facts.players, 1)])


def _classes(facts: Facts) -> list[str]:
    return list(dict.fromkeys(p.cls for p in facts.players))


def _when(claim: Claim) -> str:
    return f" ({claim.round}. kierros)" if claim.round else ""


def verify(claim: Claim, facts: Facts) -> str:
    """Tyhjä, jos väite pitää paikkansa. Muuten huomautus, jossa on oikea tieto."""
    rounds, quote = facts.data["kierroksia"], claim.quote.strip().strip('"”')
    n = 0 if rounds == 1 else claim.round
    wrong = lambda who, what: f"\"{quote}\": {who}, {what}."                       # noqa: E731
    unknown = f"Kohtaa \"{quote}\" ei voi tarkistaa tuloksista."
    if claim.kind == "muu" or not 0 <= n <= rounds:
        return unknown
    number = int(claim.target[1:]) if re.fullmatch(r"[PL]\d+", claim.target) else 0
    if claim.kind in ("osallistujat", "jakajat"):
        classes = _classes(facts)
        if claim.target.startswith("P") and 1 <= number <= len(facts.players):       # "ainoa pelaaja Rami Riutta": hänen luokkansa
            claim = replace(claim, target=f"L{classes.index(facts.players[number - 1].cls) + 1}")
            number = int(claim.target[1:])
        if claim.target != "K" and not (claim.target.startswith("L") and 1 <= number <= len(classes)):
            return unknown
        group = [p for p in facts.players if claim.target == "K" or p.cls == classes[number - 1]]
        if claim.kind == "osallistujat":
            right, what = sum(0 in p.stages for p in group), "tuloksen saaneita"
        else:
            n = 0 if n == rounds else n
            right, what = sum(n in p.stages and p.stages[n][0] == claim.extra for p in group), f"sijalla {claim.extra}"
        return "" if right == claim.value else wrong("oikea määrä", f"{what}{_when(claim)} on {right}")
    if claim.kind in ("tulos", "yhteistulos") and claim.target.startswith("L") and 1 <= number <= len(_classes(facts)):
        # "Neljä paria päätyi tulokseen −10 (51)": luokan voittotulos
        group = [p for p in facts.players if p.cls == _classes(facts)[number - 1]]
        if n and claim.kind == "tulos":
            best = min((p.rounds[n][:2] for p in group if n in p.rounds), default=None)
        else:
            stage = 0 if n == rounds else n
            best = min((p.stages[stage][1:] for p in group if stage in p.stages), default=None)
        return "" if best == (claim.value, claim.extra) else unknown
    if not claim.target.startswith("P") or not 1 <= number <= len(facts.players):
        return unknown
    p = facts.players[number - 1]
    if claim.kind in ("tulos", "yhteistulos"):
        score = p.stages.get(0 if n == rounds else n, ())[1:] if not n or claim.kind == "yhteistulos" else p.rounds.get(n, ())[:2]
        right = score_text(str(score[0]), str(score[1])) if score else "ei tulosta"
        return "" if score == (claim.value, claim.extra) else wrong(p.label, f"oikea tulos{_when(claim)} on {right}")
    if claim.kind == "holari":
        ok = any(claim.value in (0, hole) and n in (0, rnd) for rnd, hole in p.aces)
        return "" if ok else wrong(p.label, f"holarit väylillä {', '.join(str(h) for _, h in sorted(p.aces)) or 'ei yhtään'}")
    if claim.kind == "ennatys":
        record = str(facts.data["rataennätys"])
        ok = any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", record) for name in p.names) and record.startswith("tasoitettu" if claim.value == 2 else "uusi")
        return "" if ok else wrong(p.label, f"rataennätys: {facts.data['rataennätys']}")
    if claim.kind in STATS:
        if n and n not in p.rounds or not n and 0 not in p.stages:
            return unknown
        right = sum(stats[STATS[claim.kind]] for k, (_, _, stats) in p.rounds.items() if n in (0, k))
        return "" if right == claim.value else wrong(p.label, f"oikea määrä{_when(claim)} on {right}")
    n = 0 if n == rounds else n                       # viimeisen kierroksen jälkeen = lopputulos
    if n not in p.stages:
        return unknown
    place, total, _ = p.stages[n]
    others = [o for o in facts.players if o is not p and o.cls == p.cls and n in o.stages]
    if claim.kind == "sija":
        if re.fullmatch(r"L\d+", claim.other) and claim.other != f"L{_classes(facts).index(p.cls) + 1}":
            return wrong(p.label, f"oikea luokka on {clean_class(p.cls)}")
        shared = any(o.stages[n][0] == place for o in others)
        if claim.value == 0:                          # "ei johtanut"
            return "" if place > 1 else wrong(p.label, f"oikea sija{_when(claim)} on 1")
        ok = place == claim.value and shared == bool(claim.extra)
        return "" if ok else wrong(p.label, f"oikea sija{_when(claim)} on {place}{', jaettu' if shared else ', ei jaettu'}")
    if claim.kind == "ero":
        if claim.other:
            other = int(claim.other[1:]) if re.fullmatch(r"P\d+", claim.other) else 0
            if not 1 <= other <= len(facts.players) or n not in facts.players[other - 1].stages:
                return unknown
            rival = facts.players[other - 1]
        elif not others:
            return unknown
        else:                                         # johtajalla ero seuraavaan, muilla kärkeen
            rival = min(others, key=lambda o: (o.stages[n][1], o.stages[n][0]))
        right = abs(rival.stages[n][1] - total)
        return "" if right == claim.value else wrong(p.label, f"oikea ero{_when(claim)} on {right} (vertailussa {rival.label})")
    return unknown


def _plain(title: str, text: str) -> str:
    text = "\n\n".join(p for p in text.split("\n\n") if not p.startswith("Lähde:"))
    return _LINK_RE.sub(r"\1", f"{title}.\n\n{text}")


WEEKLY_RE = re.compile(r"viikkar|viikkokis|parikis", re.I)


def check(title: str, text: str, facts: Facts, claims: list[Claim]) -> list[str]:
    """Tekstin kohdat, joita ei löydy kisan tiedoista tai jotka rikkovat tyyliohjetta. Tyhjä = kunnossa."""
    if not claims:
        return ["Tekstistä ei löytynyt tarkistettavia tietoja."]
    plain = _plain(title, text)
    out = [v for v in (verify(c, facts) for c in claims) if v]
    out += uncovered(title, text, facts, claims) + _check_shared(facts, claims)
    out += _check_numbers(_PAIR_RE.sub(" ", plain), facts, claims)
    out += _check_names(plain, facts)
    if not facts.has_ace and re.search(r"holari|hole in one|ykkös(?:en|ellä) väylä", plain, re.I):
        out.append("Tekstissä on holari, mutta tuloksissa ei ole.")
    if not facts.has_record and re.search(r"ennäty", plain, re.I):
        out.append("Tekstissä on ennätys, mutta kisassa ei syntynyt rataennätystä.")
    out += [f"Väitettä \"{m.group(0)}\" ei voi tarkistaa tuloksista." for m in _CLAIM_RE.finditer(plain)]
    out += [f"Sana \"{m.group(0)}\" ei sovi tyyliohjeeseen." for m in _PRAISE_RE.finditer(plain)
            if not (m.group(0)[0].isupper() and any(_is_form(n.split()[-1], m.group(0)) for p in facts.players for n in p.names))]
    # Sivu näyttää viikkarijutun Viikkokisat-osiossa näiden sanojen perusteella (lakeusdiscgolf-site, news.js)
    if WEEKLY_RE.search(facts.title) and not WEEKLY_RE.search(_plain(title, text.strip().split("\n\n")[0])):
        out.append(f"Otsikossa tai ensimmäisessä kappaleessa ei kerrota, että kisa on {facts.title}.")
    start = " ".join("\n\n".join(text.strip().split("\n\n")[:2]).split()).casefold()
    out += [f"Väyläisäntä {name} pitää mainita ensimmäisessä tai toisessa kappaleessa nimi perusmuodossa."
            for name in facts.hosts if name.casefold() not in start]
    if not facts.hosts and re.search(r"\bisänt|väyläisän|isännöi", plain, re.I):
        out.append("Tekstissä on väyläisäntä, mutta kisan tiedoissa ei ole.")
    if "!" in plain:
        out.append("Tekstissä on huutomerkki.")
    return list(dict.fromkeys(out))


def _spans(text: str, claims: list[Claim]) -> list[tuple[Claim, int, int]]:
    """Väitteiden lainausten paikat tekstissä. Lainaus, jota tekstissä ei ole, ei kata mitään."""
    out = []
    for c in claims:
        words = [re.escape(w) for w in c.quote.strip(' ."”…').split()]
        out += [(c, m.start(), m.end()) for m in re.finditer(r"\s+".join(words), text)] if words else []
    return out


def uncovered(title: str, text: str, facts: Facts, claims: list[Claim]) -> list[str]:
    """Luvut, sijat ja pelaajat, joista lukija ei poiminut väitettä: mitään ei jää hiljaa tarkistamatta."""
    text = _plain(title, text)
    spans, out = _spans(text, claims), []

    def values(c: Claim) -> set[int]:
        return {c.value, abs(c.extra)} if c.kind in ("tulos", "yhteistulos") else {1} if c.kind == "holari" else {c.value}

    def read(start: int, end: int, fits) -> bool:
        return any(a <= start and end <= b and fits(c) for c, a, b in spans)

    def repeated(start: int, end: int, kind: str) -> bool:
        """Sama holari tai ennätys mainitaan uudelleen saman pelaajan virkkeessä."""
        left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start)) + 1
        right = min((i for i in (text.find(". ", end), text.find("\n", end)) if i >= 0), default=len(text))
        return any(c.kind == kind and re.fullmatch(r"P\d+", c.target) and 1 <= int(c.target[1:]) <= len(facts.players)
                   and _mentioned(text[left:right], facts.players[int(c.target[1:]) - 1], set()) for c in claims)

    for m in _PAIR_RE.finditer(text):
        pair = (int(m.group(2)), par_value(m.group(1).replace(" ", "").replace("–", "-")))
        if not read(m.start(), m.end(), lambda c: c.kind in ("tulos", "yhteistulos") and (c.value, c.extra) == pair):
            out.append(m.group(0))
    for regex, kinds in _POINTS:
        for m in regex.finditer(text):
            if _ORDINAL_RE.match(m.group(0)) and re.match(r" (?:kierro|osakilp|kisa|kerta|viikk)", text[m.end():]):        # "neljäs osakilpailu"
                continue
            n = _number(m.group(1)) if m.lastindex else None
            if not read(m.start(), m.end(), lambda c: c.kind in kinds and (n is None or n in values(c))):
                if kinds[0] not in ("holari", "ennatys") or not repeated(m.start(), m.end(), kinds[0]):
                    out.append(m.group(0))
    holes = facts.data["väyliä kierroksella"]
    for m in _HOLES_RE.finditer(text):
        n = _number(m.group(1))
        if n not in (holes, holes * facts.data["kierroksia"]) and not read(m.start(), m.end(), lambda c: n in values(c)):
            out.append(m.group(0))
    for m in _BARE_RE.finditer(text):                    # "−6" tai "Fränti 11" ilman yksikköä
        n = abs(int(re.sub(r"\D", "", m.group(0))))
        if not read(m.start(), m.end(), lambda c: n in {c.value, abs(c.extra)}):
            out.append(m.group(0))
    for m in _WORD_NUMBER_RE.finditer(text):             # "joista kuusi pelasi Ama-luokassa"
        if not read(m.start(), m.end(), lambda c: _number(m.group(1)) in values(c)):
            out.append(m.group(0))
    for c, start, end in spans:                          # jokaisesta samassa lainauksessa mainitusta pelaajasta oma väite
        told = {t for o, a, b in spans if a < end and start < b for t in (o.target, o.other)}
        if c.kind in ("sija", "tulos", "yhteistulos"):
            names = {w for i, p in enumerate(facts.players, 1) if f"P{i}" in told for name in p.names for w in name.split()}
            scope = text[start:end]
            if c.target.startswith("L"):                 # luokan tulos ei saa olla nimetyn pelaajan tulos
                scope = text[text.rfind("\n", 0, start) + 1:end].rsplit(". ", 1)[-1]
            out += [p.label for i, p in enumerate(facts.players, 1) if f"P{i}" not in told and _mentioned(scope, p, names)]
        if re.search(r"molem|kumpikin|kummatkin", text[start:end], re.I) and c.kind in ("sija", "tulos") \
                and len({(o.target, o.round) for o, a, b in spans if o.kind == c.kind and (a, b) == (start, end)}) < 2:
            out.append(text[start:end])
    with_claim = {t for c in claims for t in (c.target, c.other)}
    done = [p for i, p in enumerate(facts.players, 1) if f"P{i}" in with_claim]
    known = {w for p in done for name in p.names for w in name.split()}
    out += [p.label for p in facts.players if p not in done and _mentioned(text, p, known)]
    return [f"Kohta \"{o}\" jäi tarkistamatta." for o in dict.fromkeys(out)]


def _check_shared(facts: Facts, claims: list[Claim]) -> list[str]:
    """Jaetulla sijalla mainitaan kaikki tai kerrotaan määrä."""
    out, rounds = [], facts.data["kierroksia"]
    stage = lambda c: 0 if rounds == 1 or c.round == rounds else c.round          # noqa: E731
    classes = _classes(facts)
    told = {(c.target, stage(c), c.extra) for c in claims if c.kind == "jakajat"}
    for c in claims:
        if c.kind != "sija" or not c.extra or verify(c, facts):
            continue
        n, cls = stage(c), facts.players[int(c.target[1:]) - 1].cls
        if (f"L{classes.index(cls) + 1}", n, c.value) in told or len(classes) == 1 and ("K", n, c.value) in told:
            continue
        named = {x.target for x in claims if x.kind == "sija" and (stage(x), x.value) == (n, c.value)}
        out += [f"Jaetulta {c.value}. sijalta puuttuu {p.label}." for i, p in enumerate(facts.players, 1)
                if p.cls == cls and n in p.stages and p.stages[n][0] == c.value and f"P{i}" not in named]
    return out


def _check_numbers(text: str, facts: Facts, claims: list[Claim]) -> list[str]:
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
    known |= {c.value for c in claims}                       # verrattu jo tuloksiin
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
