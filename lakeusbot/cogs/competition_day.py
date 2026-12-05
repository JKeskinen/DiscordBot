"""Kisapäivän julkaisut: aamun "Onnea kisaan!" ja illan tulokset.

Automaattisesti Discordin tuloskanavalle (/asetukset kanava → Tulokset ja seuramenestys) ja
Instagramiin tarinana vasta, kun COMP_INSTAGRAM=true (aluksi vain Discord, jotta ulkoasu
ehditään tarkistaa):

    klo COMP_MORNING_HOUR (9)     "Onnea kisaan!": tänään alkavat kisat, joihin seuran jäseniä on
                                  ilmoittautunut (PDGA, viikkarit, parikisat), paikkakunta ja sää
    klo COMP_EVENING_HOUR (21)    päivän tulokset kaikista kisoista, joissa jäseniä pelasi. Jos kierros
                                  on vielä kesken, odotetaan (tarkistus 15 min välein) klo 23 asti.

PDGA-kisat ja viikkarit (myös parikisat) tulevat aina omina videoinaan.

Säännöt ja tekstit: services/competition_day.py. Seurapisteet kirjataan lopputuloksesta
(jobs.py:n pistekisa), mutta ne näkyvät vain Discordissa.

Komennot (ylläpitäjä). Video julkaistaan Discordin tuloskanavalle, instagram:True myös Instagramiin:

    /testiaktiivisuusjulkaisu [instagram]   tulevat kisat (7 pv), joihin jäseniä on ilmoittautunut
    /testitulokset [instagram]              jäsenten tulokset viimeisen 7 päivän ajalta
    /pistetilanne [jakso]                   seuran pistekisan tilanne (kaikille)
"""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import formatting as fmt
from ..models import CompetitionResults
from ..scoring import period_start, standings
from ..services.competition_day import (
    UPCOMING_DAYS,
    ROUND_GAP_DAYS,
    DayCompetition,
    FinishedEvent,
    ResultBlock,
    competitions_on,
    day_range,
    finished_events,
    missing_results,
    morning_competitions,
    result_block,
    split_by_kind,
    upcoming_competitions,
)
from ..services.http import FetchError
from ..services.instagram import InstagramError
from ..services.metrix_activity import ACTIVITY_URL, Activity, parse_activity
from ..services.metrix_lists import classify
from ..services.metrix_results import fetch_results
from ..services.weather import fetch_forecast
from ..stories import Story, warm_backgrounds, competition_evening_story, competition_morning_story, competition_upcoming_story
from .results import PERIOD_CHOICES
from .ui import send_pages

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from ..db import CompRow

log = logging.getLogger(__name__)

MORNING_KEY = "compday.morning"        # päivä, jolta aamun julkaisu on tehty
EVENING_KEY = "compday.evening"        # päivä, jolta illan julkaisu on tehty
MORNING_WINDOW_HOURS = 3               # aamun julkaisu vain tämän ajan sisällä (ei myöhään iltapäivällä)
POINTS_KEY = "compday.points"          # päivä, jolta seurapisteet on päivitetty syötteestä
WARM_KEY = "compday.backgrounds"       # päivä, jolta taustavideot on laskettu valmiiksi
POINTS_HOUR = 3                        # pisteet päivitetään kerran päivässä yöllä tästä tunnista alkaen
LAST_EVENING_HOUR = 23                 # viimeinen tarkistus: julkaistaan, vaikka joku kierros olisi kesken
DISCORD_LIMIT = 1900

def discord_text(caption: str) -> str:
    """Saateteksti Discordiin ilman hashtageja."""
    text = "\n".join(line for line in caption.splitlines() if not line.startswith("#")).strip()
    return text if len(text) <= DISCORD_LIMIT else text[:DISCORD_LIMIT] + "…"


