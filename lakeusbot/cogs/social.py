"""Somejulkaisut: Instagram-tarinat ja kotiradan tila.

    /julkaisu formaatti:<…> [kohde]   kaikki tarinat yhdellä komennolla (ylläpitäjä):
        aktiivisuus   tulevat kisat (7 pv), joihin jäseniä on ilmoittautunut (video)
        tulokset      jäsenten tulokset viimeisen 7 päivän ajalta (video)
        viikko        tämän viikon tuloksia seuran jäseniltä (Metrixin seuran aktiivisuus)
        viikkari      kotiradan viikkarin tulokset (luokittain top 3), [kisa], oletus viimeisin
        kisat         tulevat kisat kotiradalla, [paivia]
        keli          animoitu kelitervehdys (video)
        viikkoennuste       seuraavat 7 päivää kuvana (maanantaisin automaattisesti, WEEK_FORECAST_HOUR)
        viikonloppuennuste  pe–su, paras heittopäivä ja sanonta (keskiviikkoisin, WEEKEND_FORECAST_HOUR)
        juhla         juhlapäivän tervehdys (tänään, tai esikatseluna seuraava juhlapäivä)
        tapahtuma     seuran oma tapahtuma, esim. talkoot: otsikko, aika, [paikka], [kuvaus]
        kavijat_viikko / kavijat_kk / kavijat_kausi   kotiradan kävijäraportti (cogs/visitors.py):
                      edellinen viikko tai kuukausi (tai viimeisin, jolta on tietoja), tai koko kausi
        kausi         kotiradan kauden kooste tulosarkistosta (season_summary.py), [kisa = vuosi]
        yhteistyo     väyläisännän esittely: [isanta] = väylän numero tai nimi, oletus esittelyvuorossa seuraava
        yhteistyo_vuosi     kaikki väyläisännät yhdessä tarinassa (offseason-kooste)
        yhteistyo_viikkari  "Tämän viikkokisan isäntänä: …" ja logo, [kisa] kuten viikkarissa
        yhteistyo_haku      kumppanihaku: "Tuo brändisi radalle", ota yhteyttä
                            (SPONSOR_CONTACT)
        viikkari_ennakko    tuleva viikkari: aika, ilmoittautuneet / maksimi, vapaat paikat, isäntä + logo, linkki
                            saatetekstissä; [kisa] = kisan numero/linkki tai päivä, oletus seuraava 14 pv sisällä
        yhteistyo_video     Reels-videot (värikuva, lautapinta, lopussa radan ja seuran logot mustalla), ilman ääntä,
                      tallennetaan kansioon SPONSOR_VIDEOS käsin ladattaviksi, [isanta], oletus kaikki
        yhteistyo_netti     nettisivun kortit (1080×1350 PNG) Ratakumppanit-sivulle, [isanta], oletus kaikki
                      (logot: sponsors.py, kuvat: sponsor_stories.py, ohje docs/YHTEISTYO.md)
        testi         Instagram- ja Facebook-yhteyden tarkistus (ei julkaise mitään)
      kohde: esikatselu vain sinulle (oletus), Discordin tuloskanava, Instagram tai molemmat
    /taustavideo kuva kaytto       ylläpitäjä lisää taustakuvan (kesä, talvi, kisat, tulokset, aktiivisuus);
                                   botti laskee siitä heti valmiin taustavideon (stories.py), jotta
                                   julkaisut eivät odota videon laskemista
    /rata                          onko kotirata auki, mistä tieto tulee ja kävijälaskurin tilanne
    /rata aseta:Kiinni [syy]       ylläpitäjä merkitsee radan kiinni (ohittaa automaattisen tiedon)
    /rata aseta:Auki               ylläpitäjä merkitsee radan auki
    /rata aseta:Automaattinen      palataan frisbeegolfradat.fi:n tietoon

Seuran sisäistä pistekisaa ei näytetä tarinoissa (vain Discordissa: /seura pisteet).
Oletuksena komento näyttää esikatselun vain komennon antajalle. Instagramiin
tarina julkaistaan Metan rajapinnalla (services/instagram.py,
ohje docs/INSTAGRAM.md). Salasanaa ei käytetä.

Kelitervehdys tehdään automaattisesti joka aamu klo GREETING_HOUR (tai heti, jos botti käynnistyy
kolmen tunnin sisällä siitä), ellei ole liian kylmä (WEATHER_MIN_TEMP); myrskyllä se kehottaa pysymään kotona: se julkaistaan Instagramiin (INSTAGRAM_AUTO_PUBLISH)
ja/tai Discordin kelikanavalle (`/asetukset` → Keli ja rata), jos sellainen on asetettu.
Teksti valitaan kelin tason mukaan (stories.py: OPEN_TEXTS), ja mukana on
auringonnousu ja -lasku sekä viimeinen aloitusaika (services/sun.py).

Kotiradan viikkarin raportti (weekly_report.py) julkaistaan automaattisesti heti, kun tulokset
löytyvät (jobs.py): Discordiin, Instagramiin tarinana ja Reel-videona sekä Facebook-sivulle
tarinana ja kuvajulkaisuna. Ryhmään sivun julkaisu jaetaan käsin (ryhmille ei ole rajapintaa).
Jos viikon väyläisännän logo on kansiossa SPONSOR_LOGOS, raportin perään julkaistaan lisäksi
"Tämän viikkokisan isäntänä: …" -tarina logon kanssa (Discord ja tarinana Instagram/Facebook).

Kun väyläisäntien kansioon tulee uusi logo, botti lähettää ylläpidon kanavalle muistutuksen
ladata isännän kortti nettisivun Ratakumppanit-sivulle (kortti liitteenä; sivu on Google Sites,
jota ei voi päivittää rajapinnalla). Tarkistus kuuden tunnin välein.

Väyläisännän esittely voidaan tehdä automaattisesti viikkarikaudella (SPONSOR_HOUR, SPONSOR_DAYS):
yksi isäntä kerrallaan väylän mukaan, vain viikkoina, joina kotiradalla on viikkari tulevan viikon aikana.

Kaikki tarinat julkaistaan Instagramin lisäksi seuran Facebook-sivun tarinoiksi
(services/facebook.py), kun FACEBOOK_PAGE_ID on asetettu ja FACEBOOK_AUTO_PUBLISH=true.

Juhlapäivinä (holidays.py: uusi vuosi, vappu, juhannus, itsenäisyyspäivä, joulu ja muut pyhät)
aamun tervehdys on juhlatervehdys kelitervehdyksen sijaan, kelistä riippumatta. Kuvat
kansiosta HOLIDAY_PHOTOS (oletus data/juhlat), esim. data/juhlat/itsenaisyyspaiva.jpg.

Viikon tulokset -tarina tehdään automaattisesti sunnuntaisin klo CLUB_WEEK_HOUR
(oletus 20) ja julkaistaan samoin kuin kelitervehdys, jos viikolla on tuloksia.

Kelitervehdyksessä on tilastorivi, kun se pitää paikkansa (weather_stats.py): ennusteen mukaan vuoden
tuulisin, kylmin, lämpimin tai sateisin päivä, sekä kalenteripäivät (lyhyin ja pisin päivä, päiväntasaukset,
kellojen siirto; tekstit sanontatiedostossa, sayings.py). Jos tervehdystä ei tehdä (pakkanen) tai päivä on
juhlapäivä, rivi lähetetään pelkkänä viestinä kelikanavalle. Säähistoria täydennetään kuuden tunnin välein.

Viikkoennuste julkaistaan maanantaisin ja viikonloppuennuste keskiviikkoisin samoin kuin kelitervehdys
(tarina ja kelikanava). Viikonloppuennusteen sanonta ja meteorologi kiertävät ilman toistoa.

Tiedot: sää Ilmatieteen laitokselta (services/weather.py), radan tila ja
lähiradat frisbeegolfradat.fi:stä (services/fgr.py), kuvat stories.py:ssä.
"""
from __future__ import annotations

import asyncio
import dataclasses
import io
import logging
import re
from types import SimpleNamespace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import render
from .. import schedule as sched
from .competition_day import discord_text, discord_text_full
from ..bot import CHANNEL_KEYS
from ..services.fgr import ATTRIBUTION, CourseStatus, FgrClient
from ..services.http import FetchError
from ..services.facebook import FacebookClient
from ..services.instagram import InstagramClient
from ..services.metrix_competition import page_lines
from ..services.metrix_activity import ACTIVITY_URL, build_week, parse_activity, played_between, week_start, winners
from ..services.metrix_results import fetch_results
from ..services.practice import drop_practice
from ..holidays import caption as holiday_caption, holiday_for, holiday_photos, next_holiday
from ..models import Kind
from ..services.sun import daylight_note, sun_times, sunset
from ..services.weather import (Forecast, Observation, day_forecasts, fetch_forecast, fetch_hours, fetch_observation,
                                forecast_url)
from .. import sayings as sayings_mod
from ..weather_stats import (DayValues, calendar_keys, daylight_text, fill_history, record_line, today_values)
from ..visitors import VisitorError
from .. import news_rules, records
from ..weekly_report import build_report, parse_hosts, season_hosts, split_message
from .site import kick as kick_site
from ..weather_fx import SKIES
from .. import sponsors as sponsor_data
from ..sponsor_stories import LIGHT_VARIANTS
from ..sponsor_stories import annual_post as sponsor_annual_post
from ..sponsor_stories import annual_story as sponsor_annual_story
from ..sponsor_stories import feature_story as sponsor_feature_story
from ..sponsor_stories import recruit_story as sponsor_recruit_story
from ..sponsor_stories import weekly_preview_story as sponsor_preview_story
from ..sponsor_stories import weekly_story as sponsor_weekly_story
from ..sponsor_stories import WEB_PAGE as SPONSOR_WEB_PAGE
from ..sponsor_stories import reel_video as sponsor_reel_video
from ..sponsor_stories import web_card as sponsor_web_card
from ..sponsor_stories import web_cards as sponsor_web_cards
from ..services.gdrive import DriveError, DriveFolder
from ..weekly_report import clean_title
from ..complist import SERIES_DAYS, course_matches, drop_rounds_from, is_home_weekly
from ..names import comp_name
from ..dates import fmt_short
from .. import season_summary
from ..bagtag import MEMBERS_KEY
from ..stories import (
    ADDED_PHOTO_KINDS,
    season_summary_stories,
    Brand,
    render_backgrounds,
    save_added_photo,
    with_added_photos,
    Story,
    club_week_story,
    event_story,
    forecast_days_story,
    weekly_results_story,
    greeting_texts,
    greeting_video,
    holiday_story,
    still_video,
    upcoming_story,
)

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from ..db import CompRow
    from ..models import CompetitionResults

log = logging.getLogger(__name__)


def parse_day(text: str, now: datetime) -> datetime | None:
    """"20.9.2026", "20.9.26" tai "20.9." -> päivän alku (vuosi oletuksena kuluva tai edellinen). Muuten None."""
    m = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{2,4})?\s*", text)
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    year = int(m.group(3)) if m.group(3) else now.year
    if year < 100:
        year += 2000
    try:
        when = datetime(year, month, day, tzinfo=now.tzinfo)
    except ValueError:
        return None
    if not m.group(3) and when > now:      # "20.9." joulukuussa = tämä vuosi, tammikuussa = viime vuosi
        when = when.replace(year=year - 1)
    return when


