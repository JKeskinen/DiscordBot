"""Arvonnat. Komento, lomake, reaktiot ja arvonta ajetaan oikealla discord.py:llä, vain Discordin palvelin on korvattu."""
import asyncio
import json
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import discord
import pytest
from discord import app_commands
from discord.webhook.async_ import AsyncWebhookAdapter

from lakeusbot.bot import LakeusBot
from lakeusbot.cogs.raffle import Raffles
from lakeusbot.config import Config
from lakeusbot.dates import parse_deadline

from .conftest import TZ

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=TZ)
GUILD, HERE, GENERAL, ADMIN = 1, 10, 11, 12
EVERYONE, CLUB, BOT, OWNER = GUILD, 50, 99, 100
PERMS = discord.Permissions.all()
PERMS.administrator = False           # ylläpitäjän oikeus ohittaisi kanavan rajoitukset
ALL = str(PERMS.value)


@pytest.mark.parametrize("text, expected", [
    ("31.12.2026 klo 20:00", (2026, 12, 31, 20, 0)), ("31.12. klo 18.30", (2026, 12, 31, 18, 30)),
    ("to 31.12.2026 klo 9:05", (2026, 12, 31, 9, 5)), ("31.12.2026", (2026, 12, 31, 20, 0)),
    ("31.12 21", (2026, 12, 31, 21, 0)), ("5.1.", (2027, 1, 5, 20, 0)), ("24.12. klo 11", (2027, 12, 24, 11, 0)),
    ("23.12.2026 klo 20", (2026, 12, 23, 20, 0)), ("5.1.2027 klo 0:00", (2027, 1, 5, 0, 0)),
    ("31.12. 2026", (2026, 12, 31, 20, 0)), ("31.12.2026, klo 20", (2026, 12, 31, 20, 0)), ("31.12.26", (2026, 12, 31, 20, 0)),
    ("28.3.2027 klo 3:30", (2027, 3, 28, 4, 30)), ("31.2.2027", None), ("1.1.0001 klo 0", None), ("huomenna", None), ("", None), ("31.12.2026 klo 25", None),
])
def test_deadline(text, expected):
    assert parse_deadline(text, NOW, 20) == (datetime(*expected, tzinfo=TZ) if expected else None)


def user_data(uid, bot=False):
    return {"id": str(uid), "username": f"u{uid}", "discriminator": "0", "avatar": None, "global_name": None, "bot": bot}


class FakeDiscord:
    """Discordin REST-rajapinta muistissa: viestit, reaktiot ja jäsenten roolit."""

    def __init__(self):
        self.members = {BOT: [], OWNER: []}      # käyttäjä -> roolit
        self.messages, self.reactions, self.dms, self.responses = {}, {}, [], []
        self.fail: dict[tuple[str, str], int] = {}
        self.next_id = 1000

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
            return {"interaction": {"id": "1", "type": 2}}
        return {"id": "1", "channel_id": str(HERE), "author": user_data(BOT, True), "content": payload.get("content", ""),
                "timestamp": "2026-12-24T10:00:00+00:00", "edited_timestamp": None, "tts": False, "mention_everyone": False,
                "mentions": [], "mention_roles": [], "attachments": [], "embeds": [], "pinned": False, "type": 0}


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


async def interact(env, kind, data):
    """Discordin lähettämä tapahtuma: 2 = komento, 4 = ehdotukset, 5 = lomake."""
    before = asyncio.all_tasks()
    env.fake.next_id += 1
    env.state.parse_interaction_create({
        "id": str(env.fake.next_id), "application_id": str(BOT), "type": kind, "token": "t", "version": 1, "data": data,
        "guild_id": str(GUILD), "channel": {"id": str(HERE), "type": 0, "name": "komennot", "position": 1, "guild_id": str(GUILD),
                                            "permissions": ALL},
        "member": {**env.fake.member(OWNER), "permissions": ALL}, "locale": "fi", "app_permissions": ALL, "entitlements": [],
        "authorizing_integration_owners": {}, "attachment_size_limit": 1000, "context": 0})
    await asyncio.gather(*(asyncio.all_tasks() - before))


async def command(env, paattyy, channel=None, kind=2):
    options = [{"name": "paattyy", "type": 3, "value": paattyy, "focused": kind == 4}]
    resolved = {}
    if channel:
        options.append({"name": "kanava", "type": 7, "value": str(channel)})
        resolved = {"channels": {str(channel): {"id": str(channel), "type": 0, "name": "yleinen", "permissions": ALL}}}
    await interact(env, kind, {"id": "7", "name": "arvonta", "type": 1, "options": options, "resolved": resolved})
    return env.fake.responses[-1]["data"]


