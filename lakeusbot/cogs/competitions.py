"""Kisakomennot: /kisat, /tanaan, /viikkarit, /haku, /luokka, /ilmot, /paikat.

Kaikki komennot lukevat vain tietokantaa, joten vastaukset tulevat heti.
Tiedot päivittyvät taustalla (katso jobs.py).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..config import REGION_LABELS, REGIONS
from ..dates import discord_relative
from ..models import Kind
from .ui import KIND_CHOICES, REGION_CHOICES, kinds_from_choice, send_pages

if TYPE_CHECKING:
    from ..bot import LakeusBot


def day_start(dt: datetime) -> datetime:
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


class Competitions(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    # -------------------------------------------------------------- #
    @app_commands.command(name="kisat", description="Tulevat kisat valitulta ajalta")
    @app_commands.describe(
        tyyppi="Kisatyyppi (oletus: kaikki)",
        paivia="Montako päivää eteenpäin (oletus 14)",
        alue="Maakunta (oletus: PDGA koko Suomi, muut lähimaakunnista)",
        piilota="Näytä vastaus vain sinulle",
    )
    @app_commands.choices(tyyppi=KIND_CHOICES, alue=REGION_CHOICES)
    async def kisat(
        self,
        interaction: discord.Interaction,
        tyyppi: app_commands.Choice[str] | None = None,
        paivia: app_commands.Range[int, 1, 365] = 14,
        alue: app_commands.Choice[str] | None = None,
        piilota: bool = False,
    ) -> None:
        now = self.bot.now()
        kinds = kinds_from_choice(tyyppi)
        regions = REGIONS[alue.value] if alue else None
        rows = await self.db.upcoming(day_start(now), now + timedelta(days=paivia), kinds, regions)
        if alue is None:
            # Ilman aluetta: PDGA-kisat koko Suomesta, muut lähimaakunnista (muuten lista on satoja kisoja).
            watched = set(self.bot.config.watched_regions)
            rows = [r for r in rows if r.kind is Kind.PDGA or r.region in watched]
        title = (kinds[0].plural if kinds else "Kisat") + f" seuraavat {paivia} pv"
        if alue:
            title += f" – {alue.name}"
        color = fmt.COLORS[kinds[0]] if kinds else fmt.NEUTRAL
        await send_pages(interaction, fmt.comp_pages(title, rows, color, show_kind=kinds is None, show_spots=True), piilota)

    @app_commands.command(name="tanaan", description="Tämän päivän kisat lähimaakunnissa ja PDGA-kisat")
    async def tanaan(self, interaction: discord.Interaction) -> None:
        start = day_start(self.bot.now())
        watched = set(self.bot.config.watched_regions)
        rows = [r for r in await self.db.upcoming(start, start + timedelta(days=1)) if r.kind is Kind.PDGA or r.region in watched]
        await send_pages(interaction, fmt.comp_pages("Kisat tänään", rows, show_kind=True))

    @app_commands.command(name="viikkarit", description="Tämän viikon viikko- ja parikisat")
    @app_commands.describe(alue="Maakunta (oletus: oma maakunta)")
    @app_commands.choices(alue=REGION_CHOICES)
    async def viikkarit(self, interaction: discord.Interaction, alue: app_commands.Choice[str] | None = None) -> None:
        now = self.bot.now()
        key = alue.value if alue else next((k for k, v in REGIONS.items() if v == [self.bot.config.home_region]), "ep")
        monday = day_start(now) - timedelta(days=now.weekday())
        rows = await self.db.upcoming(
            max(day_start(now), monday), monday + timedelta(days=7), [Kind.VIIKKOKISA, Kind.PARIKISA], REGIONS[key] or None, limit=500
        )
        title = f"Viikkarit tällä viikolla – {REGION_LABELS[key]}"
        await send_pages(interaction, fmt.comp_pages(title, rows, fmt.COLORS[Kind.VIIKKOKISA], show_spots=True))

    # -------------------------------------------------------------- #
    @app_commands.command(name="haku", description="Hae kisaa nimen, radan tai paikkakunnan perusteella")
    @app_commands.describe(hakusana="Kirjoita osa nimestä ja valitse ehdotuksista")
    async def haku(self, interaction: discord.Interaction, hakusana: str) -> None:
        if hakusana.isdigit() and (row := await self.db.get_competition(hakusana)):
            await interaction.response.send_message(embed=fmt.competition_embed(row))
            return
        rows = await self.db.search(hakusana, self.bot.now(), limit=50)
        if len(rows) == 1:
            row = await self.db.get_competition(rows[0].id)
            await interaction.response.send_message(embed=fmt.competition_embed(row))
            return
        lines = [fmt.comp_line(r, show_kind=True) for r in rows]
        await send_pages(interaction, fmt.paginate(f"Haku: {hakusana}", lines, empty="Ei osumia."))

    @haku.autocomplete("hakusana")
    async def _haku_autocomplete(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        if len(current.strip()) < 2:
            return []
        rows = await self.db.search(current, self.bot.now(), limit=25)
        return [
            app_commands.Choice(name=f"{r.start_at:%d.%m.} {r.name}"[:100] if r.start_at else r.name[:100], value=r.id)
            for r in rows
        ]

    @app_commands.command(name="luokka", description="Tulevat kisat, joissa on tietty luokka tai luokka ratingillesi")
    @app_commands.describe(luokka="Luokan koodi, esim. MA3, tai PDGA-ratingisi, esim. 896")
    async def luokka(self, interaction: discord.Interaction, luokka: str) -> None:
        query = luokka.strip()
        if query.isdigit():
            matches = await self.db.with_class(self.bot.now(), rating=int(query))
            title = f"Kisat, joissa on luokka ratingille {query}"
        else:
            matches = await self.db.with_class(self.bot.now(), code=query)
            title = f"Kisat, joissa on luokka {query.upper()}"
        lines = []
        for row, classes in sorted(matches, key=lambda m: m[0].start_at or self.bot.now()):
            cls = ", ".join(
                f"{c.code}" + (f" <{c.rating_limit}" if c.rating_limit else "") + (f" ({c.registered})" if c.registered is not None else "")
                for c in classes
            )
            lines.append(f"{fmt.comp_line(row, show_spots=True)}\n  Luokat: {cls}")
        await send_pages(
            interaction,
            fmt.paginate(title, lines, fmt.COLORS[Kind.PDGA], empty="Ei osumia. Luokkatiedot haetaan PDGA-kisoista ja lähialueen kisoista.", per_page=10),
        )

    # -------------------------------------------------------------- #
    @app_commands.command(name="ilmot", description="Auki olevat ja pian avautuvat ilmoittautumiset")
    @app_commands.choices(tyyppi=KIND_CHOICES)
    async def ilmot(self, interaction: discord.Interaction, tyyppi: app_commands.Choice[str] | None = None) -> None:
        now = self.bot.now()
        kinds = kinds_from_choice(tyyppi)
        watched = set(self.bot.config.watched_regions)

        def keep(r) -> bool:
            return (kinds is None or r.kind in kinds) and (r.kind is Kind.PDGA or r.region in watched)

        opening = [r for r in await self.db.registrations_opening(now, now + timedelta(days=7)) if keep(r)]
        open_now = [r for r in await self.db.registrations_open(now) if keep(r)]

        e = discord.Embed(title="Ilmoittautumiset", color=fmt.NEUTRAL)
        if opening:
            lines = [f"{fmt.comp_line(r)}\n  ⏰ alkaa {discord_relative(r.reg_opens_at)}" for r in opening[:8]]
            e.add_field(name=f"Avautuu 7 päivän sisällä ({len(opening)})", value=_clip("\n".join(lines)), inline=False)
        if open_now:
            lines = [fmt.comp_line(r, show_spots=True) for r in open_now[:8]]
            if len(open_now) > 8:
                lines.append(f"…ja {len(open_now) - 8} muuta (katso /kisat)")
            e.add_field(name=f"Auki nyt ({len(open_now)})", value=_clip("\n".join(lines)), inline=False)
        if not opening and not open_now:
            e.description = "Ei tiedossa olevia ilmoittautumisia."
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="paikat", description="Kisat, joissa paikkoja on vähän jäljellä")
    @app_commands.describe(prosentti="Näytä kisat, joissa paikoista on jäljellä enintään tämä osuus (oletus 25 %)")
    async def paikat(self, interaction: discord.Interaction, prosentti: app_commands.Range[int, 1, 100] = 25) -> None:
        rows = await self.db.low_spots(self.bot.now(), prosentti)
        pages = fmt.paginate(
            f"Kisat, joissa paikkoja jäljellä alle {prosentti} %",
            [fmt.spots_line(r) for r in rows],
            fmt.WARNING,
            empty="Ei kisoja, joissa paikat olisivat vähissä.",
        )
        await send_pages(interaction, pages)


def _clip(text: str, limit: int = 1024) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Competitions(bot))
