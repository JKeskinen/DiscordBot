"""Juhlapäivät ja niiden tervehdykset.

Botti julkaisee juhlapäivän aamuna kelitervehdyksen sijaan juhlatervehdyksen
(cogs/social.py). Juhlivina päivinä (uusi vuosi, vappu, juhannus) teksti kehottaa
juhlimaan, rauhallisina päivinä (itsenäisyyspäivä, joulu, muut pyhät) nauttimaan
päivästä. Teksteissä ei ole emojeja.

Muokkaus: tekstit ovat HOLIDAYS-listassa. Uuden juhlapäivän saa lisäämällä rivin
listaan ja päivän laskennan funktioon `holiday_dates`.

Kuvat: data/juhlat/<avain>.jpg (tai .png/.webp), tai kansio data/juhlat/<avain>/,
jolloin kuva arvotaan. Kuvien oikeuksien omistajat kirjoitetaan
samaan kansioon tiedostoon data/juhlat/kuvaajat.txt, rivi kuvaa kohden, esim.
"itsenaisyyspaiva.jpg = Kuva: Joakim Honkasalo / Unsplash". Teksti näytetään tarinan
alareunassa ja saatetekstissä (myös Discordissa). Ohje: docs/MUOKKAUSOHJE.md. Avain on HOLIDAYS-listan ensimmäinen kenttä, esim.
data/juhlat/itsenaisyyspaiva.jpg. Ilman omaa kuvaa käytetään seuran vuodenajan kuvaa.
Kansion voi vaihtaa .env-asetuksella HOLIDAY_PHOTOS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from .stories import PHOTO_SUFFIXES, find_photos

INDEPENDENCE_YEAR = 1917


@dataclass(frozen=True)
class Holiday:
    key: str                  # kuvan nimi data/juhlat-kansiossa, esim. "itsenaisyyspaiva"
    title: str                # otsikko, esim. "Hyvää itsenäisyyspäivää."
    lines: tuple[str, ...]    # tervehdyksen rivit otsikon alla
    party: bool = False       # juhliva päivä (True) vai rauhallinen (False)

    def subtitle(self, day: date) -> str:
        """Alaotsikko: itsenäisyyspäivänä Suomen ikä, esim. "Suomi 109v"."""
        return f"Suomi {day.year - INDEPENDENCE_YEAR}v" if self.key == "itsenaisyyspaiva" else ""


CALM = ("Viettäkää rauhallinen päivä.",)

HOLIDAYS = {h.key: h for h in (
    Holiday("uusivuosi", "Hyvää uutta vuotta!",
            ("Vuosi on heitetty, nyt on aika juhlia.", "Kiitos kuluneesta kaudesta, nähdään radalla ensi vuonna."),
            party=True),
    Holiday("loppiainen", "Hyvää loppiaista.", CALM),
    Holiday("pitkaperjantai", "Rauhallista pitkääperjantaita.", CALM),
    Holiday("paasiainen", "Hyvää pääsiäistä.", CALM),
    Holiday("vappu", "Hyvää vappua!",
            ("Nyt on aika juhlia.", "Kauden avaus on täällä, joten kiekot bägiin ja radalle."), party=True),
    Holiday("helatorstai", "Hyvää helatorstaita.", CALM),
    Holiday("juhannus", "Hyvää juhannusta!",
            ("Nyt on aika juhlia.", "Valoisa yö antaa aikaa vaikka yhdelle kierrokselle lisää."), party=True),
    Holiday("pyhainpaiva", "Rauhallista pyhäinpäivää.", CALM),
    Holiday("itsenaisyyspaiva", "Hyvää itsenäisyyspäivää.",
            ("Pysähdytään hetkeksi ja nautitaan tästä päivästä.",)),
    # Joulun pyhille yksi tervehdys jouluaattona.
    Holiday("jouluaatto", "Rauhallista joulua.", ("Toivotamme kaikille rauhallista joulunaikaa.",)),
)}


def easter(year: int) -> date:
    """Pääsiäispäivä (gregoriaaninen kalenteri, ns. anonyymi algoritmi)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _weekday_between(year: int, month: int, first_day: int, weekday: int) -> date:
    """Ensimmäinen annettu viikonpäivä (ma=0) alkaen päivästä first_day.month."""
    start = date(year, month, first_day)
    return start + timedelta(days=(weekday - start.weekday()) % 7)


def holiday_dates(year: int) -> dict[date, str]:
    """Vuoden juhlapäivät: {päivä: avain}."""
    e = easter(year)
    return {
        date(year, 1, 6): "loppiainen",
        e - timedelta(days=2): "pitkaperjantai",
        e: "paasiainen",
        date(year, 5, 1): "vappu",
        e + timedelta(days=39): "helatorstai",
        _weekday_between(year, 6, 19, 4): "juhannus",          # juhannusaatto: perjantai 19.–25.6.
        _weekday_between(year, 10, 31, 5): "pyhainpaiva",      # lauantai 31.10.–6.11.
        date(year, 12, 6): "itsenaisyyspaiva",
        date(year, 12, 24): "jouluaatto",
        date(year, 12, 31): "uusivuosi",                       # uudenvuodenaatto
    }


def holiday_for(day: date) -> Holiday | None:
    """Päivän juhla, tai None."""
    key = holiday_dates(day.year).get(day)
    return HOLIDAYS[key] if key else None


def next_holiday(day: date) -> tuple[date, Holiday]:
    """Tämä tai seuraava juhlapäivä (esikatselua varten)."""
    found = {**holiday_dates(day.year), **holiday_dates(day.year + 1)}
    when = min(d for d in found if d >= day)
    return when, HOLIDAYS[found[when]]


def holiday_photos(folder: str, key: str) -> tuple[str, ...]:
    """Juhlan omat kuvat: <kansio>/<avain>.jpg tai kansio <kansio>/<avain>/."""
    base = Path(folder or "data/juhlat")
    if (base / key).is_dir():
        return find_photos(str(base / key))
    return tuple(str(base / f"{key}{s}") for s in sorted(PHOTO_SUFFIXES) if (base / f"{key}{s}").is_file())


def caption(holiday: Holiday, day: date, hashtag: str = "") -> str:
    """Saateteksti: otsikko, alaotsikko ja rivit. Discordiin hashtagit karsitaan pois."""
    parts = [holiday.title]
    if sub := holiday.subtitle(day):
        parts.append(sub)
    text = "\n".join(parts) + "\n\n" + "\n".join(holiday.lines)
    return text + (f"\n\n{hashtag}" if hashtag else "")
