"""Somejulkaisut: Instagram-tarinat ja kotiradan tila.

    /julkaisu tarina formaatti:<…> [kohde]   kaikki tarinat yhdellä komennolla (ylläpitäjä):
        aktiivisuus   tulevat kisat (7 pv), joihin jäseniä on ilmoittautunut (video)
        tulokset      jäsenten tulokset viimeisen 7 päivän ajalta (video)
        viikko        tämän viikon tuloksia seuran jäseniltä (Metrixin seuran aktiivisuus)
        viikkari      kotiradan viikkarin tulokset (luokittain top 3), [kisa], oletus viimeisin
        kisat         tulevat kisat kotiradalla, [paivia]
        keli          animoitu kelitervehdys (video)
        juhla         juhlapäivän tervehdys (tänään, tai esikatseluna seuraava juhlapäivä)
        tapahtuma     seuran oma tapahtuma, esim. talkoot: otsikko, aika, [paikka], [kuvaus]
      kohde: esikatselu vain sinulle (oletus), Discordin tuloskanava, Instagram tai molemmat
    /rata tila                     onko kotirata auki, ja mistä tieto tulee
    /rata kiinni [syy]             ylläpitäjä merkitsee radan kiinni (ohittaa automaattisen tiedon)
    /rata auki                     ylläpitäjä merkitsee radan auki
    /rata automaattinen            palataan frisbeegolfradat.fi:n tietoon

Seuran sisäistä pistekisaa ei näytetä tarinoissa (vain Discordissa: /seura pisteet).
Oletuksena komento näyttää esikatselun vain komennon antajalle. Instagramiin
tarina julkaistaan Metan rajapinnalla (services/instagram.py,
ohje docs/INSTAGRAM.md). Salasanaa ei käytetä.

Kelitervehdys tehdään automaattisesti joka aamu klo GREETING_HOUR (tai heti, jos botti käynnistyy
kolmen tunnin sisällä siitä), ellei ole liian kylmä,
ukkosta tai kova tuuli (WEATHER_*-rajat): se julkaistaan Instagramiin (INSTAGRAM_AUTO_PUBLISH)
ja/tai Discordin kelikanavalle (`/asetukset kanava` → Keli ja rata), jos sellainen on asetettu.
Teksti valitaan kelin tason mukaan (stories.py: OPEN_TEXTS ja CLOSED_SUBS), ja mukana on
auringonlasku ja viimeinen aloitusaika (services/sun.py).

Kotiradan viikkarin tulokset julkaistaan automaattisesti heti, kun ne löytyvät (jobs.py):
tarinana ja tavallisena julkaisuna (Reel-video), jos INSTAGRAM_AUTO_PUBLISH=true.

Juhlapäivinä (holidays.py: uusi vuosi, vappu, juhannus, itsenäisyyspäivä, joulu ja muut pyhät)
aamun tervehdys on juhlatervehdys kelitervehdyksen sijaan, kelistä riippumatta. Kuvat
kansiosta HOLIDAY_PHOTOS (oletus data/juhlat), esim. data/juhlat/itsenaisyyspaiva.jpg.

Viikon tulokset -tarina tehdään automaattisesti sunnuntaisin klo CLUB_WEEK_HOUR
(oletus 20) ja julkaistaan samoin kuin kelitervehdys, jos viikolla on tuloksia.

Tiedot: sää Ilmatieteen laitokselta (services/weather.py), radan tila ja
lähiradat frisbeegolfradat.fi:stä (services/fgr.py), kuvat stories.py:ssä.
"""
from __future__ import annotations

