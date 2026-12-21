"""Säätilastot kelitervehdykseen: vuoden ennätykset ja kalenteripäivät.

Ennätys ("Ennusteen mukaan vuoden tuulisin päivä: …") lasketaan vertaamalla tämän päivän säätä
kuluvan kalenterivuoden aiempiin päiviin. Molemmat lasketaan samalla tavalla Suomen ajan
vuorokaudelta (keskiyöstä keskiyöhön) tunnin välein:

    tuulisin    suurin tunnin keskituuli (havainnoissa 10 min keskituuli tasatunnilta)
    kylmin      alin tuntilämpötila
    lämpimin    ylin tuntilämpötila
    sateisin    tuntisademäärien summa

Tämän päivän arvo = aamun havainnot + loppupäivän ennuste. Historia tallennetaan tietokantaan
(weather_days) ja täydennetään Ilmatieteen laitoksen tuntihavainnoista (fill_history): ensimmäisellä
kerralla koko vuosi, sen jälkeen puuttuvat päivät, joten botin katkot eivät jätä aukkoja.

Lämpötila ja tuuli tulevat WEATHER_PLACE-paikkakunnan lähimmältä asemalta (Ilmajoki -> Seinäjoki Pelmaa), sade WEATHER_RAIN_PLACE-
asemalta (Kauhava), koska Seinäjoen asema ei mittaa sadetta. Asemia ei mainita teksteissä.

Kalenteripäivät (vuoden lyhyin ja pisin päivä, päiväntasaukset, kellojen siirto) lasketaan
tässä, tekstit ovat sanontatiedostossa (sayings.py, osio [kalenteri]).
"""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

from .services.weather import fetch_hours, fetch_observation_hours

log = logging.getLogger(__name__)

MIN_DAYS = 45                 # ennätyksiä vasta, kun vuodelta on näin monta vertailupäivää (noin 14.2. alkaen)
MIN_HOURS = 18                # päivä kelpaa vertailuun, kun sille on vähintään näin monta tuntiarvoa
TODAY_MIN_HOURS = 20          # tämän päivän arvoon tarvitaan havainnot + ennuste vähintään näin monelta tunnilta
MARGIN = {"wind": 0.3, "tmin": 0.5, "tmax": 0.5, "rain": 0.5}   # ennätyksen pitää ylittyä näin selvästi
MIN_RAIN = 5.0                # sateisin päivä vain, jos sadetta tulee vähintään näin paljon (mm)
REFETCH_DAYS = 3              # näin tuoreet vajaat päivät haetaan uudelleen (havainnot voivat tulla viiveellä)
FETCH_PAUSE = 1.0             # s kyselyjen välissä täydennettäessä (kohtelias Ilmatieteen laitokselle)
CHUNK_DAYS = 7                # päivää yhdessä havaintokyselyssä (raja 168 tuntia)
OBS_PARAMS = "t2m,ws_10min"
RAIN_PARAMS = "r_1h"


@dataclass
class DayValues:
    day: date
    tmin: float | None = None
    tmax: float | None = None
    wind: float | None = None
    rain: float | None = None

    def row(self) -> tuple[str, float | None, float | None, float | None, float | None]:
        return (self.day.isoformat(), self.tmin, self.tmax, self.wind, self.rain)

    @classmethod
    def from_row(cls, r: tuple) -> DayValues:
        return cls(date.fromisoformat(r[0]), r[1], r[2], r[3], r[4])


# --------------------------------------------------------------------------- #
# Päivien arvot tunneista
# --------------------------------------------------------------------------- #
def day_values(day: date, temps: list[float], winds: list[float], rains: list[float] | None,
               min_hours: int = MIN_HOURS) -> DayValues:
    """Päivän arvot tuntiarvoista. Liian vähillä tunneilla arvo jää tyhjäksi (None)."""
    out = DayValues(day)
    if len(temps) >= min_hours:
        out.tmin, out.tmax = round(min(temps), 1), round(max(temps), 1)
    if len(winds) >= min_hours:
        out.wind = round(max(winds), 1)
    if rains is not None and len(rains) >= min_hours:
        out.rain = round(sum(v for v in rains if v > 0), 1)        # -1 = ei sadetta
    return out


def _by_day(obs: dict[datetime, dict[str, float]], name: str) -> dict[date, list[float]]:
    out: dict[date, list[float]] = {}
    for when, vals in obs.items():
        if name in vals and when.minute == 0:
            out.setdefault(when.date(), []).append(vals[name])
    return out