class CompetitionDay(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        if any(h is not None and 0 <= h <= 23 for h in (cfg.comp_morning_hour, cfg.comp_evening_hour)):
            self.tick.start()
        self.points_tick.start()

    async def cog_unload(self) -> None:
        self.tick.cancel()
        self.points_tick.cancel()

    # -------------------------------------------------------------- #
    # Tiedot
    # -------------------------------------------------------------- #
    async def activities(self) -> list[Activity] | None:
        """Seuran aktiivisuussyöte. None, jos syöte ei aukea (seura-id tai kirjautuminen puuttuu)."""
        cfg = self.bot.config
        if not cfg.metrix_club_id or not self.bot.metrix:
            return None
        text = await self.bot.metrix.fetch_page(ACTIVITY_URL.format(id=cfg.metrix_club_id))
        return parse_activity(text, cfg.timezone) if text is not None else None

    async def _enrich(self, comps: list[DayCompetition], day: date) -> dict[str, "CompRow"]:
        """Täydentää kisojen tyypin, paikkakunnan ja pääkisan tietokannasta.

        Palauttaa kisan nimi -> tietokantarivi (pääkisa, jos löytyi), seurapisteitä varten.
        """
        tz = self.bot.config.timezone
        first, last = day_range(day)
        start, end = datetime.combine(first, time(), tz), datetime.combine(last, time(), tz)
        rows: dict[str, "CompRow"] = {}
        for c in comps:
            row = None
            for rid in c.round_ids:
                if row := await self.db.get_competition(rid):
                    break
            parent = await self.db.find_by_name(c.name, start, end)
            info = parent or row
            c.kind = info.kind if info else classify("", f"{c.name} {c.round_name}", "")
            c.city = info.city if info and info.city else (row.city if row else "")
            if parent and parent.id not in c.round_ids:
                c.parent_id = parent.id
                if parent.end_at and parent.end_at.date() > day:
                    c.continues = True
            if info:
                rows[c.name] = info
        return rows

    async def _forecast(self, c: DayCompetition, day: date) -> str:
        if not c.city:
            return ""
        cfg = self.bot.config
        when = datetime.combine(day, time(12), cfg.timezone)
        try:
            return (await fetch_forecast(self.bot.http_client, c.city, when, cfg.timezone)).summary
        except Exception as exc:  # noqa: BLE001 - ennuste jää pois
            log.warning("Ennustetta ei saatu (%s): %s", c.city, exc)
            return ""

    async def _results(self, comp_id: str) -> CompetitionResults | None:
        try:
            return await fetch_results(self.bot.http_client, comp_id)
        except (FetchError, ValueError) as exc:
            log.warning("Kisan %s tulosten haku epäonnistui: %s", comp_id, exc)
            return None

    @property
    def brand(self):
        social = self.bot.get_cog("Social")
        return social.brand if social else None

    # -------------------------------------------------------------- #
    # Aamu ja ilta
    # -------------------------------------------------------------- #
    async def build_morning(self, day: date, acts: list[Activity]) -> list[Story]:
        """Aamun "Onnea kisaan!": PDGA-kisat ja viikkarit omina videoinaan."""
        comps = morning_competitions(competitions_on(acts, day))
        if not comps or self.brand is None:
            return []
        await self._enrich(comps, day)
        for c in comps:
            c.forecast = await self._forecast(c, day)
        return [await asyncio.to_thread(competition_morning_story, self.brand, group, day, True, name)
                for name, group in split_by_kind(comps)]

    async def build_upcoming(self, today: date, acts: list[Activity]) -> list[Story]:
        """Tulevat kisat, joihin jäseniä on ilmoittautunut: PDGA-kisat ja viikkarit omina videoinaan."""
        comps = upcoming_competitions(acts, today)
        if not comps or self.brand is None:
            return []
        for day in sorted({c.start_at.date() for c in comps if c.start_at}):
            await self._enrich([c for c in comps if c.start_at and c.start_at.date() == day], day)
        for c in comps:
            if c.start_at:
                c.forecast = await self._forecast(c, c.start_at.date())
        return [await asyncio.to_thread(competition_upcoming_story, self.brand, group, today, True, name)
                for name, group in split_by_kind(comps)]

    async def build_evening(self, day: date, acts: list[Activity]
                            ) -> tuple[list[Story], list[str], list[tuple["CompRow", CompetitionResults]]]:
        """Illan tulokset: PDGA-kisat ja viikkarit omina videoinaan.

        Palauttaa (videot, kesken olevat pelaajat, lopputulokset pisteitä varten).
        """
        comps = competitions_on(acts, day)
        rows = await self._enrich(comps, day)
        missing: list[str] = []
        finals: list[tuple["CompRow", CompetitionResults]] = []
        stories: list[Story] = []
        for name, group in split_by_kind(comps):
            blocks: list[ResultBlock] = []
            for c in group:
                round_res = await self._results(c.round_ids[0])
                for rid in c.round_ids[1:]:             # harvinainen: kaksi kierrosta samana päivänä
                    if (more := await self._results(rid)) and round_res is None:
                        round_res = more
                    elif more and round_res:
                        seen = {x.metrix_id for x in round_res.rows}
                        round_res.rows += [r for r in more.rows if r.metrix_id not in seen]
                missing += missing_results(c, round_res)
                total = await self._results(c.parent_id) if not c.continues and c.parent_id else None
                block = result_block(c, round_res, total)
                if block is None:
                    continue
                blocks.append(block)
                if block.final and c.name in rows and (total or round_res):
                    finals.append((rows[c.name], total or round_res))
            if blocks and self.brand is not None:
                stories.append(await asyncio.to_thread(competition_evening_story, self.brand, blocks, day, True, name))
        return stories, missing, finals

    async def record_points(self, finals: list[tuple["CompRow", CompetitionResults]]) -> None:
        """Lopputulokset seuran pistekisaan (sama kirjaus kuin jobs.py:n tuloshaussa; ei tuplaa)."""
        jobs = self.bot.get_cog("Jobs")
        if jobs is None:
            return
        members = await self.db.club_member_ids()
        for row, results in finals:
            await jobs._record_club_results(row, results, members)

    async def sync_points(self, acts: list[Activity] | None = None, force: bool = False) -> int:
        """Kirjaa seurapisteet syötteen päättyneistä kisoista (myös kun botti oli kisapäivänä kiinni).

        Monipäiväinen kisa kirjataan pääkisan id:llä ja yhteistuloksella, kuten jobs.py tekee, joten
        sama kisa ei tule kahdesti. Jo kirjattuja kisoja ei haeta uudelleen. Palauttaa uusien tulosten määrän.
        """
        now = self.bot.now()
        if not force and (now.hour < POINTS_HOUR or await self.db.get_setting(POINTS_KEY) == now.date().isoformat()):
            return 0
        jobs = self.bot.get_cog("Jobs")
        if acts is None:
            acts = await self.activities()
        if acts is None or jobs is None:
            return 0
        await self.db.set_setting(POINTS_KEY, now.date().isoformat())
        done = await self.db.club_result_ids()
        members = await self.db.club_member_ids()
        tz = self.bot.config.timezone
        added = 0
        for ev in finished_events(acts, now.date()):
            first = ev.start_at.date()
            parent = await self.db.find_by_name(ev.name, datetime.combine(first - timedelta(days=ROUND_GAP_DAYS), time(), tz),
                                                datetime.combine(first + timedelta(days=1), time(), tz))
            if parent and parent.id not in ev.round_ids and parent.start_at and parent.start_at.date() <= first:
                row = parent
            else:
                row = await self.db.get_competition(ev.round_ids[-1]) or _feed_row(ev)
            if row.id in done:
                continue
            results = await self._results(row.id)
            if results is None:
                continue
            before = await self.db.count_club_results()
            await jobs._record_club_results(row, results, members | set(ev.players))
            added += await self.db.count_club_results() - before
            done.add(row.id)
            await asyncio.sleep(1)             # ei kuormiteta Metrixiä
        if added:
            log.info("Seurapisteet: %d uutta tulosta syötteestä", added)
        return added

    async def publish(self, story: Story, instagram: bool | None = None) -> bool:
        """Discordin tuloskanavalle ja, jos `instagram`, myös Instagramiin tarinana.

        Automaattisissa julkaisuissa `instagram` = COMP_INSTAGRAM (oletus false: aluksi vain Discordiin).
        """
        cfg = self.bot.config
        if instagram is None:
            instagram = cfg.comp_instagram and cfg.instagram_auto
        done = False
        social = self.bot.get_cog("Social")
        if instagram and social is not None and social.instagram.configured:
            try:
                await social.publish_instagram(story)
                done = True
            except (InstagramError, aiohttp.ClientError, RuntimeError) as exc:
                log.warning("Kisapäivän Instagram-julkaisu epäonnistui: %s", exc)
        file = discord.File(io.BytesIO(story.data), filename=story.filename)
        if await self.bot.send_to("results", content=discord_text(story.caption), files=[file]):
            done = True
        return done

    async def post_morning(self, now: datetime) -> bool:
        acts = await self.activities()
        if acts is None:
            return False
        stories = await self.build_morning(now.date(), acts)
        await self.db.set_setting(MORNING_KEY, now.date().isoformat())   # ei kisoja = ei julkaisua tänään
        return any([await self.publish(story) for story in stories])

    async def post_evening(self, now: datetime) -> bool:
        acts = await self.activities()
        if acts is None:
            return False
        stories, missing, finals = await self.build_evening(now.date(), acts)
        if missing and now.hour < LAST_EVENING_HOUR:
            log.info("Kisapäivän tulokset odottavat: kierros kesken (%s)", ", ".join(missing))
            return False
        await self.db.set_setting(EVENING_KEY, now.date().isoformat())
        if not stories:
            return False
        await self.record_points(finals)
        return any([await self.publish(story) for story in stories])

    @tasks.loop(minutes=15)
    async def tick(self) -> None:
        cfg = self.bot.config
        now = self.bot.now()
        today = now.date().isoformat()
        try:
            m = cfg.comp_morning_hour
            if m is not None and 0 <= m <= now.hour < m + MORNING_WINDOW_HOURS and await self.db.get_setting(MORNING_KEY) != today:
                await self.post_morning(now)
            e = cfg.comp_evening_hour
            if e is not None and 0 <= e <= now.hour and await self.db.get_setting(EVENING_KEY) != today:
                await self.post_evening(now)
        except Exception:
            log.exception("Kisapäivän julkaisu epäonnistui")

    @tasks.loop(hours=1)
    async def points_tick(self) -> None:
        try:
            await self.sync_points()
        except Exception:
            log.exception("Seurapisteiden päivitys syötteestä epäonnistui")
        try:
            await self.warm_backgrounds()
        except Exception:
            log.exception("Taustavideoiden esilaskenta epäonnistui")

    async def warm_backgrounds(self) -> int:
        """Kerran yössä: kauden kuvien taustavideot valmiiksi, jotta päivän julkaisut valmistuvat nopeasti."""
        now = self.bot.now()
        if now.hour < POINTS_HOUR or self.brand is None or await self.db.get_setting(WARM_KEY) == now.date().isoformat():
            return 0
        await self.db.set_setting(WARM_KEY, now.date().isoformat())
        made = await asyncio.to_thread(warm_backgrounds, self.brand, now.date())
        if made:
            log.info("Taustavideoita laskettu valmiiksi: %d", made)
        return made

    @points_tick.before_loop
    async def _points_wait(self) -> None:
        await self.bot.wait_until_ready()

    @tick.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    # -------------------------------------------------------------- #
    # Komennot
    # -------------------------------------------------------------- #
    async def _post(self, interaction: discord.Interaction, stories: list[Story], instagram: bool) -> None:
        where = "Discordin tuloskanavalle ja Instagramiin" if instagram else "Discordin tuloskanavalle"
        ok = all([await self.publish(story, instagram) for story in stories])
        await interaction.followup.send(
            f"✅ {len(stories)} video{'ta' if len(stories) > 1 else ''} julkaistu: {where}." if ok else
            "⚠️ Julkaisu ei onnistunut: aseta tuloskanava (/asetukset kanava → Tulokset ja seuramenestys).",
            ephemeral=True)

    @app_commands.command(name="testiaktiivisuusjulkaisu", description="Video: tulevat kisat, joihin seuran jäseniä on ilmoittautunut")
    @app_commands.describe(instagram="True = julkaise myös Instagramiin. Oletus: vain Discordin tuloskanavalle")
    @app_commands.default_permissions(manage_guild=True)
    async def testiaktiivisuusjulkaisu(self, interaction: discord.Interaction, instagram: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        acts = await self.activities()
        if acts is None:
            await interaction.followup.send("Seuran aktiivisuussyöte ei aukea (tarvitaan METRIX_CLUB_ID ja Metrix-kirjautuminen).",
                                            ephemeral=True)
            return
        stories = await self.build_upcoming(self.bot.now().date(), acts)
        if not stories:
            await interaction.followup.send(f"Seuran jäsenillä ei ole ilmoittautumisia seuraavalle {UPCOMING_DAYS} päivälle.",
                                            ephemeral=True)
            return
        await self._post(interaction, stories, instagram)

    @app_commands.command(name="testitulokset", description="Video: seuran jäsenten tulokset viimeisen 7 päivän ajalta")
    @app_commands.describe(instagram="True = julkaise myös Instagramiin. Oletus: vain Discordin tuloskanavalle")
    @app_commands.default_permissions(manage_guild=True)
    async def testitulokset(self, interaction: discord.Interaction, instagram: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        social = self.bot.get_cog("Social")
        now = self.bot.now()
        story = await social.build_club_week(now, since=now - timedelta(days=7)) if social else None
        if story is None:
            await interaction.followup.send("Viimeisen 7 päivän ajalta ei löytynyt jäsenten tuloksia (tai syöte ei aukea).",
                                            ephemeral=True)
            return
        await self._post(interaction, [story], instagram)

    @app_commands.command(name="pistetilanne", description="Seuran sisäisen pistekisan tilanne")
    @app_commands.describe(jakso="Viikko, kuukausi tai koko kausi (oletus: kausi)")
    @app_commands.choices(jakso=PERIOD_CHOICES)
    async def pistetilanne(self, interaction: discord.Interaction, jakso: app_commands.Choice[str] | None = None) -> None:
        since, label = period_start(jakso.value if jakso else "kausi", self.bot.now())
        table = standings(await self.db.club_results_between(since, None))
        pages = fmt.paginate(
            f"{self.bot.config.club_name}: pistekisa, {label}",
            fmt.standings_lines(table),
            fmt.RESULTS,
            empty="Ei vielä pisteitä tällä jaksolla. Pisteet kertyvät seuran jäsenten kisatuloksista.",
            per_page=15,
        )
        for page in pages:
            page.set_footer(text="Osallistuminen 1 p · voitto +5 · 2. +3 · 3. +2 · PDGA-kisat ×2")
        await send_pages(interaction, pages)


def _feed_row(ev: FinishedEvent) -> "CompRow":
    """Tietokantarivi kisalle, jota ei ole kisalistoilla (esim. viikkari muualla kuin seuratuilla alueilla)."""
    from ..db import CompRow

    rid = ev.round_ids[-1]
    return CompRow(rid, ev.name, f"https://discgolfmetrix.com/{rid}", "", classify("", ev.event_name, ""), "",
                   ev.start_at, None, "", "", "", "", None, "", None, None, None, None, "")


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(CompetitionDay(bot))