def row_from_results(res: "CompetitionResults", tz) -> "CompRow":
    """Kisan tiedot pelkistä tuloksista (kun kisaa ei ole botin tietokannassa)."""
    from ..db import CompRow

    start = None
    if res.date:
        try:
            start = datetime.fromisoformat(f"{res.date}T{res.time or '00:00:00'}").replace(tzinfo=tz)
        except ValueError:
            start = None
    return CompRow(id=res.competition_id, name=res.name, url=f"https://discgolfmetrix.com/{res.competition_id}",
                   tier="", kind=Kind.VIIKKOKISA, series="", start_at=start, end_at=None, date_raw=res.date,
                   course=res.course, region="", city="", players=len(res.rows), registration_status="",
                   reg_opens_at=None, reg_closes_at=None, max_players=None, registered=None, tjing_url="")

OVERRIDE_KEY = "course.override"        # "" = automaattinen, "open", "closed:<syy>"
LAST_GREETING_KEY = "greeting.last_date"
SKIPPED_GREETING_KEY = "greeting.skipped_date"   # päivä, jolloin sää esti tervehdyksen
WEEKLY_WEATHER_HOURS = 2                # viikkarin sää: havainnot kisan alusta näin monta tuntia
PLAY_START_HOUR, PLAY_END_HOUR = 9, 21   # heittoaika kelin tasoa varten: klo 9 – auringonlasku (enintään 21)
GREETING_WINDOW_HOURS = 3   # tervehdys tehdään klo GREETING_HOUR … +3 h, jos se ei ole vielä mennyt
GREETING_TRY_KEY = "greeting.try"   # viimeisin yritys (päivä:tunti): enintään yksi yritys tunnissa
GREETING_STARTED_KEY = "greeting.started"   # epäonnistuneen julkaisuyrityksen alkuhetki (Instagram-tarkistusta varten)
LAST_CLUB_WEEK_KEY = "club_week.last_date"
SKIPPED_CLUB_WEEK_KEY = "club_week.skipped_date"     # ei tuloksia tällä viikolla: ei yritetä uudelleen
CLUB_WEEK_TRY_KEY = "club_week.try"                  # "päivä:tunti", yksi yritys tunnissa
SPONSOR_LAST_KEY = "sponsor.last_hole"      # esittelyvuoro: viimeksi julkaistu isäntä ("väylä:nimi")
SPONSOR_DATE_KEY = "sponsor.last_date"      # automaattisen esittelyn päivä (kerran päivässä)
SPONSOR_KNOWN_KEY = "sponsor.known"         # kansion isännät ("väylä|nimi"), joista on jo muistutettu
FORECAST_LAST_KEYS = {"viikko": "forecast.week.last_date", "viikonloppu": "forecast.weekend.last_date"}
FORECAST_TRY_KEY = "forecast.try"           # "laji:päivä:tunti", yksi yritys tunnissa
FORECAST_WINDOW_HOURS = 3                   # viikko-/viikonloppuennuste klo X … X+3, jos botti oli kiinni
SAYINGS_STATE_KEY = "weather.sayings.state"  # sanontojen ja meteorologien kierto (sayings.py, JSON)
SAYINGS_ERRORS_KEY = "weather.sayings.errors"   # viimeksi ilmoitetut sanontatiedoston virheet
WEATHER_NOTE_KEY = "weather.note_date"      # tilastorivi lähetetty Discordiin erikseen (juhla- tai pakkaspäivä)
DRIVE_SYNC_MINUTES = 10                     # Drive-kansio kopioidaan enintään näin usein
CAPTION_LIMIT = 1900                    # Discordin viestin raja on 2000 merkkiä
FORMAT_CHOICES = [
    app_commands.Choice(name="Aktiivisuus: tulevat kisat, joihin jäseniä on ilmoittautunut", value="aktiivisuus"),
    app_commands.Choice(name="Tulokset: jäsenten tulokset viimeisen 7 päivän ajalta", value="tulokset"),
    app_commands.Choice(name="Viikko: tämän viikon tuloksia seuran jäseniltä", value="viikko"),
    app_commands.Choice(name="Viikkari: kotiradan viikkarin tulokset (luokittain top 3)", value="viikkari"),
    app_commands.Choice(name="Kisat: tulevat kisat kotiradalla", value="kisat"),
    app_commands.Choice(name="Keli: animoitu kelitervehdys", value="keli"),
    app_commands.Choice(name="Viikkoennuste: seuraavat 7 päivää (maanantaisin automaattisesti)", value="viikkoennuste"),
    app_commands.Choice(name="Viikonloppuennuste: pe–su ja sanonta (keskiviikkoisin automaattisesti)",
                        value="viikonloppuennuste"),
    app_commands.Choice(name="Juhla: juhlapäivän tervehdys (tänään tai seuraava juhlapäivä)", value="juhla"),
    app_commands.Choice(name="Tapahtuma: seuran oma tapahtuma (talkoot, kisailta)", value="tapahtuma"),
    app_commands.Choice(name="Kausikooste: kotiradan kausi, rataennätys, seuranmestarit ja kauden pelaajat", value="kausi"),
    app_commands.Choice(name="Kävijät viikko: kotiradan kävijälaskurin viikkoraportti", value="kavijat_viikko"),
    app_commands.Choice(name="Kävijät kuukausi: kotiradan kävijälaskurin kuukausiraportti", value="kavijat_kk"),
    app_commands.Choice(name="Kävijät kausi: kotiradan kävijät koko kaudelta (yhteenveto)", value="kavijat_kausi"),
    app_commands.Choice(name="Yhteistyö: väyläisännän esittely (esittelyvuoro tai valittu isäntä)", value="yhteistyo"),
    app_commands.Choice(name="Yhteistyö vuosikooste: kaikki väyläisännät yhdessä tarinassa", value="yhteistyo_vuosi"),
    app_commands.Choice(name="Yhteistyö viikkari: tämän viikkokisan isäntä ja logo", value="yhteistyo_viikkari"),
    app_commands.Choice(name="Yhteistyö haku: tuo brändisi radalle, ota yhteyttä (uudet väyläisännät)",
                        value="yhteistyo_haku"),
    app_commands.Choice(name="Viikkarin ennakko: aika, ilmoittautuneet / vapaat paikat, isäntä ja linkki",
                        value="viikkari_ennakko"),
    app_commands.Choice(name="Yhteistyö video: väyläisäntien Reels-videot kansioon (ilman ääntä)", value="yhteistyo_video"),
    app_commands.Choice(name="Yhteistyö nettisivu: väyläisäntien kortit Ratakumppanit-sivulle (PNG)", value="yhteistyo_netti"),
    app_commands.Choice(name="Yhteystesti: tarkista Instagram- ja Facebook-yhteys (ei julkaise mitään)", value="testi"),
]
TARGET_CHOICES = [
    app_commands.Choice(name="Esikatselu vain minulle", value="esikatselu"),
    app_commands.Choice(name="Discordin tuloskanava", value="discord"),
    app_commands.Choice(name="Instagram ja Facebook-sivu", value="instagram"),
    app_commands.Choice(name="Vain Facebook-sivu (ei Instagramiin)", value="facebook"),
    app_commands.Choice(name="Discord, Instagram ja Facebook-sivu", value="molemmat"),
]
# /taustavideo kaytto:<…> (ylläpitäjä)
PHOTO_KIND_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in ADDED_PHOTO_KINDS.items()]
# /rata aseta:<…> (ylläpitäjä)
COURSE_SET_CHOICES = [
    app_commands.Choice(name="Auki", value="auki"),
    app_commands.Choice(name="Kiinni", value="kiinni"),
    app_commands.Choice(name="Automaattinen (frisbeegolfradat.fi)", value="automaattinen"),
]


