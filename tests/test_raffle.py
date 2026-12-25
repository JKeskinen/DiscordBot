"""Arvonnat. Komento, lomake, reaktiot ja arvonta ajetaan oikealla discord.py:llä, vain Discordin palvelin on korvattu."""
import asyncio
import io
import json
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import aiohttp
import discord
import pytest
from discord import app_commands
from discord.webhook.async_ import AsyncWebhookAdapter
from PIL import Image

from lakeusbot.bot import LakeusBot
from lakeusbot.cogs.raffle import INTRO, Raffles
from lakeusbot.config import Config
from lakeusbot.db import Database

from .conftest import TZ

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=TZ)
GUILD, HERE, GENERAL, ADMIN = 1, 10, 11, 12
EVERYONE, CLUB, BOT, OWNER = GUILD, 50, 99, 100
PERMS = discord.Permissions.all()
PERMS.administrator = False           # ylläpitäjän oikeus ohittaisi kanavan rajoitukset
ALL = str(PERMS.value)


def user_data(uid, bot=False):
    return {"id": str(uid), "username": f"u{uid}", "discriminator": "0", "avatar": None, "global_name": None, "bot": bot}


class FakeDiscord:
    """Discordin REST-rajapinta muistissa: viestit, reaktiot ja jäsenten roolit."""

    def __init__(self):
        self.members = {BOT: [], OWNER: []}      # käyttäjä -> roolit
        self.messages, self.reactions, self.dms, self.responses = {}, {}, [], []
        self.fail: dict[tuple[str, str], int] = {}
        self.next_id = 1000
        self.cdn = b""
        self.shown = {}                          # esikatselu sellaisena kuin käyttäjä sen näkee

    def preview(self):
        return {"id": "5", "channel_id": str(HERE), "author": user_data(BOT, True), "content": self.shown.get("content") or "",
                "timestamp": "2026-12-24T10:00:00+00:00", "edited_timestamp": None, "tts": False, "mention_everyone": False,
                "mentions": [], "mention_roles": [], "attachments": [], "embeds": self.shown.get("embeds") or [], "pinned": False,
                "type": 0, "flags": 64}

    async def get_from_cdn(self, _url):
        return self.cdn

    def member(self, uid):
        return {"user": user_data(uid, uid == BOT), "roles": [str(r) for r in self.members[uid]], "joined_at": "2026-01-01T00:00:00+00:00",
                "deaf": False, "mute": False, "flags": 0}

    def error(self, status):
        cls = {404: discord.NotFound, 403: discord.Forbidden}.get(status, discord.HTTPException)
        raise cls(SimpleNamespace(status=status, reason="testi"), "testi")

    def message(self, mid):
        if mid not in self.messages:
            self.error(404)
        data = dict(self.messages[mid])
        data["reactions"] = [
            {"count": len(n) + len(b), "count_details": {"normal": len(n), "burst": len(b)}, "me": False, "me_burst": False,
             "emoji": {"id": None, "name": e}, "burst_colors": []}
            for (m, e), (n, b) in self.reactions.items() if m == mid and (n or b)]
        return data

    def react(self, mid, emoji, uid, burst=False):
        self.reactions.setdefault((mid, emoji), ([], []))[burst].append(uid)

    async def request(self, route, *, files=None, form=None, json=None, params=None, **_kw):
        path, method = route.path, route.method
        v = route.url.split("/api/v10")[1].split("?")[0].split("/")
        if status := self.fail.get((method, path)):
            self.error(status)
        if form:
            payload = next(f for f in form if f["name"] == "payload_json")
            json = discord.utils._from_json(payload["value"])
        if path == "/channels/{channel_id}/messages" and method == "POST":
            self.next_id += 1
            data = {"id": str(self.next_id), "channel_id": v[2], "author": user_data(BOT, True), "content": json.get("content") or "",
                    "timestamp": "2026-12-24T10:00:00+00:00", "edited_timestamp": None, "tts": False, "mention_everyone": False,
                    "mentions": [], "mention_roles": [], "attachments": [], "embeds": json.get("embeds") or [], "pinned": False, "type": 0}
            if int(v[2]) >= 9000:
                self.dms.append((int(v[2]) - 9000, data["content"]))
            else:
                self.messages[self.next_id] = data
                data["_sent"] = {**json, "files": len(files or [])}
            return data
        if path == "/channels/{channel_id}/messages/{message_id}":
            data = self.message(int(v[4]))
            if method == "DELETE":
                return self.messages.pop(int(v[4])) and None
            if method == "PATCH":
                self.messages[int(v[4])]["embeds"] = json["embeds"]
                data = self.message(int(v[4]))
            return data
        if method == "PUT" and path.endswith("/@me"):
            return self.react(int(v[4]), discord.utils._from_json('"' + _unquote(v[6]) + '"'), BOT)
        if method == "DELETE" and "/reactions/" in path:
            for users in self.reactions[(int(v[4]), _unquote(v[6]))]:
                if int(v[7]) in users:
                    users.remove(int(v[7]))
            return None
        if method == "GET" and "/reactions/" in path:
            users = sorted(self.reactions[(int(v[4]), _unquote(v[6]))][int(params.get("type") or 0)])
            after = int(params.get("after") or 0)
            return [user_data(u, u == BOT) for u in users if u > after][: params["limit"]]
        if path == "/guilds/{guild_id}/members/{member_id}":
            return self.member(int(v[4])) if int(v[4]) in self.members else self.error(404)
        if path == "/users/@me/channels":
            uid = int(json["recipient_id"])
            return {"id": str(9000 + uid), "type": 1, "recipients": [user_data(uid)], "last_message_id": None}
        if path == "/channels/{channel_id}":
            self.error(404)
        raise AssertionError(f"{method} {path}")

    async def webhook(self, route, session, *, payload=None, multipart=None, **_kw):
        if multipart:
            payload = json.loads(next(p for p in multipart if p["name"] == "payload_json")["value"])
        self.responses.append(payload)
        if "/callback" in route.path:
            if payload["type"] == 7:
                self.shown = {**self.shown, **payload["data"]}
            return {"interaction": {"id": "1", "type": 2}}
        self.shown = {**self.shown, **payload}
        return self.preview()


