"""Yhteiset käyttöliittymäpalat komennoille: sivutus ja vastausapurit."""
from __future__ import annotations

import discord
from discord import app_commands

from ..config import REGION_LABELS
from ..models import Kind

# Valintalistat, jotka näkyvät Discordissa komennon parametreina.
KIND_CHOICES = [
    app_commands.Choice(name="Kaikki", value="ALL"),
    app_commands.Choice(name="PDGA", value=Kind.PDGA.value),
    app_commands.Choice(name="Viikkokisat", value=Kind.VIIKKOKISA.value),
    app_commands.Choice(name="Parikisat", value=Kind.PARIKISA.value),
]
REGION_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in REGION_LABELS.items()]


def kinds_from_choice(choice: app_commands.Choice[str] | None) -> list[Kind] | None:
    if choice is None or choice.value == "ALL":
        return None
    return [Kind(choice.value)]


class Pager(discord.ui.View):
    """◀ ▶ -napit pitkille listoille. Vain komennon käyttäjä voi selata."""

    def __init__(self, pages: list[discord.Embed], owner_id: int):
        super().__init__(timeout=300)
        self.pages = pages
        self.owner_id = owner_id
        self.index = 0
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.prev.disabled = self.index == 0
        self.next.disabled = self.index >= len(self.pages) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Aja komento itse selataksesi.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.index -= 1
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.index], view=self)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.index += 1
        self._update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.index], view=self)


async def send_pages(interaction: discord.Interaction, pages: list[discord.Embed], ephemeral: bool = False) -> None:
    """Lähettää yhden sivun suoraan tai monta sivua selausnapeilla."""
    send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    if len(pages) == 1:
        await send(embed=pages[0], ephemeral=ephemeral)
    else:
        await send(embed=pages[0], view=Pager(pages, interaction.user.id), ephemeral=ephemeral)
