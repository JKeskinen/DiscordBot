"""Botin ydin: Discord-yhteys, yhteiset resurssit ja komentojen lataus.

Rakenne:
- `LakeusBot` pitää sisällään asetukset (`config`), tietokannan (`db`) ja
  HTTP-asiakkaan (`http_client`), joita komennot ja taustatehtävät käyttävät.
- Slash-komennot ovat `cogs/`-kansiossa, yksi tiedosto per aihe.
- Ajastetut taustatehtävät ovat `jobs.py`-tiedostossa.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from .config import Config
from . import maintenance
from .db import Database
from .services.http import HttpClient, new_session
from .services.metrix_login import MetrixAccount
from .services.pdga_api import PdgaApi

log = logging.getLogger(__name__)

# Ladattavat komentomoduulit. Uusi komentotiedosto lisätään tähän listaan.
EXTENSIONS = [
    "lakeusbot.cogs.competitions",
    "lakeusbot.cogs.results",
    "lakeusbot.cogs.players",
    "lakeusbot.cogs.discs",
    "lakeusbot.cogs.social",
    "lakeusbot.cogs.admin",
    "lakeusbot.cogs.club",
    "lakeusbot.cogs.welcome",
    "lakeusbot.cogs.competition_day",
    "lakeusbot.cogs.visitors",
    "lakeusbot.cogs.calendar",
    "lakeusbot.cogs.found_discs",
    "lakeusbot.cogs.records",
    "lakeusbot.cogs.bagtag",
    "lakeusbot.cogs.site",
    "lakeusbot.cogs.news",
    "lakeusbot.cogs.news_drafts",
    "lakeusbot.cogs.raffle",
    "lakeusbot.cogs.announcement",
    "lakeusbot.jobs",
]

# Asetusavaimet, joilla ilmoituskanavat tallennetaan tietokantaan (/asetukset).
CHANNEL_KEYS = {
    "pdga": "PDGA-kisat (teksti)",
    "weekly": "Viikko- ja parikisat (teksti, myös viikkareiden tulokset)",
    "results": "Tulokset ja kisat (videot: jäsenten tulokset, Onnea kisaan, viikkarit)",
    "social": "Keli ja rata (kelitervehdysvideo, kävijäraportit)",
    "home": "Kotiradan kilpailut (uudet viikkarit ja ilmoittautumiset)",
    "spots": "Paikat vähissä",
    "discs": "Uudet kiekot",
    "admin": "Ylläpidon ilmoitukset (CLUB-roolit, löytökiekot, uutisluonnokset)",
    "loytokiekot": "Löydetyt kiekot (julkinen lista, esim. ketju #löydetyt-kiekot)",
    "loyto_ilmoita": "Löytökiekot: ilmoitus (kuva + kuvaus; voi olla sama kuin Löydetyt kiekot)",
    "kadonneet": "Kadonneet kiekot (esim. ketju #kadonneet-kiekot)",
}


class LakeusBot(commands.Bot):
    def __init__(self, config: Config):
        intents = discord.Intents.default()
        # Uusien jäsenten tervehdys tarvitsee Server Members Intentin (Developer Portal → Bot).
        intents.members = config.welcome_new_members
        # Löytökiekkojen ilmoituskanava lukee viestien tekstin: Message Content Intent (Developer Portal → Bot).
        intents.message_content = config.found_discs_inbox
        super().__init__(
            command_prefix=commands.when_mentioned,  # vain slash-komennot, ei !-etuliitettä
            intents=intents,
            activity=discord.Activity(type=discord.ActivityType.watching, name="frisbeegolfkisoja"),
        )
        self.config = config
        self.db = Database(config.db_path, config.timezone)
        self._session: aiohttp.ClientSession | None = None
        self.http_client: HttpClient | None = None
        self.metrix: MetrixAccount | None = None   # kirjautunut Metrix-haku pelaajasivuille
        self.pdga_api = PdgaApi()                  # PDGA:n virallinen API (rating)
        self.restart_requested = False             # /botti: käynnistä uudelleen sammumisen jälkeen
        self.version = maintenance.version_sync()   # 1.<PR> (commit), näkyy /tila-komennossa

    def now(self) -> datetime:
        return datetime.now(self.config.timezone)

    async def setup_hook(self) -> None:
        """Ajetaan kerran ennen kuin botti yhdistää Discordiin."""
        await self.db.open()
        self._session = new_session()
        self.http_client = HttpClient(self._session)
        self.metrix = MetrixAccount(
            self.http_client, email=self.config.metrix_email, password=self.config.metrix_password, cookie=self.config.metrix_cookie
        )
        self.pdga_api = PdgaApi(self.config.pdga_api_user, self.config.pdga_api_password)
        log.info("PDGA-profiilit: %s", "PDGA API" if self.pdga_api.configured else "pdga.com-sivu (usein estetty)")
        for ext in EXTENSIONS:
            await self.load_extension(ext)
        self.tree.on_error = self.on_app_command_error

        # Komennot synkronoidaan omalle palvelimelle heti, globaalisti viiveellä (jopa tunti).
        if self.config.guild_id:
            guild = discord.Object(id=self.config.guild_id)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
        else:
            synced = await self.tree.sync()
        log.info("Slash-komentoja synkronoitu: %d", len(synced))

    async def close(self) -> None:
        from . import render

        render.shutdown()
        if self._session:
            await self._session.close()
        await self.pdga_api.close()
        await self.db.close()
        await super().close()

    async def on_ready(self) -> None:
        log.info("Yhdistetty Discordiin käyttäjänä %s (versio %s)", self.user, self.version)
        await self._report_restart()

    async def _report_restart(self) -> None:
        """Jos botti käynnistettiin uudelleen /botti-komennolla, kerrotaan siitä ylläpidon kanavalle."""
        if not await self.db.get_setting("restart.pending"):
            return
        await self.db.set_setting("restart.pending", "")
        cid = await self.channel_id("admin")
        channel = self.get_channel(cid) if cid else None
        if channel:
            try:
                await channel.send(f"🔄 LakeusBotti käynnistyi uudelleen, versio {self.version}.")
            except discord.HTTPException:
                log.warning("Uudelleenkäynnistysilmoitusta ei voitu lähettää")

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        """Kaikkien komentojen yhteinen virheenkäsittely: käyttäjälle lyhyt viesti, lokiin koko virhe."""
        if isinstance(error, app_commands.MissingPermissions):
            text = "Tämä komento on vain ylläpitäjille."
        else:
            log.error("Komento /%s epäonnistui", interaction.command.qualified_name if interaction.command else "?", exc_info=error)
            text = "Jokin meni pieleen. Yritä hetken päästä uudelleen."
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        try:
            await send(text, ephemeral=True)
        except discord.HTTPException:
            pass

    # ------------------------------------------------------------------ #
    # Ilmoituskanavat
    # ------------------------------------------------------------------ #
    async def channel_id(self, key: str) -> int | None:
        """Kanava, johon tietyn tyyppiset ilmoitukset postataan.

        Ylläpitäjän /asetukset-komennolla asettama kanava voittaa .env-tiedoston arvon.
        """
        stored = await self.db.get_setting(f"channel.{key}")
        if stored:
            return int(stored)
        return getattr(self.config.channels, key, None)   # esim. "admin" asetetaan vain Discordissa

    async def send_to(
        self, key: str, *, embeds: list[discord.Embed] | None = None, content: str | None = None,
        files: list[discord.File] | None = None,
    ) -> bool:
        """Lähettää viestin ilmoituskanavalle. Palauttaa True, jos lähetys onnistui."""
        channel_id = await self.channel_id(key)
        if not channel_id:
            log.debug("Kanavaa '%s' ei ole asetettu, ilmoitus ohitetaan", key)
            return False
        channel = self.get_channel(channel_id)   # palauttaa myös ketjut (thread)
        try:
            if channel is None:
                channel = await self.fetch_channel(channel_id)
            embeds = embeds or []
            for i in range(0, max(len(embeds), 1), 10):  # Discord sallii 10 upotusta per viesti
                first = i == 0
                await channel.send(content=content if first else None, embeds=embeds[i : i + 10], files=(files or []) if first else [])
            return True
        except discord.HTTPException:
            log.exception("Viestin lähetys kanavalle %s (%s) epäonnistui", key, channel_id)
            return False


def check_start(config: Config | None = None) -> int:
    """Ajaa botin käynnistyksen ilman Discord-yhteyttä: asetukset, kaikki komentomoduulit ja komentojen tiedot.

    /botti update ajaa tämän uudella koodilla ennen kuin vanha botti sammutetaan. Tietokanta on muistissa,
    joten oikeaan tietokantaan ei kosketa. Palauttaa komentojen määrän, virhe nousee sellaisenaan.
    """
    config = replace(config or Config.load(require_token=False), db_path=Path(":memory:"))

    async def start() -> int:
        bot = LakeusBot(config)
        commands_seen: list[dict] = []

        async def no_sync(*, guild=None) -> list[dict]:
            commands_seen.extend(c.to_dict(bot.tree) for c in bot.tree.get_commands(guild=guild))
            return commands_seen

        bot.tree.sync = no_sync
        try:
            await bot._async_setup_hook()         # sama kuin discord.py:n login() ennen setup_hookia
            await bot.setup_hook()
        finally:
            await bot.close()
        return len(commands_seen)

    return asyncio.run(start())