def _unquote(text):
    from urllib.parse import unquote
    return unquote(text)


@pytest.fixture
async def env(monkeypatch):
    fake = FakeDiscord()
    cfg = replace(Config.load(require_token=False), db_path=Path(":memory:"), guild_id=GUILD, club_role="CLUB")
    bot = LakeusBot(cfg)
    await bot._async_setup_hook()
    await bot.db.open()
    bot.clock = NOW
    monkeypatch.setattr(bot, "now", lambda: bot.clock)
    monkeypatch.setattr(bot.http, "request", fake.request)
    monkeypatch.setattr(bot.http, "get_from_cdn", fake.get_from_cdn)
    monkeypatch.setattr(AsyncWebhookAdapter, "request", fake.webhook)
    state = bot._connection
    state.user = discord.ClientUser(state=state, data=user_data(BOT, True))
    state.application_id = BOT
    role = {"color": 0, "colors": {"primary_color": 0, "secondary_color": None, "tertiary_color": None}, "hoist": False,
            "managed": False, "mentionable": False, "flags": 0}
    channel = {"type": 0, "topic": None, "nsfw": False, "parent_id": None, "permission_overwrites": []}
    guild = discord.Guild(state=state, data={
        "id": str(GUILD), "name": "Testi", "owner_id": str(OWNER), "member_count": 3,
        "roles": [{"id": str(EVERYONE), "name": "@everyone", "position": 0, "permissions": ALL, **role},
                  {"id": str(CLUB), "name": "CLUB", "position": 1, "permissions": "0", **role}],
        "channels": [{"id": str(i), "name": n, "position": i, **channel}
                     for i, n in ((HERE, "komennot"), (GENERAL, "yleinen"), (ADMIN, "yllapito"))],
        "members": [fake.member(BOT)], "emojis": [], "features": []})
    state._add_guild(guild)
    await bot.db.set_setting("channel.admin", str(ADMIN))
    monkeypatch.setattr(Raffles.draw_due, "start", lambda *a, **k: None)
    cog = Raffles(bot)
    await bot.add_cog(cog)
    yield SimpleNamespace(bot=bot, fake=fake, cog=cog, guild=guild, state=state)
    await bot.close()


async def interact(env, kind, data, message=False):
    """Discordin lähettämä tapahtuma: 2 = komento, 3 = nappi, 5 = lomake. message = esikatselusta lähtöisin."""
    before = asyncio.all_tasks()
    env.fake.next_id += 1
    extra = {"message": env.fake.preview()} if message else {}
    env.state.parse_interaction_create({
        "id": str(env.fake.next_id), "application_id": str(BOT), "type": kind, "token": "t", "version": 1, "data": data,
        "guild_id": str(GUILD), "channel": {"id": str(HERE), "type": 0, "name": "komennot", "position": 1, "guild_id": str(GUILD),
                                            "permissions": ALL},
        "member": {**env.fake.member(OWNER), "permissions": ALL}, "locale": "fi", "app_permissions": ALL, "entitlements": [],
        "authorizing_integration_owners": {}, "attachment_size_limit": 1000, "context": 0, **extra})
    # Napit ajetaan omina tehtävinään, ja näkymän ajastimet jäävät odottamaan: odotetaan vain komentojen tehtäviä.
    for _ in range(20):
        tasks = [t for t in asyncio.all_tasks() - before if "timeout" not in t.get_coro().__qualname__]
        if not tasks:
            return
        await asyncio.gather(*tasks)


