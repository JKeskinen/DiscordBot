"""Jäsenedut .env-tiedostosta."""
from lakeusbot.cogs.club import perks_text, read_perks


def test_read_perks():
    env = {"UDISC_alennuskoodi": "ABC", "UPSI_alennuskoodi": " ", "Jokin_muu_alennus": "Kahvi -20 %", "DISCORD_TOKEN": "x"}
    perks = read_perks(env)
    assert perks == [("Jokin muu", "Kahvi -20 %", False), ("UDISC", "ABC", True)]
    text = perks_text(perks)
    assert "**UDISC**: `ABC`" in text and "**Jokin muu**: Kahvi -20 %" in text
