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


def test_match_by_name():
    from lakeusbot.cogs.club import match_by_name

    metrix = [("1", "Matti Meikäläinen"), ("2", "Liisa Lakeus"), ("3", "Pekka Virtanen"), ("4", "Pekka Virtanen"), ("5", "Ville Vapaa")]
    discord_members = [
        ("a", ["", "matti  meikäläinen", "matti99"]),     # näyttönimi täsmää (kirjainkoko ja välit eivät haittaa)
        ("b", ["Liisa Lakeus", "", "liisa"]),             # palvelinnimi täsmää
        ("c", ["Pekka Virtanen", "", "pekka"]),           # kaksi samannimistä Metrix-jäsentä: ei arvata
        ("d", ["Joku Muu", "", "joku"]),                  # ei jäsen
        ("e", ["Ville Vapaa", "", "v1"]), ("f", ["Ville Vapaa", "", "v2"]),   # kaksi Discord-käyttäjää samalla nimellä
    ]
    assert match_by_name(discord_members, metrix, taken=set()) == {"a": "1", "b": "2"}
    assert match_by_name(discord_members, metrix, taken={"1"}) == {"b": "2"}   # jo jonkun linkittämä numero


async def test_sync_roles_removes_non_members(db, now):
    """CLUB_AUTO_MATCH: nimi tunnistetaan, seurasta lähtenyt ja käsin roolin saanut menettävät roolin."""
    from types import SimpleNamespace

    from lakeusbot.cogs.club import MEMBERS_KEY, Club

    role = SimpleNamespace(name="CLUB")

    class Member(SimpleNamespace):
        async def add_roles(self, r, reason=""):
            self.roles.append(r)

        async def remove_roles(self, r, reason=""):
            self.roles.remove(r)

    people = {
        1: Member(id=1, nick="Matti Meikäläinen", global_name=None, name="m", bot=False, roles=[], mention="@m"),
        2: Member(id=2, nick=None, global_name="Lähtenyt Pelaaja", name="l", bot=False, roles=[role], mention="@l"),
        3: Member(id=3, nick=None, global_name="Käsin Annettu", name="k", bot=False, roles=[role], mention="@k"),
    }

    async def fetch_members(limit=None):
        for m in people.values():
            yield m

    async def fetch_member(i):
        return people[i]

    guild = SimpleNamespace(roles=[role], get_member=lambda i: people.get(i), fetch_member=fetch_member, fetch_members=fetch_members)
    notes = []

    async def send_to(key, content=None):
        notes.append(content)

    cfg = SimpleNamespace(guild_id=1, club_role="CLUB", metrix_club_id="2047", club_auto_match=True)
    bot = SimpleNamespace(config=cfg, db=db, get_guild=lambda i: guild, guilds=[guild], send_to=send_to)
    await db.add_club_member("10", "Matti Meikäläinen", now)
    await db.add_club_member("20", "Lähtenyt Pelaaja", now)          # vanha jäsen, ei enää Metrixin listalla
    await db.set_player(2, metrix="20")
    await db.set_setting(MEMBERS_KEY, "10")

    added, removed = await Club(bot).sync_roles()
    assert (added, removed) == (1, 2)
    assert role in people[1].roles and role not in people[2].roles and role not in people[3].roles
    assert (await db.get_player(1))[1] == "10"
    assert any("tunnistettiin nimestä" in n for n in notes)