def fields(modal):
    return {c["label"]: c["component"] for c in modal["components"]}


async def fill(env, text, channel=None, image=None, message=False, who=None):
    """Täyttää viimeksi avatun lomakkeen kuten käyttäjä: tyhjäksi jätetty kohta pitää valmiin arvon."""
    modal = env.fake.responses[-1]["data"]
    form = fields(modal)
    where = str(channel) if channel else form["Kanava"]["default_values"][0]["id"]
    values = {"Kuvaus": {"value": text},
              "Osallistujat": {"value": who or next(o["value"] for o in form["Osallistujat"]["options"] if o.get("default"))},
              "Kanava": {"values": [where]}, "Kuva (valinnainen)": {"values": ["77"] if image else []}}
    resolved = {"channels": {where: {"id": where, "type": 0, "name": "x", "permissions": ALL}}}
    if image:
        env.fake.cdn = image
        resolved["attachments"] = {"77": {"id": "77", "filename": "IMG_1.jpg", "size": len(image), "content_type": "image/jpeg",
                                          "url": "https://cdn.discordapp.com/a", "proxy_url": "https://cdn.discordapp.com/a"}}
    await interact(env, 5, {"custom_id": modal["custom_id"], "resolved": resolved, "components": [
        {"type": 18, "id": n, "component": {"type": form[label]["type"], "id": 10 + n, "custom_id": form[label]["custom_id"], **v}}
        for n, (label, v) in enumerate(values.items())]}, message=message)
    return env.fake.responses[-1]


async def command(env):
    await interact(env, 2, {"id": "7", "name": "arvonta", "type": 1})
    return env.fake.responses[-1]["data"]


def buttons(response):
    return {b["label"]: b for row in response.get("components") or [] for b in row["components"] if b["type"] == 2}


def menus(response):
    return [c for row in response["components"] for c in row["components"] if c["type"] == 3]


def chosen(response):
    return [next((o["label"] for o in m["options"] if o.get("default")), None) for m in menus(response)]


async def choose(env, menu, label):
    select = menus(env.fake.shown)[menu]
    value = next(o["value"] for o in select["options"] if o["label"] == label)
    await interact(env, 3, {"custom_id": select["custom_id"], "component_type": 3, "values": [value]}, message=True)
    return env.fake.responses[-1]


async def press(env, label, response=None):
    button = buttons(response or env.fake.shown)[label]
    assert not button["disabled"]
    await interact(env, 3, {"custom_id": button["custom_id"], "component_type": 2}, message=True)
    return env.fake.responses[-1]


def picture():
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "green").save(out, "JPEG")
    return out.getvalue()


async def create(env, text="Destroyer, tähtimuovi\nNouto Ahonkylästä", channel=GENERAL, image=None, who=None):
    await command(env)
    await fill(env, text, channel, image, who=who)
    await press(env, "Julkaise")
    return max(env.fake.messages, default=None)


async def reacted(env, mid, uid, emoji="🎟️", burst=False):
    """Käyttäjä reagoi: Discord tallentaa reaktion ja lähettää tapahtuman."""
    env.fake.react(mid, emoji, uid, burst)
    before = asyncio.all_tasks()
    env.state.parse_message_reaction_add({
        "user_id": str(uid), "channel_id": str(GENERAL), "message_id": str(mid), "guild_id": str(GUILD), "burst": burst, "type": int(burst),
        "emoji": {"id": None, "name": emoji}, "member": env.fake.member(uid)})
    await asyncio.gather(*(asyncio.all_tasks() - before))


async def status(env):
    async with env.bot.db.db.execute("SELECT status, winner_id, participants FROM raffles ORDER BY id") as cur:
        return await cur.fetchall()


async def tick(env, at=NOW + timedelta(days=8)):
    env.bot.clock = at
    await Raffles.draw_due.coro(env.cog)


def admin_messages(env):
    return [m["content"] for m in env.fake.messages.values() if m["channel_id"] == str(ADMIN)]


