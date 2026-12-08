"""`/bagtag`: seuran virtuaaliset bagtagit (säännöt: lakeusbot/bagtag.py).

Näyttää oman (tai valitun käyttäjän) tagin kuvana ja kauden tagilistan. Näkyy vain Metrix-numeronsa
linkittäneille, ja vastaus näkyy vain kysyjälle.
Tagit päivittyvät automaattisesti tulosten haun yhteydessä (jobs._bagtag).
"""
from __future__ import annotations

import asyncio
import io
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..bagtag_image import tag_png

if TYPE_CHECKING:
    from ..bot import LakeusBot

LIST_LINES = 40
NOT_LINKED = ("Bagtag-lista näkyy vain Metrix-numeronsa linkittäneille seuran jäsenille. "
              "Linkitä omasi komennolla /pelaaja linkita metrix:<numero tai profiililinkki>.")   # listassa näytetään enintään näin monta tagia


def bagtag_embed(season: int, tags: list[tuple[int, str, str, str]], highlight: str | None = None) -> discord.Embed:
    """Kauden tagilista: tagi, pelaaja ja päivä, jolloin tagi saatiin."""
    e = discord.Embed(title=f"Lakeus Disc Golf – bagtagit {season}", color=fmt.RESULTS)
    if not tags:
        e.description = ("Tänä vuonna ei ole vielä jaettu tageja. Tagit jaetaan, kun vähintään kaksi "
                         "seuran jäsentä pelaa samassa kisassa: paras tulos saa pienimmän numeron.")
        return e
    lines = []
    for tag, metrix_id, name, since in tags[:LIST_LINES]:
        y, m, d = since.split("-")
        row = f"**#{tag}** {fmt.escape(name)} · {int(d)}.{int(m)}."
        lines.append(f"__{row}__" if metrix_id == highlight else row)
    if len(tags) > LIST_LINES:
        lines.append(f"… ja {len(tags) - LIST_LINES} muuta")
    e.description = "\n".join(lines)[: fmt.DESC_LIMIT]
    e.set_footer(text="Tagit vaihtuvat aina, kun seuran jäsenet pelaavat samassa kisassa.")
    return e


class Bagtag(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(name="bagtag", description="Seuran bagtagit: oma tagisi ja kauden lista")
    @app_commands.describe(kayttaja="Näytä tämän käyttäjän tagi (oletus: sinä)")
    async def bagtag(self, interaction: discord.Interaction, kayttaja: discord.User | None = None) -> None:
        # Lista näkyy vain Metrix-numeronsa linkittäneille, ja vastaus näkyy vain kysyjälle
        # (Juho 8.12.2026), jotta lista ei näy kanavalla muille.
        _, own_metrix = await self.db.get_player(interaction.user.id)
        if not own_metrix:
            await interaction.response.send_message(NOT_LINKED, ephemeral=True)
            return
        season = self.bot.now().year
        tags = await self.db.bagtags(season)
        metrix_id = own_metrix
        if kayttaja is not None:
            _, metrix_id = await self.db.get_player(kayttaja.id)
        mine = next((t for t in tags if t[1] == metrix_id), None) if metrix_id else None
        embed = bagtag_embed(season, tags, metrix_id)
        if mine is None:
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        png = await asyncio.to_thread(tag_png, mine[0], season, self.bot.config.club_logo)
        file = discord.File(io.BytesIO(png), filename="bagtag.png")
        embed.set_image(url="attachment://bagtag.png")
        await interaction.followup.send(embed=embed, file=file, ephemeral=True)

async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Bagtag(bot))
