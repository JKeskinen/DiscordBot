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


async def test_sync_roles_removes_non_members(db, now):
    """Seurasta lähtenyt (ei enää Metrixin jäsenlistalla) menettää roolin, jäsen saa sen."""
    from types import SimpleNamespace

    from lakeusbot.cogs.club import MEMBERS_KEY, Club

    role = SimpleNamespace(name="CLUB")

    class Member(SimpleNamespace):
        async def add_roles(self, r, reason=""):
            self.roles.append(r)

        async def remove_roles(self, r, reason=""):
            self.roles.remove(r)

        async def edit(self, nick=None, reason=""):
            self.nick = nick

    people = {
        1: Member(id=1, nick="mattiboi", global_name=None, name="m", bot=False, roles=[], mention="@m"),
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

    cfg = SimpleNamespace(guild_id=1, club_role="CLUB", metrix_club_id="2047")
    bot = SimpleNamespace(config=cfg, db=db, get_guild=lambda i: guild, guilds=[guild], send_to=send_to)
    await db.set_player(1, metrix="10")
    await db.add_club_member("10", "Matti Meikäläinen", now)
    await db.add_club_member("20", "Lähtenyt Pelaaja", now)          # vanha jäsen, ei enää Metrixin listalla
    await db.set_player(2, metrix="20")
    await db.set_setting(MEMBERS_KEY, "10")

    added, removed = await Club(bot).sync_roles()
    assert (added, removed) == (1, 1)
    assert role in people[1].roles and role not in people[2].roles
    assert role in people[3].roles                                     # käsin annettuun rooliin ei kosketa
    assert people[1].nick == "Matti Meikäläinen" and people[2].nick is None   # jäsenelle oikea nimi Metrixistä


async def test_sync_roles_keeps_own_nick_and_survives_errors(db, now):
    """P5: nimi asetetaan vain roolin annossa tai Metrix-nimen muuttuessa; yhden virhe ei katkaise ajoa."""
    from types import SimpleNamespace

    import discord

    from lakeusbot.cogs.club import MEMBERS_KEY, Club

    role = SimpleNamespace(name="CLUB")

    class Member(SimpleNamespace):
        async def add_roles(self, r, reason=""):
            if self.id == 1:
                raise discord.Forbidden(SimpleNamespace(status=403, reason="x"), "ei oikeutta")
            self.roles.append(r)

        async def remove_roles(self, r, reason=""):
            self.roles.remove(r)

        async def edit(self, nick=None, reason=""):
            self.nick = nick

    people = {
        1: Member(id=1, nick=None, roles=[], mention="@a"),             # roolin anto epäonnistuu
        2: Member(id=2, nick=None, roles=[], mention="@b"),             # uusi: saa roolin ja nimen
        3: Member(id=3, nick="oma nimi", roles=[role], mention="@c"),   # vanha jäsen, oma nimi
    }

    async def fetch_member(i):
        return people[i]

    guild = SimpleNamespace(roles=[role], get_member=lambda i: people.get(i), fetch_member=fetch_member)

    async def send_to(key, content=None):
        pass

    cfg = SimpleNamespace(guild_id=1, club_role="CLUB", metrix_club_id="2047")
    bot = SimpleNamespace(config=cfg, db=db, get_guild=lambda i: guild, guilds=[guild], send_to=send_to)
    for did, mid, name in ((1, "10", "Aa Aa"), (2, "20", "Bb Bb"), (3, "30", "Cc Cc")):
        await db.set_player(did, metrix=mid)
        await db.add_club_member(mid, name, now)
    await db.set_setting(MEMBERS_KEY, "10,20,30")
    club = Club(bot)
    added, _ = await club.sync_roles()
    assert added == 1 and role in people[2].roles and people[2].nick == "Bb Bb"
    assert people[3].nick == "oma nimi"                    # ei ylikirjoiteta
    people[2].nick = "itse vaihdettu"
    await club.sync_roles()
    assert people[2].nick == "itse vaihdettu" and people[3].nick == "oma nimi"
    await db.add_club_member("30", "Cc Uusi", now)         # nimi muuttui Metrixissä: päivitetään
    await club.sync_roles()
    assert people[3].nick == "Cc Uusi"
