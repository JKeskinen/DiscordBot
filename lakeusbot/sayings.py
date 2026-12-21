"""Sääsanonnat: viikonloppuennusteen huumoririvi ja kelitervehdyksen kalenteririvit.

Tekstit ovat muokattavassa tiedostossa WEATHER_SAYINGS (oletus data/saasanonnat.txt). Jos tiedostoa ei
ole, se luodaan oletussisällöllä (assets/saasanonnat.txt). Tiedosto luetaan joka kerta, joten Juhon
muutokset tulevat voimaan ilman uudelleenkäynnistystä.

Osiot:
    [meteorologit]   nimi | partitiivi, esim. "Pekka Pouta | Pekka Poutaa"
    [pohjat]         rivit, joissa on {nimi} tai {partitiivi}
    [sanonnat]       rivit ilman nimeä
    [yhdistelmät]    ensimmäinen rivi alkuun, perään yksi muista (joka neljäs viikonloppuennuste)
    [kalenteri]      avain | teksti (weather_stats.CALENDAR_KEYS), {valoisaa} = valoisan ajan pituus

Viikonloppurivi valitaan kierrossa: jokainen pohja ja sanonta kerran ennen kuin mikään toistuu,
ja meteorologit samoin omana kiertonaan. Kierron tila tallennetaan asetuksiin (JSON).
"""
from __future__ import annotations

import json
import random
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .weather_stats import CALENDAR_KEYS

DEFAULT_FILE = Path(__file__).parent / "assets" / "saasanonnat.txt"
MAX_LEN = 200
COMBO_EVERY = 4                 # joka neljäs rivi on yhdistelmä (hattuvakio + jatko)
NAME_FIELDS = {"nimi", "partitiivi"}
CALENDAR_FIELDS = {"valoisaa"}
SECTIONS = {"meteorologit", "pohjat", "sanonnat", "yhdistelmät", "yhdistelmat", "kalenteri"}


@dataclass
class Sayings:
    names: list[tuple[str, str]] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)
    sayings: list[str] = field(default_factory=list)
    combos: list[str] = field(default_factory=list)
    calendar: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _fields(text: str) -> set[str]:
    return set(re.findall(r"\{([^{}]*)\}", text))


def parse(text: str) -> Sayings:
    """Lukee tiedoston sisällön. Virheelliset rivit ohitetaan ja kirjataan `errors`-listaan."""
    out = Sayings()
    section = ""
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            if section not in SECTIONS:
                out.errors.append(f"rivi {n}: tuntematon osio [{section}]")
            continue
        if len(line) > MAX_LEN:
            out.errors.append(f"rivi {n}: yli {MAX_LEN} merkkiä")
            continue
        if line.count("{") != line.count("}"):
            out.errors.append(f"rivi {n}: aaltosulkeet eivät täsmää")
            continue
        used = _fields(line)
        if section == "meteorologit":
            name, sep, part = (p.strip() for p in line.partition("|"))
            if not (sep and name and part) or used:
                out.errors.append(f"rivi {n}: meteorologi muodossa nimi | partitiivi")
                continue
            out.names.append((name, part))
        elif section == "pohjat":
            if not used or not used <= NAME_FIELDS:
                out.errors.append(f"rivi {n}: pohjassa pitää olla {{nimi}} tai {{partitiivi}} (ei muita)")
                continue
            out.templates.append(line)
        elif section in ("sanonnat", "yhdistelmät", "yhdistelmat"):
            if used:
                out.errors.append(f"rivi {n}: sanonnassa ei voi olla paikkamerkkejä ({', '.join(sorted(used))})")
                continue
            (out.sayings if section == "sanonnat" else out.combos).append(line)
        elif section == "kalenteri":
            key, sep, value = (p.strip() for p in line.partition("|"))
            if not sep or key not in CALENDAR_KEYS or not value:
                out.errors.append(f"rivi {n}: kalenteririvi muodossa avain | teksti, avaimet: {', '.join(CALENDAR_KEYS)}")
                continue
            if not used <= CALENDAR_FIELDS:
                out.errors.append(f"rivi {n}: kalenteririvissä vain {{valoisaa}}")
                continue
            out.calendar[key] = value
        else:
            out.errors.append(f"rivi {n}: rivi ennen ensimmäistä osiota")
    if out.templates and not out.names:
        out.errors.append("pohjia on, mutta [meteorologit]-osio on tyhjä: pohjat ohitetaan")
        out.templates = []
    return out


