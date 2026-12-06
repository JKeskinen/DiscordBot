"""Nettisivun kisakalenterit: botti päivittää seuran Google-kalentereita.

    /kalenteri linkki       kalenterien osoitteet (katso tai tilaa omaan kalenteriin)
    /kalenteri paivita      päivitä kalenterit heti (ylläpitäjä)

Erilliset kalenterit (kotirata, lähialueen PDGA-kisat ja viikkarit, isot kisat), jotta jokainen voi
tilata vain haluamansa. Kalenterit päivitetään automaattisesti 6 tunnin välein botin
tietokannasta (ei uusia hakuja Metrixiin). Asetukset .env-tiedostossa: GOOGLE_CALENDARS,
GOOGLE_SERVICE_ACCOUNT_FILE, BIG_NAMES ja CALENDAR_DAYS. Ohje: docs/KALENTERI.md.
Sisältö: calendar_sync.py.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..calendar_sync import CATEGORIES, parse_calendars, plan, split
from ..services.gcal import CalendarError, GoogleCalendar

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)


class Calendar(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        if self.configured:
            self.sync_loop.start()

    async def cog_unload(self) -> None:
        self.sync_loop.cancel()

    def calendars(self) -> dict[str, GoogleCalendar]:
        """Asetetut kalenterit {"koti": kalenteri, ...}."""
        c = self.bot.config
        return {key: GoogleCalendar(self.bot._session, cid, c.google_service_account_file)
                for key, cid in parse_calendars(c.google_calendars).items()}

    @property
    def configured(self) -> bool:
        cals = self.calendars()
        return bool(cals) and all(cal.configured for cal in cals.values())

    async def sync(self) -> dict[str, tuple[int, int, int]]:
        """Päivittää kalenterit. Palauttaa {kalenteri: (kisoja, lisättyjä/päivitettyjä, poistettuja)}."""
        cfg = self.bot.config
        now = self.bot.now()
        rows = await self.bot.db.upcoming(now - timedelta(days=1), now + timedelta(days=cfg.calendar_days))
        groups = split(rows, cfg.home_course, cfg.home_region, tuple(cfg.big_names))
        out = {}
        for key, cal in self.calendars().items():
            existing = await cal.bot_events()
            upserts, deletes = plan(groups[key], existing, now, cfg.timezone.key)
            for eid, body in upserts.items():
                await cal.upsert(eid, body, exists=eid in existing)
            for eid in deletes:
                await cal.delete(eid)
            if upserts or deletes:
                log.info("Kalenteri %s päivitetty: %d lisätty tai muutettu, %d poistettu", key, len(upserts), len(deletes))
            out[key] = (len(groups[key]), len(upserts), len(deletes))
        return out

    @tasks.loop(hours=6)
    async def sync_loop(self) -> None:
        try:
            await self.sync()
        except Exception:
            log.exception("Kalenterin päivitys epäonnistui")

    @sync_loop.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    kalenteri = app_commands.Group(name="kalenteri", description="Seuran kisakalenterit (nettisivu)")

    @kalenteri.command(name="linkki", description="Kisakalenterien osoitteet: katso tai tilaa omaan kalenteriin")
    async def linkki(self, interaction: discord.Interaction) -> None:
        cals = self.calendars()
        if not cals:
            await interaction.response.send_message("Kalentereita ei ole vielä asetettu.", ephemeral=True)
            return
        lines = ["Seuran kisakalenterit (avaa ja valitse oikeasta alakulmasta + Google-kalenteri tilataksesi):"]
        lines += [f"{CATEGORIES[key]}: <{cal.public_url}>" for key, cal in cals.items()]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @kalenteri.command(name="paivita", description="Päivitä nettisivun kisakalenterit heti (ylläpitäjä)")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def paivita(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not self.configured:
            await interaction.followup.send(
                "Kalentereita ei ole asetettu: tarvitaan GOOGLE_CALENDARS ja palvelutilin avain "
                "(GOOGLE_SERVICE_ACCOUNT_FILE). Ohje: docs/KALENTERI.md", ephemeral=True)
            return
        try:
            result = await self.sync()
        except CalendarError as exc:
            await interaction.followup.send(f"Kalenterin päivitys epäonnistui: {exc}", ephemeral=True)
            return
        lines = [f"{CATEGORIES[k]}: {total} kisaa, lisätty tai päivitetty {changed}, poistettu {removed}."
                 for k, (total, changed, removed) in result.items()]
        await interaction.followup.send("\n".join(lines), ephemeral=True)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Calendar(bot))
