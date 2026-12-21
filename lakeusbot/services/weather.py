"""Sääennuste Ilmatieteen laitoksen avoimesta datasta (opendata.fmi.fi).

Rajapinta on maksuton eikä vaadi tunnuksia. Käytetään "simple"-muotoista
WFS-kyselyä, joka palauttaa jokaisen (aika, suure, arvo) -rivin omana
elementtinään:

    <BsWfs:BsWfsElement>
      <BsWfs:Time>2026-12-04T12:00:00Z</BsWfs:Time>
      <BsWfs:ParameterName>Temperature</BsWfs:ParameterName>
      <BsWfs:ParameterValue>3.4</BsWfs:ParameterValue>
    </BsWfs:BsWfsElement>

Botti käyttää ennustetta kelitervehdykseen, viikko- ja viikonloppuennusteeseen (day_forecasts)
ja vuoden ennätyksiin (weather_stats.py). Tietolähde mainitaan tarinassa (Ilmatieteen laitos, CC BY 4.0).
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .http import HttpClient

FMI_URL = "https://opendata.fmi.fi/wfs"
STORED_QUERY = "fmi::forecast::edited::weather::scandinavia::point::simple"
PARAMETERS = "Temperature,WindSpeedMS,Precipitation1h,WeatherSymbol3"

# WeatherSymbol3: Ilmatieteen laitoksen sääsymbolit (1 selkeää … 92 sumua)
SYMBOLS = {
    1: "selkeää", 2: "puolipilvistä", 3: "pilvistä",
    21: "heikkoja sadekuuroja", 22: "sadekuuroja", 23: "voimakkaita sadekuuroja",
    31: "heikkoa vesisadetta", 32: "vesisadetta", 33: "voimakasta vesisadetta",
    41: "heikkoja lumikuuroja", 42: "lumikuuroja", 43: "voimakkaita lumikuuroja",
    51: "heikkoa lumisadetta", 52: "lumisadetta", 53: "voimakasta lumisadetta",
    61: "ukkoskuuroja", 62: "voimakkaita ukkoskuuroja", 63: "ukkosta", 64: "voimakasta ukkosta",
    71: "heikkoja räntäkuuroja", 72: "räntäkuuroja", 73: "voimakkaita räntäkuuroja",
    81: "heikkoa räntäsadetta", 82: "räntäsadetta", 83: "voimakasta räntäsadetta",
    91: "utua", 92: "sumua",
}
DRY_SYMBOLS = {1, 2, 3, 91, 92}
# Lyhyet nimet tuntiennusteen sarakkeisiin (symbolin kymmenluvun mukaan)
SHORT = {0: "", 1: "selkeää", 2: "kuuroja", 3: "sadetta", 4: "lumikuuroja", 5: "lumisadetta",
         6: "ukkosta", 7: "räntää", 8: "räntää", 9: "sumua"}
FORECAST_HOURS = (9, 12, 15, 18)


@dataclass(frozen=True)
class WeatherLimits:
    """Kelitervehdyksen rajat (.env: WEATHER_*). Muuta näitä, jos haluat tervehdyksen eri säällä."""

    min_temp: float = -15.0          # kylmempänä ei tervehdystä
    max_wind: float = 12.0           # näin kova tuuli tai kovempi: myrsky, "älä lähde radalle"
    calm_wind: float = 5.0           # tätä heikompi tuuli on "tyyntä" (loistava keli)
    perfect_wind: float = 4.0        # täydellinen keli: tuuli alle tämän ...
    perfect_temp: float = 20.0       # ... vähintään tämä lämpötila ja aurinkoista
    rough_wind: float = 8.0          # näin kova tuuli tai kovempi: paska keli (tuulista)
    frost_temp: float = -5.0         # tätä kylmempi pouta: pakkaskeli
    hot_temp: float = 30.0           # tätä lämpimämpi: hellekeli
    cold_rain_temp: float = 3.0      # sade tätä kylmemmällä on koleaa: paska keli


# Kelin tasot (Juho 8.12.2026). None = ei tervehdystä (kylmempää kuin min_temp).
#   taydellinen  aurinkoista, vähintään +20 °C ja lähes tyyntä
#   loistava     poutaa ja tyyntä, −5 … +30 °C                         (case 1)
#   pakkanen     poutaa, mutta kylmempää kuin −5 °C
#   helle        poutaa ja kuumempaa kuin +30 °C
#   tuulinen     poutaa, tuulta 5–8 m/s
#   sumu         sumua tai utua
#   lumi         vain lumisadetta tai -kuuroja, ei kovaa tuulta
#   epavakaa     kuuroja tai sadetta osan päivää                      (case 2)
#   paska        räntää, sadetta suurimman osan päivää, kylmä sade
#                tai kova tuuli 8–12 m/s                                (case 3)
#   myrsky       ukkosta tai tuulta 12 m/s tai enemmän                 (case 4)
LEVELS = ("taydellinen", "loistava", "pakkanen", "helle", "tuulinen", "sumu", "lumi", "epavakaa", "paska", "myrsky")
NEXT_SLOTS, NEXT_STEP, FIRST_HOUR = 5, 2, 9     # tuntiennuste videossa: 5 aikaa 2 h välein, aikaisintaan klo 9


@dataclass
class Hour:
    """Yhden tunnin ennuste (paikallista aikaa)."""

    hour: int
    temperature: float | None = None
    wind: float | None = None
    symbol: int | None = None
    precipitation: float = 0.0          # sademäärä mm/h

    @property
    def short(self) -> str:
        s = self.symbol or 0
        if s in (1, 2, 3):
            return ("selkeää", "puolipilvistä", "pilvistä")[s - 1]
        return SHORT.get(s // 10, "")


@dataclass
class Forecast:
    place: str
    temperature: float | None = None   # päivän ylin lämpötila °C (klo 9–18)
    wind: float | None = None          # suurin keskituuli m/s
    precipitation: float = 0.0         # sademäärä yhteensä mm
    symbol: int | None = None          # päivän "pahin" sääsymboli
    hours: list[Hour] = field(default_factory=list)   # päivän tuntiennusteet (koko päivä)
    span: tuple[int, int] = (9, 18)    # tunnit, joilta yhteenveto on laskettu (valoisa aika)

    def hours_at(self, wanted: tuple[int, ...] = FORECAST_HOURS) -> list[Hour]:
        """Valitut tunnit (esim. klo 9, 12, 15, 18). Jos tasatuntia ei ole, otetaan lähin tunnin sisältä."""
        out: list[Hour] = []
        for w in wanted:
            near = [h for h in self.hours if abs(h.hour - w) <= 1 and h not in out]
            if near:
                out.append(min(near, key=lambda h: abs(h.hour - w)))
        return out

    def next_hours(self, now: datetime | None = None, slots: int = NEXT_SLOTS, step: int = NEXT_STEP) -> list[Hour]:
        """Tuntiennuste videoon: seuraavat `slots` kellonaikaa `step` tunnin välein.

        Alkaa seuraavasta tasatunnista, aikaisintaan klo 9 (ilman `now`:ta klo 9:stä).
        Jos tasatuntia ei ole datassa, otetaan lähin tunnin sisältä.
        """
        start = max(FIRST_HOUR, now.hour + 1) if now is not None else FIRST_HOUR
        return self.hours_at(tuple(range(start, 24, step))[:slots])

    @property
    def description(self) -> str:
        return SYMBOLS.get(self.symbol or 0, "")

    @property
    def is_dry(self) -> bool:
        if self.symbol is not None:
            return self.symbol in DRY_SYMBOLS
        return self.precipitation < 0.3

    def level(self, limits: WeatherLimits | None = None) -> str | None:
        """Kelin taso kelitervehdykseen (LEVELS) tai None, jos tervehdystä ei tehdä (liian kylmä).

        Tasot katsotaan valoisan ajan tunneilta (span): räntä tai sade suurimman osan päivää on
        "paska keli", muutama kuuro "epävakaista".
        """
        lim = limits or WeatherLimits()
        wind = self.wind if self.wind is not None else 0.0
        temp = self.temperature
        start, end = self.span
        symbols = [h.symbol for h in self.hours if start <= h.hour <= end and h.symbol is not None]
        if not symbols and self.symbol is not None:
            symbols = [self.symbol]
        if temp is not None and temp < lim.min_temp:
            return None
        if wind >= lim.max_wind or any(61 <= s <= 64 for s in symbols):
            return "myrsky"
        wet = [s for s in symbols if s not in DRY_SYMBOLS]
        if wet or (not symbols and self.precipitation >= 0.3):
            if wet and all(41 <= s <= 53 for s in wet) and wind < lim.rough_wind:
                return "lumi"
            sleet = any(71 <= s <= 83 for s in wet)
            mostly = len(wet) * 2 >= max(len(symbols), 1)
            cold = temp is not None and temp <= lim.cold_rain_temp
            if sleet or mostly or cold or wind >= lim.rough_wind:
                return "paska"
            return "epavakaa"
        if wind >= lim.rough_wind:
            return "paska"
        if temp is not None and temp > lim.hot_temp:
            return "helle"
        if (self.symbol == 1 and wind < lim.perfect_wind and temp is not None and temp >= lim.perfect_temp):
            return "taydellinen"
        if wind >= lim.calm_wind:
            return "tuulinen"
        if temp is not None and temp < lim.frost_temp:
            return "pakkanen"
        if symbols and sum(s in (91, 92) for s in symbols) * 2 >= len(symbols):
            return "sumu"
        return "loistava"

    def window(self, start: int, end: int) -> "Forecast":
        """Yhteenveto vain tunneilta start…end (esim. valoisa aika, jolloin heitetään).

        Tuntiennuste ja päivän kulku säilyvät koko päivältä. Jos väliltä ei ole tietoja, palauttaa itsensä.
        """
        if not any(start <= h.hour <= end for h in self.hours):
            return self
        return _aggregate(self.place, self.hours, start, end)

    @property
    def day_course(self) -> str:
        """Päivän kulku sanoina, esim. "Aamupäivällä ja päivällä on aurinkoista, illasta alkaa satamaan."

        Vuorokauden osat (DAY_PARTS), joiden sää on sama, yhdistetään. Osan sää on sen huonoin tunti.
        """
        segments: list[tuple[str, list[int]]] = []      # (sää, osien indeksit)
        for i, (_, _, start, end) in enumerate(DAY_PARTS):
            symbol = _worst_symbol([h.symbol for h in self.hours if start <= h.hour < end and h.symbol is not None])
            if symbol is None:
                continue
            cond = _condition(symbol)
            if segments and segments[-1][0] == cond:
                segments[-1][1].append(i)
            else:
                segments.append((cond, [i]))
        if not segments:
            return ""
        if len(segments) == 1:
            return _ALL_DAY[segments[0][0]] if len(segments[0][1]) > 1 else ""
        cond, idx = segments[0]
        names = [DAY_PARTS[idx[0]][0]] + [DAY_PARTS[i][0].lower() for i in idx[1:]]
        first = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " ja " + names[-1]
        out = [f"{first} {_FIRST[cond]}"]
        out += [_LATER[c].format(DAY_PARTS[ix[0]][1]) for c, ix in segments[1:]]
        return ", ".join(out) + "."

    @property
    def summary(self) -> str:
        parts = []
        if self.temperature is not None:
            parts.append(f"{round(self.temperature) + 0:+d} °C")
        if self.description and not self.day_course:      # päivän kulku kertoo sään tarkemmin
            parts.append(self.description)
        if self.wind is not None:
            parts.append(f"tuulta {self.wind:.0f} m/s")
        return ", ".join(parts)


def _iso(t: datetime) -> str:
    return t.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


def forecast_url(place: str, latlon: tuple[float, float] | None = None,
                 start: datetime | None = None, end: datetime | None = None) -> str:
    """Kyselyn osoite. Koordinaatit (esim. radan sijainti) ovat tarkempia kuin paikkakunnan nimi.

    Ilman `start`/`end`:iä Ilmatieteen laitos antaa vain noin kaksi vuorokautta; monen päivän
    ennusteeseen (day_forecasts) annetaan väli itse.
    """
    where = {"latlon": f"{latlon[0]:.4f},{latlon[1]:.4f}"} if latlon else {"place": place}
    span = {}
    if start is not None:
        span["starttime"] = _iso(start)
    if end is not None:
        span["endtime"] = _iso(end)
    return FMI_URL + "?" + urlencode({
        "service": "WFS", "version": "2.0.0", "request": "getFeature",
        "storedquery_id": STORED_QUERY, **where, "parameters": PARAMETERS, "timestep": "60", **span,
    })


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_forecast(xml_text: str, place: str, day: datetime, tz: ZoneInfo) -> Forecast:
    """Poimii päivän `day` päivänvalotuntien (9–18) ennusteen."""
    root = ET.fromstring(xml_text)
    values: dict[str, list[float]] = {}
    by_hour: dict[int, Hour] = {}
    for el in root.iter():
        if _local_name(el.tag) != "BsWfsElement":
            continue
        fields = {_local_name(c.tag): (c.text or "").strip() for c in el}
        try:
            when = datetime.fromisoformat(fields["Time"].replace("Z", "+00:00")).astimezone(tz)
            value = float(fields["ParameterValue"])
        except (KeyError, ValueError):
            continue
        if when.date() != day.date() or math.isnan(value):
            continue
        name = fields.get("ParameterName", "")
        h = by_hour.setdefault(when.hour, Hour(when.hour))    # tuntiennuste koko päivältä
        if name == "Temperature":
            h.temperature = value
        elif name == "WindSpeedMS":
            h.wind = value
        elif name == "WeatherSymbol3":
            h.symbol = int(value)
        elif name == "Precipitation1h":
            h.precipitation = value
        if 9 <= when.hour <= 18:                               # päivän yhteenveto vain päivänvalotunneilta
            values.setdefault(name, []).append(value)

    return _aggregate(place, [by_hour[k] for k in sorted(by_hour)], 9, 18)


def _worst_symbol(ints: list[int]) -> int | None:
    """Huonoin sää: sadesymbolit ovat suurempia lukuja kuin poutasymbolit (utu/sumu 91–92 ohitetaan,
    jos muuta on tarjolla)."""
    if not ints:
        return None
    wet = [s for s in ints if s not in DRY_SYMBOLS]
    clear = [s for s in ints if s < 90]
    return max(wet or clear or ints)


def _aggregate(place: str, hours: list[Hour], start: int, end: int) -> Forecast:
    """Yhteenveto tunneilta start…end (molemmat mukana). Tuntiennuste `hours` säilyy koko päivältä."""
    span = [h for h in hours if start <= h.hour <= end]
    fc = Forecast(place=place, hours=list(hours), span=(start, end))
    temps = [h.temperature for h in span if h.temperature is not None]
    winds = [h.wind for h in span if h.wind is not None]
    fc.temperature = max(temps) if temps else None
    fc.wind = max(winds) if winds else None
    fc.precipitation = sum(h.precipitation for h in span)
    fc.symbol = _worst_symbol([h.symbol for h in span if h.symbol is not None])
    return fc


# Päivän kulku: vuorokauden osat (alkutunti, loppu ilman), adessiivi ja elatiivi
DAY_PARTS = (("Aamupäivällä", "aamupäivästä", 9, 12), ("Päivällä", "päivästä", 12, 15),
             ("Iltapäivällä", "iltapäivästä", 15, 18), ("Illalla", "illasta", 18, 24))


def _condition(symbol: int) -> str:
    if symbol in (1, 2):
        return "aurinko"
    if symbol in (3, 91, 92):
        return "pilvi"
    return {2: "sade", 3: "sade", 4: "lumi", 5: "lumi", 6: "ukkonen", 7: "räntä", 8: "räntä"}.get(symbol // 10, "pilvi")


# (ensimmäinen jakso: "Aamupäivällä on aurinkoista", myöhempi: "illasta alkaa satamaan")
_FIRST = {"aurinko": "on aurinkoista", "pilvi": "on pilvistä", "sade": "sataa", "lumi": "sataa lunta",
          "räntä": "sataa räntää", "ukkonen": "ukkostaa"}
_LATER = {"aurinko": "{} alkaen aurinkoista", "pilvi": "{} alkaen pilvistä", "sade": "{} alkaa satamaan",
          "lumi": "{} alkaa sataa lunta", "räntä": "{} alkaa sataa räntää", "ukkonen": "{} alkaen ukkosta"}
_ALL_DAY = {"aurinko": "Aurinkoista koko päivän.", "pilvi": "Pilvistä koko päivän.", "sade": "Sadetta koko päivän.",
            "lumi": "Lumisadetta koko päivän.", "räntä": "Räntää koko päivän.", "ukkonen": "Ukkosta koko päivän."}


async def fetch_forecast(http: HttpClient, place: str, day: datetime, tz: ZoneInfo,
                         latlon: tuple[float, float] | None = None) -> Forecast:
    """Hakee päivän ennusteen. Virhetilanteessa nostaa FetchError/ValueError (ET.ParseError)."""
    text = await http.get_text(forecast_url(place, latlon))
    return parse_forecast(text, place, day, tz)


# --------------------------------------------------------------------------- #
# Havainnot: millainen sää kisan aikana oli (viikkariraportti)
# --------------------------------------------------------------------------- #
OBS_QUERY = "fmi::observations::weather::simple"
OBS_PARAMETERS = "t2m,ws_10min,r_1h"      # lämpötila, 10 min keskituuli, tunnin sademäärä


@dataclass
class Observation:
    """Havaittu sää aikaväliltä (lähin sääasema paikkakunnalla)."""

    temperature: float | None = None   # keskilämpötila °C
    wind: float | None = None          # suurin keskituuli m/s
    precipitation: float | None = 0.0  # sademäärä yhteensä mm, None = asema ei mittaa sadetta

    @property
    def rained(self) -> bool:
        return self.precipitation is not None and self.precipitation >= 0.3


def observation_url(place: str, start: datetime, end: datetime, parameters: str = OBS_PARAMETERS) -> str:
    """Havaintokysely tunnin välein. Paikkakunnan nimellä haetaan lähin sääasema.

    Ilmatieteen laitos antaa tuntihavaintoja enintään 168 tunnin väliltä kerralla."""
    return FMI_URL + "?" + urlencode({
        "service": "WFS", "version": "2.0.0", "request": "getFeature",
        "storedquery_id": OBS_QUERY, "place": place, "parameters": parameters,
        "starttime": _iso(start), "endtime": _iso(end), "timestep": "60",
    })


def parse_observation(xml_text: str) -> Observation | None:
    """Poimii havainnot. None, jos lämpötilaa ei ole (asema ei vastannut)."""
    root = ET.fromstring(xml_text)
    values: dict[str, list[float]] = {}
    for el in root.iter():
        if _local_name(el.tag) != "BsWfsElement":
            continue
        fields = {_local_name(c.tag): (c.text or "").strip() for c in el}
        try:
            value = float(fields["ParameterValue"])
        except (KeyError, ValueError):
            continue
        if not math.isnan(value):
            values.setdefault(fields.get("ParameterName", ""), []).append(value)
    temps = values.get("t2m", [])
    if not temps:
        return None
    winds = values.get("ws_10min", [])
    rain = values.get("r_1h", [])          # -1 = ei sadetta; tyhjä = asema ei mittaa sadetta (esim. Seinäjoki)
    return Observation(temperature=sum(temps) / len(temps), wind=max(winds) if winds else None,
                       precipitation=sum(v for v in rain if v > 0) if rain else None)


async def fetch_observation(http: HttpClient, place: str, start: datetime, end: datetime) -> Observation | None:
    """Hakee havainnot väliltä start–end. Virhetilanteessa nostaa FetchError/ValueError (ET.ParseError)."""
    return parse_observation(await http.get_text(observation_url(place, start, end)))


# --------------------------------------------------------------------------- #
# Tunnit päivittäin: monen päivän ennuste (viikko ja viikonloppu) ja havainnot tilastoihin
# --------------------------------------------------------------------------- #
def parse_hours(xml_text: str, tz: ZoneInfo) -> dict[date, list[Hour]]:
    """Ennusteen kaikki tunnit paikallisen päivän mukaan ryhmiteltyinä (tunnit järjestyksessä)."""
    root = ET.fromstring(xml_text)
    by_key: dict[tuple[date, int], Hour] = {}
    for el in root.iter():
        if _local_name(el.tag) != "BsWfsElement":
            continue
        fields = {_local_name(c.tag): (c.text or "").strip() for c in el}
        try:
            when = datetime.fromisoformat(fields["Time"].replace("Z", "+00:00")).astimezone(tz)
            value = float(fields["ParameterValue"])
        except (KeyError, ValueError):
            continue
        if math.isnan(value):
            continue
        h = by_key.setdefault((when.date(), when.hour), Hour(when.hour))
        name = fields.get("ParameterName", "")
        if name == "Temperature":
            h.temperature = value
        elif name == "WindSpeedMS":
            h.wind = value
        elif name == "WeatherSymbol3":
            h.symbol = int(value)
        elif name == "Precipitation1h":
            h.precipitation = value
    out: dict[date, list[Hour]] = {}
    for (d, _), h in sorted(by_key.items()):
        out.setdefault(d, []).append(h)
    return out


async def fetch_hours(http: HttpClient, place: str, start: datetime, end: datetime, tz: ZoneInfo,
                      latlon: tuple[float, float] | None = None) -> dict[date, list[Hour]]:
    """Ennusteen tunnit väliltä start–end päivittäin. Virhetilanteessa nostaa FetchError/ValueError."""
    return parse_hours(await http.get_text(forecast_url(place, latlon, start, end)), tz)


DAY_HOURS = (9, 21)          # päivän sää ja tuuli viikkoennusteessa: heittoaika klo 9–21


@dataclass
class DayForecast:
    """Yhden päivän ennuste viikko- ja viikonloppuennusteeseen.

    Lämpötilat ja sademäärä koko vuorokaudelta (siltä osin kuin ennustetta on), tuuli ja sää
    heittoajalta klo 9–21. Taso (level) lasketaan samoin kuin kelitervehdyksessä.
    """

    day: date
    tmin: float | None
    tmax: float | None
    wind: float | None
    precipitation: float
    symbol: int | None
    level: str | None
    hours: int                     # montako tuntia ennustetta päivälle oli

    @property
    def weather_word(self) -> str:
        """Sää sanana: "sadetta", "lunta", "räntää", "ukkosta" tai poutasää ("pilvistä" …)."""
        s = self.symbol
        if s is None:
            return ""
        if s in (1, 2, 3):
            return ("selkeää", "puolipilvistä", "pilvistä")[s - 1]
        if s in (91, 92):
            return "sumua"
        return {2: "sadetta", 3: "sadetta", 4: "lunta", 5: "lunta", 6: "ukkosta", 7: "räntää",
                8: "räntää"}.get(s // 10, "")

    @property
    def wet(self) -> bool:
        return self.symbol is not None and self.symbol not in DRY_SYMBOLS


def day_forecasts(hours_by_day: dict[date, list[Hour]], days: list[date], place: str,
                  limits: WeatherLimits | None = None) -> list[DayForecast]:
    """Päivien ennusteet annetuille päiville (päivä jää pois, jos sille ei ole yhtään tuntia)."""
    out: list[DayForecast] = []
    start, end = DAY_HOURS
    for d in days:
        hours = hours_by_day.get(d) or []
        if not hours:
            continue
        temps = [h.temperature for h in hours if h.temperature is not None]
        play = [h for h in hours if start <= h.hour <= end] or hours
        winds = [h.wind for h in play if h.wind is not None]
        fc = _aggregate(place, hours, start, end) if any(start <= h.hour <= end for h in hours) else \
            _aggregate(place, hours, 0, 23)
        out.append(DayForecast(
            day=d, tmin=min(temps) if temps else None, tmax=max(temps) if temps else None,
            wind=max(winds) if winds else None, precipitation=sum(h.precipitation for h in hours),
            symbol=_worst_symbol([h.symbol for h in play if h.symbol is not None]),
            level=fc.level(limits), hours=len(hours)))
    return out


def parse_observation_hours(xml_text: str, tz: ZoneInfo) -> dict[datetime, dict[str, float]]:
    """Tuntihavainnot: {paikallinen tasatunti: {suure: arvo}}. Puuttuvat (NaN) arvot jätetään pois."""
    root = ET.fromstring(xml_text)
    out: dict[datetime, dict[str, float]] = {}
    for el in root.iter():
        if _local_name(el.tag) != "BsWfsElement":
            continue
        fields = {_local_name(c.tag): (c.text or "").strip() for c in el}
        try:
            when = datetime.fromisoformat(fields["Time"].replace("Z", "+00:00")).astimezone(tz)
            value = float(fields["ParameterValue"])
        except (KeyError, ValueError):
            continue
        if not math.isnan(value):
            out.setdefault(when, {})[fields.get("ParameterName", "")] = value
    return out


OBS_MAX_HOURS = 168          # Ilmatieteen laitoksen raja yhdelle tuntihavaintokyselylle


async def fetch_observation_hours(http: HttpClient, place: str, start: datetime, end: datetime, tz: ZoneInfo,
                                  parameters: str) -> dict[datetime, dict[str, float]]:
    """Tuntihavainnot väliltä start–end (pilkotaan 168 tunnin paloihin)."""
    out: dict[datetime, dict[str, float]] = {}
    t = start
    while t < end:
        stop = min(t + timedelta(hours=OBS_MAX_HOURS - 1), end)
        text = await http.get_text(observation_url(place, t, stop, parameters))
        for when, vals in parse_observation_hours(text, tz).items():
            out.setdefault(when, {}).update(vals)
        t = stop + timedelta(hours=1)
    return out
