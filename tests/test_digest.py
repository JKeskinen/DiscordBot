"""Päivittäisen koosteen sisältö (ei Discordia)."""
from datetime import timedelta
from types import SimpleNamespace

from lakeusbot.config import Config
from lakeusbot.jobs import Jobs
from lakeusbot.models import Kind

from .test_db import comp


async def test_digest_contents(db, now, monkeypatch):
    monkeypatch.setenv("DB_PATH", ":memory:")
    config = Config.load(env_file="/nonexistent", require_token=False)
    bot = SimpleNamespace(config=config, db=db, now=lambda: now)
    jobs = Jobs(bot)
    await db.upsert_competitions([
        comp("1", "Lakeus Open", now + timedelta(days=10), kind=Kind.PDGA, region="Uusimaa"),
        comp("2", "Tiistaiviikkari", now + timedelta(days=1)),                      # oma maakunta, tällä viikolla
        comp("3", "Muun maakunnan viikkari", now + timedelta(days=1), region="Pirkanmaa"),
        comp("4", "Ensi viikon viikkari", now + timedelta(days=8)),
        comp("5", "Kaukainen PDGA", now + timedelta(days=60), kind=Kind.PDGA),
    ], now)
    digest = await jobs.build_digest()
    pdga_text = " ".join(e.description for e in digest["pdga"])
    weekly_text = " ".join(e.description for e in digest["weekly"])
    assert "Lakeus Open" in pdga_text and "Kaukainen" not in pdga_text
    assert "Tiistaiviikkari" in weekly_text
    assert "Muun maakunnan" not in weekly_text and "Ensi viikon" not in weekly_text
