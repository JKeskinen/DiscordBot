"""Pelaajakomennot: /pelaaja profiili, /pelaaja linkita ja /pelaaja poista.

Jokainen käyttäjä voi linkittää oman PDGA- ja Metrix-numeronsa, jolloin
/pelaaja profiili toimii ilman numeroa ja muut voivat katsoa tietoja valitsemalla
käyttäjän.

    /pelaaja profiili [kayttaja] [pdga] [metrix]   näytä PDGA- ja Metrix-profiili
    /pelaaja linkita [pdga] [metrix]                tallenna omat numerot
    /pelaaja poista [mita]                          poista oma linkitys

PDGA-tiedot tulevat välimuistista (PDGA:sta haetaan vain kerran päivässä).
Metrixin profiili haetaan joka kerta, joten vastaus voi viipyä pari sekuntia.
Jos haku ei onnistu (Metrixin kirjautuminen puuttuu), näytetään linkki profiiliin.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..models import Kind
from ..names import comp_name
from ..services.players import (
    METRIX_PLAYER_URL,
    PDGA_PLAYER_URL,
    MetrixPlayer,
    PdgaPlayer,
)
from .. import player_stats
from ..services import pdga_cache
from .club import MEMBERS_KEY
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
        e.add_field(name="Paras kierros", value=f"{best.rating:g} – {fmt.escape(comp_name(best.competition))} ({best.date})"[:1024], inline=False)
    if p.rounds:
        recent = "\n".join(f"{r.date} · {fmt.escape(comp_name(r.competition))} · **{r.rating:g}**" for r in p.rounds[:5])
        e.add_field(name="Viimeisimmät kierrokset", value=recent[:1024], inline=False)
    return e


UNLINK_CHOICES = [
    app_commands.Choice(name="Molemmat", value="molemmat"),
    app_commands.Choice(name="PDGA", value="pdga"),
    app_commands.Choice(name="Metrix", value="metrix"),
]


class Players(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    # -------------------------------------------------------------- #
    pelaaja = app_commands.Group(name="pelaaja", description="PDGA- ja Metrix-profiilit")

    @pelaaja.command(name="profiili", description="PDGA- ja Metrix-profiili: oma, toisen käyttäjän tai numerolla")
    @app_commands.describe(
        kayttaja="Discord-käyttäjä, joka on linkittänyt numeronsa (oletus: sinä)",
        pdga="Näytä tämä PDGA-numero",
        metrix="Näytä tämä Metrix-numero tai profiililinkki",
    )
    async def profiili(
        self,
        interaction: discord.Interaction,
        kayttaja: discord.User | None = None,
        pdga: app_commands.Range[int, 1] | None = None,
        metrix: str | None = None,
    ) -> None:
        if pdga or metrix:
            # Numero annettu: näytetään vain annetut profiilit.
            pdga_number, metrix_id = (str(pdga) if pdga else None), (metrix_id_from(metrix) if metrix else None)
        else:
            pdga_number, metrix_id = await self.db.get_player((kayttaja or interaction.user).id)
        if not pdga_number and not metrix_id:
            who = "Käyttäjä ei ole" if kayttaja else "Et ole"
            await interaction.response.send_message(
                f"{who} linkittänyt PDGA- tai Metrix-numeroa. Linkitä omasi: /pelaaja linkita.", ephemeral=True)
            return
        await interaction.response.defer()
        embeds = []
        if pdga_number:
            # PDGA:sta haetaan vain kerran päivässä (services/pdga_cache.py): näytetään tallennettu tieto.
            player = await pdga_cache.cached_player(self.db, pdga_number)
            if player is None:
                await pdga_cache.queue_player(self.db, pdga_number)
                player = pdga_cache.placeholder(pdga_number)
            embeds.append(pdga_embed(player))
        if metrix_id:
            own = not (pdga or metrix or kayttaja) or (kayttaja is not None and kayttaja.id == interaction.user.id)
            player = await self.bot.metrix.fetch_player(metrix_id)
            for r in player.rounds:   # kisan nimi omasta tietokannasta, jos profiilin rivillä ei ollut nimeä
                if not r.competition and r.competition_id:
                    r.competition = await self.db.competition_name(r.competition_id) or f"kisa {r.competition_id}"
            embed = metrix_embed(player)
            if player.available:
                embed.description = await self.rating_info(player, own)
            embeds.append(embed)
        await interaction.followup.send(embeds=embeds)

    async def rating_info(self, player: MetrixPlayer, own: bool) -> str:
        """Tallentaa ratinghistorian ja palauttaa infotekstin (player_stats.py)."""
        today = self.bot.now().date()
        points = await self.bot.metrix.fetch_rating_history(player.metrix_id)
        if not points and player.rating is not None:
            points = [(today, player.rating)]
        await self.db.save_ratings(player.metrix_id, points)
        history = await self.db.rating_history(player.metrix_id)
        members = set(filter(None, (await self.db.get_setting(MEMBERS_KEY) or "").split(",")))
        members -= set(self.bot.config.club_exclude_members)   # botin oma tunnus ei ole jäsen
        club = player_stats.club_ratings(await self.db.latest_ratings(members), player.metrix_id, player.rating,
                                         members=len(members))
        return player_stats.info_text(player, history, club, today, own=own)

    @pelaaja.command(name="linkita", description="Tallenna oma PDGA- ja/tai Metrix-numerosi")
    @app_commands.describe(pdga="Oma PDGA-numero", metrix="Oma Metrix-numero tai profiililinkki")
    async def linkita(
        self, interaction: discord.Interaction, pdga: app_commands.Range[int, 1] | None = None, metrix: str | None = None
    ) -> None:
        if not pdga and not metrix:
            await interaction.response.send_message("Anna PDGA-numero, Metrix-numero tai molemmat.", ephemeral=True)
            return
        metrix_id = metrix_id_from(metrix) if metrix else None
        if metrix and not metrix_id:
            await interaction.response.send_message("Anna Metrix-numero tai profiililinkki.", ephemeral=True)
            return
        lines = []
        if pdga:
            await self.db.set_player(interaction.user.id, pdga=str(pdga))
            await pdga_cache.queue_player(self.db, str(pdga))   # tiedot haetaan seuraavassa päivittäisessä ajossa
            lines.append(f"PDGA-numerosi {pdga} on tallennettu: {PDGA_PLAYER_URL.format(number=pdga)}")
        if metrix_id:
            await self.db.set_player(interaction.user.id, metrix=metrix_id)
            lines.append(f"Metrix-numerosi {metrix_id} on tallennettu: {METRIX_PLAYER_URL.format(id=metrix_id)}")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)
        club = self.bot.get_cog("Club")
        if metrix_id and club is not None:   # seuran jäsen saa CLUB-roolin heti, ja botti toivottaa tervetulleeksi
            await club.check_new_link(interaction.user.id, metrix_id)
            if welcome := await club.welcome_for(interaction.user.id):
                await interaction.followup.send(welcome, ephemeral=True)

    @pelaaja.command(name="poista", description="Poista oma PDGA- ja/tai Metrix-linkityksesi")
    @app_commands.describe(mita="Mikä linkitys poistetaan (oletus: molemmat)")
    @app_commands.choices(mita=UNLINK_CHOICES)
    async def poista(self, interaction: discord.Interaction, mita: app_commands.Choice[str] | None = None) -> None:
        which = mita.value if mita else "molemmat"
        if which in ("pdga", "molemmat"):
            await self.db.set_player(interaction.user.id, pdga=None)
        if which in ("metrix", "molemmat"):
            await self.db.set_player(interaction.user.id, metrix=None)
        label = {"pdga": "PDGA-linkitys", "metrix": "Metrix-linkitys", "molemmat": "PDGA- ja Metrix-linkitys"}[which]
        await interaction.response.send_message(f"{label} poistettu.", ephemeral=True)
        club = self.bot.get_cog("Club")
        if which != "pdga" and club is not None:
            await club.remove_role(str(interaction.user.id))

async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Players(bot))
