"""Tiedotteen lähetys md-tiedostosta.

    /tiedote tiedosto:<.md> [kanava]     esikatselu → Julkaise   (ylläpitäjä)

Botti lähettää tiedoston tekstin sellaisenaan. Esikatselu näkyy vain komennon käyttäjälle.

Yhdessä tiedostossa voi olla monta viestiä: jokainen alkaa rivillä "# Viesti", jonka perässä voi olla oma
muistiinpano (esim. "# Viesti 2: botin esittely"). Näitä rivejä ei julkaista. Ilman niitä koko tiedosto on yksi viesti.

Tiedote ei hälytä ketään, vaikka tekstissä olisi maininta (esim. @everyone).
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)

MESSAGE_MAX = 2000               # Discordin raja yhdelle viestille
MAX_MESSAGES = 10
MAX_BYTES = 100_000
VIEW_SECONDS = 14 * 60           # Discordin vastaus vanhenee 15 minuutissa
SPLIT_RE = re.compile(r"^#[ \t]*Viesti\b.*$", re.IGNORECASE | re.MULTILINE)
NO_MENTIONS = discord.AllowedMentions.none()
SEND_ERRORS = (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError, OSError)


class AnnouncementError(Exception):
    """Tiedotetta ei voi lähettää. Teksti näytetään käyttäjälle."""


def split_messages(data: bytes) -> list[str]:
    """Tiedoston viestit julkaisujärjestyksessä."""
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as exc:
        raise AnnouncementError("Tiedostoa ei voitu lukea. Tallenna se tekstinä (UTF-8).") from exc
    messages = [part for part in (p.strip() for p in SPLIT_RE.split(text)) if part]
    if not messages:
        raise AnnouncementError("Tiedostossa ei ole tekstiä.")
    if len(messages) > MAX_MESSAGES:
        raise AnnouncementError(f"Tiedostossa on {len(messages)} viestiä. Enintään {MAX_MESSAGES} kerralla.")
    long = [f"Viesti {i}: {len(m)} merkkiä" for i, m in enumerate(messages, start=1) if len(m) > MESSAGE_MAX]
    if long:
        raise AnnouncementError(f"Discordin viestiin mahtuu {MESSAGE_MAX} merkkiä. Lyhennä tekstiä tai jaa se "
                                "rivillä \"# Viesti\".\n" + "\n".join(long))
    return messages


def missing_permissions(channel: discord.TextChannel | discord.Thread) -> list[str]:
    perms = channel.permissions_for(channel.guild.me)
    send = ((perms.send_messages_in_threads, "Lähetä viestejä ketjuihin") if isinstance(channel, discord.Thread)
            else (perms.send_messages, "Lähetä viestejä"))
    return [name for ok, name in ((perms.view_channel, "Näytä kanava"), send) if not ok]


async def publish(channel: discord.TextChannel | discord.Thread, messages: list[str]) -> str:
    """Lähettää viestit järjestyksessä ja palauttaa ensimmäisen osoitteen. Jos jokin ei mene perille,
    jo lähetetyt poistetaan, jotta uusi yritys ei tee tuplaviestejä."""
    sent: list[discord.Message] = []
    try:
        for text in messages:
            sent.append(await channel.send(text, allowed_mentions=NO_MENTIONS))
    except SEND_ERRORS as exc:
        log.exception("Tiedotteen lähetys epäonnistui")
        left = []
        for msg in sent:
            try:
                await msg.delete()
            except SEND_ERRORS:
                left.append(msg.jump_url)
        note = "\nPoista nämä viestit ennen uutta yritystä: " + " ".join(left) if left else ""
        raise AnnouncementError(f"Julkaisu epäonnistui. Tarkista kanava ennen uutta yritystä.{note}") from exc
    return sent[0].jump_url


class AnnouncementPreview(discord.ui.View):
    """Esikatselun napit. Vain komennon käyttäjä näkee ne."""

    def __init__(self, channel: discord.TextChannel | discord.Thread, messages: list[str]):
        super().__init__(timeout=VIEW_SECONDS)
        self.channel, self.messages = channel, messages
        self.busy = False
        self.shown: discord.WebhookMessage | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.busy:
            await interaction.response.send_message("Tiedote on jo julkaistu tai peruttu, tai sitä julkaistaan parhaillaan.",
                                                    ephemeral=True)
        return not self.busy

    async def on_timeout(self) -> None:
        if self.shown is not None and not self.busy:
            try:
                await self.shown.edit(content="Esikatselu vanheni, eikä tiedotetta julkaistu. Aloita uudelleen: /tiedote",
                                      view=None)
            except SEND_ERRORS:
                pass                      # vastaus ehti vanhentua tai yhteys katkesi

    @discord.ui.button(label="Julkaise", style=discord.ButtonStyle.success)
    async def publish_button(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.busy = True
        try:
            await interaction.response.edit_message(content="Julkaistaan…", view=None)
        except Exception:                 # mitään ei ole julkaistu, joten napit toimivat yhä
            self.busy = False
            raise
        try:
            url = await publish(self.channel, self.messages)
        except AnnouncementError as exc:
            self.busy, self.shown = False, None      # vanheneminen ei korvaa virheilmoitusta
            await interaction.edit_original_response(content=f"⚠️ {exc}", view=self)
            return
        self.stop()
        await interaction.edit_original_response(content=f"Tiedote on julkaistu: {url}")

    @discord.ui.button(label="Peruuta", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.busy = True
        self.stop()
        await interaction.response.edit_message(content="Peruttu. Tiedotetta ei julkaistu.", view=None)


class Announcements(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot

    @app_commands.command(name="tiedote", description="Lähetä tiedote md-tiedostosta (ylläpitäjä)")
    @app_commands.describe(tiedosto="Tekstitiedosto (.md). Rivi \"# Viesti\" aloittaa uuden viestin.",
                           kanava="Kanava, jolle tiedote lähetetään (oletus: tämä kanava)")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def tiedote(self, interaction: discord.Interaction, tiedosto: discord.Attachment,
                      kanava: app_commands.AppCommandChannel | app_commands.AppCommandThread | None = None) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        channel = kanava.resolve() if kanava else interaction.channel
        try:
            if channel is None:
                raise AnnouncementError("Botti ei näe valittua kanavaa.")
            if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                raise AnnouncementError("Valitse tekstikanava.")
            if missing := missing_permissions(channel):
                raise AnnouncementError(f"Botilta puuttuu oikeuksia kanavalla {channel.mention}: {', '.join(missing)}.")
            messages = split_messages(await self.load(tiedosto))
        except AnnouncementError as exc:
            await interaction.edit_original_response(content=f"⚠️ {exc}")
            return
        await interaction.edit_original_response(content="Esikatselu, ei vielä julkaistu:")
        for text in messages:
            await interaction.followup.send(text, ephemeral=True, allowed_mentions=NO_MENTIONS)
        view = AnnouncementPreview(channel, messages)
        count = "Yllä oleva viesti" if len(messages) == 1 else f"Yllä olevat {len(messages)} viestiä"
        view.shown = await interaction.followup.send(f"{count} → {channel.mention}", view=view, ephemeral=True, wait=True)

    @staticmethod
    async def load(attachment: discord.Attachment) -> bytes:
        if not attachment.filename.lower().endswith((".md", ".txt")):
            raise AnnouncementError("Liitä tekstitiedosto (.md tai .txt).")
        if attachment.size > MAX_BYTES:
            raise AnnouncementError(f"Tiedosto saa olla enintään {MAX_BYTES // 1000} kt.")
        try:
            return await attachment.read()
        except (discord.DiscordException, *SEND_ERRORS) as exc:
            raise AnnouncementError("Tiedostoa ei saatu haettua Discordista. Liitä se uudelleen.") from exc


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Announcements(bot))