async def create(env, text="Destroyer, tähtimuovi\nNouto Ahonkylästä", paattyy="31.12.2026 klo 20:00", channel=GENERAL):
    modal = await command(env, paattyy, channel)
    assert modal["title"] == "Uusi arvonta"
    row = modal["components"][0]
    field = row["components"][0]
    await interact(env, 5, {"custom_id": modal["custom_id"], "components": [
        {"type": 1, "id": 1, "components": [{"type": 4, "id": 2, "custom_id": field["custom_id"], "value": text}]}]})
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
    assert embed["description"] == "Destroyer, tähtimuovi\nNouto Ahonkylästä" and "CLUB" in embed["footer"]["text"]
    end = int(datetime(2026, 12, 31, 20, tzinfo=TZ).timestamp())
    assert embed["fields"][1]["value"] == f"<t:{end}:f> (<t:{end}:R>)"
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
    assert [uid for uid, _ in env.fake.dms] == [203] and "/pelaaja linkita" in env.fake.dms[0][1]
    env.fake.members[204] = []                   # rooli poistui ennen arvontaa
    del env.fake.members[205]                    # lähti palvelimelta

    await tick(env, datetime(2026, 12, 31, 19, 59, tzinfo=TZ))
    assert (await status(env))[0][0] == "open"
    await tick(env, datetime(2026, 12, 31, 20, 0, tzinfo=TZ))
    state, winner, count = (await status(env))[0]
    assert (state, count) == ("done", 2) and winner in ("201", "202")
    result = env.fake.messages[max(env.fake.messages)]
    assert result["content"] == f"🎉 Arvonnan voittaja on <@{winner}>, onnea! Arvonnassa oli mukana 2 seuran jäsentä."
    assert result["channel_id"] == str(GENERAL) and result["_sent"]["message_reference"]["message_id"] == mid
    assert result["_sent"]["allowed_mentions"]["parse"] == ["users"]
    closed = env.fake.messages[mid]["embeds"][0]
    assert closed["title"] == "🎁 Arvonta päättynyt" and closed["description"] == embed["description"]
    assert [f["value"] for f in closed["fields"]] == [f"<@{winner}>", "2"] and "footer" not in closed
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
    assert "ei ollut yhtään seuran jäsentä" in env.fake.messages[max(env.fake.messages)]["content"]
    assert env.fake.messages[mid]["embeds"][0]["fields"][0]["value"] == "Ei osallistujia"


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


@pytest.mark.parametrize("when, text", [
    ("joskus", "31.12.2026 klo 20:00"), ("23.12.2026", "on jo mennyt"), ("23.12.", "yli 180 päivän")])
async def test_bad_time(env, when, text):
    assert text in (await command(env, when))["content"]


async def test_missing_role_and_permission(env):
    env.guild.get_channel(GENERAL)._overwrites = [discord.abc._Overwrites(
        {"id": str(EVERYONE), "type": 0, "allow": "0", "deny": str(discord.Permissions(add_reactions=True).value)})]
    assert "Lisää reaktioita" in (await command(env, "31.12.2026", GENERAL))["content"]
    env.guild._roles.pop(CLUB)
    assert "ei löydy roolia CLUB" in (await command(env, "31.12.2026", HERE))["content"]


async def test_default_channel_and_suggestions(env):
    mid = await create(env, channel=None)
    assert env.fake.messages[mid]["channel_id"] == str(HERE)
    choices = (await command(env, "", kind=4))["choices"]
    assert choices[0] == {"name": "pe 25.12.2026 klo 20:00", "value": "25.12.2026 klo 20:00"} and len(choices) == 4
    assert [c["value"] for c in (await command(env, "31.12. klo 18", kind=4))["choices"]] == ["31.12.2026 klo 18:00"]
    assert (await command(env, "31", kind=4))["choices"] == []


async def test_failed_publish_returns_text(env):
    env.fake.fail[("POST", "/channels/{channel_id}/messages")] = 500
    await create(env, text="Pitkä kuvaus")
    assert "Pitkä kuvaus" in env.fake.responses[-1]["content"] and await status(env) == []


async def test_unsaved_raffle_is_removed(env, monkeypatch):
    """Tietokantavirhe: kanavalle ei jää arvontaa, jota ei koskaan arvota."""
    async def broken(*_a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(env.bot.db, "add_raffle", broken)
    await create(env, text="Pitkä kuvaus")
    assert not env.fake.messages and "Pitkä kuvaus" in env.fake.responses[-1]["content"]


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
    posts = [m for m in env.fake.messages.values() if m["content"].startswith("Arvonta päättyi")]
    assert len(posts) == 1 and (await status(env))[0][0] == "done"


async def test_midnight_is_shown(env):
    assert (await command(env, "5.1.2027 klo 0:00", kind=4))["choices"][0]["name"] == "ti 5.1.2027 klo 0:00"


async def test_image(env):
    async def to_file(filename):
        import io
        return discord.File(io.BytesIO(b"x"), filename=filename)
    image = SimpleNamespace(content_type="image/jpeg", to_file=to_file)
    await env.cog.publish(env.guild.get_channel(GENERAL), "Kiekko", NOW + timedelta(days=1), OWNER, image)
    post = env.fake.messages[max(env.fake.messages)]
    assert post["embeds"][0]["image"]["url"] == "attachment://arvonta.jpg" and post["_sent"]["files"] == 1


def test_only_admins_see_command():
    cmd = Raffles.arvonta
    assert isinstance(cmd, app_commands.Command) and cmd.default_permissions.manage_guild and cmd.guild_only
