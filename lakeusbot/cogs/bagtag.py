"""`/bagtag`: seuran virtuaaliset bagtagit (säännöt: lakeusbot/bagtag.py).

`/bagtag` näyttää pelkän oman (tai valitun käyttäjän) tagin pyörivänä 3D-animaationa (GIF); kuvan alla on nappi
"Näytä lista". `/bagtag nayta: Lista` antaa suoraan kauden listan. Komentoa voi
käyttää vain Metrix-numeronsa linkittänyt, mutta vastaus näkyy kanavalla kaikille.
Tagit päivittyvät automaattisesti tulosten haun yhteydessä (jobs._bagtag).
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from .. import bagtag_image

log = logging.getLogger(__name__)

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


class ListButton(discord.ui.View):
    """Oman tagin kuvan alla nappi, joka näyttää kauden listan (vain kysyjälle)."""

    def __init__(self, season: int, tags, highlight: str | None, db=None):
        super().__init__(timeout=600)
        self.season, self.tags, self.highlight, self.db = season, tags, highlight, db

    @discord.ui.button(label="Näytä lista", style=discord.ButtonStyle.secondary)
    async def show(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        # Napin painaja näkee listan itse, jos hän on linkittänyt Metrix-numeronsa.
        if self.db is not None and not (await self.db.get_player(interaction.user.id))[1]:
            await interaction.response.send_message(NOT_LINKED, ephemeral=True)
            return
        await interaction.response.send_message(
            embed=bagtag_embed(self.season, self.tags, self.highlight), ephemeral=True)


SHOW_CHOICES = [
    app_commands.Choice(name="Oma tagi", value="oma"),
    app_commands.Choice(name="Lista", value="lista"),
]


class Bagtag(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    @app_commands.command(name="bagtag", description="Oma bagtagisi (tai nayta: Lista = kauden tagilista)")
    @app_commands.describe(nayta="Oma tagi (oletus) tai koko lista",
                           kayttaja="Näytä tämän käyttäjän tagi (oletus: sinä)")
    @app_commands.choices(nayta=SHOW_CHOICES)
    async def bagtag(self, interaction: discord.Interaction, nayta: app_commands.Choice[str] | None = None,
                     kayttaja: discord.User | None = None) -> None:
        # Komentoa voi käyttää vain Metrix-numeronsa linkittänyt, mutta vastaus näkyy kanavalla
        # kaikille, jotta muutkin innostuvat linkittämään (Juho 8.12.2026).
        # /bagtag = pelkkä oma tagi kuvana, lista napista tai nayta: Lista.
        _, own_metrix = await self.db.get_player(interaction.user.id)
        if not own_metrix:
            await interaction.response.send_message(NOT_LINKED, ephemeral=True)
            return
        season = self.bot.now().year
        tags = await self.db.bagtags(season)
        metrix_id = own_metrix
        if kayttaja is not None:
            _, metrix_id = await self.db.get_player(kayttaja.id)
        if nayta is not None and nayta.value == "lista":
            await interaction.response.send_message(embed=bagtag_embed(season, tags, metrix_id))
            return
        mine = next((t for t in tags if t[1] == metrix_id), None) if metrix_id else None
        view = ListButton(season, tags, metrix_id, self.db)
        if mine is None:
            who = "Sinulla" if kayttaja is None else "Pelaajalla"
            await interaction.response.send_message(
                f"{who} ei ole vielä bagtagia kaudella {season}. Tagi tulee, kun pelaat samassa kisassa "
                "toisen seuran jäsenen kanssa.", view=view)
            return
        await interaction.response.defer()   # ensimmäinen animaatio tagille vie ~10 s, sitten välimuistista
        cache = Path(self.bot.config.db_path).parent / "bagtag"
        try:
            path = await asyncio.to_thread(bagtag_image.animation_gif, mine[0], season, self.bot.config.club_logo, cache)
        except Exception:
            log.exception("Bagtag-animaation teko epäonnistui, lähetetään kuva")
            path = cache / f"bagtag-{season}-{mine[0]}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(await asyncio.to_thread(bagtag_image.tag_png, mine[0], season))
        await interaction.followup.send(file=discord.File(path, filename=f"bagtag-{mine[0]}{path.suffix}"), view=view)

async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Bagtag(bot))
