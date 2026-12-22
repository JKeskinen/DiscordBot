"""Rataennätyskomennot: /rataennatys nayta, /rataennatys aseta ja /rataennatys poista.

Ennätykset lasketaan botin tulosarkistosta (db.py: archived_results), johon tulosajo
tallentaa jokaisen haetun kisan (jobs.py). Komennot eivät hae mitään Metrixistä.
Säännöt (mitkä kisat kelpaavat) ovat tiedostossa records.py.

Vanhan, ennen botin arkistoa tehdyn ennätyksen voi syöttää käsin (/rataennatys aseta).
Käsin syötetty ennätys on mukana samassa vertailussa: jos arkistossa on parempi tulos, se voittaa.
"""
from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from ..names import player_name
from ..records import RecordRound, current_record, history
from .site import kick as kick_site

if TYPE_CHECKING:
    from ..bot import LakeusBot

HISTORY_LINES = 12
_DATE_RE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})")


def parse_date(text: str) -> date | None:
    """"8.9.2026" -> date(2026, 9, 8)"""
    m = _DATE_RE.search(text or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def record_embed(rounds: list[RecordRound], course: str, par: int | None, layout: str) -> discord.Embed:
    """Voimassa oleva ennätys ja sen kehitys (uusin ensin)."""
    title = f"Rataennätys – {course or 'kotirata'}"
    if par:
        title += f" (par {par})"
    best = current_record(rounds)
    if best is None:
        desc = "Ennätystä ei ole vielä tallennettu. Ennätys lasketaan viikkareiden, seuranmestaruuskisojen ja PDGA-kisojen kierroksista."
        return discord.Embed(title=title[:256], description=desc, color=fmt.RESULTS)
    lines = [f"**{best.text}**", "", "Ennätyksen kehitys:"]
    for r, tied in reversed(history(rounds)[-HISTORY_LINES:]):
        mark = " (tasoitus)" if tied else ""
        manual = " (syötetty käsin)" if not r.competition_id else ""
        lines.append(f"• {r.text}{mark}{manual}")
    lines += ["", "Mukana viikkarit, seuranmestaruuskisat ja PDGA-kisat (täydet kierrokset)."]
    return discord.Embed(title=title[:256], description="\n".join(lines)[: fmt.DESC_LIMIT], color=fmt.RESULTS)


class Records(commands.Cog):
    rataennatys = app_commands.Group(name="rataennatys", description="Kotiradan rataennätys")

    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    def _layout(self, layout: str | None) -> str:
        layouts = self.bot.config.record_layouts
        return (layout or "").strip() or (layouts[0] if layouts else "")

    @rataennatys.command(name="nayta", description="Näytä rataennätys: kuka, milloin, missä kisassa ja tulos")
    @app_commands.describe(layout="Layoutin Metrix-numero (oletus: kotiradan nykyinen layout)")
    async def nayta(self, interaction: discord.Interaction, layout: str | None = None) -> None:
        course_id = self._layout(layout)
        par, course = await self.db.course_par(course_id)
        course = dict(self.bot.config.record_layout_names).get(course_id) or course
        rounds = await self.db.record_rounds(course_id)
        await interaction.response.send_message(embed=record_embed(rounds, course, par, course_id))

    @rataennatys.command(name="aseta", description="Syötä vanha rataennätys käsin (ylläpitäjä)")
    @app_commands.describe(
        heitot="Heittojen määrä, esim. 51",
        pelaaja="Ennätyksen tekijä",
        paiva="Päivämäärä muodossa pp.kk.vvvv",
        kisa="Kisan nimi",
        par="Radan par (oletus: arkistosta)",
        layout="Layoutin Metrix-numero (oletus: kotiradan nykyinen layout)",
    )
    @app_commands.checks.has_permissions(manage_guild=True)
    async def aseta(self, interaction: discord.Interaction, heitot: app_commands.Range[int, 18, 200], pelaaja: str,
                    paiva: str, kisa: str = "", par: int | None = None, layout: str | None = None) -> None:
        course_id = self._layout(layout)
        day = parse_date(paiva)
        if day is None:
            await interaction.response.send_message("Anna päivämäärä muodossa pp.kk.vvvv, esim. 8.9.2026.", ephemeral=True)
            return
        if par is None:
            par, _ = await self.db.course_par(course_id)
        if par is None:
            await interaction.response.send_message("Radan paria ei löytynyt arkistosta. Anna par-arvo.", ephemeral=True)
            return
        record = RecordRound(course_id, heitot, heitot - par, player_name(pelaaja.strip()), kisa.strip(), day.isoformat())
        await self.db.add_manual_record(record)
        kick_site(self.bot, "tila")
        await interaction.response.send_message(f"Tallennettu: {record.text}", ephemeral=True)

    @rataennatys.command(name="poista", description="Poista käsin syötetyt ennätykset (ylläpitäjä)")
    @app_commands.describe(layout="Layoutin Metrix-numero (oletus: kotiradan nykyinen layout)")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def poista(self, interaction: discord.Interaction, layout: str | None = None) -> None:
        n = await self.db.remove_manual_records(self._layout(layout))
        kick_site(self.bot, "tila")
        await interaction.response.send_message(f"Poistettu {n} käsin syötettyä ennätystä.", ephemeral=True)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Records(bot))
