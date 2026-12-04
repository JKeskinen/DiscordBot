"""Pelaajakomennot: /pdga ja /metrix.

Jokainen käyttäjä voi linkittää oman PDGA- ja Metrix-numeronsa, jolloin
komennot toimivat ilman numeroa ja muut voivat katsoa tietoja valitsemalla
käyttäjän.

    /pdga [numero] [kayttaja]     näytä PDGA-profiili
    /pdga linkita <numero>        tallenna oma PDGA-numero
    /pdga poista                  poista oma PDGA-linkitys
    /metrix ...                   samat Metrixille

Profiilisivut haetaan joka kerta suoraan PDGA:sta ja Metrixistä, joten
vastaus voi viipyä pari sekuntia. Jos haku ei onnistu (PDGA:n Cloudflare-suojaus,
Metrixin kirjautuminen puuttuu), näytetään linkki profiiliin.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..models import Kind
from ..services.players import (
    METRIX_PLAYER_URL,
    PDGA_PLAYER_URL,
    MetrixPlayer,
    PdgaPlayer,
)
from ..services import pdga_cache
from .results import metrix_id_from

if TYPE_CHECKING:
    from ..bot import LakeusBot


def pdga_embed(p: PdgaPlayer) -> discord.Embed:
    if not p.available:
        return discord.Embed(
            title=f"PDGA #{p.number}",
            url=p.url,
            description="PDGA:n tiedot haetaan kerran päivässä, eikä tätä pelaajaa ole vielä haettu. "
                        "Avaa profiili linkistä.",
            color=fmt.COLORS[Kind.PDGA],
        )
    e = discord.Embed(title=f"{p.name}"[:256], url=p.url, color=fmt.COLORS[Kind.PDGA])
    for label, value in (
        ("PDGA #", p.number),
        ("Rating", p.rating),
        ("Luokka", p.classification),
        ("Jäsenyys", p.membership),
        ("Paikkakunta", p.location),
    ):
        if value:
            e.add_field(name=label, value=value[:1024])
    e.set_footer(text="Tiedot: PDGA (pdga.com)")   # PDGA:n API:n ehdot vaativat lähdemaininnan
    return e


def metrix_embed(p: MetrixPlayer) -> discord.Embed:
    if not p.available:
        return discord.Embed(
            title=f"Metrix #{p.metrix_id}",
            url=p.url,
            description="Metrixin profiilin lukeminen vaatii kirjautumisen (METRIX_EMAIL ja METRIX_PASSWORD). Avaa profiili linkistä.",
            color=fmt.NEUTRAL,
        )
    e = discord.Embed(title=p.name[:256], url=p.url, color=fmt.NEUTRAL)
    if p.rating is not None:
        change = f" ({p.rating_change:+g})" if p.rating_change is not None else ""
        e.add_field(name="Metrix-rating", value=f"{p.rating:g}{change}")
    if p.clubs:
        e.add_field(name="Seura", value=", ".join(p.clubs)[:1024])
    if best := p.best_round:
        e.add_field(name="Paras kierros", value=f"{best.rating:g} – {fmt.escape(best.competition)} ({best.date})"[:1024], inline=False)
    if p.rounds:
        recent = "\n".join(f"{r.date} · {fmt.escape(r.competition)} · **{r.rating:g}**" for r in p.rounds[:5])
        e.add_field(name="Viimeisimmät kierrokset", value=recent[:1024], inline=False)
    return e


class Players(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    async def _resolve(self, interaction: discord.Interaction, given: str | None, user: discord.User | None, which: int) -> str | None:
        """Palauttaa numeron: annettu numero > valitun käyttäjän linkitys > oma linkitys.

        `which` on 0 = PDGA, 1 = Metrix (järjestys kuten `db.get_player`).
        """
        if given:
            return given.strip() if which == 0 else metrix_id_from(given)
        return (await self.db.get_player((user or interaction.user).id))[which]

    # -------------------------------------------------------------- #
    pdga = app_commands.Group(name="pdga", description="PDGA-profiilit")

    @pdga.command(name="profiili", description="Näytä PDGA-profiili (oma, toisen käyttäjän tai numerolla)")
    @app_commands.describe(numero="PDGA-numero", kayttaja="Discord-käyttäjä, joka on linkittänyt numeronsa")
    async def pdga_profile(self, interaction: discord.Interaction, numero: app_commands.Range[int, 1] | None = None, kayttaja: discord.User | None = None) -> None:
        number = await self._resolve(interaction, str(numero) if numero else None, kayttaja, 0)
        if not number:
            await interaction.response.send_message("PDGA-numeroa ei ole linkitetty. Käytä /pdga linkita <numero>.", ephemeral=True)
            return
        # PDGA:sta haetaan vain kerran päivässä (services/pdga_cache.py): näytetään tallennettu tieto.
        player = await pdga_cache.cached_player(self.db, number)
        if player is None:
            await pdga_cache.queue_player(self.db, number)
            player = pdga_cache.placeholder(number)
        await interaction.response.send_message(embed=pdga_embed(player))

    @pdga.command(name="linkita", description="Tallenna oma PDGA-numerosi")
    async def pdga_link(self, interaction: discord.Interaction, numero: app_commands.Range[int, 1]) -> None:
        await self.db.set_player(interaction.user.id, pdga=str(numero))
        await pdga_cache.queue_player(self.db, str(numero))   # tiedot haetaan seuraavassa päivittäisessä ajossa
        await interaction.response.send_message(f"PDGA-numerosi {numero} on tallennettu: {PDGA_PLAYER_URL.format(number=numero)}", ephemeral=True)

    @pdga.command(name="poista", description="Poista oma PDGA-linkityksesi")
    async def pdga_unlink(self, interaction: discord.Interaction) -> None:
        await self.db.set_player(interaction.user.id, pdga=None)
        await interaction.response.send_message("PDGA-linkitys poistettu.", ephemeral=True)

    # -------------------------------------------------------------- #
    metrix = app_commands.Group(name="metrix", description="Metrix-profiilit")

    @metrix.command(name="profiili", description="Näytä Metrix-profiili ja rating (oma, toisen käyttäjän tai numerolla)")
    @app_commands.describe(numero="Metrix-numero tai profiililinkki", kayttaja="Discord-käyttäjä, joka on linkittänyt numeronsa")
    async def metrix_profile(self, interaction: discord.Interaction, numero: str | None = None, kayttaja: discord.User | None = None) -> None:
        metrix_id = await self._resolve(interaction, numero, kayttaja, 1)
        if not metrix_id:
            await interaction.response.send_message("Metrix-numeroa ei ole linkitetty. Käytä /metrix linkita <numero>.", ephemeral=True)
            return
        await interaction.response.defer()
        player = await self.bot.metrix.fetch_player(metrix_id)
        await interaction.followup.send(embed=metrix_embed(player))

    @metrix.command(name="linkita", description="Tallenna oma Metrix-numerosi")
    @app_commands.describe(numero="Metrix-numero tai profiililinkki")
    async def metrix_link(self, interaction: discord.Interaction, numero: str) -> None:
        metrix_id = metrix_id_from(numero)
        if not metrix_id:
            await interaction.response.send_message("Anna Metrix-numero tai profiililinkki.", ephemeral=True)
            return
        await self.db.set_player(interaction.user.id, metrix=metrix_id)
        await interaction.response.send_message(f"Metrix-numerosi {metrix_id} on tallennettu: {METRIX_PLAYER_URL.format(id=metrix_id)}", ephemeral=True)
        club = self.bot.get_cog("Club")
        if club is not None:   # seuran jäsen saa CLUB-roolin heti, ja botti toivottaa tervetulleeksi
            await club.check_new_link(interaction.user.id, metrix_id)
            if welcome := await club.welcome_for(interaction.user.id):
                await interaction.followup.send(welcome, ephemeral=True)

    @metrix.command(name="poista", description="Poista oma Metrix-linkityksesi")
    async def metrix_unlink(self, interaction: discord.Interaction) -> None:
        await self.db.set_player(interaction.user.id, metrix=None)
        await interaction.response.send_message("Metrix-linkitys poistettu.", ephemeral=True)
        club = self.bot.get_cog("Club")
        if club is not None:
            await club.remove_role(str(interaction.user.id))


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Players(bot))