async def test_whole_raffle(env):
    mid = await create(env)
    post = env.fake.messages[mid]
    assert post["channel_id"] == str(GENERAL)
    embed = post["embeds"][0]
    assert embed["title"] == "ARVONTA!" and "fields" not in embed
    assert embed["footer"]["text"] == "Päättyy to 31.12.2026 klo 20:00\nOsallistujia yht: 0"
    assert embed["description"] == ("Reagoi viestiin osallistuaksesi arvontaan. Onnea kaikille!\n\n"
                                    "Destroyer, tähtimuovi\nNouto Ahonkylästä")
    assert f"channels/{GUILD}/{GENERAL}/{mid}" in env.fake.responses[-1]["content"]
    assert env.fake.reactions == {(mid, "🎟️"): ([BOT], [])}

    env.fake.members |= {201: [CLUB], 202: [CLUB], 203: [], 204: [CLUB], 205: [CLUB]}
    await reacted(env, mid, 201)
    await reacted(env, mid, 201, "🔥")           # toinen reaktio ei anna toista arpaa
    await reacted(env, mid, 202, "🥏", burst=True)
    await reacted(env, mid, 203)                 # ei seuran jäsen
    await reacted(env, mid, 203, "🔥")
    await reacted(env, mid, 204)
    await reacted(env, mid, 205)
    assert not any(203 in n + b for n, b in env.fake.reactions.values())
    assert env.fake.dms == [(203, "Tämä arvonta on seuran jäsenille. Jos olet jäsen, linkitä Metrix-numerosi komennolla "
                                  "/pelaaja linkita ja reagoi sitten uudelleen.")]
    env.fake.members[204] = []                   # rooli poistui ennen arvontaa
    del env.fake.members[205]                    # lähti palvelimelta

    await tick(env, datetime(2026, 12, 31, 19, 59, tzinfo=TZ))
    assert (await status(env))[0][0] == "open"
    await tick(env, datetime(2026, 12, 31, 20, 0, tzinfo=TZ))
    state, winner, count = (await status(env))[0]
    assert (state, count) == ("done", 2) and winner in ("201", "202")
    result = env.fake.messages[max(env.fake.messages)]
    assert result["content"] == f"🎉 Voittaja on <@{winner}>. Onnea!"
    assert result["channel_id"] == str(GENERAL) and result["_sent"]["message_reference"]["message_id"] == mid
    assert result["_sent"]["allowed_mentions"]["parse"] == ["users"]
    closed = env.fake.messages[mid]["embeds"][0]
    assert closed["title"] == "ARVONTA PÄÄTTYNYT" and closed["description"] == "Destroyer, tähtimuovi\nNouto Ahonkylästä"
    assert not closed.get("fields") and closed["footer"]["text"] == "Osallistujia yht: 2"
    total = len(env.fake.messages)
    await tick(env)
    assert len(env.fake.messages) == total       # ei toista arvontaa


async def test_every_member_can_win(env):
    env.fake.members |= {201: [CLUB], 202: [CLUB], 203: [CLUB]}
    winners = set()
    for _ in range(40):
        mid = await create(env)
        for uid in (201, 202, 203):
            env.fake.react(mid, "🎟️", uid)
        await tick(env)
        winners.add((await status(env))[-1][1])
        env.bot.clock = NOW
    assert winners == {"201", "202", "203"}


async def test_more_than_hundred_participants(env):
    mid = await create(env)
    env.fake.members |= {uid: [CLUB] for uid in range(300, 530)}
    for uid in range(300, 530):
        env.fake.react(mid, "🎟️", uid)
    await tick(env)
    assert (await status(env))[0][2] == 230


async def test_no_participants(env):
    mid = await create(env)
    await tick(env)
    assert await status(env) == [("done", None, 0)]
    assert env.fake.messages[max(env.fake.messages)]["content"] == "Arvontaan ei tullut osallistujia."
    assert env.fake.messages[mid]["embeds"][0]["title"] == "ARVONTA PÄÄTTYNYT"


async def test_open_for_everyone(env):
    """Kaikki: rooli ei ratkaise, eikä kenenkään reaktiota poisteta. Toimii myös ilman CLUB-roolia."""
    env.guild._roles.pop(CLUB)
    mid = await create(env, who="kaikki")
    assert env.fake.messages[mid]["embeds"][0]["footer"]["text"] == "Päättyy to 31.12.2026 klo 20:00\nOsallistujia yht: 0"
    env.fake.members |= {201: [CLUB], 202: [], 203: []}
    for uid in (201, 202, 203):
        await reacted(env, mid, uid)
    assert not env.fake.dms and env.fake.reactions[(mid, "🎟️")][0] == [BOT, 201, 202, 203]
    del env.fake.members[203]                    # lähti palvelimelta
    await tick(env)
    state, winner, count = (await status(env))[0]
    assert (state, count) == ("done", 2) and winner in ("201", "202")


def footer(env, mid):
    return env.fake.messages[mid]["embeds"][0]["footer"]["text"]


async def test_count_follows_reactions(env):
    env.fake.members |= {201: [CLUB], 202: [CLUB], 203: []}
    mid = await create(env, image=picture())
    await tick(env, NOW)
    embed = env.fake.messages[mid]["embeds"][0]
    await reacted(env, mid, 201)
    await reacted(env, mid, 202)
    await reacted(env, mid, 203)                 # ei jäsen: ei laskuun
    await reacted(env, mid, 202, "🔥")           # sama henkilö lasketaan kerran
    await tick(env, NOW)
    assert footer(env, mid) == "Päättyy to 31.12.2026 klo 20:00\nOsallistujia yht: 2"
    now = env.fake.messages[mid]["embeds"][0]
    assert {k: v for k, v in now.items() if k != "footer"} == {k: v for k, v in embed.items() if k != "footer"}
    env.fake.reactions[(mid, "🔥")][0].remove(202)
    env.fake.reactions[(mid, "🎟️")][0].remove(202)
    before = asyncio.all_tasks()
    env.state.parse_message_reaction_remove({"user_id": "202", "channel_id": str(GENERAL), "message_id": str(mid),
                                             "guild_id": str(GUILD), "burst": False, "type": 0, "emoji": {"id": None, "name": "🎟️"}})
    await asyncio.gather(*(asyncio.all_tasks() - before))
    await tick(env, NOW)
    assert footer(env, mid).endswith("yht: 1")


