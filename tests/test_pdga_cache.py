"""PDGA:sta haetaan vain kerran päivässä."""
from datetime import timedelta

from lakeusbot.services import pdga_cache


async def test_once_per_day(db, now):
    assert await pdga_cache.claim_daily_run(db, now) is True
    assert await pdga_cache.claim_daily_run(db, now + timedelta(hours=5)) is False   # sama päivä, myös uudelleenkäynnistyksen jälkeen
    assert await pdga_cache.claim_daily_run(db, now + timedelta(days=1)) is True


class FakeApi:
    configured = True

    def __init__(self):
        self.calls = []

    async def player(self, number):
        self.calls.append(number)
        return {"pdga_number": number, "first_name": "Testi", "last_name": "Pelaaja", "rating": "950"}


async def test_players_from_cache_only(db, now):
    assert await pdga_cache.cached_player(db, "12345") is None
    await pdga_cache.queue_player(db, "12345")
    await db.set_player(1, pdga="777")
    api = FakeApi()
    assert await pdga_cache.refresh_players(db, None, api, now) == 2
    assert sorted(api.calls) == ["12345", "777"]
    player = await pdga_cache.cached_player(db, "12345")
    assert player is not None and player.available
    assert await db.get_setting(pdga_cache.PENDING_KEY) == ""
