"""Nimien siistiminen tekstejä varten (pelaajat ja väyläisännät)."""
from __future__ import annotations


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
