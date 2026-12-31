"""Yhteiset testiapurit.

Testit käyttävät `tests/samples/`-kansion lyhennettyjä esimerkkisivuja, jotka on
tallennettu oikeilta sivustoilta (pelaajien nimet korvattu keksityillä).
Jos Metrix muuttaa sivujaan, tallenna uusi esimerkki ja aja testit.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from lakeusbot.db import Database

SAMPLES = Path(__file__).parent / "samples"
TZ = ZoneInfo("Europe/Helsinki")


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


@pytest.fixture
async def db():
    database = Database(":memory:", TZ)
    await database.open()
    yield database
    await database.close()


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 12, 4, 12, 0, tzinfo=TZ)


@pytest.fixture(autouse=True)
def video_cache(tmp_path, monkeypatch):
    """Taustavideot testikansioon, ei botin data-kansioon."""
    monkeypatch.setenv("VIDEO_CACHE_DIR", str(tmp_path / "taustat"))
    monkeypatch.setenv("ICON_CACHE_DIR", str(tmp_path / "ikonit"))
    from lakeusbot import render
    monkeypatch.setattr(render, "USE_PROCESS", False)   # testeissä säikeessä: monkeypatch näkyy


@pytest.fixture
def all_as_home(monkeypatch):
    """Muualla pelatut kisat julkaistaan kuten kotiradan kisat (muotoilun ja kierrosten testit).

    Sääntö "vain jäsenten kisat ja podium" testataan tiedostossa test_harjoituskierros.py.
    """
    from lakeusbot import news_rules

    monkeypatch.setattr(news_rules, "is_away", lambda *a: False)