async def test_count_only_when_changed_and_after_restart(env):
    env.fake.members[201] = [CLUB]
    mid = await create(env)
    env.fake.react(mid, "🎟️", 201)               # botti oli kiinni: tapahtumaa ei tullut
    await tick(env, NOW)                         # ensimmäinen kierros tarkistaa kaikki
    assert footer(env, mid).endswith("yht: 1")
    env.fake.fail[("GET", "/channels/{channel_id}/messages/{message_id}")] = 500
    await tick(env, NOW)                         # ei muutoksia: ei yhtään hakua
    assert env.cog._changed == set()
    await reacted(env, mid, 201)
    await tick(env, NOW)
    assert env.cog._changed == {mid}             # yhteysvirhe: yritetään uudelleen
    env.fake.fail.clear()
    await tick(env, NOW)
    assert env.cog._changed == set() and footer(env, mid).endswith("yht: 1")


async def test_reactions_during_connection_gap_are_counted(env):
    env.fake.members[201] = [CLUB]
    mid = await create(env)
    await tick(env, NOW)
    env.fake.react(mid, "🎟️", 201)               # yhteyskatko: tapahtumaa ei tullut
    before = asyncio.all_tasks()
    env.bot.dispatch("ready")
    await asyncio.gather(*(asyncio.all_tasks() - before))
    await tick(env, NOW)
    assert footer(env, mid).endswith("yht: 1")


async def test_edit_remembers_participants(env):
    form = fields(await command(env))
    assert [(o["label"], o.get("default", False)) for o in form["Osallistujat"]["options"]] == [("Jäsenet", True), ("Kaikki", False)]
    await fill(env, "Kiekko", who="kaikki")
    form = fields((await press(env, "Muokkaa"))["data"])
    assert [o.get("default", False) for o in form["Osallistujat"]["options"]] == [False, True]
    assert env.fake.shown["content"].split("\n")[0].endswith("Osallistujat: Kaikki")
    assert (await fill(env, "Kiekko", message=True, who="jasenet"))["content"].split("\n")[0].endswith("Osallistujat: Jäsenet")


async def test_old_database_gets_new_column(tmp_path):
    """Tietokanta PR 132:n ajalta: avoin arvonta säilyy ja on vain jäsenille."""
    path = tmp_path / "vanha.sqlite3"
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE raffles (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, creator_id TEXT NOT NULL,"
                    " channel_id TEXT NOT NULL, message_id TEXT NOT NULL, created_at INTEGER NOT NULL, ends_at INTEGER NOT NULL,"
                    " status TEXT NOT NULL DEFAULT 'open', winner_id TEXT, participants INTEGER NOT NULL DEFAULT 0)")
        old.execute("INSERT INTO raffles(text, creator_id, channel_id, message_id, created_at, ends_at) VALUES('x', '1', '2', '3', 0, 0)")
    old.close()
    for _ in range(2):                           # toinen avaus ei yritä lisätä saraketta uudelleen
        db = Database(path, TZ)
        await db.open()
        assert (await db.due_raffles(NOW))[0]["members_only"] == 1 and await db.is_open_members_raffle(3)
        await db.close()


async def test_deleted_message_cancels(env):
    mid = await create(env)
    del env.fake.messages[mid]
    await tick(env)
    assert (await status(env))[0][0] == "cancelled" and not env.fake.messages


async def test_failed_announcement_keeps_winner(env):
    """Ilmoitus ei mene perille: sama voittaja ilmoitetaan myöhemmin, ylläpito saa yhden viestin."""
    mid = await create(env)
    env.fake.members |= {uid: [CLUB] for uid in range(300, 330)}
    for uid in range(300, 330):
        env.fake.react(mid, "🎟️", uid)
    real = env.fake.request

    async def broken(route, **kw):
        if route.method == "POST" and route.channel_id == GENERAL:
            env.fake.error(403)
        return await real(route, **kw)
    env.bot.http.request = broken
    await tick(env)
    await tick(env)
    state, winner, _ = (await status(env))[0]
    assert state == "drawn" and len(admin_messages(env)) == 1
    env.bot.http.request = real
    await tick(env)
    assert (await status(env))[0][:2] == ("done", winner)
    assert f"<@{winner}>" in env.fake.messages[max(env.fake.messages)]["content"]