class Social(commands.Cog):
    forecast_error = ""     # viimeisimmän sääennustehaun virhe (näytetään esikatselussa)

    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        if cfg.greeting_hour is not None and 0 <= cfg.greeting_hour <= 23:
            self.daily_greeting.start()
        if cfg.club_week_hour is not None and 0 <= cfg.club_week_hour <= 23:
            self.weekly_results.start()
        self._drive_synced: datetime | None = None
        self._picked_sponsor: sponsor_data.Sponsor | None = None
        if 0 <= cfg.sponsor_hour <= 23:
            self.sponsor_feature.start()
        self.sponsor_new_check.start()
        if any(h is not None and 0 <= h <= 23 for h in (cfg.week_forecast_hour, cfg.weekend_forecast_hour)):
            self.forecast_posts.start()
        self.weather_history.start()

    def schedule(self, now: datetime) -> list[sched.Entry]:
        cfg = self.bot.config
        return [
            ("Kelitervehdys / juhlapäivän tervehdys (Instagram)", sched.next_at(now, cfg.greeting_hour)),
            ("Viikon tulokset -tarina (su)", sched.next_at(now, cfg.club_week_hour, day_ok=sched.weekdays(6))),
            ("Väyläisännän esittely (viikkarikaudella)",
             sched.next_at(now, cfg.sponsor_hour, day_ok=sched.weekdays(*cfg.sponsor_days))),
            ("Viikkoennuste (ma)", sched.next_at(now, cfg.week_forecast_hour, day_ok=sched.weekdays(0))),
            ("Viikonloppuennuste (ke)", sched.next_at(now, cfg.weekend_forecast_hour, day_ok=sched.weekdays(2))),
        ]

    async def cog_unload(self) -> None:
        self.daily_greeting.cancel()
        self.weekly_results.cancel()
        self.sponsor_feature.cancel()
        self.sponsor_new_check.cancel()
        self.forecast_posts.cancel()
        self.weather_history.cancel()

    @property
    def brand(self) -> Brand:
        c = self.bot.config
        brand = Brand.from_config(c.club_name, c.club_color, c.club_logo, c.club_photos, c.story_template, c.club_video,
                                  c.source_logos, c.club_photos_winter, c.photo_sun, c.story_photos, c.course_logo)
        return with_added_photos(brand)   # /taustavideo-komennolla lisätyt kuvat mukaan

    @property
    def instagram(self) -> InstagramClient:
        c = self.bot.config
        return InstagramClient(self.bot._session, c.instagram_user_id, c.instagram_token)

    @property
    def facebook(self) -> FacebookClient:
        c = self.bot.config
        return FacebookClient(self.bot._session, c.facebook_page_id, c.facebook_token)

    def can_publish(self, auto: bool = True) -> bool:
        """Voiko tarinan julkaista someen (Instagram tai Facebook-sivu).

        `auto` = automaattinen julkaisu: vain palveluihin, joiden *_AUTO_PUBLISH on päällä.
        """
        cfg = self.bot.config
        return (((cfg.instagram_auto or not auto) and self.instagram.configured)
                or ((cfg.facebook_auto or not auto) and self.facebook.configured))

    @property
    def fgr(self) -> FgrClient:
        return FgrClient(self.bot.http_client)

    # -------------------------------------------------------------- #
    # Tiedot tarinoihin
    # -------------------------------------------------------------- #
    async def course_status(self) -> tuple[CourseStatus, object | None]:
        """Kotiradan tila: ylläpitäjän asetus voittaa, muuten frisbeegolfradat.fi."""
        override = await self.db.get_setting(OVERRIDE_KEY) or ""
        course = None
        auto = CourseStatus(True)
        try:
            auto, course = await self.fgr.status(self.bot.config.home_course_slug, self.bot.now().date())
        except (FetchError, ValueError, KeyError) as exc:
            log.warning("Radan tilaa ei saatu frisbeegolfradat.fi:stä: %s", exc)
        if override == "open":
            return CourseStatus(True, source="ylläpitäjä"), course
        if override.startswith("closed"):
            return CourseStatus(False, override.partition(":")[2], "ylläpitäjä"), course
        return auto, course

    async def forecast(self, course=None) -> Forecast | None:
        """Päivän ennuste kotiradan koordinaateilla (jos tiedossa), muuten WEATHER_PLACE-paikkakunnalle."""
        cfg = self.bot.config
        latlon = (course.lat, course.lng) if course is not None and course.lat and course.lng else None
        self.forecast_error = ""
        try:
            fc = await fetch_forecast(self.bot.http_client, cfg.weather_place, self.bot.now(), cfg.timezone, latlon)
        except Exception as exc:  # noqa: BLE001 - säätä ei saatu: tervehdys tehdään ilman sitä
            url = forecast_url(cfg.weather_place, latlon)
            self.forecast_error = str(exc).removeprefix(f"{url}: ")[:500] or type(exc).__name__   # osoite vain lokiin
            log.warning("Sääennustetta ei saatu (%s): %s", forecast_url(cfg.weather_place, latlon), self.forecast_error)
            return None
        if fc.temperature is None and fc.symbol is None:
            self.forecast_error = f"Ilmatieteen laitokselta ei saatu tämän päivän klo 9–18 ennustetta (illalla se on jo ohi; sijainti {latlon or cfg.weather_place})"
            log.warning("Sääennuste tyhjä: %s", forecast_url(cfg.weather_place, latlon))
            return None
        return fc

    async def nearby(self, home) -> list[str]:
        cfg = self.bot.config
        if cfg.nearby_courses:
            return list(cfg.nearby_courses)
        try:
            courses = await self.fgr.nearby(home, list(cfg.nearby_cities), self.bot.now().date())
        except (FetchError, ValueError, KeyError) as exc:
            log.warning("Lähiratoja ei saatu: %s", exc)
            return []
        return [c.label for c in courses]

    async def home_competitions(self, days: int) -> list["CompRow"]:
        now = self.bot.now()
        rows = drop_rounds_from(await self.db.upcoming(now - timedelta(days=SERIES_DAYS), now + timedelta(days=days),
                                                       limit=100_000), now)
        out = []
        for row in rows:
            if course_matches(row.course, self.bot.config.home_course):
                out.append(await self.db.get_competition(row.id) or row)  # luokat mukaan
        return out

    async def build_greeting(self) -> tuple[Story, bool]:
        """Kelitervehdys. Palauttaa (tarina, onko keli komia)."""
        cfg = self.bot.config
        status, course = await self.course_status()
        forecast = await self.forecast(course)
        nearby = [] if status.is_open else await self.nearby(course)
        next_comp = ""
        if status.is_open:
            comps = await self.home_competitions(7)
            if comps:
                c = comps[0]
                next_comp = f"{comp_name(c.name)} ({c.start_at:%d.%m. klo %H:%M})" if c.start_at else comp_name(c.name)
        sources = [("fmi", "sää: Ilmatieteen laitos")] if forecast else []
        if status.source in ("tiedote", "talvi") or (nearby and not cfg.nearby_courses):
            sources.append(("fgr", ATTRIBUTION))
        now = self.bot.now()
        lat, lng = (course.lat, course.lng) if course is not None and course.lat and course.lng else cfg.home_latlon
        if forecast is not None:
            # Kelin taso, sääefekti ja sontsa-kehotus valoisan ajan mukaan (klo 9 – auringonlasku), jolloin
            # heitetään. Iltasade pimeän tultua näkyy vain päivän kulku -rivillä.
            dusk = sunset(now.date(), lat, lng, cfg.timezone) if lat and lng else None
            forecast = forecast.window(PLAY_START_HOUR, min(dusk.hour, PLAY_END_HOUR) if dusk else 18)
        g = greeting_texts(
            cfg.home_course, status.is_open, forecast, cfg.weather_limits, nearby, next_comp,
            reason="" if status.reason in ("", "suljettu") else status.reason, footer=" · ".join(t for _, t in sources),
            now=now, daylight=daylight_note(now.date(), lat, lng, cfg.timezone) if lat and lng else "",
            sun=sun_times(now.date(), lat, lng, cfg.timezone) if lat and lng else (),
            note=await self.weather_note(now),
        )
        g = dataclasses.replace(g, sources=tuple(sources))
        story = await render.run(greeting_video, self.brand, g, getattr(cfg, "saavideo", ""))
        return story, g.nice

    async def build_holiday(self, day=None, upcoming: bool = False) -> Story | None:
        """Juhlapäivän tervehdys päivälle `day` (oletus tänään). None, jos päivä ei ole juhlapäivä.

        `upcoming=True`: jos päivä ei ole juhlapäivä, tehdään seuraavan juhlapäivän tervehdys (esikatselu).
        """
        day = day or self.bot.now().date()
        holiday = holiday_for(day)
        if holiday is None:
            if not upcoming:
                return None
            day, holiday = next_holiday(day)
        photos = holiday_photos(self.bot.config.holiday_photos, holiday.key)
        text = holiday_caption(holiday, day, self.brand.hashtag)
        return await render.run(holiday_story, self.brand, holiday.title, holiday.subtitle(day), holiday.lines,
                                       holiday.key, text, photos, day)

    async def build_club_week(self, now: datetime | None = None, since: datetime | None = None) -> Story | None:
        """Tämän viikon (ma–nyt) tulokset seuran jäseniltä. None, jos tuloksia ei ole tai syöte ei aukea."""
        story, _ = await self.club_week(now, since)
        return story

    async def club_week(self, now: datetime | None = None, since: datetime | None = None) -> tuple[Story | None, str]:
        """Kuten build_club_week, mutta palauttaa myös syyn, jos tarinaa ei tullut.

        `since` korvaa viikon alun (/julkaisu formaatti:tulokset: viimeiset 7 päivää).
        """
        cfg = self.bot.config
        if not cfg.metrix_club_id or not self.bot.metrix:
            return None, "Seuran aktiivisuussyöte vaatii .env-asetukset METRIX_CLUB_ID ja METRIX_EMAIL/METRIX_PASSWORD."
        text = await self.bot.metrix.fetch_page(ACTIVITY_URL.format(id=cfg.metrix_club_id))
        if text is None:
            return None, "Seuran aktiivisuussyöte ei auennut (Metrix-kirjautuminen epäonnistui tai sivu ei vastannut). Katso lokit."
        now = now or self.bot.now()
        start = since or week_start(now)
        week = played_between(parse_activity(text, cfg.timezone), start, now)
        week = await drop_practice(self.bot.http_client, self.db, week, week)
        if not week:
            return None, (f"Syöte toimii, mutta seuran jäsenillä ei ole kisatuloksia {start:%d.%m.} jälkeen "
                          "(viikko alkaa maanantaista).")
        results = {}
        for comp_id in {a.competition_id for a in week}:
            try:
                results[comp_id] = await fetch_results(self.bot.http_client, comp_id)
            except (FetchError, ValueError) as exc:     # sijoitus jää pois, tulos tulee syötteestä
                log.warning("Kisan %s tulosten haku epäonnistui: %s", comp_id, exc)
        rules = await news_rules.load(self.db)
        week = [a for a in week if (r := results.get(a.competition_id)) is None
                or not rules.blocked(r.name, r.metrix_type)]   # tyyppi vaihdettu listalle tulon jälkeen
        if not week:
            return None, "Syöte toimii, mutta seuran jäsenillä on vain harjoituskierroksia."
        podium_only = set()
        for a in week:
            row, res = await self.db.get_competition(a.competition_id), results.get(a.competition_id)
            kind = row.kind if row else records.kind_from_metrix_type(res.metrix_type if res else "", a.event_name)
            course = f"{row.course if row else ''} {res.course if res else ''}"
            if news_rules.is_away(a.event_name, course, kind, cfg.home_course):
                podium_only.add((a.competition, a.start_at.date()))
        blocks = [b for b in build_week(week, results)
                  if (b.name, b.day.date()) not in podium_only or any(p.place and p.place <= 3 for p in b.players)]
        if not blocks:
            return None, "Syöte toimii, mutta seuran jäsenillä ei ole julkaistavia tuloksia."
        return await render.run(club_week_story, self.brand, blocks, winners(blocks), now.date()), ""

    async def weekly_by_id(self, comp_id: str) -> tuple["CompRow", "CompetitionResults"] | None:
        """Kisa numeron tai linkin perusteella: ensin tietokannasta, muuten Metrixin tulosrajapinnasta."""
        numbers = re.findall(r"\d{5,}", comp_id)
        if not numbers:
            return None
        cid = numbers[-1]
        row, res = await self.db.get_competition(cid), await self.db.get_results(cid)
        if res is None:
            try:
                res = await fetch_results(self.bot.http_client, cid)
            except Exception as exc:
                log.warning("Viikkarin %s tulokset eivät auenneet Metrixistä: %s", cid, exc)
                return None
        if res is None:
            return None
        return (row or row_from_results(res, self.bot.config.timezone)), res

    def is_home_weekly(self, row: "CompRow") -> bool:
        return is_home_weekly(row, self.bot.config.home_course)

    async def latest_home_weekly(self, comp_id: str | None = None) -> tuple["CompRow", "CompetitionResults"] | None:
        """Annettu kisa tai viimeisin kotiradan viikkari, jolla on tulokset (30 päivän ajalta).

        `comp_id` voi olla Metrixin kisan numero tai linkki (esim. https://discgolfmetrix.com/3796390)
        tai pelipäivä (esim. 20.9.2026 tai 20.9.). Jos kisaa ei ole botin tietokannassa, tulokset
        haetaan kerran Metrixistä (vain tämä yksi kisa).
        """
        if comp_id:
            day = parse_day(comp_id, self.bot.now())
            if day is not None:
                found = [(r, res) for r, res in await self.db.results_between(day, day + timedelta(days=1), None)
                         if self.is_home_weekly(r)]
                return found[-1] if found else None
            return await self.weekly_by_id(comp_id)
        now = self.bot.now()
        found = [(r, res) for r, res in await self.db.results_between(now - timedelta(days=30), now, None)
                 if self.is_home_weekly(r)]
        return found[-1] if found else None

    # -------------------------------------------------------------- #
    # Kotiradan viikkarin raportti (weekly_report.py)
    # -------------------------------------------------------------- #
    async def weekly_report(self, row: "CompRow", results: "CompetitionResults", hosts=None,
                            season: list[str] | None = None) -> str:
        """Viikkariraportti: luokittain top 3, osallistujat, sää, kamppailut, isännät ja seuraava viikkari."""
        if hosts is None:
            hosts, season = await self.weekly_hosts(row, results)
        weather = await self.weekly_weather(row)
        next_when = await self.next_home_weekly(row)
        record = ""
        try:
            news = await records.news_for(self.db, row.id)
            record = news.line if news else ""
        except Exception as exc:
            log.warning("Rataennätystä ei saatu raporttiin (%s): %s", row.id, exc)
        return build_report(results, row.start_at, row.url, hosts, weather, next_when, name=results.name or row.name,
                            season=season, record=record)

    async def weekly_hosts(self, row: "CompRow", results: "CompetitionResults") -> tuple[list, list[str]]:
        """(viikon isännät, kauden muut isännät).

        Viikon isäntä kisasivun kuvauksesta ("ISÄNTÄ: VÄYLÄ 3 - …"), muuten kisan nimestä.
        Kauden isännät sarjan viikkarien nimistä ("… #5 ISÄNTÄNÄ: IDEAPARK"): kisasivun sivupalkista
        ja botin tietokannasta (tämän vuoden kotiradan viikkarit).
        """
        page = ""
        try:
            page = page_lines(await self.bot.http_client.get_text(row.url))
        except Exception as exc:     # sivu ei auennut: isäntä haetaan vielä kisan nimestä
            log.warning("Viikkarin kisasivu ei auennut isäntien hakuun (%s): %s", row.id, exc)
        hosts = parse_hosts(page, results.name or row.name)
        names = page.splitlines()
        if row.start_at is not None:
            year_start = row.start_at.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
            try:
                names += [r.name for r, _ in await self.db.results_between(year_start, self.bot.now(), None)
                          if self.is_home_weekly(r)]
            except Exception as exc:
                log.warning("Kauden viikkareita ei saatu tietokannasta: %s", exc)
        return hosts, season_hosts(names, exclude=hosts)

    async def weekly_weather(self, row: "CompRow") -> Observation | None:
        """Havaittu sää kisan ajalta (alku + WEEKLY_WEATHER_HOURS), Ilmatieteen laitos."""
        if row.start_at is None:
            return None
        end = min(row.start_at + timedelta(hours=WEEKLY_WEATHER_HOURS), self.bot.now())
        if end <= row.start_at:
            return None
        try:
            return await fetch_observation(self.bot.http_client, self.bot.config.weather_place, row.start_at, end)
        except Exception as exc:     # ilman säätä raportista jää vain säärivi pois
            log.warning("Viikkarin säähavaintoja ei saatu: %s", exc)
            return None

    async def next_home_weekly(self, row: "CompRow") -> datetime | None:
        """Seuraavan kotiradan viikkarin alkamisaika (tulevat 3 viikkoa), jos se on tiedossa."""
        if row.start_at is None or row.start_at < self.bot.now() - timedelta(days=7):
            return None              # vanhan kisan raportissa (esim. testi) ei seuraavaa viikkaria
        for other in await self.home_competitions(21):
            if (other.id != row.id and other.start_at and self.is_home_weekly(other)
                    and other.start_at.date() > row.start_at.date()):
                return other.start_at
        return None

    def weekly_story(self, row: "CompRow", results: "CompetitionResults", report: str = "", hosts=None,
                     season: list[str] | None = None, logo: str = "") -> Story:
        """Tulosvideo (tarina) ja sen pysäytyskuva Facebook-sivun julkaisuun. Saatetekstinä raportti,
        kuvassa lopuksi kiitos viikon isännälle isolla (ja logo) ja kauden muut isännät pienemmällä."""
        story = weekly_results_story(self.brand, results, row.start_at, row.url, report=report, hosts=hosts,
                                     season=season, logo=logo)
        still = weekly_results_story(self.brand, results, row.start_at, row.url, animate=False, report=report,
                                     hosts=hosts, season=season, logo=logo)
        story.still = still.data
        return story

    async def host_logo(self, hosts) -> str:
        """Viikon isännän logon polku väyläisäntäkansiosta (vain yksi isäntä), muuten ""."""
        if not hosts or len(hosts) != 1:
            return ""
        try:
            folder = await self.sponsor_folder()
        except Exception as exc:     # kansio ei auennut: tulostarina tehdään ilman logoa
            log.warning("Väyläisäntäkansio ei auennut: %s", exc)
            return ""
        s = sponsor_data.find_sponsor(folder.holes, hosts[0].name, hosts[0].hole)
        return str(s.logo) if s is not None else ""

    async def build_weekly(self, row: "CompRow", results: "CompetitionResults", to_site: bool = False) -> Story:
        """Viikkarin tulostarina. `to_site`: sama raportti myös nettisivulle (vain oikea julkaisu, ei esikatselu)."""
        hosts, season = await self.weekly_hosts(row, results)
        report = await self.weekly_report(row, results, hosts, season)
        site = self.bot.get_cog("Site") if to_site else None
        if site is not None:
            try:
                await site.add_report(row, results, report, hosts)
            except Exception:   # nettisivu ei saa estää julkaisua
                log.exception("Viikkariraporttia ei saatu nettisivun jonoon (%s)", row.id)
        logo = await self.host_logo(hosts)
        return await asyncio.to_thread(self.weekly_story, row, results, report, hosts, season, logo)

    async def publish_weekly_results(self, row: "CompRow", results: "CompetitionResults") -> bool:
        """Kotiradan viikkarin raportti Discordiin, Instagramiin ja Facebook-sivulle.

        - viikkokisakanava: raportti tekstinä
        - tuloskanava: tulosvideo ja raportti
        - Instagram: tarina ja Reel (saatetekstinä raportti), jos INSTAGRAM_AUTO_PUBLISH=true
        - Facebook-sivu: tarina ja kuvajulkaisu raportin kanssa, jos FACEBOOK_AUTO_PUBLISH=true.
          Sivun julkaisun voi jakaa ryhmään käsin (ryhmiin ei ole rajapintaa).
        Kutsutaan jobs.py:stä, kun tulokset löytyvät.
        """
        if not self.is_home_weekly(row):
            return False
        story = await self.build_weekly(row, results, to_site=True)
        report = discord_text_full(story.caption)
        done = False
        for part in split_message(report):
            done = await self.bot.send_to("weekly", content=part) or done
        parts = split_message(report)
        file = discord.File(io.BytesIO(story.data), filename=story.filename)
        if await self.bot.send_to("results", content=parts[0], files=[file]):
            done = True
            for part in parts[1:]:
                await self.bot.send_to("results", content=part)
        if self.can_publish():
            ok, _ = await self.publish_story(story, feed=True)
            done = done or ok
        try:
            await self.publish_weekly_host(row, results)
        except Exception:   # isännän tarina ei saa kaataa raporttia
            log.exception("Viikkarin isännän tarina epäonnistui (%s)", row.id)
        return done

    # -------------------------------------------------------------- #
    # Yhteistyökumppanit eli väyläisännät (sponsors.py, sponsor_stories.py)
    # -------------------------------------------------------------- #
    async def sponsor_folder(self) -> sponsor_data.SponsorFolder:
        """Väyläisännät kansiosta SPONSOR_LOGOS. Jos SPONSOR_DRIVE_FOLDER on asetettu, kansio päivitetään
        ensin Google Drivesta (enintään kerran 10 minuutissa). Drive-virhe: käytetään edellistä kopiota."""
        cfg = self.bot.config
        drive = DriveFolder(self.bot._session, cfg.sponsor_drive_folder, cfg.google_service_account_file)
        now = self.bot.now()
        if drive.configured and (self._drive_synced is None
                                 or now - self._drive_synced > timedelta(minutes=DRIVE_SYNC_MINUTES)):
            try:
                await drive.sync_to(cfg.sponsor_logos, sponsor_data.is_logo_name)
                self._drive_synced = now
            except (DriveError, OSError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                log.warning("Väyläisäntien Drive-kansiota ei saatu kopioitua: %s", exc)
        elif cfg.sponsor_drive_folder and not drive.configured:
            log.warning("SPONSOR_DRIVE_FOLDER on asetettu, mutta palvelutilin avainta ei löydy (%s)",
                        cfg.google_service_account_file)
        return await asyncio.to_thread(sponsor_data.load_sponsors, cfg.sponsor_logos)

    def _no_sponsors(self, folder: sponsor_data.SponsorFolder) -> str:
        if not folder.exists:
            return (f"Väyläisäntien kansiota ei ole vielä ({folder.path}). Luo kansio ja lisää logot nimellä "
                    "vayla_<numero>_<nimi>.png, esim. vayla_3_POP Pankki Lakeus.png (ohje: docs/YHTEISTYO.md).")
        note = folder.problems()
        return f"Kansiossa {folder.path} ei ole väyläisäntien logoja." + (f"\n{note}" if note else "")

    async def build_sponsor_feature(self, choice: str = "") -> tuple[list[Story], str]:
        """Yhden väyläisännän esittely: annettu väylä tai nimi, muuten esittelyvuorossa seuraava."""
        folder = await self.sponsor_folder()
        if not folder.sponsors:
            return [], self._no_sponsors(folder)
        last = await self.db.get_setting(SPONSOR_LAST_KEY)
        s = sponsor_data.pick(folder.holes, choice, last or None)
        if s is None:
            holes = ", ".join(f"{x.hole} {x.name}" for x in folder.holes)
            return [], f"Isäntää '{choice}' ei löytynyt. Kansiossa: {holes}"
        self._picked_sponsor = s
        cfg = self.bot.config
        story = await render.run(sponsor_feature_story, self.brand, s, cfg.home_course, cfg.sponsor_period,
                                   True, None, cfg.sponsor_style)
        return [story], ""

    async def build_sponsor_web(self, choice: str = "") -> tuple[list[Story], str]:
        """Nettisivun kortit: annettu isäntä tai kaikki (ladataan Ratakumppanit-sivulle käsin)."""
        folder = await self.sponsor_folder()
        if not folder.sponsors:
            return [], self._no_sponsors(folder)
        chosen = folder.holes
        if choice.strip():
            s = sponsor_data.pick(folder.holes, choice)
            if s is None:
                return [], f"Isäntää '{choice}' ei löytynyt."
            chosen = [s]
        return await render.run(sponsor_web_cards, self.brand, chosen, self.bot.config.sponsor_period), ""

    async def build_sponsor_reels(self, choice: str = "") -> tuple[list[Story], str]:
        """Reels-videot (sama väyläisäntävideo kuin esittelyssä) kansioon SPONSOR_VIDEOS.

        Ääntä ei ole: video ladataan Instagramiin käsin, ja musiikki valitaan siellä.
        Palauttaa ensimmäisen videon esikatseluun ja tiedon tallennetuista tiedostoista.
        """
        folder = await self.sponsor_folder()
        if not folder.sponsors:
            return [], self._no_sponsors(folder)
        chosen = folder.holes
        if choice.strip():
            s = sponsor_data.pick(folder.holes, choice)
            if s is None:
                return [], f"Isäntää '{choice}' ei löytynyt."
            chosen = [s]
        out_dir = Path(self.bot.config.sponsor_videos)
        out_dir.mkdir(parents=True, exist_ok=True)
        made = []
        for s in chosen:
            cfg = self.bot.config
            story = await render.run(sponsor_reel_video, self.brand, s, cfg.home_course, cfg.sponsor_period,
                                     cfg.sponsor_style)
            await asyncio.to_thread((out_dir / story.filename).write_bytes, story.data)
            made.append(story)
        names = ", ".join(st.filename for st in made)
        first = made[0]
        first.caption = f"Tallennettu kansioon {out_dir}: {names}\n\n{first.caption}"
        return [first], ""

    async def check_new_sponsors(self) -> list[str]:
        """Uudet logot kansiossa: muistutus ylläpidolle ladata kortti nettisivulle. Palauttaa uudet isännät.

        Ensimmäisellä kerralla nykyiset isännät vain kirjataan (kortit saa /julkaisu formaatti:Yhteistyö nettisivu).
        """
        folder = await self.sponsor_folder()
        current = {f"{s.hole}|{s.name}": s for s in folder.sponsors}
        raw = await self.db.get_setting(SPONSOR_KNOWN_KEY)
        if raw is None:
            await self.db.set_setting(SPONSOR_KNOWN_KEY, "\n".join(sorted(current)))
            return []
        known = set(raw.splitlines())
        new = [s for key, s in current.items() if key not in known]
        sent = []
        for s in new:
            card = await render.run(sponsor_web_card, self.brand, s, self.bot.config.sponsor_period)
            text = (f"Uusi väyläisäntä: {s.name} (väylä {s.hole}). Muista ladata kortti nettisivun "
                    f"Ratakumppanit-sivulle: {SPONSOR_WEB_PAGE}")
            if await self.bot.send_to("admin", content=text,
                                      files=[discord.File(io.BytesIO(card.data), filename=card.filename)]):
                sent.append(f"{s.hole}|{s.name}")
        if sent or set(current) != known:
            # poistetut pois, uudet mukaan vain jos muistutus meni perille (muuten yritetään uudelleen)
            keep = (known & set(current)) | set(sent)
            await self.db.set_setting(SPONSOR_KNOWN_KEY, "\n".join(sorted(keep)))
        return [s.split("|", 1)[1] for s in sent]

    @tasks.loop(hours=6)
    async def sponsor_new_check(self) -> None:
        try:
            await self.check_new_sponsors()
        except Exception:
            log.exception("Uusien väyläisäntien tarkistus epäonnistui")

    async def build_sponsor_annual(self) -> tuple[list[Story], str]:
        """Kaikki väyläisännät yhdessä tarinassa (offseason-kooste)."""
        folder = await self.sponsor_folder()
        if not folder.sponsors:
            return [], self._no_sponsors(folder)
        cfg = self.bot.config
        if cfg.sponsor_annual in LIGHT_VARIANTS:     # vaalea somejulkaisu 1080×1350 (kuva)
            return [await render.run(sponsor_annual_post, self.brand, folder.sponsors, cfg.home_course,
                                     cfg.sponsor_period, cfg.sponsor_annual)], ""
        return [await render.run(sponsor_annual_story, self.brand, folder.sponsors, cfg.home_course,
                                 cfg.sponsor_period, True, None, cfg.sponsor_style, cfg.sponsor_annual)], ""

    async def weekly_host_story(self, row: "CompRow", results: "CompetitionResults",
                                hosts=None) -> tuple[Story | None, str]:
        """"Tämän viikkokisan isäntänä: …" ja logo. Isäntä kisan tiedoista (weekly_hosts), logo kansiosta."""
        if hosts is None:
            hosts, _ = await self.weekly_hosts(row, results)
        if not hosts:
            return None, "Viikkarin tiedoissa ei ole väyläisäntää (ISÄNTÄ: VÄYLÄ n - nimi)."
        folder = await self.sponsor_folder()
        for host in hosts:
            s = sponsor_data.find_sponsor(folder.holes, host.name, host.hole)
            if s is not None:
                title = clean_title(results.name or row.name)
                when = f" {fmt_short(row.start_at)}" if row.start_at else ""
                story = await render.run(sponsor_weekly_story, self.brand, s, f"{title}{when}", True, None,
                                           self.bot.config.sponsor_style)
                return story, ""
        names = ", ".join(h.text for h in hosts)
        return None, (f"Viikkarin isännän ({names}) logoa ei löytynyt kansiosta {folder.path}. "
                      "Lisää se nimellä vayla_<numero>_<nimi>.png.")

    async def publish_weekly_host(self, row: "CompRow", results: "CompetitionResults") -> bool:
        """Viikkariraportin perään: isännän tarina Discordin tuloskanavalle ja tarinana someen."""
        story, reason = await self.weekly_host_story(row, results)
        if story is None:
            log.info("Viikkarin isännän tarina ohitettu: %s", reason)
            return False
        content, file = self._public_message(story)
        done = await self.bot.send_to("results", content=content, files=[file])
        if self.can_publish():
            ok, _ = await self.publish_story(story)
            done = done or ok
        return bool(done)

    async def next_weekly_row(self, comp: str | None = None) -> "CompRow | None":
        """Tuleva kotiradan viikkari: annettu kisa (numero, linkki tai päivä) tai seuraava 14 päivän sisällä."""
        rows = [r for r in await self.home_competitions(14) if self.is_home_weekly(r)]
        if not comp:
            return rows[0] if rows else None
        day = parse_day(comp, self.bot.now())
        m = re.search(r"(\d{5,})", comp)
        for r in rows:
            if (day is not None and r.start_at and r.start_at.date() == day.date()) or (m and r.id == m.group(1)):
                return r
        return await self.db.get_competition(m.group(1)) if m else None

    async def build_weekly_preview(self, comp: str | None = None) -> tuple[list[Story], str]:
        """Viikkarin ennakkotarina: aika, ilmoittautuneet / maksimi, vapaat paikat, isäntä ja logo, tervetuloa.
        Ilmoittautumislinkki on saatetekstissä (Instagramin rajapinta ei lisää linkkitarraa)."""
        row = await self.next_weekly_row(comp)
        if row is None:
            return [], ("Tulevaa kotiradan viikkaria ei löytynyt (14 päivän sisällä). Anna kisan numero tai linkki "
                        "Metrixistä tai pelipäivä (esim. 14.6.2026).")
        hosts, _ = await self.weekly_hosts(row, SimpleNamespace(name=row.name))
        s = None
        if hosts:
            folder = await self.sponsor_folder()
            s = next((x for h in hosts if (x := sponsor_data.find_sponsor(folder.holes, h.name, h.hole))), None)
        when = fmt_short(row.start_at) if row.start_at else row.date_raw
        story = await render.run(sponsor_preview_story, self.brand, clean_title(row.name), when, row.registered,
                                 row.max_players, s, row.url, True, None, self.bot.config.sponsor_style)
        return [story], ""

    async def home_weekly_soon(self, days: int = 7) -> bool:
        """Onko kotiradalla viikkari seuraavan `days` päivän aikana (= viikkarikausi)."""
        return any(self.is_home_weekly(c) for c in await self.home_competitions(days))

    async def post_sponsor_feature(self, now: datetime | None = None) -> bool:
        """Automaattinen väyläisännän esittely (kerran päivässä, vain viikkarikaudella)."""
        now = now or self.bot.now()
        if await self.db.get_setting(SPONSOR_DATE_KEY) == now.date().isoformat():
            return False
        if not await self.home_weekly_soon():
            return False
        stories, reason = await self.build_sponsor_feature()
        if not stories:
            log.info("Väyläisännän esittely ohitettu: %s", reason)
            return False
        story = stories[0]
        content, file = self._public_message(story)
        done = await self.bot.send_to("results", content=content, files=[file])
        if self.can_publish():
            ok, _ = await self.publish_story(story, feed=True)
            done = done or ok
        if done:
            await self.db.set_setting(SPONSOR_DATE_KEY, now.date().isoformat())
            if self._picked_sponsor is not None:
                await self.db.set_setting(SPONSOR_LAST_KEY, sponsor_data.rotation_key(self._picked_sponsor))
        return bool(done)

    @tasks.loop(minutes=30)
    async def sponsor_feature(self) -> None:
        cfg = self.bot.config
        try:
            now = self.bot.now()
            if now.weekday() in cfg.sponsor_days and now.hour >= cfg.sponsor_hour:
                await self.post_sponsor_feature(now)
        except Exception:
            log.exception("Väyläisännän esittely epäonnistui")

    # -------------------------------------------------------------- #
    # Lähetys
    # -------------------------------------------------------------- #
    @staticmethod
    def _public_message(story: Story) -> tuple[str, discord.File]:
        """Julkinen Discord-viesti: video ja siisti teksti ilman emojeja ja hashtageja."""
        return discord_text(story.caption), discord.File(io.BytesIO(story.data), filename=story.filename)

    @staticmethod
    def _message(story: Story) -> tuple[str, discord.File]:
        """Esikatselu ylläpitäjälle: video ja Instagramin saateteksti sellaisenaan."""
        caption = story.caption if len(story.caption) <= CAPTION_LIMIT else story.caption[:CAPTION_LIMIT] + "…"
        content = f"Saateteksti Instagramiin:\n```\n{caption}\n```"
        return content, discord.File(io.BytesIO(story.data), filename=story.filename)

    async def publish_story(self, story: Story, auto: bool = True, feed: bool = False,
                            instagram: bool = True, facebook: bool = True) -> tuple[bool, list[str]]:
        """Tarina Instagramiin ja seuran Facebook-sivulle. Palauttaa (onnistuiko jokin, viestit).

        `auto` = automaattinen julkaisu: vain palveluihin, joiden *_AUTO_PUBLISH on päällä.
        `feed` = lisäksi tavallisena julkaisuna: Instagramiin Reel, Facebook-sivulle kuva ja teksti.
        Yhden palvelun virhe ei estä toista. `instagram`/`facebook` = False jättää palvelun pois.
        """
        cfg = self.bot.config
        ok, notes = False, []
        if instagram and (cfg.instagram_auto or not auto) and self.instagram.configured:
            try:
                await self.publish_instagram(story)
                if feed:
                    await self.publish_instagram_feed(story)
                ok = True
                notes.append("Julkaistu Instagramiin" + (" tarinana ja tavallisena julkaisuna." if feed else " tarinana."))
            except Exception as exc:     # mikä tahansa virhe (myös aikakatkaisu) ei saa kaataa muita
                log.warning("Instagram-julkaisu epäonnistui (%s): %r", story.filename, exc)
                notes.append(f"Instagram-julkaisu epäonnistui: {exc}")
        if facebook and (cfg.facebook_auto or not auto) and self.facebook.configured:
            try:
                await self.facebook.publish_story(story.data, story.filename)
                if feed:
                    image = story.still or story.data
                    await self.facebook.publish_photo_post(image, discord_text_full(story.caption))
                ok = True
                notes.append("Julkaistu Facebook-sivulle" + (" tarinana ja julkaisuna." if feed else " tarinana."))
            except Exception as exc:
                log.warning("Facebook-julkaisu epäonnistui (%s): %r", story.filename, exc)
                notes.append(f"Facebook-julkaisu epäonnistui: {exc}")
        return ok, notes

    async def publish_carousel(self, stories: list[Story], instagram: bool = True,
                               facebook: bool = True) -> list[str]:
        """Tarinat yhtenä julkaisuna: Instagramiin karuselli (videot), Facebook-sivulle kuvat. Palauttaa viestit."""
        text = "\n\n".join(discord_text_full(s.caption) for s in stories)
        tags = next((line for s in stories for line in s.caption.splitlines() if line.startswith("#")), "")
        notes = []
        if instagram and self.instagram.configured:
            try:
                videos = [s.data if s.filename.endswith(".mp4") else await render.run(still_video, s.data)
                          for s in stories]
                await self.instagram.publish_carousel_videos(videos, f"{text}\n\n{tags}".strip())
                notes.append(f"Julkaistu Instagramiin karusellina ({len(videos)} sivua).")
            except Exception as exc:
                log.warning("Instagram-karuselli epäonnistui: %r", exc)
                notes.append(f"Instagram-karuselli epäonnistui: {exc}")
        if facebook and self.facebook.configured:
            try:
                await self.facebook.publish_photos_post([s.still or s.data for s in stories], text)
                notes.append(f"Julkaistu Facebook-sivulle kuvina ({len(stories)} kuvaa).")
            except Exception as exc:
                log.warning("Facebook-kuvajulkaisu epäonnistui: %r", exc)
                notes.append(f"Facebook-kuvajulkaisu epäonnistui: {exc}")
        return notes

    async def publish_instagram(self, story: Story) -> str:
        """Julkaisee tarinan Instagramiin. Kuva muutetaan ensin lyhyeksi videoksi. Palauttaa julkaisun id:n."""
        video = story.data
        if not story.filename.endswith(".mp4"):
            video = await render.run(still_video, story.data)
        return await self.instagram.publish_story_video(video)

    async def publish_instagram_feed(self, story: Story) -> str:
        """Julkaisee kuvan tavallisena julkaisuna (lyhyt Reel-video) saatetekstin kanssa."""
        video = story.data
        if not story.filename.endswith(".mp4"):
            video = await render.run(still_video, story.data)
        return await self.instagram.publish_feed_video(video, story.caption)

    # -------------------------------------------------------------- #
    # /julkaisu formaatti:<…> [kohde]
    # -------------------------------------------------------------- #
    @app_commands.command(name="julkaisu", description="Tee tarina (kuva tai video): esikatselu, Discord ja/tai Instagram (ylläpitäjä)")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        formaatti="Mikä tarina tehdään",
        kohde="Minne: esikatselu vain sinulle (oletus), Discord, Instagram ja Facebook, vain Facebook tai kaikki",
        paivia="kisat: montako päivää eteenpäin (oletus 14)",
        kisa="viikkari ja yhteistyö viikkari: kisan numero, linkki tai pelipäivä (20.9.2026); kausikooste: vuosi (2026)",
        isanta="yhteistyö: väylän numero tai isännän nimi (oletus: esittelyvuorossa seuraava)",
        otsikko="tapahtuma: esim. Ahonkylän talkoot",
        aika="tapahtuma: esim. la 12.12. klo 10",
        paikka="tapahtuma: oletus kotirata",
        kuvaus="tapahtuma: lyhyt kuvaus, esim. Tervetuloa raivaamaan väylää 7! Kahvia tarjolla.",
    )
    @app_commands.choices(formaatti=FORMAT_CHOICES, kohde=TARGET_CHOICES)
    async def julkaisu(
        self, interaction: discord.Interaction, formaatti: app_commands.Choice[str],
        kohde: app_commands.Choice[str] | None = None, paivia: app_commands.Range[int, 1, 60] = 14,
        kisa: str | None = None, otsikko: str | None = None, aika: str | None = None, paikka: str | None = None,
        kuvaus: str = "", isanta: str | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        target = kohde.value if kohde else "esikatselu"
        fmt_ = formaatti.value
        if fmt_ == "testi":
            await self._connection_test(interaction)
            return
        if fmt_ == "tapahtuma" and not (otsikko and aika):
            await interaction.followup.send("Tapahtumaan tarvitaan otsikko ja aika.", ephemeral=True)
            return
        stories, error = await self.build_format(fmt_, paivia=paivia, kisa=kisa, otsikko=otsikko or "", aika=aika or "",
                                                 paikka=paikka, kuvaus=kuvaus, isanta=isanta or "",
                                                 publish=target != "esikatselu")
        if not stories:
            await interaction.followup.send(error, ephemeral=True)
            return
        # tervehdykset ja kävijäraportit kelikanavalle, muut tuloskanavalle
        channel = "social" if fmt_ in ("keli", "juhla", "kavijat_viikko", "kavijat_kk", "kavijat_kausi", "viikkoennuste",
                                       "viikonloppuennuste") else "results"   # kausi: tuloskanava
        feed = fmt_ in ("viikkari", "kavijat_kk", "kavijat_kausi", "yhteistyo", "yhteistyo_vuosi", "yhteistyo_haku")   # ennakko: vain tarina
        if fmt_ in ("yhteistyo_video", "yhteistyo_netti"):
            target = "esikatselu"     # ladataan käsin (Instagram omalla musiikilla, nettisivu Google Sitesiin)
        await self._deliver(interaction, stories, target, feed=feed, channel=channel, carousel=fmt_ == "kausi")
        if fmt_ == "yhteistyo" and target != "esikatselu" and not isanta and self._picked_sponsor is not None:
            # esittelyvuoro etenee vain julkaisusta (ei esikatselusta eikä itse valitusta isännästä)
            await self.db.set_setting(SPONSOR_LAST_KEY, sponsor_data.rotation_key(self._picked_sponsor))
        if fmt_ == "keli" and self.forecast_error:
            await interaction.followup.send(
                f"Huom: sääennustetta ei saatu, joten videossa ei ole säätä eikä sääefektejä. Syy: {self.forecast_error}",
                ephemeral=True)

    async def _connection_test(self, interaction: discord.Interaction) -> None:
        """Tarkistaa Instagram- ja Facebook-yhteyden (/julkaisu formaatti:Yhteystesti). Ei julkaise mitään."""
        steps = await self.instagram.check() + await self.facebook.check()
        lines = [("✅ " if ok else "❌ ") + text for ok, text in steps]
        lines.append("Kaikki kunnossa." if all(ok for ok, _ in steps) else "Ohje: docs/INSTAGRAM.md")
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    async def build_format(self, fmt_: str, paivia: int = 14, kisa: str | None = None, otsikko: str = "", aika: str = "",
                           paikka: str | None = None, kuvaus: str = "", isanta: str = "",
                           publish: bool = False) -> tuple[list[Story], str]:
        """Tarinat formaatin mukaan. Palauttaa (tarinat, virheteksti, jos tarinoita ei tullut).

        `publish` = julkaistaan (ei esikatselu): viikonloppuennusteen sanontakierto etenee."""
        if fmt_ == "yhteistyo":
            return await self.build_sponsor_feature(isanta)
        if fmt_ == "yhteistyo_vuosi":
            return await self.build_sponsor_annual()
        if fmt_ == "yhteistyo_video":
            return await self.build_sponsor_reels(isanta)
        if fmt_ == "yhteistyo_netti":
            return await self.build_sponsor_web(isanta)
        if fmt_ == "yhteistyo_haku":
            cfg = self.bot.config
            return [await render.run(sponsor_recruit_story, self.brand, cfg.sponsor_contact, cfg.sponsor_info, True, None,
                                     cfg.sponsor_style, cfg.sponsor_font, cfg.sponsor_waves)], ""
        if fmt_ == "viikkari_ennakko":
            return await self.build_weekly_preview(kisa.strip() if kisa else None)
        if fmt_ == "yhteistyo_viikkari":
            found = await self.latest_home_weekly(kisa.strip() if kisa else None)
            if found is None:
                return [], ("Viikkaria ei löytynyt. Anna kisan numero tai linkki Metrixistä, tai pelipäivä "
                            "(esim. 20.9.2026). Ilman valintaa haetaan viimeisin kotiradan viikkari 30 päivän ajalta.")
            story, reason = await self.weekly_host_story(*found)
            return ([story], "") if story else ([], reason)
        if fmt_ == "kisat":
            comps = await self.home_competitions(paivia)
            return [await render.run(upcoming_story, self.brand, self.bot.config.home_course, comps)], ""
        if fmt_ == "tapahtuma":
            place = paikka if paikka is not None else self.bot.config.home_course
            return [await render.run(event_story, self.brand, otsikko[:80], aika[:60], place[:60], kuvaus[:400])], ""
        if fmt_ == "keli":
            story, _ = await self.build_greeting()
            return [story], ""
        if fmt_ in ("viikkoennuste", "viikonloppuennuste"):
            story, reason, state = await self.build_forecast("viikko" if fmt_ == "viikkoennuste" else "viikonloppu")
            if story is not None and publish and state:
                await self.db.set_setting(SAYINGS_STATE_KEY, state)
            return ([story], "") if story else ([], reason)
        if fmt_ == "juhla":
            return [await self.build_holiday(upcoming=True)], ""
        if fmt_ == "viikko":
            story, reason = await self.club_week()
            return ([story], "") if story else ([], reason)
        if fmt_ == "tulokset":
            now = self.bot.now()
            story, reason = await self.club_week(now, since=now - timedelta(days=7))
            return ([story], "") if story else ([], reason)
        if fmt_ == "viikkari":
            found = await self.latest_home_weekly(kisa.strip() if kisa else None)
            if found is None:
                return [], ("Viikkarin tuloksia ei löytynyt. Anna kisan numero tai linkki Metrixistä, tai pelipäivä "
                            "(esim. 20.9.2026). Ilman valintaa haetaan viimeisin kotiradan viikkari 30 päivän ajalta.")
            return [await self.build_weekly(*found)], ""
        if fmt_ in ("kavijat_viikko", "kavijat_kk", "kavijat_kausi"):
            visitors = self.bot.get_cog("Visitors")
            if visitors is None or not visitors.configured:
                return [], "Kävijälaskuria ei ole asetettu (.env: VISITOR_SHEET_ID)."
            try:
                builders = {"kavijat_viikko": visitors.week_story, "kavijat_kk": visitors.month_story,
                            "kavijat_kausi": visitors.season_story}
                story, reason = await builders[fmt_]()
            except VisitorError as exc:
                return [], str(exc)
            return ([story], "") if story else ([], reason)
        if fmt_ == "kausi":
            return await self.build_season_summary(kisa)
        if fmt_ == "aktiivisuus":
            comp_day = self.bot.get_cog("CompetitionDay")
            acts = await comp_day.activities() if comp_day else None
            if acts is None:
                return [], "Seuran aktiivisuussyöte ei auennut (tarvitaan METRIX_CLUB_ID ja toimiva Metrix-kirjautuminen). Katso lokit."
            stories = await comp_day.build_upcoming(self.bot.now().date(), acts)
            return stories, "" if stories else "Seuran jäsenillä ei ole ilmoittautumisia seuraavalle 7 päivälle."
        return [], f"Tuntematon formaatti: {fmt_}"

    async def build_season_summary(self, year: str | None = None) -> tuple[list[Story], str]:
        """Kotiradan kauden kooste tulosarkistosta (season_summary.py). Kolme tarinaa (julkaisussa myös karuselli).

        `year` = kausi (kisa-kentästä, esim. "2026"); oletus: kuluva vuosi lokakuusta alkaen, muuten edellinen.
        """
        cfg = self.bot.config
        now = self.bot.now()
        m = re.search(r"\b(20\d\d)\b", year or "")
        season = int(m.group(1)) if m else (now.year if now.month >= 10 else now.year - 1)
        layouts = tuple(cfg.record_layouts)
        rows = [season_summary.Row(cid, name, day, Kind(kind), holes or 0, mid or "", pname, cls or "", total,
                                   to_par, rholes or 0)
                for cid, name, day, kind, holes, mid, pname, cls, total, to_par, rholes
                in await self.db.season_rows(season, layouts)]
        if not rows:
            return [], (f"Kauden {season} tuloksia ei ole botin arkistossa kotiradan layouteilta "
                        f"({', '.join(layouts)}). Hae ne ensin: python scripts/hae_tulokset.py.")
        record_rounds = [r for cid in layouts for r in await self.db.record_rounds(cid)]
        hosts = season_hosts(sorted({r.competition for r in rows
                                     if season_summary.category(r.kind, r.competition) == season_summary.VIIKKARI}))
        summary = season_summary.summarize(season, cfg.home_course, rows, record_rounds,
                                           ratings=await self.season_ratings(season), hosts=hosts)
        if not any(summary.counts.values()):
            return [], f"Kaudella {season} ei ollut kotiradalla seuran tai SFL:n kisoja arkistossa."
        return await render.run(season_summary_stories, self.brand, summary), ""

    async def season_ratings(self, season: int) -> dict[str, tuple[str, float | None, float | None]]:
        """Seuran nykyisten Metrix-jäsenten rating kauden alussa ja lopussa (metrix_ratings-taulusta).

        Alku = viimeisin rating ennen kauden vuotta, loppu = viimeisin rating vuoden lopussa. Pelaaja, jolla ei
        ollut ratingia ennen kautta (uusi pelaaja), jätetään pois: hänen ensimmäinen ratinginsa ei ole nousu.
        Ratinghistoria haetaan kaikille jäsenille kerralla komennolla /paivita mita:Seuran ratingit.
        """
        ids = [i for i in (await self.db.get_setting(MEMBERS_KEY) or "").split(",")
               if i and i not in self.bot.config.club_exclude_members]
        names = dict(await self.db.club_members())
        out = {}
        for mid in ids:
            history = await self.db.rating_history(mid)
            before = [r for d, r in history if d.year < season]
            during = [r for d, r in history if d.year <= season]
            if before and during:
                out[mid] = (names.get(mid, mid), before[-1], during[-1])
        return out

    async def _deliver(self, interaction: discord.Interaction, stories: list[Story], target: str, feed: bool = False,
                       channel: str = "results", carousel: bool = False) -> None:
        """Esikatselu vain komennon antajalle, tai julkaisu Discordin tuloskanavalle ja/tai Instagramiin.

        `feed` = Instagramiin myös tavallisena julkaisuna (Reel), kuten kotiradan viikkarin tulokset.
        `carousel` = tarinoiden lisäksi yksi yhteinen julkaisu: Instagramiin karuselli, Facebook-sivulle kuvat
        (kauden kooste).
        """
        if target == "esikatselu":
            for story in stories:
                content, file = self._message(story)
                await interaction.followup.send(content=content, file=file, ephemeral=True)
            return
        notes = []
        if target in ("discord", "molemmat"):
            sent = [await self.bot.send_to(channel, content=discord_text(s.caption),
                                           files=[discord.File(io.BytesIO(s.data), filename=s.filename)]) for s in stories]
            label = CHANNEL_KEYS[channel].split(" (")[0]
            notes.append(f"✅ Julkaistu Discordiin ({label})." if all(sent) else
                         f"⚠️ Discord-julkaisu ei onnistunut: aseta kanava (/asetukset → {label}).")
        if target == "facebook":
            if not self.facebook.configured:
                notes.append("Facebook-sivua ei ole asetettu (FACEBOOK_PAGE_ID), joten mitään ei julkaistu.")
            else:
                for story in stories:
                    _, msgs = await self.publish_story(story, auto=False, feed=feed, instagram=False)
                    notes += msgs
                if carousel:
                    notes += await self.publish_carousel(stories, instagram=False)
        if target in ("instagram", "molemmat"):
            if not self.can_publish(auto=False):
                notes.append("Instagram- ja Facebook-tunnuksia ei ole asetettu, joten someen ei julkaistu (docs/INSTAGRAM.md).")
            else:
                for story in stories:
                    _, msgs = await self.publish_story(story, auto=False, feed=feed)
                    notes += msgs
                if carousel:
                    notes += await self.publish_carousel(stories)
        await interaction.followup.send("\n".join(notes), ephemeral=True)

    # -------------------------------------------------------------- #
    # /taustavideo kuva:<kuva> kaytto:<…> (ylläpitäjä)
    # -------------------------------------------------------------- #
    @app_commands.command(name="taustavideo", description="Lisää kuva, josta tehdään tarinoiden taustavideo (ylläpitäjä)")
    @app_commands.describe(kuva="Kuva radalta (jpg tai png)", kaytto="Missä tarinoissa kuvaa käytetään")
    @app_commands.choices(kaytto=PHOTO_KIND_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    async def taustavideo(self, interaction: discord.Interaction, kuva: discord.Attachment,
                          kaytto: app_commands.Choice[str]) -> None:
        """Tallentaa kuvan ja laskee siitä heti valmiin 15 s taustavideon, jotta julkaisut ovat nopeita."""
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            path = await asyncio.to_thread(save_added_photo, await kuva.read(), kaytto.value)
        except Exception as exc:   # ei kuva tai tiedosto rikki
            await interaction.followup.send(f"Kuvaa ei voitu tallentaa: {exc}", ephemeral=True)
            return
        # Kelitervehdys käyttää päivän säätä, joten kesä- ja talvikuvista lasketaan kaikki säät.
        skies = SKIES if kaytto.value in ("kesa", "talvi") else ("puolipilvi",)
        await interaction.followup.send(
            f"Kuva tallennettu ({kaytto.name}). Lasken taustavideot ({len(skies)} kpl, muutama minuutti/kpl). "
            "Kuva on käytössä heti, ja valmiit videot nopeuttavat julkaisuja.", ephemeral=True)
        try:
            made = await render.run(render_backgrounds, self.brand, path, skies)
            text = f"Valmis: {made} taustavideota laskettu kuvasta {Path(path).name}."
        except Exception as exc:
            log.exception("Taustavideon laskeminen epäonnistui")
            text = f"Kuva on tallennettu, mutta taustavideon laskeminen epäonnistui: {exc}"
        try:
            await interaction.followup.send(text, ephemeral=True)
        except discord.HTTPException:   # vastausaika (15 min) ehti umpeutua
            log.info(text)

    # -------------------------------------------------------------- #
    # /rata [aseta] [syy]
    # -------------------------------------------------------------- #
    @app_commands.command(name="rata", description="Onko kotirata auki ja montako kävijää laskuri on laskenut")
    @app_commands.describe(
        aseta="Ylläpitäjä: merkitse rata auki tai kiinni, tai palauta tieto frisbeegolfradat.fi:stä",
        syy="Kiinni-merkinnän syy, esim. talvikausi tai metsätyöt",
    )
    @app_commands.choices(aseta=COURSE_SET_CHOICES)
    async def rata(
        self, interaction: discord.Interaction, aseta: app_commands.Choice[str] | None = None, syy: str | None = None
    ) -> None:
        name = self.bot.config.home_course
        if aseta is not None:
            if not interaction.permissions.manage_guild:
                await interaction.response.send_message("Radan tilan voi asettaa vain ylläpitäjä.", ephemeral=True)
                return
            value = {"auki": "open", "kiinni": f"closed:{(syy or '').strip()[:80]}", "automaattinen": ""}[aseta.value]
            await self.db.set_setting(OVERRIDE_KEY, value)
            kick_site(self.bot, "tila")
            text = ("Radan tila luetaan taas frisbeegolfradat.fi:stä." if aseta.value == "automaattinen" else
                    f"{name} merkitty {aseta.value}. Palauta automaattinen tieto: /rata aseta:Automaattinen.")
            await interaction.response.send_message(text, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        status, _ = await self.course_status()
        text = f"{name} on auki." if status.is_open else f"{name} on kiinni" + (f" ({status.reason})." if status.reason else ".")
        source = {"ylläpitäjä": "ylläpitäjän asetus", "tiedote": "frisbeegolfradat.fi:n tiedote",
                  "talvi": "frisbeegolfradat.fi (ei pelattavissa talvella)"}.get(status.source, "frisbeegolfradat.fi")
        lines = [text, f"Tieto: {source}."]
        visitors = self.bot.get_cog("Visitors")
        if visitors is not None and visitors.configured:
            lines += ["", await visitors.counter_text()]
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    # -------------------------------------------------------------- #
    # Aamun kelitervehdys
    # -------------------------------------------------------------- #
    # Yritetään klo GREETING_HOUR alkaen GREETING_WINDOW_HOURS tunnin ajan, enintään KERRAN TUNNISSA.
    # Uusi yritys tehdään vain, jos edellinen epäonnistui JA Instagramin rajapinta vahvistaa, ettei
    # tilille ole tullut tarinaa edellisen yrityksen jälkeen. Näin tuplia ei synny, vaikka Instagram
    # olisi julkaissut tarinan ja vain vastaus olisi epäonnistunut. Jos tarkistus ei onnistu, uutta
    # yritystä ei tehdä. Epäonnistumisista ilmoitetaan ylläpidon kanavalle.
    @tasks.loop(minutes=15)
    async def daily_greeting(self) -> None:
        now = self.bot.now()
        hour = self.bot.config.greeting_hour
        if hour is None or not hour <= now.hour < hour + GREETING_WINDOW_HOURS:
            return
        slot = f"{now.date().isoformat()}:{now.hour}"
        if await self.db.get_setting(GREETING_TRY_KEY) == slot:
            return
        await self.db.set_setting(GREETING_TRY_KEY, slot)
        try:
            await self.post_greeting_if_nice(now)
        except Exception as exc:   # esim. sääennuste ei vastannut: mitään ei julkaistu
            log.exception("Kelitervehdys epäonnistui")
            last = now.hour >= hour + GREETING_WINDOW_HOURS - 1
            await self._tell_admin(f"Kelitervehdys epäonnistui: {exc}. "
                                   + ("Ei yritetä enää tänään; julkaise tarvittaessa käsin: /julkaisu formaatti:Keli."
                                      if last else "Uusi yritys tunnin päästä."))

    async def post_greeting_if_nice(self, now: datetime | None = None) -> bool:
        """Julkaisee kelitervehdyksen, jos keli on komia eikä tänään ole vielä julkaistu.

        Juhlapäivänä julkaistaan juhlatervehdys (holidays.py) kelitervehdyksen sijaan.

        Instagram-tunnusten kanssa (ja INSTAGRAM_AUTO_PUBLISH=true) video julkaistaan
        suoraan Instagramiin tarinana. Lisäksi se lähetetään Discordin somekanavalle,
        jos sellainen on asetettu (/asetukset social).
        """
        now = now or self.bot.now()
        today = now.date().isoformat()
        if today in (await self.db.get_setting(LAST_GREETING_KEY), await self.db.get_setting(SKIPPED_GREETING_KEY)):
            return False
        started = await self.db.get_setting(GREETING_STARTED_KEY) or ""
        if started.startswith(today) and not await self._safe_to_retry(datetime.fromisoformat(started)):
            await self.db.set_setting(LAST_GREETING_KEY, today)   # ei enää yrityksiä tänään
            return False
        # Juhlapäivänä juhlatervehdys kelitervehdyksen sijaan, kelistä riippumatta.
        holiday = await self.build_holiday(now.date())
        story, nice = (holiday, True) if holiday is not None else await self.build_greeting()
        if holiday is not None:
            await self.post_weather_note(now)          # juhlatervehdyksessä ei ole tilastoriviä: erikseen Discordiin
        if not nice:
            log.info("Kelitervehdys ohitettu tänään: liian kylmä, ukkosta tai kova tuuli")
            await self.db.set_setting(SKIPPED_GREETING_KEY, today)
            await self.post_weather_note(now)          # esim. vuoden kylmin päivä: tervehdystä ei tehdä, rivi silti
            return False
        # Yrityksen alkuhetki talteen ennen julkaisua: seuraava yritys tarkistaa Instagramista,
        # onko tämän hetken jälkeen tullut tarina (eli menikö tämä yritys sittenkin läpi).
        await self.db.set_setting(GREETING_STARTED_KEY, self.bot.now().isoformat())
        done = False
        try:
            if self.can_publish():
                done, _ = await self.publish_story(story)
            content, file = self._public_message(story)
            if await self.bot.send_to("social", content=content, files=[file]):
                done = True
        except Exception:
            log.exception("Kelitervehdyksen julkaisu kaatui kesken")
            done = False
        if done:
            await self.db.set_setting(LAST_GREETING_KEY, today)
        else:
            await self._tell_admin("Kelitervehdyksen julkaisu epäonnistui. Uusi yritys tunnin päästä vain, jos "
                                   "Instagramissa ei näy uutta tarinaa.")
        return done

    async def _safe_to_retry(self, since: datetime) -> bool:
        """Saako epäonnistuneen tervehdyksen yrittää uudelleen: vain jos Instagram vahvistaa,
        ettei edellisen yrityksen jälkeen ole julkaistu tarinaa."""
        if not (self.bot.config.instagram_auto and self.instagram.configured):
            log.info("Kelitervehdystä ei yritetä uudelleen: Instagramista ei voi tarkistaa, menikö edellinen läpi")
            return False
        try:
            count = await self.instagram.stories_since(since - timedelta(minutes=1))
        except Exception as exc:
            log.warning("Instagramin tarinoita ei voitu tarkistaa: %s", exc)
            await self._tell_admin(f"Kelitervehdystä ei yritetty uudelleen: Instagramin tarinoita ei voitu tarkistaa ({exc}).")
            return False
        if count:
            log.info("Kelitervehdys oli sittenkin julkaistu Instagramiin (%d tarinaa): ei uutta yritystä", count)
            await self._tell_admin("Kelitervehdys näkyy Instagramissa, vaikka julkaisu ilmoitti virheestä. Ei uutta yritystä.")
            return False
        return True

    async def _tell_admin(self, text: str) -> None:
        """Ilmoitus ylläpidon kanavalle. Ei kaada mitään, jos kanavaa ei ole tai Discord ei vastaa."""
        try:
            await self.bot.send_to("admin", content=text)
        except Exception:
            log.warning("Ylläpidon ilmoitus epäonnistui: %s", text)

    # -------------------------------------------------------------- #
    # Säätilastot, viikko- ja viikonloppuennuste (weather_stats.py, sayings.py)
    # -------------------------------------------------------------- #
    async def load_sayings(self) -> "sayings_mod.Sayings":
        """Sanontatiedosto (WEATHER_SAYINGS). Uusista virheistä kerrotaan ylläpidolle kerran."""
        s = await asyncio.to_thread(sayings_mod.load, self.bot.config.weather_sayings)
        errors = "; ".join(s.errors)
        if errors != (await self.db.get_setting(SAYINGS_ERRORS_KEY) or ""):
            await self.db.set_setting(SAYINGS_ERRORS_KEY, errors)
            if errors:
                await self._tell_admin(f"Sanontatiedostossa {self.bot.config.weather_sayings} on virheitä "
                                       f"(rivit ohitettiin): {errors[:1500]}")
        return s

    async def weather_note(self, now: datetime | None = None) -> str:
        """Kelitervehdyksen tilastorivi: vuoden ennätys (ennusteen mukaan) ja/tai kalenteripäivä. Tyhjä, jos ei ole."""
        cfg = self.bot.config
        now = now or self.bot.now()
        tz = cfg.timezone
        parts = []
        try:
            first, yesterday = date(now.year, 1, 1), now.date() - timedelta(days=1)
            rows = await self.db.weather_days(first.isoformat(), yesterday.isoformat())
            if len(rows) >= (yesterday - first).days + 1:      # historia täydennetty: muuten väärä "ennätys"
                today = await today_values(self.bot.http_client, cfg.weather_place, cfg.weather_rain_place, now, tz)
                parts.append(record_line(today, [DayValues.from_row(r) for r in rows]))
            elif rows or yesterday >= first:
                log.info("Säähistoria vielä vajaa (%d päivää): ei ennätysriviä tänään", len(rows))
        except Exception as exc:     # noqa: BLE001 - tilastorivi ei saa estää tervehdystä
            log.warning("Säätilastoa ei saatu: %s", exc)
        keys = calendar_keys(now.date(), tz)
        if keys:
            lat, lng = cfg.home_latlon
            parts.append(sayings_mod.calendar_line(await self.load_sayings(), keys,
                                                   daylight_text(now.date(), lat, lng, tz)))
        return " ".join(p for p in parts if p)

    async def post_weather_note(self, now: datetime) -> None:
        """Tilastorivi pelkkänä viestinä Discordin kelikanavalle (kerran päivässä), kun tervehdyksessä sitä ei ole."""
        today = now.date().isoformat()
        try:
            if await self.db.get_setting(WEATHER_NOTE_KEY) == today:
                return
            note = await self.weather_note(now)
            if note and await self.bot.send_to("social", content=note):
                await self.db.set_setting(WEATHER_NOTE_KEY, today)
        except Exception as exc:     # noqa: BLE001 - ei saa estää tervehdystä
            log.warning("Tilastoriviä ei lähetetty: %s", exc)

    def forecast_days_for(self, kind: str, today: date) -> list[date]:
        """Viikko: tänään ja 6 seuraavaa päivää. Viikonloppu: tuleva pe–su (pe–su aikana loput siitä)."""
        if kind == "viikko":
            return [today + timedelta(days=i) for i in range(7)]
        start = today if today.weekday() >= 4 else today + timedelta(days=4 - today.weekday())
        return [start + timedelta(days=i) for i in range(7 - start.weekday())]

    async def build_forecast(self, kind: str) -> tuple[Story | None, str, str]:
        """Viikko- tai viikonloppuennusteen tarina. Palauttaa (tarina, syy jos ei tullut, sanontakierron uusi tila)."""
        cfg = self.bot.config
        now = self.bot.now()
        tz = cfg.timezone
        days = self.forecast_days_for(kind, now.date())
        end = datetime.combine(days[-1], datetime.min.time(), tz) + timedelta(hours=23)
        # Kotiradan koordinaatit (HOME_LATLON, Ahonkylä Metrixin mukaan), otsikkoon radan kylä
        latlon = cfg.home_latlon
        place = cfg.home_course.split()[0] if cfg.home_course else cfg.weather_place
        try:
            hours = await fetch_hours(self.bot.http_client, cfg.weather_place, now, end, tz, latlon)
        except Exception as exc:    # noqa: BLE001
            log.warning("Monen päivän ennustetta ei saatu: %s", exc)
            return None, f"Ilmatieteen laitokselta ei saatu ennustetta: {exc}", ""
        forecast = day_forecasts(hours, days, place, cfg.weather_limits)
        if not forecast:
            return None, "Ilmatieteen laitoksen ennusteessa ei ollut näitä päiviä.", ""
        saying, state = "", ""
        if kind == "viikonloppu":
            saying, state = sayings_mod.weekend_line(await self.load_sayings(),
                                                     await self.db.get_setting(SAYINGS_STATE_KEY))
        story = await render.run(forecast_days_story, self.brand, kind, place, forecast, saying, latlon, True,
                                 getattr(cfg, "saavideo", ""))
        return story, "", state

    async def post_forecast(self, kind: str, now: datetime) -> bool:
        """Julkaisee viikko- tai viikonloppuennusteen tarinana ja Discordin kelikanavalle (kerran päivässä)."""
        key = FORECAST_LAST_KEYS[kind]
        today = now.date().isoformat()
        if await self.db.get_setting(key) == today:
            return False
        story, reason, state = await self.build_forecast(kind)
        if story is None:
            await self._tell_admin(f"{'Viikko' if kind == 'viikko' else 'Viikonloppu'}ennuste jäi tekemättä: {reason}")
            return False
        done = False
        if self.can_publish():
            done, _ = await self.publish_story(story)
        content, file = self._public_message(story)
        if await self.bot.send_to("social", content=content, files=[file]):
            done = True
        if done:
            await self.db.set_setting(key, today)
            if state:
                await self.db.set_setting(SAYINGS_STATE_KEY, state)
        return done

    # Maanantaina klo WEEK_FORECAST_HOUR viikkoennuste, keskiviikkona klo WEEKEND_FORECAST_HOUR viikonloppuennuste.
    # Jos botti oli kiinni tai julkaisu epäonnistui, yritetään kerran tunnissa kolmen tunnin ajan.
    @tasks.loop(minutes=15)
    async def forecast_posts(self) -> None:
        cfg = self.bot.config
        now = self.bot.now()
        for kind, weekday, hour in (("viikko", 0, cfg.week_forecast_hour),
                                    ("viikonloppu", 2, cfg.weekend_forecast_hour)):
            try:
                if hour is None or not 0 <= hour <= 23 or now.weekday() != weekday:
                    continue
                if not hour <= now.hour < hour + FORECAST_WINDOW_HOURS:
                    continue
                if await self.db.get_setting(FORECAST_LAST_KEYS[kind]) == now.date().isoformat():
                    continue
                slot = f"{kind}:{now.date().isoformat()}:{now.hour}"
                if await self.db.get_setting(FORECAST_TRY_KEY) == slot:
                    continue
                await self.db.set_setting(FORECAST_TRY_KEY, slot)
                await self.post_forecast(kind, now)
            except Exception:
                log.exception("%s epäonnistui", "Viikkoennuste" if kind == "viikko" else "Viikonloppuennuste")

    # Säähistoria vuoden ennätyksiin: puuttuvat päivät eiliseen asti, käynnistyessä ja kuuden tunnin välein.
    @tasks.loop(hours=6)
    async def weather_history(self) -> None:
        cfg = self.bot.config
        try:
            await fill_history(self.bot.http_client, self.db, cfg.weather_place, cfg.weather_rain_place,
                               self.bot.now(), cfg.timezone)
        except Exception as exc:     # noqa: BLE001 - yritetään uudelleen seuraavalla kierroksella
            log.warning("Säähistorian täydennys epäonnistui: %s", exc)

    # -------------------------------------------------------------- #
    # Viikon tulokset sunnuntai-iltana
    # -------------------------------------------------------------- #
    # Sunnuntaina klo CLUB_WEEK_HOUR alkaen. Jos botti oli silloin kiinni tai julkaisu epäonnistui,
    # yritetään kerran tunnissa sunnuntain loppuun asti (julkaistu päivä tallessa: ei tuplia).
    @tasks.loop(minutes=15)
    async def weekly_results(self) -> None:
        try:
            now = self.bot.now()
            hour = self.bot.config.club_week_hour
            if now.weekday() != 6 or hour is None or now.hour < hour:
                return
            today = now.date().isoformat()
            if today in (await self.db.get_setting(LAST_CLUB_WEEK_KEY), await self.db.get_setting(SKIPPED_CLUB_WEEK_KEY)):
                return
            slot = f"{today}:{now.hour}"
            if await self.db.get_setting(CLUB_WEEK_TRY_KEY) == slot:
                return
            await self.db.set_setting(CLUB_WEEK_TRY_KEY, slot)
            await self.post_club_week(now)
        except Exception:
            log.exception("Viikon tulokset -tarina epäonnistui")

    async def post_club_week(self, now: datetime | None = None) -> bool:
        """Julkaisee viikon tulokset (kerran viikossa), jos tuloksia on."""
        now = now or self.bot.now()
        if await self.db.get_setting(LAST_CLUB_WEEK_KEY) == now.date().isoformat():
            return False
        story, reason = await self.club_week(now)
        if story is None:
            log.info("Viikon tulokset ohitettu: %s", reason)
            if reason.startswith("Syöte toimii"):     # ei tuloksia tällä viikolla: ei uusia yrityksiä
                await self.db.set_setting(SKIPPED_CLUB_WEEK_KEY, now.date().isoformat())
            return False
        done = False
        if self.can_publish():
            done, _ = await self.publish_story(story)
        content, file = self._public_message(story)
        if await self.bot.send_to("results", content=content, files=[file]):
            done = True
        if done:
            await self.db.set_setting(LAST_CLUB_WEEK_KEY, now.date().isoformat())
        return done

    @daily_greeting.before_loop
    @weekly_results.before_loop
    @sponsor_feature.before_loop
    @sponsor_new_check.before_loop
    @forecast_posts.before_loop
    @weather_history.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Social(bot))