async def fill_history(http, db, place: str, rain_place: str, now: datetime, tz: ZoneInfo,
                       pause: float = FETCH_PAUSE) -> int:
    """Hakee kuluvan vuoden puuttuvat päivät eiliseen asti. Palauttaa tallennettujen päivien määrän."""
    today = now.date()
    first, last = date(today.year, 1, 1), today - timedelta(days=1)
    if last < first:
        return 0
    have = {r[0]: r for r in await db.weather_days(first.isoformat(), last.isoformat())}
    fresh = today - timedelta(days=REFETCH_DAYS)
    missing = []
    d = first
    while d <= last:
        r = have.get(d.isoformat())
        if r is None or (d >= fresh and any(v is None for v in r[1:])):
            missing.append(d)
        d += timedelta(days=1)
    saved = 0
    for chunk in _runs(missing, CHUNK_DAYS):
        start = datetime.combine(chunk[0], time(0), tz)
        end = datetime.combine(chunk[-1], time(23), tz)
        obs = await fetch_observation_hours(http, place, start, end, tz, OBS_PARAMS)
        await asyncio.sleep(pause)
        rain = await fetch_observation_hours(http, rain_place, start, end, tz, RAIN_PARAMS)
        await asyncio.sleep(pause)
        temps, winds, rains = _by_day(obs, "t2m"), _by_day(obs, "ws_10min"), _by_day(rain, "r_1h")
        rows = [day_values(d, temps.get(d, []), winds.get(d, []), rains.get(d, [])).row() for d in chunk]
        await db.save_weather_days(rows)
        saved += len(rows)
    if saved:
        log.info("Säähistoria täydennetty: %d päivää", saved)
    return saved


def _runs(days: list[date], size: int) -> list[list[date]]:
    """Peräkkäiset päivät enintään `size` päivän paloihin."""
    out: list[list[date]] = []
    for d in days:
        if out and (d - out[-1][-1]).days == 1 and len(out[-1]) < size:
            out[-1].append(d)
        else:
            out.append([d])
    return out


async def today_values(http, place: str, rain_place: str, now: datetime, tz: ZoneInfo) -> DayValues:
    """Tämän päivän arvot: havainnot keskiyöstä tähän asti, loppupäivä ennusteesta (samat asemat kuin historiassa)."""
    day = now.date()
    midnight = datetime.combine(day, time(0), tz)
    end = midnight + timedelta(hours=23)
    temps: dict[int, float] = {}
    winds: dict[int, float] = {}
    rains: dict[int, float] = {}
    if now > midnight + timedelta(hours=1):
        obs = await fetch_observation_hours(http, place, midnight, now, tz, OBS_PARAMS)
        rain = await fetch_observation_hours(http, rain_place, midnight, now, tz, RAIN_PARAMS)
        for when, vals in obs.items():
            if when.date() == day and when.minute == 0:
                if "t2m" in vals:
                    temps[when.hour] = vals["t2m"]
                if "ws_10min" in vals:
                    winds[when.hour] = vals["ws_10min"]
        for when, vals in rain.items():
            if when.date() == day and when.minute == 0 and "r_1h" in vals:
                rains[when.hour] = vals["r_1h"]
    fc = (await fetch_hours(http, place, now, end, tz)).get(day, [])
    for h in fc:
        if h.temperature is not None:
            temps.setdefault(h.hour, h.temperature)
        if h.wind is not None:
            winds.setdefault(h.hour, h.wind)
    for h in (await fetch_hours(http, rain_place, now, end, tz)).get(day, []):
        rains.setdefault(h.hour, h.precipitation)
    return day_values(day, list(temps.values()), list(winds.values()), list(rains.values()), TODAY_MIN_HOURS)


# --------------------------------------------------------------------------- #
# Ennätysrivi
# --------------------------------------------------------------------------- #
def _num(v: float, sign: bool = False) -> str:
    text = f"{abs(v):.1f}".replace(".", ",")
    if sign:
        return ("−" if v < 0 else "+" if v > 0 else "") + text
    return text


def _short(d: date) -> str:
    return f"{d.day}.{d.month}."


def record_line(today: DayValues, history: list[DayValues], min_days: int = MIN_DAYS) -> str:
    """Yksi rivi, jos tänään on (ennusteen mukaan) vuoden tuulisin, kylmin, lämpimin tai sateisin päivä.

    `history` = kuluvan vuoden aiemmat päivät. Tyhjä, jos ennätystä ei tule tai vertailupäiviä on liian vähän.
    """
    past = [h for h in history if h.day.year == today.day.year and h.day < today.day]

    def best(attr: str, low: bool = False) -> DayValues | None:
        vals = [h for h in past if getattr(h, attr) is not None]
        if len(vals) < min_days:
            return None
        return (min if low else max)(vals, key=lambda h: (getattr(h, attr), h.day.toordinal() * (1 if low else -1)))

    if today.wind is not None and (b := best("wind")) and today.wind > b.wind + MARGIN["wind"]:
        return (f"Ennusteen mukaan vuoden tuulisin päivä: tuulta {_num(today.wind)} m/s "
                f"(edellinen {_num(b.wind)} m/s {_short(b.day)}).")
    if today.tmin is not None and (b := best("tmin", low=True)) and today.tmin < b.tmin - MARGIN["tmin"]:
        return (f"Ennusteen mukaan vuoden kylmin päivä: {_num(today.tmin, True)} °C "
                f"(edellinen {_num(b.tmin, True)} °C {_short(b.day)}).")
    if today.tmax is not None and (b := best("tmax")) and today.tmax > b.tmax + MARGIN["tmax"]:
        return (f"Ennusteen mukaan vuoden lämpimin päivä: {_num(today.tmax, True)} °C "
                f"(edellinen {_num(b.tmax, True)} °C {_short(b.day)}).")
    if (today.rain is not None and today.rain >= MIN_RAIN and (b := best("rain"))
            and today.rain > b.rain + MARGIN["rain"]):
        return (f"Ennusteen mukaan vuoden sateisin päivä: sadetta {_num(today.rain)} mm "
                f"(edellinen {_num(b.rain)} mm {_short(b.day)}).")
    return ""


