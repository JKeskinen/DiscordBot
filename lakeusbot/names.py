"""Nimien siistiminen tekstejä varten (pelaajat ja väyläisännät)."""
from __future__ import annotations

import re


def player_name(name: str) -> str:
    """Pelaajan nimi siistiksi: "olavi koivunen" -> "Olavi Koivunen" (muuten ennallaan)."""
    name = " ".join((name or "").split())
    if name and (name.islower() or name.isupper()):
        return " ".join("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")) for w in name.split(" "))
    return name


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
# Kisan nimi teksteihin (ei nuolia: vain osakisan nimi)
# --------------------------------------------------------------------------- #
# Kierroksen nimi: "Kierros 1", "2. Kierros", "Round 3"
# Myös "1-Kierros", "1st Round", "Kierros #5" ja "1. lisäkierros".
ROUND_RE = re.compile(r"^(?:(?:kierros|round)\s*#?\s*(\d+)|(\d+)(?:\.|st|nd|rd|th)?\s*[-–]?\s*(?:lisä)?(?:kierros|round))\b",
                      re.I)
# Isäntä kisan nimen lopussa: "… ISÄNTÄNÄ: Ideapark"
NAME_HOST_RE = re.compile(r"\s*[-–|,]?\s*\b(?:isäntänä|isäntinä|isäntä)\b\s*:?\s*(.*)$", re.I)
SHORT_PART = 8      # tätä lyhyempi osakisan nimi (esim. "vko 49") näytetään sarjan nimen kanssa


def name_parts(name: str) -> list[str]:
    """Metrixin nimen osat: "Sarja → Osakisa → Kierros 1" -> ["Sarja", "Osakisa", "Kierros 1"]."""
    return [p.strip() for p in (name or "").replace("&rarr;", "→").split("→") if p.strip()]


def comp_name(name: str, drop_round: bool = False) -> str:
    """Kisan nimi ilman nuolia: vain osakisan nimi.

    "Ahonkylän viikkarit 2026 → Ahonkylän viikkarit #11" -> "Ahonkylän viikkarit #11"
    "KINKKUKISA 2026 → 2. Kierros" -> "KINKKUKISA 2026 2. Kierros" (pelkkä kierros: sarjan nimi eteen)
    "FGK viikkarit 2026 → vko 1" -> "FGK viikkarit 2026 vko 1" (lyhyt osa: sarjan nimi eteen)
    `drop_round=True` jättää kierroksen pois: "Karvalakki tour → Korsholm open → Round 2" -> "Korsholm open".
    Isäntä jätetään pois ("… ISÄNTÄNÄ: Ideapark").
    """
    parts = name_parts(name)
    if not parts:
        return (name or "").strip()
    if drop_round and len(parts) > 1 and ROUND_RE.match(parts[-1]):
        parts = parts[:-1]
    title = parts[-1]
    if len(parts) > 1 and (ROUND_RE.match(title) or len(title) < SHORT_PART):
        title = f"{parts[-2]} {title}"
    return NAME_HOST_RE.sub("", title).strip(" -–|,") or title


# Merkintä "@nimi" (ei sähköpostiosoite: info@lakeusdiscgolf.com jää ennalleen).
_MENTION_RE = re.compile(r"(?<![\w.@])@(?=[\w.])")


def strip_mentions(text: str) -> str:
    """Poistaa @-merkinnät Instagram- ja Facebook-teksteistä: "@lakeus" -> "lakeus".

    Instagram voi estää tilin automaattisten @-merkintöjen takia (Juho 20.12.2026). Merkinnät
    lisätään tarvittaessa käsin. Sähköpostiosoitteet ja #aihetunnisteet jäävät ennalleen.
    """
    return _MENTION_RE.sub("", text or "")