async def test_member_lookup_error_does_not_drop_anyone(env):
    mid = await create(env)
    env.fake.members[201] = [CLUB]
    env.fake.react(mid, "🎟️", 201)
    env.fake.fail[("GET", "/guilds/{guild_id}/members/{member_id}")] = 500
    await tick(env)
    assert (await status(env))[0][0] == "open"
    env.fake.fail.clear()
    await tick(env)
    assert await status(env) == [("done", "201", 1)]


async def test_menu_opens_without_options(env):
    """Pelkkä /arvonta ja Enter: lomakkeessa on kaikki kohdat, aika ja kanava valmiina."""
    assert Raffles.arvonta.parameters == []
    modal = await command(env)
    form = fields(modal)
    assert modal["title"] == "Uusi arvonta" and list(form) == ["Kuvaus", "Kanava", "Osallistujat", "Kuva (valinnainen)"]
    assert form["Kanava"]["default_values"] == [{"id": HERE, "type": "channel"}]
    shown = await fill(env, "Kiekko")
    assert list(buttons(shown)) == ["Julkaise", "Muokkaa", "Peruuta"] and f"<#{HERE}>" in shown["content"]
    assert not env.fake.messages                 # mitään ei julkaista ennen painallusta
    await press(env, "Julkaise")
    assert env.fake.messages[max(env.fake.messages)]["channel_id"] == str(HERE)


async def test_text_and_image_in_same_message(env):
    """Kuvaus ja kuva ovat samassa viestissä esikatselussa, kanavalla ja arvonnan päätyttyä."""
    await command(env)
    shown = await fill(env, "Rivi 1\nRivi 2", channel=GENERAL, image=picture())
    assert "Poista kuva" in buttons(shown) and shown["embeds"][0]["image"]["url"] == "attachment://arvonta.jpg"
    await press(env, "Julkaise")
    mid = max(env.fake.messages)
    post = env.fake.messages[mid]
    assert post["embeds"] == shown["embeds"] and post["_sent"]["files"] == 1
    assert post["embeds"][0]["description"] == f"{INTRO}\n\nRivi 1\nRivi 2"
    await tick(env)
    closed = env.fake.messages[mid]["embeds"][0]
    assert closed["description"] == "Rivi 1\nRivi 2" and closed["image"] == post["embeds"][0]["image"]


async def test_edit_keeps_everything_and_remove_image(env):
    await command(env)
    await fill(env, "Kiekko", GENERAL, picture())
    modal = (await press(env, "Muokkaa"))["data"]
    form = fields(modal)
    assert form["Kuvaus"]["value"] == "Kiekko"
    assert form["Kanava"]["default_values"][0]["id"] == GENERAL
    shown = await fill(env, "Kaksi kiekkoa", message=True)
    assert "Kaksi kiekkoa" in shown["embeds"][0]["description"] and "image" in shown["embeds"][0]
    shown = await press(env, "Poista kuva")
    assert "image" not in shown["embeds"][0] and "Poista kuva" not in buttons(shown)
    await press(env, "Julkaise")
    assert len(env.fake.messages) == 1 and env.fake.messages[max(env.fake.messages)]["_sent"]["files"] == 0


async def test_old_buttons_wait_while_image_loads(env):
    """Julkaise tai Peruuta kesken kuvan haun ei julkaise vanhaa versiota eikä sotke esikatselua."""
    await command(env)
    await fill(env, "Vanha")
    old = dict(env.fake.shown)
    await press(env, "Muokkaa")
    ready = asyncio.Event()
    data = picture()

    async def slow(_url):
        await ready.wait()
        return data
    env.bot.http.get_from_cdn = slow
    saving = asyncio.create_task(fill(env, "Uusi", image=data, message=True))
    await asyncio.sleep(0.05)
    for label in ("Julkaise", "Peruuta"):
        assert "käsitellään parhaillaan" in (await press(env, label, old))["data"]["content"]
    ready.set()
    await saving
    assert not env.fake.messages and "Uusi" in env.fake.shown["embeds"][0]["description"]
    await press(env, "Julkaise")
    assert env.fake.messages[max(env.fake.messages)]["_sent"]["files"] == 1


async def test_failed_edit_publishes_what_preview_shows(env, monkeypatch):
    await command(env)
    await fill(env, "Vanha")
    old = dict(env.fake.shown)
    real = env.fake.webhook

    async def broken(_adapter, route, *args, **kw):
        if route.method == "PATCH":
            env.fake.error(500)
        return await real(route, *args, **kw)
    await press(env, "Muokkaa")
    monkeypatch.setattr(AsyncWebhookAdapter, "request", broken)
    await fill(env, "Uusi", image=picture(), message=True)
    monkeypatch.setattr(AsyncWebhookAdapter, "request", real)
    await press(env, "Julkaise", old)
    post = env.fake.messages[max(env.fake.messages)]
    assert "Vanha" in post["embeds"][0]["description"] and post["_sent"]["files"] == 0


