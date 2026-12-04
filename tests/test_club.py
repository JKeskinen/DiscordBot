"""Jäsenedut .env-tiedostosta."""
from lakeusbot.cogs.club import perks_text, read_perks


def test_read_perks():
    env = {"EDUT": "[udisc:ABC123, upsi:XYZ, kauppa:Jäsenille -15 %, paikkaX:Katsastuksista -10 %, lisää_joku:Viesti, jossa pilkku]"}
    perks = read_perks(env)
    assert perks == [
        ("udisc", "ABC123", True), ("upsi", "XYZ", True), ("kauppa", "Jäsenille -15 %", False),
        ("paikkaX", "Katsastuksista -10 %", False), ("lisää joku", "Viesti, jossa pilkku", False),
    ]
    text = perks_text(perks)
    assert "**udisc**: `ABC123`" in text and "**kauppa**: Jäsenille -15 %" in text
    assert read_perks({}) == []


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
