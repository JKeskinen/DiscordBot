"""Jokaisella /asetukset kanava -avaimella on oletusarvo (myös ilman .env-riviä), ettei /tila kaadu."""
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
