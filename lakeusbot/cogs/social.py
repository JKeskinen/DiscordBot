"""Somejulkaisut: Instagram-tarinat ja kotiradan tila.

    /tarina kisat [paivia]         tulevat kisat kotiradalla (kuva)
    /tarina tapahtuma ...          seuran oma tapahtuma, esim. talkoot (kuva)
    /tarina keli                   animoitu kelitervehdys (video)
    /tarina viikko                 tämän viikon tuloksia seuran jäseniltä (Metrixin seuran aktiivisuus)
    /tarina viikkari [kisa]        kotiradan viikkarin tulokset (luokittain top 3), oletus viimeisin
    /rata tila                     onko kotirata auki, ja mistä tieto tulee
    /rata kiinni [syy]             ylläpitäjä merkitsee radan kiinni (ohittaa automaattisen tiedon)
    /rata auki                     ylläpitäjä merkitsee radan auki
    /rata automaattinen            palataan frisbeegolfradat.fi:n tietoon

Seuran sisäistä pistekisaa ei näytetä tarinoissa (vain Discordissa: /seura pisteet).
Komennot näyttävät esikatselun vain komennon antajalle. Valinnalla julkaise:True
tarina julkaistaan Instagramiin Metan rajapinnalla (services/instagram.py,
ohje docs/INSTAGRAM.md). Salasanaa ei käytetä.

Kelitervehdys tehdään automaattisesti joka aamu klo GREETING_HOUR, jos sää on komia:
se julkaistaan Instagramiin (INSTAGRAM_AUTO_PUBLISH) ja/tai Discordin somekanavalle
(`/asetukset kanava` → Somejulkaisut), jos sellainen on asetettu. Rata auki: "Nyt on oikein
hyvä keli tulla heittämään!". Rata kiinni: "<rata> on tänään kiinni, mutta sää on
komia!" ja lähiradat.

Kotiradan viikkarin tulokset julkaistaan automaattisesti heti, kun ne löytyvät (jobs.py):
tarinana ja tavallisena julkaisuna (Reel-video), jos INSTAGRAM_AUTO_PUBLISH=true.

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

from ..services.fgr import ATTRIBUTION, CourseStatus, FgrClient
from ..services.http import FetchError
from ..services.instagram import InstagramClient, InstagramError
from ..services.metrix_activity import ACTIVITY_URL, build_week, parse_activity, played_between, week_start, winners
from ..services.metrix_results import fetch_results
from ..models import Kind
from ..services.weather import Forecast, fetch_forecast
from ..stories import (
    Brand,
    Story,
    club_week_story,
    event_story,
    weekly_results_story,
    greeting_texts,
    greeting_video,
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
LAST_CLUB_WEEK_KEY = "club_week.last_date"
CAPTION_LIMIT = 1900                    # Discordin viestin raja on 2000 merkkiä
JULKAISE_OHJE = "True = julkaise heti Instagramiin tarinana. Oletus: vain esikatselu sinulle."


def course_matches(course: str, home: str) -> bool:
    """Onko kisan rata kotirata? Verrataan kotiradan nimen ensimmäiseen sanaan ("Ahonkylä")."""
    key = (home.split() or [""])[0].lower()
    return bool(key) and key in (course or "").lower()


class Social(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        if cfg.greeting_hour is not None and 0 <= cfg.greeting_hour <= 23:
            self.daily_greeting.change_interval(time=time(hour=cfg.greeting_hour, tzinfo=cfg.timezone))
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
                                 c.source_logos, c.club_photos_winter, c.photo_sun)

    @property
    def instagram(self) -> InstagramClient:
        c = self.bot.config
        return InstagramClient(self.bot._session, c.instagram_user_id, c.instagram_token, c.instagram_tags)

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
        try:
            return await fetch_forecast(self.bot.http_client, cfg.weather_place, self.bot.now(), cfg.timezone, latlon)
        except Exception as exc:  # noqa: BLE001 - säätä ei saatu: tervehdys tehdään ilman sitä
            log.warning("Sääennustetta ei saatu: %s", exc)
            return None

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
        g = greeting_texts(
            cfg.home_course, status.is_open, forecast, cfg.nice_weather_min_temp, nearby, next_comp,
            reason="" if status.reason in ("", "suljettu") else status.reason, footer=" · ".join(t for _, t in sources),
            now=self.bot.now(),
        )
        g = dataclasses.replace(g, sources=tuple(sources))
        story = await asyncio.to_thread(greeting_video, self.brand, g)
        return story, g.nice

    async def build_club_week(self, now: datetime | None = None, latest: bool = False) -> Story | None:
        """Tämän viikon (ma–nyt) tulokset seuran jäseniltä. None, jos tuloksia ei ole tai syöte ei aukea.

        latest=True (testikomento): jos tällä viikolla ei ole tuloksia, käytetään viimeisintä
        viikkoa, jolta syötteessä on pelattuja kierroksia.
        """
        cfg = self.bot.config
        if not cfg.metrix_club_id or not self.bot.metrix:
            return None
        text = await self.bot.metrix.fetch_page(ACTIVITY_URL.format(id=cfg.metrix_club_id))
        if text is None:
            return None
        now = now or self.bot.now()
        acts = parse_activity(text, cfg.timezone)
        week = played_between(acts, week_start(now), now)
        if not week and latest:
            played = [a.start_at for a in acts if a.played and a.start_at and a.start_at <= now]
            if played:
                now = week_start(max(played)) + timedelta(days=7) - timedelta(seconds=1)
                week = played_between(acts, week_start(now), now)
        if not week:
            return None
        results = {}
        for comp_id in {a.competition_id for a in week}:
            try:
                results[comp_id] = await fetch_results(self.bot.http_client, comp_id)
            except (FetchError, ValueError) as exc:     # sijoitus jää pois, tulos tulee syötteestä
                log.warning("Kisan %s tulosten haku epäonnistui: %s", comp_id, exc)
        blocks = build_week(week, results)
        return await asyncio.to_thread(club_week_story, self.brand, blocks, winners(blocks), now.date())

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
        """Kotiradan viikkarin tulokset Instagramiin: tarina ja tavallinen julkaisu (Reel).

        Kutsutaan jobs.py:stä, kun tulokset löytyvät. Vain jos INSTAGRAM_AUTO_PUBLISH=true.
        """
        cfg = self.bot.config
        if not (cfg.instagram_auto and self.instagram.configured and self.is_home_weekly(row)):
            return False
        story = await asyncio.to_thread(self.weekly_story, row, results)
        try:
            await self.publish_instagram(story)
            await self.publish_instagram_feed(story)
            return True
        except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
            log.warning("Viikkarin tulosten Instagram-julkaisu epäonnistui: %s", exc)
            return False

    # -------------------------------------------------------------- #
    # Lähetys
    # -------------------------------------------------------------- #
    @staticmethod
    def _message(story: Story) -> tuple[str, discord.File]:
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

    async def _reply(self, interaction: discord.Interaction, story: Story, publish: bool = False,
                     feed: bool = False) -> None:
        """Esikatselu ylläpitäjälle (vain hänelle) ja pyydettäessä julkaisu Instagramiin."""
        content, file = self._message(story)
        if publish:
            if not self.instagram.configured:
                content += "\nInstagram-tunnuksia ei ole asetettu, joten tarinaa ei julkaistu (docs/INSTAGRAM.md)."
            else:
                try:
                    await self.publish_instagram(story)
                    content += "\n✅ Julkaistu Instagramiin tarinana."
                    if feed:
                        await self.publish_instagram_feed(story)
                        content += "\n✅ Julkaistu myös tavallisena julkaisuna."
                except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                    log.warning("Instagram-julkaisu epäonnistui: %s", exc)
                    content += f"\n⚠️ Instagram-julkaisu epäonnistui: {exc}"
        await interaction.followup.send(content=content, file=file, ephemeral=True)

    # -------------------------------------------------------------- #
    # /tarina
    # -------------------------------------------------------------- #
    tarina = app_commands.Group(
        name="tarina",
        description="Instagram-tarinat seuran somea varten",
        default_permissions=discord.Permissions(manage_guild=True),
    )

    @tarina.command(name="kisat", description="Kuva tulevista kisoista kotiradalla")
    @app_commands.describe(paivia="Montako päivää eteenpäin (oletus 14)", julkaise=JULKAISE_OHJE)
    async def tarina_kisat(self, interaction: discord.Interaction, paivia: app_commands.Range[int, 1, 60] = 14,
                           julkaise: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        comps = await self.home_competitions(paivia)
        story = await asyncio.to_thread(upcoming_story, self.brand, self.bot.config.home_course, comps)
        await self._reply(interaction, story, julkaise)

    @tarina.command(name="tapahtuma", description="Kuva seuran omasta tapahtumasta (talkoot, kisailta tms.)")
    @app_commands.describe(
        otsikko="Esim. Ahonkylän talkoot",
        aika="Esim. la 12.12. klo 10",
        paikka="Oletus: kotirata",
        kuvaus="Lyhyt kuvaus, esim. Tervetuloa raivaamaan väylää 7! Kahvia tarjolla.",
        julkaise=JULKAISE_OHJE,
    )
    async def tarina_tapahtuma(
        self, interaction: discord.Interaction, otsikko: str, aika: str, paikka: str | None = None, kuvaus: str = "",
        julkaise: bool = False,
    ) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        place = paikka if paikka is not None else self.bot.config.home_course
        story = await asyncio.to_thread(event_story, self.brand, otsikko[:80], aika[:60], place[:60], kuvaus[:400])
        await self._reply(interaction, story, julkaise)

    @tarina.command(name="keli", description="Animoitu kelitervehdys (rata auki tai kiinni)")
    @app_commands.describe(julkaise=JULKAISE_OHJE)
    async def tarina_keli(self, interaction: discord.Interaction, julkaise: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        story, _ = await self.build_greeting()
        await self._reply(interaction, story, julkaise)

    @tarina.command(name="viikko", description="Tämän viikon tuloksia seuran jäseniltä (Metrix)")
    @app_commands.describe(julkaise=JULKAISE_OHJE)
    async def tarina_viikko(self, interaction: discord.Interaction, julkaise: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        story = await self.build_club_week()
        if story is None:
            await interaction.followup.send(
                "Tällä viikolla ei ole vielä seuran jäsenten tuloksia, tai seuran aktiivisuussyöte ei aukea "
                "(tarvitaan METRIX_CLUB_ID ja Metrix-kirjautuminen).", ephemeral=True)
            return
        await self._reply(interaction, story, julkaise)

    @tarina.command(name="viikkari", description="Kotiradan viikkarin tulokset (luokittain top 3)")
    @app_commands.describe(kisa="Kisan numero Metrixissä. Oletus: viimeisin kotiradan viikkari",
                           julkaise="True = julkaise tarinana ja tavallisena julkaisuna. Oletus: esikatselu")
    async def tarina_viikkari(self, interaction: discord.Interaction, kisa: str | None = None,
                              julkaise: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        found = await self.latest_home_weekly(kisa.strip() if kisa else None)
        if found is None:
            await interaction.followup.send("Kotiradan viikkarin tuloksia ei löytynyt (30 päivän ajalta).", ephemeral=True)
            return
        story = await asyncio.to_thread(self.weekly_story, *found)
        await self._reply(interaction, story, julkaise, feed=True)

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
    @tasks.loop(time=time(hour=8))
    async def daily_greeting(self) -> None:
        try:
            await self.post_greeting_if_nice()
        except Exception:
            log.exception("Kelitervehdys epäonnistui")

    async def post_greeting_if_nice(self, now: datetime | None = None) -> bool:
        """Julkaisee kelitervehdyksen, jos keli on komia eikä tänään ole vielä julkaistu.

        Instagram-tunnusten kanssa (ja INSTAGRAM_AUTO_PUBLISH=true) video julkaistaan
        suoraan Instagramiin tarinana. Lisäksi se lähetetään Discordin somekanavalle,
        jos sellainen on asetettu (/asetukset kanava social).
        """
        today = (now or self.bot.now()).date().isoformat()
        if await self.db.get_setting(LAST_GREETING_KEY) == today:
            return False
        story, nice = await self.build_greeting()
        if not nice:
            log.info("Kelitervehdys ohitettu: keli ei ole komia")
            return False
        done = False
        cfg = self.bot.config
        if cfg.instagram_auto and self.instagram.configured:
            try:
                await self.publish_instagram(story)
                done = True
            except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                log.warning("Kelitervehdyksen Instagram-julkaisu epäonnistui: %s", exc)
        content, file = self._message(story)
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
        content, file = self._message(story)
        if await self.bot.send_to("social", content=content, files=[file]):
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
