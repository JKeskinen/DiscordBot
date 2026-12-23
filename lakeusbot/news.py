"""Nettisivun uutinen: tekstin siistiminen, tarkistukset ja taulukon rivi (komento /uutinen, cogs/news.py).

Ohje: docs/UUTISET.md. Uutinen on yksi rivi taulukon LakeusSiteData välilehdellä Raportit (docs/SIVUSTO.md).
Sivu näyttää tekstin rivinvaihtoineen: tyhjä rivi vaihtaa kappaleen, ja linkki kirjoitetaan [teksti](https://osoite).
Muita muotoiluja sivu ei tunne, joten lihavoinnin tähdet poistetaan.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from .dates import date_fi
from .site_data import sheet_date, sheet_text

TITLE_MAX = 100
TITLE_GOOD = 70                 # pidempi rivittyy puhelimessa monelle riville
TEXT_MAX = 4000                 # Discordin lomakkeen kentän raja
SUMMARY_MAX = 300               # etusivun kortin teksti
TYPES = {"uutinen": "Uutinen", "tapahtuma": "Tapahtuma"}

# Emojit ja kuvamerkit. Tekstimerkit ✓ (2713) ja ✕ (2715) jäävät.
_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u203C\u2049\u2139\u2194-\u21AA\u2300-\u23FF\u25A0-\u2712\u2714"
                       "\u2716-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3\U000E0020-\U000E007F]+")
_HASHTAG_RE = re.compile(r"(?<!\S)#(?=[^\W\d_])")               # "#11" on viikkarin numero, ei hashtag
_HASHTAGS_END_RE = re.compile(r"(?:(?:^|\s+)#[^\W\d_][\w#-]*)+\s*$")
_MENTION_RE = re.compile(r"(?<![\w.])@\w")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https://|mailto:)[^)\s]+\)")
_DIGITS_RE = re.compile(r"(?<![\d+(])[+(]*\d[\d\s()/.–-]{5,}\d")
_DATE_RE = re.compile(r"\d{1,2}\.\d{1,2}\.(?:\d{4})?")
_CLOCK_RE = re.compile(r"klo\s*[\d.:–-]+(?:\s+\d{4})?|\b\d{1,2}[.:]\d{2}(?:[\s/,–-]+\d{1,2}[.:]\d{2})+\b", re.I)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.\w+")
_METRIX_RE = re.compile(r"discgolfmetrix\.com/(\d+)")
_URL_RE = re.compile(r"(?:https?://|\bwww\.)\S+", re.I)
CLUB_DOMAIN = "@lakeusdiscgolf.com"
DELAY = "Muutos näkyy sivulla noin 10 minuutin sisällä. Päivitä sivu silloin."
EDITED = "Olet muokannut tekstiä. Alla olevat huomiot koskevat alkuperäistä luonnosta."


def clean_line(text: str) -> str:
    """Rivi ilman emojeja ja lihavointia. Rivin lopun hashtagit poistuvat, lauseen sisällä jää pelkkä sana."""
    text = _EMOJI_RE.sub(" ", text).replace("**", "")
    text = _HASHTAG_RE.sub("", _HASHTAGS_END_RE.sub("", text))
    text = re.sub(r"[ \t\u00A0]{2,}", " ", text).strip()
    return re.sub(r" (?=[.,!?](?:\s|$))", "", text)


def clean_text(text: str) -> str:
    """Teksti siistittynä. Rivinvaihdot säilyvät, peräkkäisiä tyhjiä rivejä jää enintään yksi."""
    text = "\n".join(clean_line(line) for line in text.replace("\r", "").split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def summary(text: str) -> str:
    """Etusivun kortin teksti: ensimmäinen kappale ilman linkkien osoitteita."""
    first = _LINK_RE.sub(r"\1", text.split("\n\n")[0]).replace("\n", " ")
    if len(first) <= SUMMARY_MAX:
        return first
    return first[:SUMMARY_MAX].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"


def _has_phone(text: str) -> bool:
    """Puhelinnumero eri kirjoitustavoilla: 040 123 4567, (040) 1234567, 040/1234567, +358 (0)40 …"""
    text = _DATE_RE.sub(" ; ", _CLOCK_RE.sub(" ; ", text))
    for found in _DIGITS_RE.findall(text):
        digits = re.sub(r"\D", "", found)
        if 7 <= len(digits) <= 16 and ("+" in found or re.match(r"00[1-9]|0[1-9]", digits)):
            return True
    return False


def warnings(title: str, text: str) -> list[str]:
    """Huomiot esikatseluun. Ne eivät estä julkaisua."""
    out = []
    both = f"{title}\n{text}"
    plain = _URL_RE.sub(" ; ", _LINK_RE.sub(r"\1", both))
    if _has_phone(plain):
        out.append("Tekstissä näyttää olevan puhelinnumero. Sivu on julkinen.")
    if any(not m.lower().endswith(CLUB_DOMAIN) for m in _EMAIL_RE.findall(both)):
        out.append("Tekstissä on muu kuin seuran sähköpostiosoite. Sivu on julkinen.")
    if _MENTION_RE.search(plain):
        out.append("Tekstissä on @-merkintä. Sivulla se näkyy pelkkänä tekstinä.")
    if len(title) > TITLE_GOOD:
        out.append(f"Otsikko on pitkä ({len(title)} merkkiä, suositus enintään {TITLE_GOOD}).")
    if _URL_RE.search(_LINK_RE.sub("", both)):
        out.append("Pelkkä osoite ei ole sivulla linkki. Kirjoita se muodossa [teksti](https://osoite).")
    return out


def is_hidden(row: dict) -> bool:
    return str(row.get("julkaistu", "")).strip().upper() == "FALSE"


def row_date(row: dict) -> str:
    """Rivin päivä muodossa 2026-12-23. Google antaa päivämääräsolun lukuna."""
    text = sheet_text(row.get("pvm"), "%Y-%m-%d")
    day = sheet_date(text)
    return day.isoformat() if day else text


def origin(news_id: str) -> str:
    """Mistä uutinen on peräisin. Erottaa ehdotuslistalla uutiset, joilla on sama päivä ja otsikko."""
    if m := re.fullmatch(r"uutinen_metrix_(\d+)", news_id):
        return f"kisasta {m.group(1)}"
    if m := re.fullmatch(r"uutinen_\d{4}(\d\d)(\d\d)_(\d\d)(\d\d)\d\d", news_id):
        month, day, hour, minute = m.groups()
        return f"kirjoitettu {int(day)}.{int(month)}. klo {int(hour)}.{minute}"
    return news_id


def twin_note(draft: "Draft", rows: list[dict]) -> str:
    """Huomio, jos sama uutinen on jo taulukossa toisella id:llä: sama päivä ja otsikko tai linkki samaan kisaan."""
    links = set(_METRIX_RE.findall(draft.text))
    for row in rows:
        if str(row.get("tyyppi") or "") not in TYPES or str(row["id"]).strip() == draft.id:
            continue
        title = str(row.get("otsikko") or "")
        news_id = str(row["id"]).strip()
        same = draft.title.casefold() == title.strip().casefold() and draft.day == row_date(row)
        shared = links & {*_METRIX_RE.findall(str(row.get("teksti") or "")), news_id.removeprefix("uutinen_metrix_")}
        if same or shared:
            what = "Sama uutinen" if same else "Uutinen samasta kisasta"
            where = "on jo taulukossa piilotettuna" if is_hidden(row) else "on jo sivulla"
            return f"{what} {where}: \"{title}\" ({origin(news_id)}). Julkaise lisää toisen uutisen."
    return ""


@dataclass
class Draft:
    """Uutinen esikatselussa. `original` on taulukon rivi, kun muokataan julkaistua uutista."""

    id: str
    title: str = ""
    text: str = ""
    day: str = ""                                  # 2026-12-23
    kind: str = "uutinen"
    lead: str = ""                                 # etusivun kortin teksti, tyhjä = ensimmäinen kappale
    busy: bool = False                             # vienti sivulle on alkanut
    images: str = ""                               # taulukon kuvat-kenttä: osoitteet, erotin |
    image: bytes = b""                             # uusi kuva, viedään julkaisun yhteydessä
    original: dict | None = None
    notes: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)   # kisauutisen tarkistuksen huomiot
    host: str = ""                                 # väyläisäntä, näkyy sivulla uutisen yläreunassa
    price: str = ""                                # Clauden kirjoittaman luonnoksen hinta

    @classmethod
    def new(cls, now: datetime, kind: str = "uutinen") -> "Draft":
        return cls(id=f"uutinen_{now:%Y%m%d_%H%M%S}", day=now.date().isoformat(), kind=kind)

    @classmethod
    def from_row(cls, row: dict) -> "Draft":
        lead = str(row.get("tiivistelma") or "")
        text = str(row.get("teksti") or lead)
        return cls(id=str(row["id"]).strip(), title=str(row.get("otsikko") or ""), day=row_date(row),
                   text=text, lead="" if lead in ("", text, summary(text)) else lead,
                   kind=str(row.get("tyyppi") or "uutinen"), images=str(row.get("kuvat") or ""), host=str(row.get("isanta") or ""), original=row)

    def fill(self, title: str, text: str, day: str, lead: str = "", host: str | None = None) -> None:
        """Lomakkeen tiedot. Muuttamaton teksti jää täsmälleen ennalleen."""
        self.notes = []
        before = (self.title, self.text)
        if title != self.title:
            self.title = clean_line(title.replace("\n", " "))
        if text.replace("\r", "").strip() != self.text.replace("\r", "").strip():
            self.text = clean_text(text)
        if lead.replace("\r", "").strip() != self.lead.replace("\r", "").strip():
            self.lead = clean_text(lead)
        if host is not None and host.strip() != self.host.strip():
            self.host = clean_line(host)
        if self.checks and self.checks[0] != EDITED and before != (self.title, self.text):
            self.checks.insert(0, EDITED)
        parsed = sheet_date(day.strip())
        if parsed:
            self.day = parsed.isoformat()
        elif day.strip() != date_fi(self.day):
            self.notes.append(f"Päivää \"{day.strip()}\" ei tunnistettu, joten päivä on {date_fi(self.day)}. "
                              "Kirjoita se muodossa 23.12.2026.")
        if not self.ready:
            self.notes.append("Otsikko tai teksti puuttuu.")

    @property
    def ready(self) -> bool:
        return bool(self.title and self.text)

    @property
    def picture_count(self) -> int:
        return len([p for p in self.images.split("|") if p.strip()])

    def changes(self) -> dict:
        """Muuttuneet kentät. Uudessa uutisessa kaikki."""
        values = {"pvm": self.day, "otsikko": self.title, "teksti": self.text, "kuvat": self.images,
                  "isanta": self.host}
        if self.original is None:
            return {**values, "tyyppi": self.kind, "tiivistelma": self.lead or summary(self.text), "julkaistu": "TRUE"}
        before = Draft.from_row(self.original)
        old = {"pvm": before.day, "otsikko": before.title, "teksti": before.text, "kuvat": before.images,
               "isanta": before.host}
        out = {k: v for k, v in values.items() if v != old[k]}
        # Oma etusivun teksti (esim. viikkariraportin) säilyy, kunnes se vaihdetaan lomakkeella
        if self.lead != before.lead or (not self.lead and "teksti" in out):
            out["tiivistelma"] = self.lead or summary(self.text)
        return out
