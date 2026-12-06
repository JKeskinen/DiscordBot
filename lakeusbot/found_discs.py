"""Löytökiekot ja kadonneet kiekot: kuvauksen tulkinta ja osumien etsintä.

Löydetty kiekko ilmoitetaan puhelimella nopeasti: kuva ja vapaa kuvaus (esim. sanelemalla
näppäimistön mikrofonilla) "Discmania PD, punainen, nimi Matti Meikäläinen, väylä 7".
Tämä tiedosto poimii kuvauksesta valmistajan ja mallin (botin kiekkotietokannasta), värin,
nimen ja väylän sekä piilottaa puhelinnumerot ja sähköpostit julkisesta tekstistä.

Kadonneen kiekon ilmoitus (/kadotin) tulkitaan samalla tavalla, ja `match_score` kertoo,
kuinka hyvin löytökiekko ja kadonnut kiekko vastaavat toisiaan.

Discord-osa (kanavat, napit, komennot): cogs/found_discs.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Värit: sanan alku -> perusmuoto ("punaisen", "punainen" -> punainen)
COLORS = {
    "punai": "punainen", "sinin": "sininen", "sinis": "sininen", "vaaleansinin": "vaaleansininen",
    "tummansinin": "tummansininen", "vihre": "vihreä", "keltai": "keltainen", "orans": "oranssi",
    "valkoi": "valkoinen", "musta": "musta", "mustan": "musta", "violet": "violetti", "lila": "lila",
    "pinkk": "pinkki", "vaaleanpunai": "vaaleanpunainen", "harmaa": "harmaa", "ruske": "ruskea",
    "turkoo": "turkoosi", "läpinäky": "läpinäkyvä", "kirkas": "läpinäkyvä", "kulta": "kulta", "kultai": "kulta",
    "hopea": "hopea", "beige": "beige", "liila": "lila",
}
_WORD_RE = re.compile(r"[0-9A-Za-zÄÖÅäöåÉéÜü]+")
_HOLE_RE = re.compile(r"(?:väylä\w*|v\.|hole|#)\s*(\d{1,2})\b", re.I)
_NAME_RE = re.compile(r"\bnimi(?:\s+(?:takana|alla|pohjassa|kiekossa))?\s*[:,]?\s*([^,.;\n]+)", re.I)
_PHONE_RE = re.compile(r"(?<!\w)\+?\d[\d \-]{5,}\d(?!\w)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_NUMBER_WORDS_RE = re.compile(r"\b(puh(?:elin)?(?:numero)?|numero)\s*[:,]?\s*$", re.I)


@dataclass
class DiscInfo:
    """Kuvauksesta poimitut tiedot. Puuttuva tieto on tyhjä merkkijono / None."""

    text: str = ""                  # alkuperäinen kuvaus (vain botin tietokantaan)
    public_text: str = ""           # julkinen kuvaus: yhteystiedot piilotettu
    manufacturer: str = ""
    model: str = ""
    color: str = ""
    name: str = ""                  # kiekkoon kirjoitettu nimi
    hole: int | None = None
    extra: list[str] = field(default_factory=list)

    @property
    def title(self) -> str:
        """Lyhyt otsikko: "Discmania PD, punainen" tai "Kiekko, punainen"."""
        disc = " ".join(p for p in (self.manufacturer, self.model) if p) or "Kiekko"
        return disc + (f", {self.color}" if self.color else "")


def scrub(text: str) -> str:
    """Piilottaa puhelinnumerot ja sähköpostit (julkiseen ilmoitukseen)."""
    text = _EMAIL_RE.sub("[yhteystieto piilotettu]", text or "")
    return _PHONE_RE.sub("[puhelinnumero piilotettu]", text)


def _norm(text: str) -> str:
    return " " + " ".join(_WORD_RE.findall((text or "").lower())) + " "


def find_color(text: str) -> str:
    for word in _WORD_RE.findall((text or "").lower()):
        for prefix in sorted(COLORS, key=len, reverse=True):
            if word.startswith(prefix):
                return COLORS[prefix]
    return ""


def find_name(text: str) -> str:
    m = _NAME_RE.search(text or "")
    if not m:
        return ""
    name = scrub(m.group(1)).replace("[puhelinnumero piilotettu]", "").replace("[yhteystieto piilotettu]", "")
    name = _NUMBER_WORDS_RE.sub("", name).strip(" :-")
    return " ".join(w.capitalize() if w.islower() else w for w in name.split()[:3])


def find_disc(text: str, catalog: list[tuple[str, str]]) -> tuple[str, str]:
    """Valmistaja ja malli kiekkotietokannasta: pisin tekstissä kokonaisina sanoina esiintyvä malli.

    Jos sama mallinimi on usealla valmistajalla, valitaan se, jonka valmistaja mainitaan tekstissä.
    `catalog` = [(valmistaja, malli), ...]. Palauttaa ("", "") jos mallia ei löydy.
    """
    norm = _norm(text)
    brand_hit = {m for m, _ in catalog if _brand_key(m) and f" {_brand_key(m)} " in norm}
    best: tuple[int, int, str, str] | None = None
    for manufacturer, model in catalog:
        key = _norm(model).strip()
        if len(key) < 2 or f" {key} " not in norm:
            continue
        score = (len(key), int(manufacturer in brand_hit))
        if best is None or score > best[:2]:
            best = (*score, manufacturer, model)
    if best:
        return best[2], best[3]
    brand = next(iter(sorted(brand_hit, key=len)), "")
    return brand, ""


def _brand_key(manufacturer: str) -> str:
    """Valmistajan tunnistesana: "Innova Champion Discs" -> "innova", "MVP Disc Sports" -> "mvp"."""
    words = _WORD_RE.findall((manufacturer or "").lower())
    return words[0] if words else ""


def parse(text: str, catalog: list[tuple[str, str]]) -> DiscInfo:
    """Tulkitsee vapaan kuvauksen.

    >>> info = parse("Discmania PD punainen, nimi Matti Meikäläinen 040 123 4567, väylä 7", catalog)
    >>> (info.model, info.color, info.name, info.hole)
    ('PD', 'punainen', 'Matti Meikäläinen', 7)
    """
    text = (text or "").strip()
    manufacturer, model = find_disc(text, catalog)
    hole = _HOLE_RE.search(text)
    return DiscInfo(text=text, public_text=scrub(text), manufacturer=manufacturer, model=model,
                    color=find_color(text), name=find_name(text), hole=int(hole.group(1)) if hole else None)


def match_score(found: DiscInfo, lost: DiscInfo) -> int:
    """Kuinka hyvin löytökiekko vastaa kadonnutta (0 = ei lainkaan). Osuma, kun pisteitä on 4 tai enemmän.

    Sama malli 3, sama valmistaja 1, sama väri 1, nimessä yhteinen sana 4.
    Eri väri tai eri malli (kun molemmat tiedossa) pudottaa pisteet nollaan.
    """
    if found.model and lost.model and found.model.lower() != lost.model.lower():
        return 0
    if found.color and lost.color and found.color != lost.color:
        return 0
    score = 0
    if found.model and lost.model:
        score += 3
    if found.manufacturer and found.manufacturer == lost.manufacturer:
        score += 1
    if found.color and found.color == lost.color:
        score += 1
    names_f = {w.lower() for w in found.name.split() if len(w) > 2}
    names_l = {w.lower() for w in (lost.name or lost.text).split() if len(w) > 2}
    if names_f & names_l:
        score += 4
    return score


MATCH_LIMIT = 4


def from_row(row: dict) -> DiscInfo:
    """Tietokantarivi (found_discs tai lost_discs) takaisin DiscInfoksi osumien laskemista varten."""
    return DiscInfo(text=row.get("text", ""), public_text=scrub(row.get("text", "")),
                    manufacturer=row.get("manufacturer", ""), model=row.get("model", ""),
                    color=row.get("color", ""), name=row.get("name", ""), hole=row.get("hole"))


def matches(found: DiscInfo, lost_rows: list[dict]) -> list[dict]:
    """Kadonneiden kiekkojen ilmoitukset, jotka vastaavat löytökiekkoa (paras ensin)."""
    scored = [(match_score(found, from_row(r)), r) for r in lost_rows]
    return [r for s, r in sorted(scored, key=lambda x: -x[0]) if s >= MATCH_LIMIT]


def matches_for_lost(lost: DiscInfo, found_rows: list[dict]) -> list[dict]:
    """Löytökiekot, jotka vastaavat kadonnutta kiekkoa (paras ensin)."""
    scored = [(match_score(from_row(r), lost), r) for r in found_rows]
    return [r for s, r in sorted(scored, key=lambda x: -x[0]) if s >= MATCH_LIMIT]


def search(rows: list[dict], text: str) -> list[dict]:
    """Yksinkertainen haku löytökiekoista: kaikkien hakusanojen pitää löytyä tiedoista."""
    words = [w for w in _WORD_RE.findall((text or "").lower()) if len(w) > 1]
    out = []
    for r in rows:
        hay = " ".join(str(r.get(k) or "") for k in ("text", "manufacturer", "model", "color", "name")).lower()
        if all(w in hay for w in words):
            out.append(r)
    return out