import asyncio
import dataclasses
import io
import logging
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .competition_day import discord_text
from ..bot import CHANNEL_KEYS
from ..services.fgr import ATTRIBUTION, CourseStatus, FgrClient
from ..services.http import FetchError
from ..services.instagram import InstagramClient, InstagramError
from ..services.metrix_activity import ACTIVITY_URL, build_week, parse_activity, played_between, week_start, winners
from ..services.metrix_results import fetch_results
from ..holidays import caption as holiday_caption, holiday_for, holiday_photos, next_holiday
from ..models import Kind
from ..services.sun import daylight_note, sunset
from ..services.weather import Forecast, fetch_forecast, forecast_url
from ..stories import (
    Brand,
    Story,
    club_week_story,
    event_story,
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

OVERRIDE_KEY = "course.override"        # "" = automaattinen, "open", "closed:<syy>"
LAST_GREETING_KEY = "greeting.last_date"
SKIPPED_GREETING_KEY = "greeting.skipped_date"   # päivä, jolloin sää esti tervehdyksen
PLAY_START_HOUR, PLAY_END_HOUR = 9, 21   # heittoaika kelin tasoa varten: klo 9 – auringonlasku (enintään 21)
GREETING_WINDOW_HOURS = 3   # tervehdys tehdään klo GREETING_HOUR … +3 h, jos se ei ole vielä mennyt
LAST_CLUB_WEEK_KEY = "club_week.last_date"
CAPTION_LIMIT = 1900                    # Discordin viestin raja on 2000 merkkiä
FORMAT_CHOICES = [
    app_commands.Choice(name="Aktiivisuus: tulevat kisat, joihin jäseniä on ilmoittautunut", value="aktiivisuus"),
    app_commands.Choice(name="Tulokset: jäsenten tulokset viimeisen 7 päivän ajalta", value="tulokset"),
    app_commands.Choice(name="Viikko: tämän viikon tuloksia seuran jäseniltä", value="viikko"),
    app_commands.Choice(name="Viikkari: kotiradan viikkarin tulokset (luokittain top 3)", value="viikkari"),
    app_commands.Choice(name="Kisat: tulevat kisat kotiradalla", value="kisat"),
    app_commands.Choice(name="Keli: animoitu kelitervehdys", value="keli"),
    app_commands.Choice(name="Juhla: juhlapäivän tervehdys (tänään tai seuraava juhlapäivä)", value="juhla"),
    app_commands.Choice(name="Tapahtuma: seuran oma tapahtuma (talkoot, kisailta)", value="tapahtuma"),
]
TARGET_CHOICES = [
    app_commands.Choice(name="Esikatselu vain minulle", value="esikatselu"),
    app_commands.Choice(name="Discordin tuloskanava", value="discord"),
    app_commands.Choice(name="Instagram", value="instagram"),
    app_commands.Choice(name="Discord ja Instagram", value="molemmat"),
]


def course_matches(course: str, home: str) -> bool:
    """Onko kisan rata kotirata? Verrataan kotiradan nimen ensimmäiseen sanaan ("Ahonkylä")."""
    key = (home.split() or [""])[0].lower()
    return bool(key) and key in (course or "").lower()


class Social(commands.Cog):
    forecast_error = ""     # viimeisimmän sääennustehaun virhe (näytetään esikatselussa)

    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        if cfg.greeting_hour is not None and 0 <= cfg.greeting_hour <= 23:
            self.daily_greeting.start()
        if cfg.club_week_hour is not None and 0 <= cfg.club_week_hour <= 23:
            self.weekly_results.change_interval(time=time(hour=cfg.club_week_hour, tzinfo=cfg.timezone))
            self.weekly_results.start()

    async def cog_unload(self) -> None:
        self.daily_greeting.cancel()
        self.weekly_results.cancel()

    @property
    def brand(self) -> Brand:
        c = self.bot.config
        return Brand.from_config(c.club_name, c.club_color, c.club_logo, c.club_photos, c.story_template, c.club_video,
                                 c.source_logos, c.club_photos_winter, c.photo_sun, c.story_photos, c.course_logo)

    @property
    def instagram(self) -> InstagramClient:
        c = self.bot.config
        return InstagramClient(self.bot._session, c.instagram_user_id, c.instagram_token)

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
        rows = await self.db.upcoming(now, now + timedelta(days=days))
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
                next_comp = f"{c.name} ({c.start_at:%d.%m. klo %H:%M})" if c.start_at else c.name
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
        )
        g = dataclasses.replace(g, sources=tuple(sources))
        story = await asyncio.to_thread(greeting_video, self.brand, g)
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
        return await asyncio.to_thread(holiday_story, self.brand, holiday.title, holiday.subtitle(day), holiday.lines,
                                       holiday.key, text, photos, day)

    async def build_club_week(self, now: datetime | None = None, since: datetime | None = None) -> Story | None:
        """Tämän viikon (ma–nyt) tulokset seuran jäseniltä. None, jos tuloksia ei ole tai syöte ei aukea."""
        story, _ = await self.club_week(now, since)
        return story

    async def club_week(self, now: datetime | None = None, since: datetime | None = None) -> tuple[Story | None, str]:
        """Kuten build_club_week, mutta palauttaa myös syyn, jos tarinaa ei tullut.

        `since` korvaa viikon alun (/julkaisu tarina formaatti:tulokset: viimeiset 7 päivää).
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
        if not week:
            return None, (f"Syöte toimii, mutta seuran jäsenillä ei ole tuloksia {start:%d.%m.} jälkeen "
                          "(viikko alkaa maanantaista).")
        results = {}
        for comp_id in {a.competition_id for a in week}:
            try:
                results[comp_id] = await fetch_results(self.bot.http_client, comp_id)
            except (FetchError, ValueError) as exc:     # sijoitus jää pois, tulos tulee syötteestä
                log.warning("Kisan %s tulosten haku epäonnistui: %s", comp_id, exc)
        blocks = build_week(week, results)
        return await asyncio.to_thread(club_week_story, self.brand, blocks, winners(blocks), now.date()), ""

    def is_home_weekly(self, row: "CompRow") -> bool:
        return row.kind in (Kind.VIIKKOKISA, Kind.PARIKISA) and course_matches(row.course, self.bot.config.home_course)

    async def latest_home_weekly(self, comp_id: str | None = None) -> tuple["CompRow", "CompetitionResults"] | None:
        """Annettu kisa tai viimeisin kotiradan viikkari, jolla on tulokset (30 päivän ajalta)."""
        if comp_id:
            row, res = await self.db.get_competition(comp_id), await self.db.get_results(comp_id)
            return (row, res) if row and res else None
        now = self.bot.now()
        found = [(r, res) for r, res in await self.db.results_between(now - timedelta(days=30), now, None)
                 if self.is_home_weekly(r)]
        return found[-1] if found else None

    def weekly_story(self, row: "CompRow", results: "CompetitionResults") -> Story:
        return weekly_results_story(self.brand, results, row.start_at, f"{row.url}&view=result")

    async def publish_weekly_results(self, row: "CompRow", results: "CompetitionResults") -> bool:
        """Kotiradan viikkarin tulosvideo Discordin tuloskanavalle ja Instagramiin (tarina + Reel).

        Kutsutaan jobs.py:stä, kun tulokset löytyvät. Instagramiin vain, jos INSTAGRAM_AUTO_PUBLISH=true.
        """
        cfg = self.bot.config
        if not self.is_home_weekly(row):
            return False
        to_instagram = cfg.instagram_auto and self.instagram.configured
        if not to_instagram and not await self.bot.channel_id("results"):
            return False
        story = await asyncio.to_thread(self.weekly_story, row, results)
        content, file = self._public_message(story)
        done = await self.bot.send_to("results", content=content, files=[file])
        if to_instagram:
            try:
                await self.publish_instagram(story)
                await self.publish_instagram_feed(story)
                done = True
            except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                log.warning("Viikkarin tulosten Instagram-julkaisu epäonnistui: %s", exc)
        return done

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

    async def publish_instagram(self, story: Story) -> str:
        """Julkaisee tarinan Instagramiin. Kuva muutetaan ensin lyhyeksi videoksi. Palauttaa julkaisun id:n."""
        video = story.data
        if not story.filename.endswith(".mp4"):
            video = await asyncio.to_thread(still_video, story.data)
        return await self.instagram.publish_story_video(video)

    async def publish_instagram_feed(self, story: Story) -> str:
        """Julkaisee kuvan tavallisena julkaisuna (lyhyt Reel-video) saatetekstin kanssa."""
        video = story.data
        if not story.filename.endswith(".mp4"):
            video = await asyncio.to_thread(still_video, story.data)
        return await self.instagram.publish_feed_video(video, story.caption)

    # -------------------------------------------------------------- #
    # /julkaisu tarina <formaatti> [kohde]
    # -------------------------------------------------------------- #
    julkaisu = app_commands.Group(
        name="julkaisu",
        description="Somejulkaisut: tarinat Instagramiin ja Discordin tuloskanavalle",
        default_permissions=discord.Permissions(manage_guild=True),
    )

    @julkaisu.command(name="tarina", description="Tee tarina (kuva tai video): esikatselu, Discord ja/tai Instagram")
    @app_commands.describe(
        formaatti="Mikä tarina tehdään",
        kohde="Minne: esikatselu vain sinulle (oletus), Discordin tuloskanava, Instagram tai molemmat",
        paivia="kisat: montako päivää eteenpäin (oletus 14)",
        kisa="viikkari: kisan numero Metrixissä (oletus viimeisin kotiradan viikkari)",
        otsikko="tapahtuma: esim. Ahonkylän talkoot",
        aika="tapahtuma: esim. la 12.12. klo 10",
        paikka="tapahtuma: oletus kotirata",
        kuvaus="tapahtuma: lyhyt kuvaus, esim. Tervetuloa raivaamaan väylää 7! Kahvia tarjolla.",
    )
    @app_commands.choices(formaatti=FORMAT_CHOICES, kohde=TARGET_CHOICES)
    async def julkaisu_tarina(
        self, interaction: discord.Interaction, formaatti: app_commands.Choice[str],
        kohde: app_commands.Choice[str] | None = None, paivia: app_commands.Range[int, 1, 60] = 14,
        kisa: str | None = None, otsikko: str | None = None, aika: str | None = None, paikka: str | None = None,
        kuvaus: str = "",
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        target = kohde.value if kohde else "esikatselu"
        fmt_ = formaatti.value
        if fmt_ == "tapahtuma" and not (otsikko and aika):
            await interaction.followup.send("Tapahtumaan tarvitaan otsikko ja aika.", ephemeral=True)
            return
        stories, error = await self.build_format(fmt_, paivia=paivia, kisa=kisa, otsikko=otsikko or "", aika=aika or "",
                                                 paikka=paikka, kuvaus=kuvaus)
        if not stories:
            await interaction.followup.send(error, ephemeral=True)
            return
        channel = "social" if fmt_ in ("keli", "juhla") else "results"   # tervehdykset kelikanavalle, muut tuloskanavalle
        await self._deliver(interaction, stories, target, feed=fmt_ == "viikkari", channel=channel)
        if fmt_ == "keli" and self.forecast_error:
            await interaction.followup.send(
                f"Huom: sääennustetta ei saatu, joten videossa ei ole säätä eikä sääefektejä. Syy: {self.forecast_error}",
                ephemeral=True)

    @julkaisu.command(name="instagramtesti", description="Tarkista Instagram-yhteys ja julkaisuoikeus (ei julkaise mitään)")
    async def julkaisu_instagramtesti(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        steps = await self.instagram.check()
        lines = [("✅ " if ok else "❌ ") + text for ok, text in steps]
        lines.append("Kaikki kunnossa." if all(ok for ok, _ in steps) else "Ohje: docs/INSTAGRAM.md")
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    async def build_format(self, fmt_: str, paivia: int = 14, kisa: str | None = None, otsikko: str = "", aika: str = "",
                           paikka: str | None = None, kuvaus: str = "") -> tuple[list[Story], str]:
        """Tarinat formaatin mukaan. Palauttaa (tarinat, virheteksti, jos tarinoita ei tullut)."""
        if fmt_ == "kisat":
            comps = await self.home_competitions(paivia)
            return [await asyncio.to_thread(upcoming_story, self.brand, self.bot.config.home_course, comps)], ""
        if fmt_ == "tapahtuma":
            place = paikka if paikka is not None else self.bot.config.home_course
            return [await asyncio.to_thread(event_story, self.brand, otsikko[:80], aika[:60], place[:60], kuvaus[:400])], ""
        if fmt_ == "keli":
            story, _ = await self.build_greeting()
            return [story], ""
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
                return [], "Kotiradan viikkarin tuloksia ei löytynyt (30 päivän ajalta)."
            return [await asyncio.to_thread(self.weekly_story, *found)], ""
        if fmt_ == "aktiivisuus":
            comp_day = self.bot.get_cog("CompetitionDay")
            acts = await comp_day.activities() if comp_day else None
            if acts is None:
                return [], "Seuran aktiivisuussyöte ei auennut (tarvitaan METRIX_CLUB_ID ja toimiva Metrix-kirjautuminen). Katso lokit."
            stories = await comp_day.build_upcoming(self.bot.now().date(), acts)
            return stories, "" if stories else "Seuran jäsenillä ei ole ilmoittautumisia seuraavalle 7 päivälle."
        return [], f"Tuntematon formaatti: {fmt_}"

    async def _deliver(self, interaction: discord.Interaction, stories: list[Story], target: str, feed: bool = False,
                       channel: str = "results") -> None:
        """Esikatselu vain komennon antajalle, tai julkaisu Discordin tuloskanavalle ja/tai Instagramiin.

        `feed` = Instagramiin myös tavallisena julkaisuna (Reel), kuten kotiradan viikkarin tulokset.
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
                         f"⚠️ Discord-julkaisu ei onnistunut: aseta kanava (/asetukset kanava → {label}).")
        if target in ("instagram", "molemmat"):
            if not self.instagram.configured:
                notes.append("Instagram-tunnuksia ei ole asetettu, joten Instagramiin ei julkaistu (docs/INSTAGRAM.md).")
            else:
                try:
                    for story in stories:
                        await self.publish_instagram(story)
                        if feed:
                            await self.publish_instagram_feed(story)
                    notes.append("✅ Julkaistu Instagramiin" + (" tarinana ja tavallisena julkaisuna." if feed else " tarinana."))
                except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                    log.warning("Instagram-julkaisu epäonnistui: %s", exc)
                    notes.append(f"⚠️ Instagram-julkaisu epäonnistui: {exc}")
        await interaction.followup.send("\n".join(notes), ephemeral=True)

    # -------------------------------------------------------------- #
    # /rata
    # -------------------------------------------------------------- #
    rata = app_commands.Group(name="rata", description="Kotiradan tila")

    @rata.command(name="tila", description="Onko kotirata auki")
    async def rata_tila(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        status, _ = await self.course_status()
        name = self.bot.config.home_course
        text = f"{name} on auki." if status.is_open else f"{name} on kiinni" + (f" ({status.reason})." if status.reason else ".")
        source = {"ylläpitäjä": "ylläpitäjän asetus", "tiedote": "frisbeegolfradat.fi:n tiedote",
                  "talvi": "frisbeegolfradat.fi (ei pelattavissa talvella)"}.get(status.source, "frisbeegolfradat.fi")
        await interaction.followup.send(f"{text}\nTieto: {source}.", ephemeral=True)

    @rata.command(name="kiinni", description="Merkitse kotirata kiinni (ylläpitäjä)")
    @app_commands.describe(syy="Syy, esim. talvikausi tai metsätyöt")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def rata_kiinni(self, interaction: discord.Interaction, syy: str | None = None) -> None:
        await self.db.set_setting(OVERRIDE_KEY, f"closed:{(syy or '').strip()[:80]}")
        await interaction.response.send_message(
            f"{self.bot.config.home_course} merkitty kiinni. Palauta automaattinen tieto komennolla /rata automaattinen.", ephemeral=True)

    @rata.command(name="auki", description="Merkitse kotirata auki (ylläpitäjä)")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def rata_auki(self, interaction: discord.Interaction) -> None:
        await self.db.set_setting(OVERRIDE_KEY, "open")
        await interaction.response.send_message(
            f"{self.bot.config.home_course} merkitty auki. Palauta automaattinen tieto komennolla /rata automaattinen.", ephemeral=True)

    @rata.command(name="automaattinen", description="Radan tila frisbeegolfradat.fi:stä (ylläpitäjä)")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def rata_automaattinen(self, interaction: discord.Interaction) -> None:
        await self.db.set_setting(OVERRIDE_KEY, "")
        await interaction.response.send_message("Radan tila luetaan taas frisbeegolfradat.fi:stä.", ephemeral=True)

    # -------------------------------------------------------------- #
    # Aamun kelitervehdys
    # -------------------------------------------------------------- #
    # Tarkistetaan vartin välein klo GREETING_HOUR alkaen GREETING_WINDOW_HOURS tunnin ajan. Näin
    # tervehdys tulee myös, jos botti käynnistyy vasta klo 8 jälkeen tai julkaisu epäonnistuu
    # ensimmäisellä kerralla (esim. hetkellinen verkkokatko). Kiinteä kellonaika (tasks.loop(time=))
    # ohitti koko päivän, jos se ei osunut kohdalleen.
    @tasks.loop(minutes=15)
    async def daily_greeting(self) -> None:
        now = self.bot.now()
        hour = self.bot.config.greeting_hour
        if hour is None or not hour <= now.hour < hour + GREETING_WINDOW_HOURS:
            return
        try:
            await self.post_greeting_if_nice(now)
        except Exception:
            log.exception("Kelitervehdys epäonnistui, yritetään uudelleen vartin päästä")

    async def post_greeting_if_nice(self, now: datetime | None = None) -> bool:
        """Julkaisee kelitervehdyksen, jos keli on komia eikä tänään ole vielä julkaistu.

        Juhlapäivänä julkaistaan juhlatervehdys (holidays.py) kelitervehdyksen sijaan.

        Instagram-tunnusten kanssa (ja INSTAGRAM_AUTO_PUBLISH=true) video julkaistaan
        suoraan Instagramiin tarinana. Lisäksi se lähetetään Discordin somekanavalle,
        jos sellainen on asetettu (/asetukset kanava social).
        """
        day = (now or self.bot.now()).date()
        today = day.isoformat()
        if today in (await self.db.get_setting(LAST_GREETING_KEY), await self.db.get_setting(SKIPPED_GREETING_KEY)):
            return False
        # Juhlapäivänä juhlatervehdys kelitervehdyksen sijaan, kelistä riippumatta.
        holiday = await self.build_holiday(day)
        story, nice = (holiday, True) if holiday is not None else await self.build_greeting()
        if not nice:
            log.info("Kelitervehdys ohitettu tänään: liian kylmä, ukkosta tai kova tuuli")
            await self.db.set_setting(SKIPPED_GREETING_KEY, today)
            return False
        done = False
        cfg = self.bot.config
        if cfg.instagram_auto and self.instagram.configured:
            try:
                await self.publish_instagram(story)
                done = True
            except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                log.warning("Kelitervehdyksen Instagram-julkaisu epäonnistui: %s", exc)
        content, file = self._public_message(story)
        if await self.bot.send_to("social", content=content, files=[file]):
            done = True
        if done:
            await self.db.set_setting(LAST_GREETING_KEY, today)
        return done

    # -------------------------------------------------------------- #
    # Viikon tulokset sunnuntai-iltana
    # -------------------------------------------------------------- #
    @tasks.loop(time=time(hour=20))
    async def weekly_results(self) -> None:
        try:
            now = self.bot.now()
            if now.weekday() == 6:
                await self.post_club_week(now)
        except Exception:
            log.exception("Viikon tulokset -tarina epäonnistui")

    async def post_club_week(self, now: datetime | None = None) -> bool:
        """Julkaisee viikon tulokset (kerran viikossa), jos tuloksia on."""
        now = now or self.bot.now()
        if await self.db.get_setting(LAST_CLUB_WEEK_KEY) == now.date().isoformat():
            return False
        story = await self.build_club_week(now)
        if story is None:
            log.info("Viikon tulokset ohitettu: ei tuloksia")
            return False
        done = False
        if self.bot.config.instagram_auto and self.instagram.configured:
            try:
                await self.publish_instagram(story)
                done = True
            except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                log.warning("Viikon tulosten Instagram-julkaisu epäonnistui: %s", exc)
        content, file = self._public_message(story)
        if await self.bot.send_to("results", content=content, files=[file]):
            done = True
        if done:
            await self.db.set_setting(LAST_CLUB_WEEK_KEY, now.date().isoformat())
        return done

    @daily_greeting.before_loop
    @weekly_results.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Social(bot))
