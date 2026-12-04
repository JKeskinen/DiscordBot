"""Tulokomennot: /tulokset ja /seura.

- /tulokset näyttää tämän viikon pelattujen viikkareiden top 3 -sijat tietokannasta,
  tai yhden kisan tulokset, jos kisan numero annetaan.
- /seura näyttää seuran pelaajien palkintosijatilaston ja antaa ylläpitäjän
  hallita seuran jäsenlistaa.

Tulokset haetaan taustalla (jobs.py, `refresh_results`), joten /tulokset on nopea.
Vain yksittäisen kisan haku numerolla voi hakea tulokset suoraan Metrixistä.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..config import REGION_LABELS, REGIONS
from ..services.http import FetchError
from ..scoring import PERIODS, period_start, standings
from ..services.metrix_results import fetch_results
from .ui import REGION_CHOICES, send_pages

if TYPE_CHECKING:
    from ..bot import LakeusBot

_METRIX_ID_RE = re.compile(r"(\d{4,})")
_INSTAGRAM_RE = re.compile(r"^@?([A-Za-z0-9._]{1,30})$")
PERIOD_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in PERIODS.items()]


def instagram_handle(text: str) -> str | None:
    """'@pelaaja', 'pelaaja' tai profiililinkki -> 'pelaaja'. Virheellinen -> None."""
    text = (text or "").strip().rstrip("/")
    if "instagram.com/" in text:
        text = text.split("instagram.com/", 1)[1].split("?")[0].strip("/")
    m = _INSTAGRAM_RE.match(text)
    return m.group(1) if m else None


def metrix_id_from(text: str) -> str | None:
    """Poimii Metrix-numeron tekstistä tai linkistä (esim. https://discgolfmetrix.com/3523248)."""
    m = _METRIX_ID_RE.search(text or "")
    return m.group(1) if m else None


class Results(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    # -------------------------------------------------------------- #
    @app_commands.command(name="tulokset", description="Viikkareiden palkintosijat tältä viikolta tai yhden kisan tulokset")
    @app_commands.describe(
        alue="Maakunta (oletus: oma maakunta)",
        kisa="Kisan numero tai Metrix-linkki, jos haluat yhden kisan tulokset",
        viikkoja="Montako viikkoa taaksepäin (oletus 1 = tämä viikko)",
    )
    @app_commands.choices(alue=REGION_CHOICES)
    async def tulokset(
        self,
        interaction: discord.Interaction,
        alue: app_commands.Choice[str] | None = None,
        kisa: str | None = None,
        viikkoja: app_commands.Range[int, 1, 8] = 1,
    ) -> None:
        members = await self.db.club_member_ids()
        if kisa:
            await self._single_competition(interaction, kisa, members)
            return

        now = self.bot.now()
        key = alue.value if alue else self._home_key()
        monday = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=now.weekday())
        start = monday - timedelta(weeks=viikkoja - 1)
        found = await self.db.results_between(start, now + timedelta(days=1), REGIONS[key] or None)

        lines = [fmt.results_block(row, results, members) for row, results in sorted(found, key=lambda f: f[0].start_at or now)]
        period = "tällä viikolla" if viikkoja == 1 else f"{viikkoja} viikon ajalta"
        pages = fmt.paginate(
            f"Tulokset {period} – {REGION_LABELS[key]}",
            lines,
            fmt.RESULTS,
            empty="Ei vielä tuloksia. Tulokset haetaan noin tunnin välein kisan päättymisen jälkeen.",
            per_page=4,
        )
        await send_pages(interaction, pages)

    async def _single_competition(self, interaction: discord.Interaction, kisa: str, members: set[str]) -> None:
        comp_id = metrix_id_from(kisa)
        if not comp_id:
            await interaction.response.send_message("Anna kisan numero tai Metrix-linkki.", ephemeral=True)
            return
        row = await self.db.get_competition(comp_id)
        results = await self.db.get_results(comp_id)
        if results is None:
            # Ei vielä tietokannassa: haetaan suoraan Metrixistä (voi kestää hetken).
            await interaction.response.defer()
            try:
                results = await fetch_results(self.bot.http_client, comp_id)
            except (FetchError, ValueError):
                results = None
            if results is not None:
                await self.db.save_results(results, self.bot.now())
        if results is None:
            send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            await send(f"Kisalle {comp_id} ei löytynyt tuloksia (kisaa ei ehkä ole vielä pelattu).")
            return
        if row is not None:
            embed = fmt.results_embed(row, results, members)
        else:
            embed = discord.Embed(
                title=f"Tulokset: {results.name}"[:256],
                url=f"https://discgolfmetrix.com/{comp_id}&view=result",
                description="\n".join(fmt.podium_lines(results, members))[: fmt.DESC_LIMIT] or "Ei tuloksia.",
                color=fmt.RESULTS,
            )
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(embed=embed)

    def _home_key(self) -> str:
        home = self.bot.config.home_region
        return next((k for k, v in REGIONS.items() if v == [home]), "mk")

    # -------------------------------------------------------------- #
    # /seura ...
    # -------------------------------------------------------------- #
    seura = app_commands.Group(name="seura", description="Seuran pelaajien menestys ja jäsenlista")

    @seura.command(name="tilasto", description="Seuran pelaajien palkintosijat viikkareissa")
    @app_commands.describe(kausi="Vuosi, esim. 2026 (oletus: kaikki)")
    async def seura_tilasto(self, interaction: discord.Interaction, kausi: app_commands.Range[int, 2020, 2100] | None = None) -> None:
        tz = self.bot.config.timezone
        since = datetime(kausi, 1, 1, tzinfo=tz) if kausi else None
        until = datetime(kausi + 1, 1, 1, tzinfo=tz) if kausi else None
        ranking = await self.db.club_ranking(since=since, until=until, limit=25)
        lines = [
            f"**{i}.** {fmt.escape(name)} – {total} kpl (🥇 {wins} · 🥈 {seconds} · 🥉 {thirds})"
            for i, (name, total, wins, seconds, thirds) in enumerate(ranking, start=1)
        ]
        title = f"{self.bot.config.club_name}: palkintosijat" + (f" {kausi}" if kausi else "")
        pages = fmt.paginate(
            title,
            lines,
            fmt.RESULTS,
            empty="Ei vielä kirjattuja palkintosijoja. Lisää seuran pelaajia komennolla /seura lisaa.",
            per_page=15,
        )
        await send_pages(interaction, pages)

    @seura.command(name="pisteet", description="Seuran sisäinen pistekisa kisamenestyksistä")
    @app_commands.describe(jakso="Viikko, kuukausi tai koko kausi (oletus: kausi)")
    @app_commands.choices(jakso=PERIOD_CHOICES)
    async def seura_pisteet(self, interaction: discord.Interaction, jakso: app_commands.Choice[str] | None = None) -> None:
        period = jakso.value if jakso else "kausi"
        since, label = period_start(period, self.bot.now())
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

    @seura.command(name="instagram", description="Liitä Instagram-tunnuksesi seuran somejulkaisuihin")
    @app_commands.describe(
        tunnus="Instagram-tunnus (esim. @pelaaja). Jätä tyhjäksi poistaaksesi.",
        metrix="Ylläpitäjä: toisen pelaajan Metrix-numero",
    )
    async def seura_instagram(self, interaction: discord.Interaction, tunnus: str | None = None, metrix: str | None = None) -> None:
        metrix_id = await self._target_member(interaction, metrix)
        if metrix_id is None:
            return
        handle = None
        if tunnus:
            handle = instagram_handle(tunnus)
            if not handle:
                await interaction.response.send_message("Anna Instagram-tunnus muodossa @tunnus.", ephemeral=True)
                return
        await self.db.set_instagram(metrix_id, handle)
        text = (f"Instagram-tunnus @{handle} liitetty. Se mainitaan seuran somejulkaisuissa." if handle
                else "Instagram-tunnus poistettu.")
        await interaction.response.send_message(text, ephemeral=True)

    @seura.command(name="julkisuus", description="Saako nimesi näkyä seuran somejulkaisuissa")
    @app_commands.describe(
        sallittu="Kyllä = nimi voi näkyä Instagram-tarinoissa, Ei = jätetään pois",
        metrix="Ylläpitäjä: toisen pelaajan Metrix-numero",
    )
    async def seura_julkisuus(self, interaction: discord.Interaction, sallittu: bool, metrix: str | None = None) -> None:
        metrix_id = await self._target_member(interaction, metrix)
        if metrix_id is None:
            return
        await self.db.set_public(metrix_id, sallittu)
        text = ("Nimesi voi näkyä seuran somejulkaisuissa." if sallittu
                else "Nimeäsi ei näytetä seuran somejulkaisuissa. Discordin onnittelut ja pistekisa näkyvät edelleen.")
        await interaction.response.send_message(text, ephemeral=True)

    async def _target_member(self, interaction: discord.Interaction, metrix: str | None) -> str | None:
        """Oma linkitetty Metrix-numero, tai ylläpitäjälle annettu numero. Vastaa itse virheeseen."""
        if metrix:
            perms = getattr(interaction.user, "guild_permissions", None)
            if not (perms and perms.manage_guild):
                await interaction.response.send_message("Toisen pelaajan tietoja voi muuttaa vain ylläpitäjä.", ephemeral=True)
                return None
            metrix_id = metrix_id_from(metrix)
        else:
            metrix_id = (await self.db.get_player(interaction.user.id))[1]
        if not metrix_id:
            await interaction.response.send_message(
                "Metrix-numeroa ei löytynyt. Linkitä omasi ensin komennolla /metrix linkita.", ephemeral=True)
            return None
        return metrix_id

    @seura.command(name="jasenet", description="Seuran pelaajat, joiden tuloksia seurataan")
    async def seura_jasenet(self, interaction: discord.Interaction) -> None:
        members = await self.db.club_members()
        lines = [f"• {fmt.escape(name)} ([{mid}](https://discgolfmetrix.com/player/{mid}))" for mid, name in members]
        pages = fmt.paginate(f"{self.bot.config.club_name}: seuratut pelaajat", lines, empty="Jäsenlista on tyhjä.", per_page=25)
        await send_pages(interaction, pages, ephemeral=True)

    @seura.command(name="lisaa", description="Lisää pelaaja seuran jäsenlistaan (ylläpitäjä)")
    @app_commands.describe(metrix="Pelaajan Metrix-numero tai profiililinkki", nimi="Pelaajan nimi")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def seura_lisaa(self, interaction: discord.Interaction, metrix: str, nimi: str) -> None:
        metrix_id = metrix_id_from(metrix)
        if not metrix_id:
            await interaction.response.send_message("Anna Metrix-numero tai profiililinkki.", ephemeral=True)
            return
        await self.db.add_club_member(metrix_id, nimi.strip(), self.bot.now())
        await interaction.response.send_message(f"Lisätty {nimi} ({metrix_id}) seuran pelaajiin.", ephemeral=True)

    @seura.command(name="poista", description="Poista pelaaja seuran jäsenlistasta (ylläpitäjä)")
    @app_commands.describe(metrix="Pelaajan Metrix-numero tai profiililinkki")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def seura_poista(self, interaction: discord.Interaction, metrix: str) -> None:
        metrix_id = metrix_id_from(metrix)
        removed = bool(metrix_id) and await self.db.remove_club_member(metrix_id)
        text = f"Poistettu {metrix_id} jäsenlistasta." if removed else "Pelaajaa ei löytynyt jäsenlistasta."
        await interaction.response.send_message(text, ephemeral=True)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Results(bot))
