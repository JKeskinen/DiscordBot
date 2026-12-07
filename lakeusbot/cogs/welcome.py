"""Uusien jäsenten tervehdys ja infopaketti.

Tervehdys: kun uusi käyttäjä liittyy palvelimelle, botti lähettää hänelle yksityisviestin
(näkyy vain hänelle, ei roskaa kanaville):

    Tervetuloa serverille <käyttäjä>!
    Saadaksesi jäsentunnuksen, lisää Metrix-numerosi komennolla /pelaaja linkita metrix:<numero>.
    Kysy lisäohjeita minulta kirjoittamalla /ohje

Discord ei salli "vain sinulle näkyviä" kanavaviestejä ilman komentoa, joten yksityisviesti on
ainoa yksityinen tapa. Jos käyttäjä on estänyt yksityisviestit, tervehdys jää pois.

Tervehdys on pois päältä, kunnes .env-tiedostossa on WELCOME_NEW_MEMBERS=true. Se vaatii
Discord Developer Portalista Bot → Server Members Intent -valinnan (muuten botti ei käynnisty).
Oman tekstin voi antaa WELCOME_DM-rivillä.

Infopaketti: /infopaketti kanava:#tervetuloa (ylläpitäjä) lähettää valitulle kanavalle viestin botin
toiminnoista ja palvelimen säännöistä. Säännöt luetaan tiedostosta SERVER_RULES_FILE
(oletus data/saannot.md), jota voi muokata vapaasti. Viestin voi kiinnittää kanavalle.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)

DEFAULT_DM = (
    "Tervetuloa serverille {nimi}!\n"
    "Saadaksesi jäsentunnuksen, lisää Metrix-numerosi komennolla `/pelaaja linkita metrix:<numero>`.\n"
    "Kysy lisäohjeita minulta kirjoittamalla `/ohje`"
)

FEATURES = [
    ("🏆 Kisat", "Tulevat kisat ja ilmoittautumiset: `/kisat`, `/ilmot`, `/haku`"),
    ("📊 Tulokset", "Viikkarien tulokset ja seuran menestys: `/tulokset`, `/seura pisteet`"),
    ("👤 Oma profiili", "Linkitä Metrix-numerosi: `/pelaaja linkita metrix:<numero>`. Seuran jäsenet saavat "
                       "CLUB-roolin ja näkevät jäsenedut komennolla `/edut`. Samalla komennolla myös PDGA-numero."),
    ("🥏 Kiekot", "PDGA-hyväksytyn kiekon tiedot: `/kiekko`"),
    ("❓ Ohje", "Kaikki komennot: `/ohje`"),
]


def welcome_text(template: str, mention: str, club: str) -> str:
    return (template or DEFAULT_DM).replace("{nimi}", mention).replace("{seura}", club)


def read_rules(path: str | None = None) -> str:
    """Palvelimen säännöt tekstitiedostosta (tyhjä, jos tiedostoa ei ole)."""
    file = Path(path or os.environ.get("SERVER_RULES_FILE", "") or "data/saannot.md")
    try:
        return file.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _color(text: str) -> int:
    try:
        return int(text.strip().lstrip("#"), 16)
    except ValueError:
        return 0xFFCD00


def info_embed(club: str, color: int, rules: str) -> discord.Embed:
    e = discord.Embed(title=f"Tervetuloa seuran {club} Discordiin! 🥏",
                      description="LakeusBotti kertoo kisoista, tuloksista ja seuran kuulumisista.", color=color)
    for name, value in FEATURES:
        e.add_field(name=name, value=value, inline=False)
    if rules:
        e.add_field(name="📜 Säännöt", value=rules[:1024], inline=False)
    return e


class Welcome(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        cfg = self.bot.config
        if not cfg.welcome_new_members or member.bot:
            return
        try:
            await member.send(welcome_text(cfg.welcome_dm, member.mention, cfg.club_name))
        except (discord.Forbidden, discord.HTTPException) as exc:   # yksityisviestit estetty
            log.info("Tervehdystä ei voitu lähettää käyttäjälle %s: %s", member, exc)

    @app_commands.command(name="infopaketti", description="Lähetä kanavalle infopaketti botin toiminnoista ja säännöistä")
    @app_commands.describe(kanava="Kanava, esim. #tervetuloa")
    @app_commands.default_permissions(manage_guild=True)
    async def infopaketti(self, interaction: discord.Interaction, kanava: discord.TextChannel) -> None:
        rules = read_rules()
        cfg = self.bot.config
        try:
            await kanava.send(embed=info_embed(cfg.club_name, _color(cfg.club_color), rules))
        except discord.Forbidden:
            await interaction.response.send_message(f"Botilla ei ole oikeutta kirjoittaa kanavalle {kanava.mention}.",
                                                    ephemeral=True)
            return
        note = "" if rules else "\nSääntöjä ei lisätty: kirjoita ne tiedostoon data/saannot.md ja lähetä uudelleen."
        await interaction.response.send_message(f"Infopaketti lähetetty kanavalle {kanava.mention}.{note}", ephemeral=True)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Welcome(bot))
