"""Kotiradan kävijälaskuri: tiedot Google-taulukosta, tilastot ja raporttien tekstit.

Ahonkylän radalla on kävijälaskuri, joka kirjaa tiedot Google-taulukkoon (välilehti
COLLECTORHUB-DATA): yksi rivi päivässä, sarakkeessa B päivämäärä ja sarakkeissa I–AF
tunneittaiset ohitukset (Hour 00 … Hour 23). Laskuri näkee jokaisen kävijän kahdesti
(menee ja tulee), joten kävijät = ohitukset / 2.

Taulukko luetaan Googlen julkisella gviz-kyselyllä ilman tunnuksia, joten taulukon pitää
olla jaettu "kaikki, joilla on linkki: katselija". Asetukset .env-tiedostossa:

    VISITOR_SHEET_ID=<taulukon id osoitteesta docs.google.com/spreadsheets/d/<id>/edit>
    VISITOR_SHEET_GID=87451547          # välilehden gid (osoitteen #gid=...)
    VISITOR_REPORT_HOUR=10              # viikko- ja kuukausiraportin kellonaika, -1 = ei raportteja

Raportit (cogs/visitors.py):
- viikkoraportti maanantaisin edelliseltä viikolta (ma–su)
- kuukausiraportti kuun 1. päivänä edelliseltä kuukaudelta (laajempi)
- /rata näyttää laskurin viimeisimmän tiedon

Puolikkaat kävijät (pariton määrä ohituksia) lasketaan yhteen sellaisinaan ja pyöristetään
vasta näytettäessä, jotta summat täsmäävät nettisivun upotuksen kanssa.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING
from urllib.parse import quote

from .dates import day_month

if TYPE_CHECKING:
    from .services.http import HttpClient

# Sarakkeet: B = päivämäärä, I..AF = Hour 00..Hour 23
QUERY = "select B,I,J,K,L,M,N,O,P,Q,R,S,T,U,V,W,X,Y,Z,AA,AB,AC,AD,AE,AF where B is not null order by B"
URL = "https://docs.google.com/spreadsheets/d/{id}/gviz/tq?gid={gid}&tqx=out:json&tq={query}"
MIN_VISITORS = 20           # tätä hiljaisemmasta jaksosta ei tehdä raporttia (esim. talvi, laskuri pois päältä)

WEEKDAY_NAMES = ["maanantai", "tiistai", "keskiviikko", "torstai", "perjantai", "lauantai", "sunnuntai"]
WEEKDAY_SHORT = ["ma", "ti", "ke", "to", "pe", "la", "su"]
MONTHS = ["tammikuu", "helmikuu", "maaliskuu", "huhtikuu", "toukokuu", "kesäkuu",
          "heinäkuu", "elokuu", "syyskuu", "lokakuu", "marraskuu", "joulukuu"]


class VisitorError(Exception):
    """Taulukkoa ei saatu luettua (ei jaettu, väärä id tai verkkovirhe)."""


@dataclass(frozen=True)
class Day:
    """Yhden päivän kävijät tunneittain (jo jaettu kahdella)."""

    day: date
    hours: tuple[float, ...]        # 24 arvoa, klo 0–23

    @property
    def visitors(self) -> float:
        return sum(self.hours)


def count(value: float) -> int:
    """Kävijämäärä näytettäväksi: puolikas pyöristetään ylöspäin (12,5 -> 13)."""
    return int(value + 0.5)


def num(value: float) -> str:
    """Luku tuhaterottimella: 1068 -> "1 068"."""
    return f"{count(value):,}".replace(",", " ")


# ------------------------------------------------------------------ #
# Haku ja jäsennys
# ------------------------------------------------------------------ #
def sheet_url(sheet_id: str, gid: str) -> str:
    return URL.format(id=sheet_id, gid=gid, query=quote(QUERY))


def parse_gviz(text: str) -> list[Day]:
    """Googlen gviz-vastaus ("google.visualization.Query.setResponse({...});") päiviksi.

    Päivämäärät tulevat muodossa "Date(2026,5,13)", jossa kuukausi alkaa nollasta.
    """
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise VisitorError("Taulukon vastaus ei ollut odotettua muotoa (onko taulukko jaettu linkillä?)")
    data = json.loads(text[start:end + 1])
    if data.get("status") != "ok":
        raise VisitorError(f"Taulukon luku epäonnistui: {data.get('errors') or data.get('status')}")
    days: list[Day] = []
    for row in data.get("table", {}).get("rows", []):
        cells = row.get("c") or []
        first = (cells[0] or {}).get("v") if cells else None
        m = re.match(r"Date\((\d+),(\d+),(\d+)", str(first or ""))
        if not m:
            continue
        y, mo, d = (int(x) for x in m.groups())
        hours = [float((c or {}).get("v") or 0) / 2 for c in cells[1:25]]
        hours += [0.0] * (24 - len(hours))
        days.append(Day(date(y, mo + 1, d), tuple(hours)))
    return sorted(days, key=lambda x: x.day)


async def fetch_days(http: "HttpClient", sheet_id: str, gid: str) -> list[Day]:
    """Hakee kaikki päivät taulukosta. Heittää VisitorError, jos haku ei onnistu."""
    try:
        text = await http.get_text(sheet_url(sheet_id, gid))
    except Exception as exc:  # noqa: BLE001 - verkkovirhe tai 404
        raise VisitorError(f"Kävijälaskurin taulukkoon ei saatu yhteyttä: {exc}") from exc
    return parse_gviz(text)


# ------------------------------------------------------------------ #
# Tilastot
# ------------------------------------------------------------------ #
def between(days: list[Day], start: date, end: date) -> list[Day]:
    """Päivät väliltä start–end (molemmat mukaan)."""
    return [d for d in days if start <= d.day <= end]


def total(days: list[Day]) -> float:
    return sum(d.visitors for d in days)


def busiest_day(days: list[Day]) -> Day | None:
    return max(days, key=lambda d: d.visitors, default=None)


def busiest_hour(days: list[Day]) -> int | None:
    """Tunti (0–23), jolloin jakson aikana kävi eniten pelaajia yhteensä."""
    sums = [sum(d.hours[h] for d in days) for h in range(24)]
    return sums.index(max(sums)) if days and max(sums) > 0 else None


def best_weekday(days: list[Day]) -> int | None:
    """Viikonpäivä (0 = ma), jona kävijöitä oli keskimäärin eniten."""
    groups: dict[int, list[float]] = {}
    for d in days:
        groups.setdefault(d.day.weekday(), []).append(d.visitors)
    if not groups:
        return None
    return max(groups, key=lambda w: sum(groups[w]) / len(groups[w]))


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly_totals(days: list[Day]) -> dict[date, float]:
    """Viikkojen (maanantai) kävijät."""
    out: dict[date, float] = {}
    for d in days:
        out[week_start(d.day)] = out.get(week_start(d.day), 0) + d.visitors
    return out


def monthly_totals(days: list[Day]) -> dict[tuple[int, int], float]:
    out: dict[tuple[int, int], float] = {}
    for d in days:
        key = (d.day.year, d.day.month)
        out[key] = out.get(key, 0) + d.visitors
    return out


def month_range(year: int, month: int) -> tuple[date, date]:
    first = date(year, month, 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    return first, nxt - timedelta(days=1)


def previous_week(today: date) -> tuple[date, date]:
    """Edellinen kokonainen viikko (ma–su)."""
    start = week_start(today) - timedelta(days=7)
    return start, start + timedelta(days=6)


def previous_month(today: date) -> tuple[int, int]:
    return (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)


def hour_text(hour: int) -> str:
    return f"klo {hour}–{hour + 1}"


def inessive(month: str) -> str:
    """"kesäkuu" -> "kesäkuussa"."""
    return month + "ssa"


def place_forms(course: str) -> tuple[str, str]:
    """Radan nimestä genetiivi ja inessiivi: "Ahonkylä Disc Golf" -> ("Ahonkylän", "Ahonkylässä")."""
    place = (course or "").split()[0] if (course or "").split() else "Kotirata"
    front = place[-1].lower() in "äöy" or not re.search(r"[aou]", place[-3:].lower())
    return place + "n", place + ("ssä" if front else "ssa")


# ------------------------------------------------------------------ #
# Raportit
# ------------------------------------------------------------------ #
@dataclass
class Report:
    """Raportin tiedot: teksti Discordiin ja Facebookiin sekä kuvan sisältö."""

    title: str                      # "Ahonkylän radan viikko 27"
    visitors: float                 # jakson kävijät
    bars: list[tuple[str, float]]   # pylväät: (nimi, kävijät)
    lines: list[str]                # tekstirivit isomman luvun jälkeen
    thanks: str                     # kiitosrivi
    filename: str                   # tarinan tiedostonimi
    headline: str = ""              # tekstin toinen rivi, esim. "Radalla kävi 812 kävijää."
    sub: str = "kävijää"            # kuvassa ison luvun alla

    @property
    def text(self) -> str:
        return "\n".join([self.title, self.headline or f"Radalla kävi {num(self.visitors)} kävijää.", *self.lines,
                          self.thanks])


def week_report(days: list[Day], start: date, course: str = "Ahonkylä") -> Report | None:
    """Viikon (ma–su, alkaa `start`) raportti. None, jos kävijöitä oli alle MIN_VISITORS.

    Esimerkki:
        Ahonkylän radan viikko 27
        Radalla kävi 812 kävijää.
        Vilkkain päivä: lauantai 4.7., 195 kävijää.
        Vilkkain hetki: klo 18–19.
        Edellisellä viikolla 1 068 kävijää.
        Kiitos kaikille radalla kävineille!
    """
    end = start + timedelta(days=6)
    week = between(days, start, end)
    visitors = total(week)
    if visitors < MIN_VISITORS:
        return None
    genitive, _ = place_forms(course)
    by_day = {d.day: d.visitors for d in week}
    bars = [(WEEKDAY_SHORT[i], by_day.get(start + timedelta(days=i), 0)) for i in range(7)]
    lines = []
    top = busiest_day(week)
    if top:
        lines.append(f"Vilkkain päivä: {WEEKDAY_NAMES[top.day.weekday()]} {day_month(top.day)}, {num(top.visitors)} kävijää.")
    hour = busiest_hour(week)
    if hour is not None:
        lines.append(f"Vilkkain hetki: {hour_text(hour)}.")
    earlier = {w: v for w, v in weekly_totals([d for d in days if d.day < start]).items()}
    if earlier and visitors > max(earlier.values()):
        lines.append("Uusi viikkoennätys!")
    else:
        prev = earlier.get(start - timedelta(days=7))
        if prev:
            lines.append(f"Edellisellä viikolla {num(prev)} kävijää.")
    week_no = start.isocalendar()[1]
    return Report(f"{genitive} radan viikko {week_no}", visitors, bars, lines,
                  "Kiitos kaikille radalla kävineille!", f"kavijat-viikko-{week_no}.png")


def month_report(days: list[Day], year: int, month: int, course: str = "Ahonkylä") -> Report | None:
    """Kuukauden raportti (laajempi). None, jos kävijöitä oli alle MIN_VISITORS.

    Esimerkki:
        Ahonkylän rata, heinäkuu 2026
        Kuukauden aikana radalla kävi 3 912 kävijää, keskimäärin 126 päivässä.
        Kesäkuussa kävijöitä oli 2 105.
        Vilkkain päivä: lauantai 4.7., 195 kävijää.
        Suosituin viikonpäivä: lauantai.
        Vilkkain kellonaika: klo 18–19.
        Kaudella 2026 tähän mennessä 6 017 kävijää.
        Kiitos, että pelaatte Ahonkylässä!
    """
    first, last = month_range(year, month)
    period = between(days, first, last)
    visitors = total(period)
    if visitors < MIN_VISITORS:
        return None
    genitive, inside = place_forms(course)
    # Pylväät viikoittain (kuun sisällä), esim. "vko 27"
    bars: dict[date, float] = {}
    for d in period:
        bars[week_start(d.day)] = bars.get(week_start(d.day), 0) + d.visitors
    average = num(visitors / len(period))
    lines = []
    py, pm = previous_month(first)
    prev = monthly_totals(days).get((py, pm))
    if prev:
        lines.append(f"{inessive(MONTHS[pm - 1]).capitalize()} kävijöitä oli {num(prev)}.")
    top = busiest_day(period)
    if top:
        lines.append(f"Vilkkain päivä: {WEEKDAY_NAMES[top.day.weekday()]} {day_month(top.day)}, {num(top.visitors)} kävijää.")
    wd = best_weekday(period)
    if wd is not None:
        lines.append(f"Suosituin viikonpäivä: {WEEKDAY_NAMES[wd]}.")
    hour = busiest_hour(period)
    if hour is not None:
        lines.append(f"Vilkkain kellonaika: {hour_text(hour)}.")
    season = total(between(days, date(year, 1, 1), last))
    if season > visitors:
        lines.append(f"Kaudella {year} tähän mennessä {num(season)} kävijää.")
    earlier = [v for (y, m), v in monthly_totals(days).items() if (y, m) < (year, month)]
    if earlier and visitors > max(earlier):
        lines.append("Uusi kuukausiennätys!")
    return Report(f"{genitive} rata, {MONTHS[month - 1]} {year}", visitors,
                  [(f"vko {w.isocalendar()[1]}", v) for w, v in sorted(bars.items())], lines,
                  f"Kiitos, että pelaatte {inside}!", f"kavijat-{year}-{month:02d}.png",
                  headline=f"Kuukauden aikana radalla kävi {num(visitors)} kävijää, keskimäärin {average} päivässä.",
                  sub=f"kävijää, keskimäärin {average} päivässä")


STALE_DAYS = 14             # näin vanha viimeisin tieto = laskuri talvitauolla, /rata näyttää kauden yhteenvedon


def season_days(days: list[Day], year: int) -> list[Day]:
    return [d for d in days if d.day.year == year]


def season_lines(days: list[Day], year: int) -> list[str]:
    """Kauden kohokohdat: vilkkain kuukausi ja viikko, ennätyspäivä, viikonpäivä ja kellonaika."""
    season = season_days(days, year)
    lines = []
    months = monthly_totals(season)
    if months:
        (_, m), v = max(months.items(), key=lambda kv: kv[1])
        lines.append(f"Vilkkain kuukausi: {MONTHS[m - 1]}, {num(v)} kävijää.")
    weeks = weekly_totals(season)
    if weeks:
        w, v = max(weeks.items(), key=lambda kv: kv[1])
        lines.append(f"Vilkkain viikko: vko {w.isocalendar()[1]}, {num(v)} kävijää.")
    top = busiest_day(season)
    if top:
        lines.append(f"Ennätyspäivä: {WEEKDAY_NAMES[top.day.weekday()]} {day_month(top.day)}, {num(top.visitors)} kävijää.")
    wd = best_weekday(season)
    if wd is not None:
        lines.append(f"Suosituin viikonpäivä: {WEEKDAY_NAMES[wd]}.")
    hour = busiest_hour(season)
    if hour is not None:
        lines.append(f"Vilkkain kellonaika: {hour_text(hour)}.")
    return lines


def season_report(days: list[Day], year: int, course: str = "Ahonkylä", ended: bool = True) -> Report | None:
    """Kauden yhteenveto (esim. talvella, kun laskuri on tauolla). None, jos kaudelta ei ole tietoja.

    Esimerkki:
        Ahonkylän radan kausi 2026
        Kaudella radalla kävi 9 222 kävijää (13.6.–30.9.).
        Vilkkain kuukausi: heinäkuu, 3 323 kävijää.
        Vilkkain viikko: vko 25, 1 068 kävijää.
        Ennätyspäivä: lauantai 4.7., 195 kävijää.
        Suosituin viikonpäivä: keskiviikko.
        Vilkkain kellonaika: klo 20–21.
        Kiitos kaudesta! Nähdään radalla keväällä.
    """
    season = season_days(days, year)
    visitors = total(season)
    if visitors < MIN_VISITORS:
        return None
    genitive, _ = place_forms(course)
    first, last = season[0].day, season[-1].day
    bars = [(MONTHS[m - 1].removesuffix("kuu"), v) for (_, m), v in sorted(monthly_totals(season).items())]
    return Report(f"{genitive} radan kausi {year}", visitors, bars, season_lines(days, year),
                  "Kiitos kaudesta! Nähdään radalla keväällä." if ended else "Kiitos kaikille radalla kävineille!",
                  f"kavijat-kausi-{year}.png",
                  headline=f"Kaudella radalla kävi {num(visitors)} kävijää ({day_month(first)}–{day_month(last)}).",
                  sub=f"kävijää kaudella {day_month(first)}–{day_month(last)}")


def status_text(days: list[Day], course: str = "Ahonkylä", today: date | None = None) -> str:
    """/rata: kävijälaskurin tilanne viimeisimmän tiedon mukaan.

    Kauden aikana (esimerkki):
        Ahonkylän kävijälaskuri, viimeisin tieto 30.9.2026
        Viimeisin päivä (ke 30.9.): 14 kävijää
        Viikko 40 (ma 28.9. alkaen): 41 kävijää
        Syyskuu: 1 204 kävijää
        Kausi 2026: 9 222 kävijää
        Ennätyspäivä: la 4.7.2026, 195 kävijää

    Jos viimeisin tieto on yli STALE_DAYS päivää vanha (rata kiinni, laskuri talvitauolla),
    näytetään kauden yhteenveto:
        Ahonkylän kävijälaskuri on talvitauolla (viimeisin tieto 30.9.2026).
        Kausi 2026: 9 222 kävijää (13.6.–30.9.), keskimäärin 90 päivässä.
        Vilkkain kuukausi: heinäkuu, 3 323 kävijää.
        ...
    """
    genitive, _ = place_forms(course)
    if not days:
        return f"{genitive} kävijälaskurin taulukossa ei ole vielä tietoja."
    last = days[-1]
    if today is not None and (today - last.day).days > STALE_DAYS:
        season = season_days(days, last.day.year)
        avg = total(season) / len(season)
        return "\n".join([
            f"{genitive} kävijälaskuri on talvitauolla (viimeisin tieto {day_month(last.day)}{last.day.year}).",
            f"Kausi {last.day.year}: {num(total(season))} kävijää ({day_month(season[0].day)}–{day_month(last.day)}), "
            f"keskimäärin {num(avg)} päivässä.",
            *season_lines(days, last.day.year),
        ])
    ws = week_start(last.day)
    first, _ = month_range(last.day.year, last.day.month)
    record = busiest_day(days)
    lines = [
        f"{genitive} kävijälaskuri, viimeisin tieto {day_month(last.day)}{last.day.year}",
        f"Viimeisin päivä ({WEEKDAY_SHORT[last.day.weekday()]} {day_month(last.day)}): {num(last.visitors)} kävijää",
        f"Viikko {ws.isocalendar()[1]} (ma {day_month(ws)} alkaen): {num(total(between(days, ws, last.day)))} kävijää",
        f"{MONTHS[last.day.month - 1].capitalize()}: {num(total(between(days, first, last.day)))} kävijää",
        f"Kausi {last.day.year}: {num(total(between(days, date(last.day.year, 1, 1), last.day)))} kävijää",
    ]
    if record:
        lines.append(f"Ennätyspäivä: {WEEKDAY_SHORT[record.day.weekday()]} {day_month(record.day)}{record.day.year}, "
                     f"{num(record.visitors)} kävijää")
    return "\n".join(lines)