# --------------------------------------------------------------------------- #
# Kalenteripäivät: päivänseisaukset, päiväntasaukset ja kellojen siirto
# --------------------------------------------------------------------------- #
# Jean Meeus, Astronomical Algorithms (2. painos), luku 27: vuodet 2000–3000, tarkkuus noin minuutti.
_JDE0 = {
    3: (2451623.80984, 365242.37404, 0.05169, -0.00411, -0.00057),
    6: (2451716.56767, 365241.62603, 0.00325, 0.00888, -0.00030),
    9: (2451810.21715, 365242.01767, -0.11575, 0.00337, 0.00078),
    12: (2451900.05952, 365242.74049, -0.06223, -0.00823, 0.00032),
}
_TERMS = (
    (485, 324.96, 1934.136), (203, 337.23, 32964.467), (199, 342.08, 20.186), (182, 27.85, 445267.112),
    (156, 73.14, 45036.886), (136, 171.52, 22518.443), (77, 222.54, 65928.934), (74, 296.72, 3034.906),
    (70, 243.58, 9037.513), (58, 119.81, 33718.147), (52, 297.17, 150.678), (50, 21.02, 2281.226),
    (45, 247.54, 29929.562), (44, 325.15, 31555.956), (29, 60.93, 4443.417), (18, 155.12, 67555.328),
    (17, 288.79, 4562.452), (16, 198.04, 62894.029), (14, 199.76, 31436.921), (12, 95.39, 14577.848),
    (12, 287.11, 31931.756), (12, 320.81, 34777.259), (9, 227.73, 1222.114), (8, 15.45, 16859.074),
)


def season_start(year: int, month: int) -> datetime:
    """Kevätpäiväntasaus (month=3), kesäpäivänseisaus (6), syyspäiväntasaus (9) tai talvipäivänseisaus (12), UTC."""
    y = (year - 2000) / 1000
    a, b, c, d, e = _JDE0[month]
    jde0 = a + b * y + c * y ** 2 + d * y ** 3 + e * y ** 4
    t = (jde0 - 2451545.0) / 36525
    w = math.radians(35999.373 * t - 2.47)
    dl = 1 + 0.0334 * math.cos(w) + 0.0007 * math.cos(2 * w)
    s = sum(a_ * math.cos(math.radians(b_ + c_ * t)) for a_, b_, c_ in _TERMS)
    jde = jde0 + 0.00001 * s / dl - 69 / 86400          # TT -> UT (ΔT noin 69 s)
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(days=jde - 2440587.5)


CALENDAR_KEYS = ("lyhyin_paiva", "pisin_paiva", "kevatpaivantasaus", "syyspaivantasaus",
                 "kesaaika_huomenna", "kesaaika_tanaan", "talviaika_huomenna", "talviaika_tanaan")


def _offset(d: date, tz: tzinfo) -> timedelta:
    return datetime.combine(d, time(12), tz).utcoffset() or timedelta(0)


def calendar_keys(day: date, tz: tzinfo) -> list[str]:
    """Päivän kalenteritapahtumat (CALENDAR_KEYS): päivänseisaus tai -tasaus Suomen aikaa ja kellojen siirto.

    Kellot siirtyvät yöllä: lauantaina "huomenna" (ensi yönä), sunnuntaina "tänään" (yöllä).
    """
    keys = []
    for month, key in ((12, "lyhyin_paiva"), (6, "pisin_paiva"), (3, "kevatpaivantasaus"), (9, "syyspaivantasaus")):
        if day.month == month and season_start(day.year, month).astimezone(tz).date() == day:
            keys.append(key)
    today, before, after = _offset(day, tz), _offset(day - timedelta(days=1), tz), _offset(day + timedelta(days=1), tz)
    if after > today:
        keys.append("kesaaika_huomenna")
    elif after < today:
        keys.append("talviaika_huomenna")
    if today > before:
        keys.append("kesaaika_tanaan")
    elif today < before:
        keys.append("talviaika_tanaan")
    return keys


def daylight_text(day: date, lat: float, lng: float, tz: tzinfo) -> str:
    """Valoisan ajan pituus, esim. "4 h 49 min". Tyhjä kaamoksessa ja yöttömänä yönä."""
    from .services.sun import sunrise, sunset

    up, down = sunrise(day, lat, lng, tz), sunset(day, lat, lng, tz)
    if up is None or down is None:
        return ""
    minutes = round((down - up).total_seconds() / 60)
    return f"{minutes // 60}\u00a0h {minutes % 60}\u00a0min".replace(" ", "\u00a0")   # ei rivitystä luvun keskeltä
