"""Jäsenedut .env-tiedostosta."""
from lakeusbot.cogs.club import perks_text, read_perks


def test_read_perks():
    env = {"UDISC_alennuskoodi": "ABC", "UPSI_alennuskoodi": " ", "Jokin_muu_alennus": "Kahvi -20 %", "DISCORD_TOKEN": "x"}
    perks = read_perks(env)
    assert perks == [("Jokin muu", "Kahvi -20 %", False), ("UDISC", "ABC", True)]
    text = perks_text(perks)
    assert "**UDISC**: `ABC`" in text and "**Jokin muu**: Kahvi -20 %" in text


async def test_welcome_for():
    from types import SimpleNamespace

    from lakeusbot.cogs.club import Club

    role = SimpleNamespace(name="CLUB")
    member = SimpleNamespace(display_name="Juho", roles=[role])
    async def fetch_member(i):
        return member

    guild = SimpleNamespace(roles=[role], get_member=lambda i: member, fetch_member=fetch_member)
    cfg = SimpleNamespace(guild_id=1, club_role="CLUB", club_name="Lakeus Disc Golf",
                          club_welcome="Tervetuloa, {nimi}! Olet seuran {seura} jäsen ja sait CLUB-roolin. 🥏")
    bot = SimpleNamespace(config=cfg, db=None, get_guild=lambda i: guild, guilds=[guild])
    club = Club(bot)
    text = await club.welcome_for(5)
    assert text.startswith("Tervetuloa, Juho! Olet seuran Lakeus Disc Golf jäsen")
    member.roles = []
    assert await club.welcome_for(5) is None
