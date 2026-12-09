"""Jokaisella /asetukset -avaimella on oletusarvo (myös ilman .env-riviä), ettei /tila kaadu."""
import asyncio
from types import SimpleNamespace

from lakeusbot.bot import CHANNEL_KEYS, LakeusBot
from lakeusbot.config import Channels


class _Db:
    async def get_setting(self, key):
        return None


def test_every_channel_key_resolves():
    fake = SimpleNamespace(db=_Db(), config=SimpleNamespace(channels=Channels(social=5)))
    got = {key: asyncio.run(LakeusBot.channel_id(fake, key)) for key in CHANNEL_KEYS}
    assert got["social"] == 5
    assert got["admin"] is None


def test_send_to_uses_real_client_methods():
    """send_to toimii oikealla discord.Client-oliolla (ei valeoliolla, joka hyväksyy minkä tahansa kutsun)."""
    import discord

    sent = []

    class Channel:
        async def send(self, **kw):
            sent.append(kw)

    class Bot(discord.Client):
        send_to = LakeusBot.send_to

        async def channel_id(self, key):
            return 123

    bot = Bot(intents=discord.Intents.none())
    bot.get_channel = lambda cid: Channel() if cid == 123 else None
    assert asyncio.run(bot.send_to("social", content="hei")) is True
    assert sent[0]["content"] == "hei"


def test_bot_methods_called_by_cogs_exist():
    """Jokainen koodissa kutsuttu self.bot.<metodi>(...) on oikeasti olemassa LakeusBotissa."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "lakeusbot"
    called = set()
    for path in root.rglob("*.py"):
        called |= set(re.findall(r"self\.bot\.([a-zA-Z_]\w*)\(", path.read_text(encoding="utf-8")))
    called |= set(re.findall(r"self\.([a-zA-Z_]\w*)\(", (root / "bot.py").read_text(encoding="utf-8")))
    missing = sorted(n for n in called if not hasattr(LakeusBot, n))
    assert not missing, f"LakeusBotilla ei ole: {missing}"
