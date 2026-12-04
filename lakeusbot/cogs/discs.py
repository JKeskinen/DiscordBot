"""Kiekkokomennot: /kiekko ja /lentonumerot.

Kiekkojen tekniset tiedot tulevat PDGA:n hyväksyttyjen kiekkojen listasta,
joka päivitetään tietokantaan kerran vuorokaudessa (jobs.py, `refresh_discs`). PDGA sallii haut
vain kerran päivässä, joten /kiekko käyttää vain tallennettuja tietoja (myös kuvat).

PDGA ei julkaise lentonumeroita (speed, glide, turn, fade), joten ne
tallennetaan itse komennolla /lentonumerot. Ne näkyvät sen jälkeen /kiekko-vastauksessa.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..services import pdga_cache

if TYPE_CHECKING:
    from ..bot import LakeusBot


class Discs(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(name="kiekko", description="PDGA-hyväksytyn kiekon tiedot ja kuva")
    @app_commands.describe(malli="Kiekon nimi, esim. Destroyer. Valitse ehdotuksista.")
    async def kiekko(self, interaction: discord.Interaction, malli: str) -> None:
        # Autocomplete palauttaa sertifikaattinumeron; käsin kirjoitettu nimi haetaan.
        disc = await self.db.get_disc(malli)
        if disc is None:
            matches = await self.db.search_discs(malli, limit=1)
            disc = matches[0] if matches else None
        if disc is None:
            await interaction.response.send_message(f"Kiekkoa '{malli}' ei löytynyt PDGA:n listalta.", ephemeral=True)
            return
        await interaction.response.defer()
        image = await pdga_cache.cached_image(self.db, disc.cert_number)   # ei hakua PDGA:sta (kerran päivässä)
        flight = await self.db.get_flight_numbers(disc.model)
        await interaction.followup.send(embed=fmt.disc_embed(disc, image, flight))

    @kiekko.autocomplete("malli")
    async def _kiekko_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        if len(current.strip()) < 2:
            return []
        discs = await self.db.search_discs(current, limit=25)
        return [app_commands.Choice(name=f"{d.model} ({d.manufacturer})"[:100], value=d.cert_number) for d in discs]

    @app_commands.command(name="lentonumerot", description="Tallenna kiekon lentonumerot (ylläpitäjä)")
    @app_commands.describe(malli="Kiekon nimi täsmälleen, esim. Destroyer", speed="Nopeus", glide="Liito", turn="Kääntö", fade="Feidi")
    @app_commands.default_permissions(manage_guild=True)
    async def lentonumerot(
        self,
        interaction: discord.Interaction,
        malli: str,
        speed: app_commands.Range[float, 1, 15],
        glide: app_commands.Range[float, 0, 7],
        turn: app_commands.Range[float, -5, 2],
        fade: app_commands.Range[float, 0, 6],
    ) -> None:
        await self.db.set_flight_numbers(malli, speed, glide, turn, fade)
        await interaction.response.send_message(f"Tallennettu: {malli} {speed:g} | {glide:g} | {turn:g} | {fade:g}", ephemeral=True)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Discs(bot))