async def test_failed_time_change_is_told_and_undone(env, monkeypatch):
    await command(env)
    await fill(env, "Kiekko")
    real = env.fake.webhook

    async def broken(_adapter, route, *args, **kw):
        if route.method == "PATCH":
            env.fake.error(500)
        return await real(route, *args, **kw)
    monkeypatch.setattr(AsyncWebhookAdapter, "request", broken)
    old = dict(env.fake.shown)
    assert "Yritä uudelleen" in (await choose(env, 1, "Klo 18"))["content"]
    monkeypatch.setattr(AsyncWebhookAdapter, "request", real)
    await press(env, "Julkaise", old)
    assert "klo 20:00" in env.fake.messages[max(env.fake.messages)]["embeds"][0]["footer"]["text"]


async def test_past_time_in_repeated_autumn_hour(env):
    env.bot.clock = datetime(2027, 10, 31, 3, 30, tzinfo=TZ, fold=1)
    await command(env)
    await fill(env, "Kiekko")
    await choose(env, 0, "Tänään su 31.10.2027")
    await choose(env, 1, "Klo 3")
    shown = await choose(env, 2, "45 minuuttia")
    assert "on jo mennyt" in shown["content"] and buttons(shown)["Julkaise"]["disabled"]


async def test_channel_is_required(env):
    modal = await command(env)
    form = fields(modal)
    assert form["Kanava"]["required"] is True
    await interact(env, 5, {"custom_id": modal["custom_id"], "components": [
        {"type": 18, "id": 1, "component": {"type": c["type"], "id": 2, "custom_id": c["custom_id"], **v}}
        for c, v in zip(form.values(), ({"value": "Kiekko"}, {"values": []}, {"value": "jasenet"}, {"values": []}))]})
    assert "Valitse kanava" in env.fake.shown["content"]


async def test_lost_connection_after_publishing_does_not_duplicate(env):
    real = env.fake.request

    async def broken(route, **kw):
        if route.method == "PUT":
            raise aiohttp.ServerDisconnectedError
        return await real(route, **kw)
    env.bot.http.request = broken
    await create(env)
    assert "Arvonta on julkaistu" in env.fake.shown["content"] and len(await status(env)) == 1


async def test_only_newest_preview_times_out(env):
    await command(env)
    await fill(env, "Kiekko")
    old = env.bot._connection._view_store._views
    first = next(iter({id(v.view): v.view for d in old.values() for v in d.values()}.values()))
    await press(env, "Muokkaa")
    await fill(env, "Kiekko 2", message=True)
    assert first.is_finished()


async def test_time_is_chosen_from_menus(env):
    """Päivä, tunti ja minuutit valitaan; muut osat pysyvät, ja aika näkyy viestissä heti."""
    await command(env)
    shown = await fill(env, "Kiekko", image=picture())
    day, hour, minute = menus(shown)
    assert [len(m["options"]) for m in (day, hour, minute)] == [25, 24, 12]
    assert [o["label"] for o in day["options"][:3]] == ["Tänään to 24.12.2026", "Huomenna pe 25.12.2026", "la 26.12.2026"]
    assert chosen(shown) == ["to 31.12.2026", "Klo 20", "00 minuuttia"]
    await choose(env, 0, "Tänään to 24.12.2026")
    await choose(env, 1, "Klo 12")
    shown = await choose(env, 2, "05 minuuttia")
    assert chosen(shown) == ["Tänään to 24.12.2026", "Klo 12", "05 minuuttia"] and "image" in shown["embeds"][0]
    assert shown["embeds"][0]["footer"]["text"].startswith("Päättyy to 24.12.2026 klo 12:05")
    assert "klo 12:05" in (await press(env, "Julkaise"))["content"]
    await tick(env, NOW + timedelta(minutes=4))
    assert (await status(env))[0][0] == "open"
    await tick(env, NOW + timedelta(minutes=5))
    assert (await status(env))[0][0] == "done"


async def test_past_time_can_be_fixed(env):
    await command(env)
    await fill(env, "Kiekko")
    await choose(env, 0, "Tänään to 24.12.2026")
    shown = await choose(env, 1, "Klo 9")
    assert "on jo mennyt" in shown["content"] and buttons(shown)["Julkaise"]["disabled"]
    shown = await choose(env, 1, "Klo 0")
    shown = await choose(env, 0, "Huomenna pe 25.12.2026")
    assert "⚠️" not in shown["content"] and "klo 0:00" in (await press(env, "Julkaise"))["content"]


