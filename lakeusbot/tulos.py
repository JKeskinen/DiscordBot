"""Tulosten muotoilu yhdessä paikassa.

Sääntö (Juho 8.12.2026): tulos kerrotaan AINA ensin parin suhteen ja heittomäärä
suluissa: "−3 (58)". Miinusmerkki on typografinen (−), tasapari on "E".

Kaikki raportit, tarinat ja komennot käyttävät näitä funktioita, joten muoto on sama
kaikkialla ja sen voi muuttaa yhdestä kohdasta.
"""
from __future__ import annotations

MINUS = "−"


def par_text(to_par: int) -> str:
    """Kokonaisluku parin suhteen tekstiksi: −10, E tai +3."""
    if to_par == 0:
        return "E"
    return f"+{to_par}" if to_par > 0 else f"{MINUS}{abs(to_par)}"


def par_value(to_par: str) -> int:
    """Metrixin teksti ("-3", "−3", "+2", "E", "0") luvuksi järjestämistä varten. Tuntematon -> 999."""
    text = (to_par or "").strip().replace(MINUS, "-")
    if text in ("E", "0"):
        return 0
    try:
        return int(text)
    except ValueError:
        return 999


def par_label(to_par: str) -> str:
    """Metrixin teksti siistiksi: "-3" -> "−3", "0" -> "E", "+2" pysyy. Tuntematon jää ennalleen."""
    value = par_value(to_par)
    return par_text(value) if value != 999 else (to_par or "").strip()


def score(total: int, to_par: int) -> str:
    """Kokonaisluvuista: "−10 (51)"."""
    return f"{par_text(to_par)} ({total})"


def score_text(total: str, to_par: str) -> str:
    """Metrixin tekstikentistä: "−3 (58)". Jos toinen puuttuu, näytetään se, mikä on."""
    par = par_label(to_par) if to_par else ""
    if total and par:
        return f"{par} ({total})"
    return par or total or ""


def signed(value: float) -> str:
    """Muutos etumerkillä (esim. rating): +4, −2 tai ±0. Desimaali vain tarvittaessa."""
    if abs(value) < 0.05:
        return "±0"
    text = f"{abs(value):.0f}" if abs(abs(value) - round(abs(value))) < 0.05 else f"{abs(value):.1f}"
    return f"+{text}" if value > 0 else f"{MINUS}{text}"


def place_texts(places: list[int | None]) -> list[str]:
    """Sijat tekstinä. Jaettu sija merkitään T-kirjaimella: [1, 2, 2] -> ["1", "T2", "T2"]."""
    counts: dict[int | None, int] = {}
    for p in places:
        counts[p] = counts.get(p, 0) + 1
    return [("T" if counts[p] > 1 else "") + str(p) for p in places]


def rank_texts(values: list) -> list[str]:
    """Järjestetyn listan sijat arvon mukaan (tasatulos jakaa sijan): [−11, −11, −9] -> ["T1", "T1", "3"]."""
    return place_texts([values.index(v) + 1 for v in values])
