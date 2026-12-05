"""Kisapäivän julkaisut: aamun "Onnea kisaan!" ja PDGA-kisojen illan tulokset.

Automaattisesti Discordin tuloskanavalle (/asetukset kanava → Tulokset ja seuramenestys) ja
Instagramiin tarinana vasta, kun COMP_INSTAGRAM=true (aluksi vain Discord, jotta ulkoasu
ehditään tarkistaa):

    klo COMP_MORNING_HOUR (9)     "Onnea kisaan!": tänään alkavat kisat, joihin seuran jäseniä on
                                  ilmoittautunut (PDGA, viikkarit, parikisat), paikkakunta ja sää
    klo COMP_EVENING_HOUR (21)    PDGA-kisojen päivän tulokset. Jos kierros on vielä kesken,
                                  odotetaan (tarkistus 15 min välein) klo 23 asti.

Säännöt ja tekstit: services/competition_day.py. Seurapisteet kirjataan lopputuloksesta
(jobs.py:n pistekisa), mutta ne näkyvät vain Discordissa.

Komennot (ylläpitäjä, esikatselu näkyy vain komennon antajalle):

    /testikisajulkaisu vaihe [paiva] [julkaise]    aamun tai illan julkaisu valitulle päivälle
                                                  (julkaise: discord = vain tuloskanavalle, instagram = myös IG)
    /testiaktiivisuusjulkaisu [julkaise]           mitä seuran aktiivisuussyötteessä on + viikon tulokset
                                                  (tämä viikko, tai viimeisin viikko, jolla on tuloksia)
    /pistetilanne [jakso]                          seuran pistekisan tilanne (kaikille)
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import formatting as fmt
from ..models import CompetitionResults, Kind
from ..scoring import period_start, standings
from ..services.competition_day import (
    DayCompetition,
    ResultBlock,
    competitions_on,
    day_range,
    missing_results,
    morning_competitions,
    result_block,
)
from ..services.http import FetchError
from ..services.instagram import InstagramError
from ..services.metrix_activity import ACTIVITY_URL, Activity, parse_activity
from ..services.metrix_lists import classify
from ..services.metrix_results import fetch_results
from ..services.weather import fetch_forecast
from ..stories import Story, competition_evening_story, competition_morning_story
from .results import PERIOD_CHOICES
from .ui import send_pages

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from ..db import CompRow

log = logging.getLogger(__name__)

MORNING_KEY = "compday.morning"        # päivä, jolta aamun julkaisu on tehty
EVENING_KEY = "compday.evening"        # päivä, jolta illan julkaisu on tehty
MORNING_WINDOW_HOURS = 3               # aamun julkaisu vain tämän ajan sisällä (ei myöhään iltapäivällä)
LAST_EVENING_HOUR = 23                 # viimeinen tarkistus: julkaistaan, vaikka joku kierros olisi kesken
DISCORD_LIMIT = 1900

JULKAISE_CHOICES = [
    app_commands.Choice(name="discord: vain Discordin tuloskanavalle", value="discord"),
    app_commands.Choice(name="instagram: Discordiin ja Instagramiin", value="instagram"),
]
JULKAISE_OHJE = "Oletus: esikatselu vain sinulle. discord = tuloskanavalle, instagram = myös Instagramiin"

VAIHE_CHOICES = [
    app_commands.Choice(name="aamu: Onnea kisaan!", value="aamu"),
    app_commands.Choice(name="ilta: PDGA-kisojen tulokset", value="ilta"),
]


def parse_day(text: str | None, today: date) -> date | None:
    """Päivä komennosta: tyhjä = tänään, "eilen", "5.12.", "5.12.2026" tai "2026-12-05"."""
    text = (text or "").strip().lower()
    if not text or text == "tänään":
        return today
    if text == "eilen":
        return today - timedelta(days=1)
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text):
        y, mo, d = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.?(\d{4})?", text):
        d, mo = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else today.year
    else:
        return None
    try:
        return date(y, mo, d)
    except ValueError:
        return None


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

    async def cog_unload(self) -> None:
        self.tick.cancel()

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
    async def build_morning(self, day: date, acts: list[Activity]) -> tuple[Story | None, list[DayCompetition]]:
        comps = morning_competitions(competitions_on(acts, day))
        if not comps or self.brand is None:
            return None, comps
        await self._enrich(comps, day)
        for c in comps:
            c.forecast = await self._forecast(c, day)
        story = await asyncio.to_thread(competition_morning_story, self.brand, comps, day)
        return story, comps

    async def build_evening(self, day: date, acts: list[Activity]
                            ) -> tuple[Story | None, list[ResultBlock], list[str], list[tuple["CompRow", CompetitionResults]]]:
        """Illan tarina PDGA-kisoista. Palauttaa (tarina, lohkot, kesken olevat pelaajat, lopputulokset pisteitä varten)."""
        comps = competitions_on(acts, day)
        rows = await self._enrich(comps, day)
        blocks: list[ResultBlock] = []
        missing: list[str] = []
        finals: list[tuple["CompRow", CompetitionResults]] = []
        for c in (c for c in comps if c.kind is Kind.PDGA):
            round_res = await self._results(c.round_ids[0])
            for rid in c.round_ids[1:]:                 # harvinainen: kaksi kierrosta samana päivänä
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
        if not blocks or self.brand is None:
            return None, blocks, missing, finals
        story = await asyncio.to_thread(competition_evening_story, self.brand, blocks, day)
        return story, blocks, missing, finals

    async def record_points(self, finals: list[tuple["CompRow", CompetitionResults]]) -> None:
        """Lopputulokset seuran pistekisaan (sama kirjaus kuin jobs.py:n tuloshaussa; ei tuplaa)."""
        jobs = self.bot.get_cog("Jobs")
        if jobs is None:
            return
        members = await self.db.club_member_ids()
        for row, results in finals:
            await jobs._record_club_results(row, results, members)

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
        story, _ = await self.build_morning(now.date(), acts)
        await self.db.set_setting(MORNING_KEY, now.date().isoformat())   # ei kisoja = ei julkaisua tänään
        return await self.publish(story) if story else False

    async def post_evening(self, now: datetime) -> bool:
        acts = await self.activities()
        if acts is None:
            return False
        story, _, missing, finals = await self.build_evening(now.date(), acts)
        if missing and now.hour < LAST_EVENING_HOUR:
            log.info("Kisapäivän tulokset odottavat: kierros kesken (%s)", ", ".join(missing))
            return False
        await self.db.set_setting(EVENING_KEY, now.date().isoformat())
        if story is None:
            return False
        await self.record_points(finals)
        return await self.publish(story)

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

    @tick.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    # -------------------------------------------------------------- #
    # Komennot
    # -------------------------------------------------------------- #
    async def _preview(self, interaction: discord.Interaction, story: Story, notes: list[str], publish: str | None) -> None:
        content = "\n".join(notes + ["", "Saateteksti:", f"```\n{discord_text(story.caption)}\n```"])
        if publish:
            where = "Discordin tuloskanavalle ja Instagramiin" if publish == "instagram" else "Discordin tuloskanavalle"
            content += f"\n✅ Julkaistu: {where}." if await self.publish(story, publish == "instagram") else \
                "\n⚠️ Julkaisu ei onnistunut (tuloskanava tai Instagram-tunnukset puuttuvat, katso lokit)."
        file = discord.File(io.BytesIO(story.data), filename=story.filename)
        await interaction.followup.send(content=content[:DISCORD_LIMIT], file=file, ephemeral=True)

    @app_commands.command(name="testikisajulkaisu", description="Kisapäivän julkaisu: aamun tsemppi tai illan PDGA-tulokset")
    @app_commands.describe(vaihe="aamu = Onnea kisaan!, ilta = PDGA-kisojen tulokset",
                           paiva="Päivä, esim. 5.12.2026, 2026-12-05 tai eilen (oletus tänään)",
                           julkaise=JULKAISE_OHJE)
    @app_commands.choices(vaihe=VAIHE_CHOICES, julkaise=JULKAISE_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    async def testikisajulkaisu(self, interaction: discord.Interaction, vaihe: app_commands.Choice[str],
                                paiva: str | None = None,
                                julkaise: app_commands.Choice[str] | None = None) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        day = parse_day(paiva, self.bot.now().date())
        if day is None:
            await interaction.followup.send("Päivää ei tunnistettu. Esimerkki: 5.12.2026", ephemeral=True)
            return
        acts = await self.activities()
        if acts is None:
            await interaction.followup.send("Seuran aktiivisuussyöte ei aukea (tarvitaan METRIX_CLUB_ID ja Metrix-kirjautuminen).",
                                            ephemeral=True)
            return
        all_comps = competitions_on(acts, day)
        found = ", ".join(f"{c.name} ({len(c.players)})" for c in all_comps) or "ei yhtään"
        notes = [f"{day:%d.%m.%Y}: syötteessä kisat {found}."]
        if vaihe.value == "aamu":
            story, comps = await self.build_morning(day, acts)
            skipped = [c.name for c in all_comps if not c.first_day]
            if skipped:
                notes.append(f"Ei aamun tsemppiä (kisa alkoi jo aiemmin): {', '.join(skipped)}.")
            if story is None:
                await interaction.followup.send("\n".join(notes + ["Tälle päivälle ei ole aamun tsemppiä."]), ephemeral=True)
                return
        else:
            story, blocks, missing, finals = await self.build_evening(day, acts)
            if missing:
                notes.append(f"Kierroksen tulos puuttuu vielä: {', '.join(missing)}.")
            for b in blocks:
                notes.append(f"{b.title}: {'lopputulos' if b.final else 'kisa jatkuu, kierroksen tulos'}.")
            if story is None:
                await interaction.followup.send("\n".join(notes + ["Tälle päivälle ei ole PDGA-kisojen tuloksia jäseniltä."]),
                                                ephemeral=True)
                return
            if julkaise:
                await self.record_points(finals)
        await self._preview(interaction, story, notes, julkaise.value if julkaise else None)

    @app_commands.command(name="testiaktiivisuusjulkaisu", description="Seuran aktiivisuussyötteen sisältö ja viikon tulokset -tarina")
    @app_commands.describe(julkaise=JULKAISE_OHJE)
    @app_commands.choices(julkaise=JULKAISE_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    async def testiaktiivisuusjulkaisu(self, interaction: discord.Interaction,
                                       julkaise: app_commands.Choice[str] | None = None) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        acts = await self.activities()
        if acts is None:
            await interaction.followup.send("Seuran aktiivisuussyöte ei aukea (tarvitaan METRIX_CLUB_ID ja Metrix-kirjautuminen).",
                                            ephemeral=True)
            return
        now = self.bot.now()
        played = [a for a in acts if a.played]
        coming = sorted((a for a in acts if not a.played and a.start_at and a.start_at >= now - timedelta(hours=12)),
                        key=lambda a: a.start_at)
        lines = [f"Syötteessä {len(acts)} riviä: {len(played)} pelattua kierrosta, {len(coming)} tulevaa ilmoittautumista."]
        by_comp: dict[tuple[str, str], list[str]] = {}
        for a in coming:
            by_comp.setdefault((f"{a.start_at:%d.%m.}", a.competition), []).append(a.name)
        if by_comp:
            lines.append("**Tulevat kisat:**")
            lines += [f"{when} {name}: {', '.join(names)}" for (when, name), names in list(by_comp.items())[:15]]
        social = self.bot.get_cog("Social")
        story = await social.build_club_week(now, latest=True) if social else None
        if story is None:
            await interaction.followup.send("\n".join(lines + ["", "Viikon tulokset -tarinaa ei tehty: syötteessä ei ole pelattuja kierroksia."])[:DISCORD_LIMIT],
                                            ephemeral=True)
            return
        await self._preview(interaction, story, lines, julkaise.value if julkaise else None)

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


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(CompetitionDay(bot))