async def test_missing_hour_in_spring(env):
    env.bot.clock = datetime(2027, 3, 20, 12, tzinfo=TZ)
    await command(env)
    await fill(env, "Kiekko")
    await choose(env, 0, "su 28.3.2027")
    shown = await choose(env, 1, "Klo 3")
    assert "klo 4:00" in shown["embeds"][0]["footer"]["text"] and chosen(shown)[1] == "Klo 4"


async def test_editing_text_keeps_time(env):
    await command(env)
    await fill(env, "Kiekko")
    await choose(env, 1, "Klo 18")
    await press(env, "Muokkaa")
    assert chosen(await fill(env, "Kaksi", message=True)) == ["to 31.12.2026", "Klo 18", "00 minuuttia"]


async def test_time_passes_during_preview(env):
    await command(env)
    await fill(env, "Kiekko")
    await choose(env, 0, "Tänään to 24.12.2026")
    await choose(env, 1, "Klo 12")
    await choose(env, 2, "05 minuuttia")
    env.bot.clock = NOW + timedelta(minutes=6)
    assert "on jo mennyt" in (await press(env, "Julkaise"))["content"] and not env.fake.messages


async def test_missing_role_and_permission(env):
    env.guild.get_channel(GENERAL)._overwrites = [discord.abc._Overwrites(
        {"id": str(EVERYONE), "type": 0, "allow": "0", "deny": str(discord.Permissions(add_reactions=True).value)})]
    await command(env)
    shown = await fill(env, "Kiekko", channel=GENERAL)
    assert "Lisää reaktioita" in shown["content"] and buttons(shown)["Julkaise"]["disabled"]
    env.guild._roles.pop(CLUB)
    await command(env)
    assert "ei löydy roolia CLUB" in (await fill(env, "Kiekko"))["content"]


async def test_broken_image_and_cancel(env):
    await command(env)
    shown = await fill(env, "Kiekko", image=b"ei kuva")
    assert "Kuvaa ei voitu avata" in shown["content"] and "Kiekko" in shown["embeds"][0]["description"]
    await press(env, "Muokkaa")
    form = env.fake.responses[-1]
    await press(env, "Peruuta")
    assert env.fake.shown["content"] == "Peruttu. Arvontaa ei julkaistu."
    env.fake.responses.append(form)              # lomake jäi auki, kun arvonta peruttiin
    assert "jo julkaistu tai peruttu" in (await fill(env, "Kiekko", message=True))["data"]["content"]
    assert not env.fake.messages and await status(env) == []


async def test_failed_publish_keeps_preview(env):
    env.fake.fail[("POST", "/channels/{channel_id}/messages")] = 500
    await create(env, text="Pitkä kuvaus")
    assert "Julkaisu epäonnistui" in env.fake.shown["content"] and await status(env) == []
    env.fake.fail.clear()
    await press(env, "Julkaise")
    assert "Pitkä kuvaus" in env.fake.messages[max(env.fake.messages)]["embeds"][0]["description"]


async def test_unsaved_raffle_is_removed(env, monkeypatch):
    """Tietokantavirhe: kanavalle ei jää arvontaa, jota ei koskaan arvota."""
    async def broken(*_a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(env.bot.db, "add_raffle", broken)
    await create(env, text="Pitkä kuvaus")
    assert not env.fake.messages and "Pitkä kuvaus" in env.fake.shown["embeds"][0]["description"]


async def test_reaction_listing_404_is_not_cancellation(env):
    mid = await create(env)
    env.fake.members[201] = [CLUB]
    env.fake.react(mid, "🎟️", 201)
    path = "/channels/{channel_id}/messages/{message_id}/reactions/{emoji}"
    env.fake.fail[("GET", path)] = 404
    await tick(env)
    assert (await status(env))[0][0] == "open" and len(admin_messages(env)) == 1
    env.fake.fail.clear()
    await tick(env)
    assert await status(env) == [("done", "201", 1)]


async def test_failed_closing_edit_is_not_reported(env):
    mid = await create(env)
    env.fake.fail[("PATCH", "/channels/{channel_id}/messages/{message_id}")] = 500
    await tick(env)
    assert (await status(env))[0][0] == "done" and mid in env.fake.messages and admin_messages(env) == []


async def test_winner_is_announced_once_when_saving_fails(env, monkeypatch):
    await create(env)
    real = env.bot.db.set_raffle_status

    async def broken(*_a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(env.bot.db, "set_raffle_status", broken)
    await tick(env)
    await tick(env)
    monkeypatch.setattr(env.bot.db, "set_raffle_status", real)
    await tick(env)
    posts = [m for m in env.fake.messages.values() if m["content"].startswith("Arvontaan ei tullut")]
    assert len(posts) == 1 and (await status(env))[0][0] == "done"


def test_only_admins_see_command():
    cmd = Raffles.arvonta
    assert isinstance(cmd, app_commands.Command) and cmd.default_permissions.manage_guild and cmd.guild_only
