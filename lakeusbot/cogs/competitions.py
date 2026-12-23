"""Kisakomennot: /kisat, /haku ja /ilmot.

/kisat kattaa kaiken listaamisen: aika (tänään, tämä viikko, 2 vk, kuukausi, 3 kk),
tyyppi (PDGA, viikkokisat, parikisat), maakunta ja luokka (MA3 tai rating, esim. 896).
/ilmot näyttää ilmoittautumiset ja kisat, joissa paikat ovat vähissä.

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
from ..complist import SERIES_DAYS, drop_event_rounds, drop_rounds_from
from ..config import REGIONS
from ..dates import discord_relative
from ..models import Kind
from ..names import comp_name
from .ui import KIND_CHOICES, REGION_CHOICES, kinds_from_choice, send_pages

if TYPE_CHECKING:
    from ..bot import LakeusBot


# /ilmot näyttää kisat, joissa paikoista on jäljellä enintään tämä osuus.
LOW_SPOTS_PERCENT = 25

# /kisat-komennon aikavalinnat. Arvo on päivien määrä tai "tanaan" / "viikko".
TIME_CHOICES = [
    app_commands.Choice(name="Tänään", value="tanaan"),
    app_commands.Choice(name="Tämä viikko (ma–su)", value="viikko"),
    app_commands.Choice(name="2 viikkoa", value="14"),
    app_commands.Choice(name="Kuukausi", value="30"),
    app_commands.Choice(name="3 kuukautta", value="90"),
]


def day_start(dt: datetime) -> datetime:
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


def time_window(period: str, now: datetime) -> tuple[datetime, datetime, str]:
    """Aikavalinta → (alku, loppu, otsikon teksti). Alku on aina tämän päivän alku."""
    today = day_start(now)
    if period == "tanaan":
        return today, today + timedelta(days=1), "tänään"
    if period == "viikko":
        monday = today - timedelta(days=now.weekday())
        return today, monday + timedelta(days=7), "tällä viikolla"
    days = int(period)
    return today, now + timedelta(days=days), f"seuraavat {days} pv"


class Competitions(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    # -------------------------------------------------------------- #
    @app_commands.command(name="kisat", description="Tulevat kisat: valitse aika, tyyppi, maakunta tai luokka")
    @app_commands.describe(
        aika="Miltä ajalta (oletus 2 viikkoa, luokkahaulla 3 kuukautta)",
        tyyppi="Kisatyyppi (oletus: kaikki)",
        alue="Maakunta (oletus: PDGA koko Suomi, muut lähimaakunnista)",
        luokka="Vain kisat, joissa on tämä luokka (esim. MA3) tai luokka ratingillesi (esim. 896)",
        piilota="Näytä vastaus vain sinulle",
    )
    @app_commands.choices(aika=TIME_CHOICES, tyyppi=KIND_CHOICES, alue=REGION_CHOICES)
    async def kisat(
        self,
        interaction: discord.Interaction,
        aika: app_commands.Choice[str] | None = None,
        tyyppi: app_commands.Choice[str] | None = None,
        alue: app_commands.Choice[str] | None = None,
        luokka: str | None = None,
        piilota: bool = False,
    ) -> None:
        now = self.bot.now()
        luokka = (luokka or "").strip()
        period = aika.value if aika else ("90" if luokka else "14")
        start, end, label = time_window(period, now)
        kinds = kinds_from_choice(tyyppi)
        regions = REGIONS[alue.value] if alue else None
        watched = set(self.bot.config.watched_regions)

        def keep(r) -> bool:
            if kinds and r.kind not in kinds:
                return False
            if alue is not None:
                return not regions or r.region in regions   # tyhjä lista = koko Suomi
            # Ilman aluetta: PDGA-kisat koko Suomesta, muut lähimaakunnista (muuten lista on satoja kisoja).
            return r.kind is Kind.PDGA or r.region in watched

        title = (kinds[0].plural if kinds else "Kisat") + f" {label}"
        if alue:
            title += f" – {alue.name}"
        color = fmt.COLORS[kinds[0]] if kinds else fmt.NEUTRAL

        if luokka:
            # Luokkahaku: kisat, joissa on annettu luokka (MA3) tai luokka, johon rating riittää (896).
            if luokka.isdigit():
                matches = await self.db.with_class(now, rating=int(luokka))
                title += f", luokka ratingille {luokka}"
            else:
                matches = await self.db.with_class(now, code=luokka)
                title += f", luokka {luokka.upper()}"
            matches = [m for m in matches if m[0].start_at and start <= m[0].start_at < end and keep(m[0])]
            lines = []
            for row, classes in sorted(matches, key=lambda m: m[0].start_at):
                cls = ", ".join(
                    f"{c.code}" + (f" <{c.rating_limit}" if c.rating_limit else "") + (f" ({c.registered})" if c.registered is not None else "")
                    for c in classes
                )
                lines.append(f"{fmt.comp_line(row, show_kind=kinds is None, show_spots=True)}\n  Luokat: {cls}")
            pages = fmt.paginate(title, lines, color, per_page=10,
                                 empty="Ei osumia. Luokkatiedot haetaan PDGA-kisoista ja lähialueen kisoista.")
            await send_pages(interaction, pages, piilota)
            return

        # Rajaus tehdään tietokannassa, ettei kesän satojen kisojen raja katkaise listaa.
        rows = await self.db.upcoming(start - timedelta(days=SERIES_DAYS), end, kinds, regions or None,
                                      pdga_or_regions=None if alue is not None else sorted(watched))
        rows = drop_rounds_from((r for r in rows if keep(r)), start)
        await send_pages(interaction, fmt.comp_pages(title, rows, color, show_kind=kinds is None, show_spots=True), piilota)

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
            app_commands.Choice(name=f"{r.start_at:%d.%m.} {comp_name(r.name)}"[:100] if r.start_at else comp_name(r.name)[:100],
                                value=r.id)
            for r in rows
        ]

    # -------------------------------------------------------------- #
    @app_commands.command(name="ilmot", description="Ilmoittautumiset: auki nyt, pian avautuvat ja kisat, joissa paikat vähissä")
    @app_commands.describe(tyyppi="Kisatyyppi (oletus: kaikki)")
    @app_commands.choices(tyyppi=KIND_CHOICES)
    async def ilmot(self, interaction: discord.Interaction, tyyppi: app_commands.Choice[str] | None = None) -> None:
        now = self.bot.now()
        kinds = kinds_from_choice(tyyppi)
        watched = set(self.bot.config.watched_regions)

        def keep(r) -> bool:
            return (kinds is None or r.kind in kinds) and (r.kind is Kind.PDGA or r.region in watched)

        # Ei rajaa: otsikon määrät ovat oikeat myös kesällä, kun kisoja on satoja.
        opening = drop_event_rounds(r for r in await self.db.registrations_opening(now, now + timedelta(days=7), limit=5000) if keep(r))
        open_now = drop_event_rounds(r for r in await self.db.registrations_open(now, limit=5000) if keep(r))
        low = [r for r in await self.db.low_spots(now, LOW_SPOTS_PERCENT, limit=5000) if keep(r)]

        e = discord.Embed(title="Ilmoittautumiset", color=fmt.NEUTRAL)
        if opening:
            lines = [f"{fmt.comp_line(r)}\n  ⏰ alkaa {discord_relative(r.reg_opens_at)}" for r in opening[:8]]
            e.add_field(name=f"Avautuu 7 päivän sisällä ({len(opening)})", value=_clip("\n".join(lines)), inline=False)
        if open_now:
            lines = [fmt.comp_line(r, show_spots=True) for r in open_now[:8]]
            if len(open_now) > 8:
                lines.append(f"…ja {len(open_now) - 8} muuta (katso /kisat)")
            e.add_field(name=f"Auki nyt ({len(open_now)})", value=_clip("\n".join(lines)), inline=False)
        if low:
            lines = [fmt.spots_line(r) for r in low[:8]]
            if len(low) > 8:
                lines.append(f"…ja {len(low) - 8} muuta")
            e.add_field(name=f"Paikat vähissä, alle {LOW_SPOTS_PERCENT} % jäljellä ({len(low)})", value=_clip("\n".join(lines)), inline=False)
        if not opening and not open_now and not low:
            e.description = "Ei tiedossa olevia ilmoittautumisia."
        await interaction.response.send_message(embed=e)


def _clip(text: str, limit: int = 1024) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Competitions(bot))