def load(path: str | Path) -> Sayings:
    """Lukee tiedoston. Puuttuva tiedosto luodaan oletussisällöllä; jos sekään ei onnistu, käytetään oletusta."""
    p = Path(path)
    if not p.is_file():
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(DEFAULT_FILE, p)
        except OSError:
            p = DEFAULT_FILE
    try:
        text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        out = parse(DEFAULT_FILE.read_text(encoding="utf-8"))
        out.errors.insert(0, f"{path} ei auennut ({exc}), käytetään oletussanontoja")
        return out
    out = parse(text)
    if not (out.templates or out.sayings or out.combos):
        default = parse(DEFAULT_FILE.read_text(encoding="utf-8"))
        out.templates, out.sayings, out.combos, out.names = (default.templates, default.sayings, default.combos,
                                                            default.names)
        out.errors.append("tiedostossa ei ole yhtään sanontaa, käytetään oletussanontoja")
    return out


def _next(pool: list[str], used: list[str], rng: random.Random,
          avoid: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    """Arpoo käyttämättömän (kierto alkaa alusta, kun kaikki on käytetty). Palauttaa (valinta, uusi käytetyt).

    avoid = rivit, joita ei arvota juuri nyt (esim. viimeksi näytetty), jos muitakin on jäljellä."""
    used = [u for u in used if u in pool]
    left = [p for p in pool if p not in used]
    if not left:                              # kierros täynnä: alusta, mutta ei heti samaa kuin viimeksi
        last = used[-1:] if len(pool) > 1 else []
        used, left = [], [p for p in pool if p not in last]
    rest = [p for p in left if p not in avoid]
    if rest:
        left = rest
    elif avoid:                               # vain vältettäviä jäljellä: otetaan vanhin muu, vältettävä jää seuraavaksi
        older = [u for u in used if u not in avoid] or [p for p in pool if p not in avoid]
        if older:
            pick = older[0] if older[0] in used else rng.choice(older)
            return pick, [u for u in used if u != pick] + [pick]
    pick = rng.choice(left)
    return pick, used + [pick]


def weekend_line(s: Sayings, state_json: str | None, rng: random.Random | None = None) -> tuple[str, str]:
    """Viikonloppuennusteen rivi ja kierron uusi tila (JSON). Tyhjä rivi, jos sanontoja ei ole."""
    rng = rng or random.Random()
    try:
        state = json.loads(state_json) if state_json else {}
    except ValueError:
        state = {}
    count = int(state.get("count", 0)) + 1
    used_lines = list(state.get("lines", []))
    used_names = list(state.get("names", []))
    used_combos = list(state.get("combos", []))
    last_tail = state.get("last_combo", "")       # viimeksi näytetty yhdistelmän jatko (ei toisteta peräkkäin)
    last_line = state.get("last_line", "")        # viimeksi yksinään näytetty pohja/sanonta
    pool = s.templates + s.sayings
    if count % COMBO_EVERY == 0 and len(s.combos) >= 2:
        tail, used_combos = _next(s.combos[1:], used_combos, rng, avoid=(last_tail, last_line))
        line = f"{s.combos[0]} {tail}"
        last_tail = tail
        if tail in pool and tail not in used_lines:      # sama sanonta ei tule pian uudelleen yksinään
            used_lines.append(tail)
    elif pool:
        avoid = [last_tail]
        if len(s.combos) >= 2 and COMBO_EVERY in (count % COMBO_EVERY + 1, count % COMBO_EVERY - 1 + COMBO_EVERY):
            # yhdistelmäviikon naapuriviikolla ei samalla avauksella alkavaa riviä (ei hattuvakiota kahdesti peräkkäin)
            avoid += [p for p in pool if p.startswith(s.combos[0])]
        line, used_lines = _next(pool, used_lines, rng, avoid=tuple(avoid))
        last_line = line
        if line in s.combos[1:] and line not in used_combos:
            used_combos.append(line)
        if _fields(line):
            name, used_names = _next([n for n, _ in s.names], used_names, rng)
            part = dict(s.names)[name]
            line = line.replace("{nimi}", name).replace("{partitiivi}", part)
    elif len(s.combos) >= 2:
        tail, used_combos = _next(s.combos[1:], used_combos, rng, avoid=(last_tail,))
        line = f"{s.combos[0]} {tail}"
        last_tail = tail
    else:
        line = ""
    return line, json.dumps({"count": count, "lines": used_lines, "names": used_names, "combos": used_combos,
                             "last_combo": last_tail, "last_line": last_line}, ensure_ascii=False)


def calendar_line(s: Sayings, keys: list[str], daylight: str = "") -> str:
    """Kalenteripäivän rivi(t) aamun tervehdykseen. {valoisaa} jää pois, jos pituutta ei tiedetä."""
    out = []
    for key in keys:
        text = s.calendar.get(key, "")
        if not text:
            continue
        if "{valoisaa}" in text:
            if not daylight:
                continue
            text = text.replace("{valoisaa}", daylight)
        out.append(text)
    return " ".join(out)
