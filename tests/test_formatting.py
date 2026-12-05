"""Viestien muotoilu ja ilmoitusrajat."""
from datetime import timedelta

from lakeusbot import formatting as fmt
from lakeusbot.jobs import spots_level
from lakeusbot.models import Kind

from .test_db import comp


def test_spots_level():
    assert spots_level(40, 100) == 50
    assert spots_level(8, 100) == 10
    assert spots_level(60, 100) is None
    assert spots_level(0, 100) is None   # täynnä: ei enää hälytystä
    assert spots_level(5, 0) is None


def test_paginate_splits_pages():
    pages = fmt.paginate("Otsikko", [f"rivi {i}" for i in range(40)], per_page=15)
    assert len(pages) == 3
    assert pages[0].footer.text == "Sivu 1/3 · 40 kpl"
    assert fmt.paginate("Tyhjä", [], empty="Ei mitään")[0].description == "Ei mitään"


async def test_comp_line_and_embeds(db, now):
    await db.upsert_competitions([comp("1", "Testi [kisa]", now + timedelta(days=1), kind=Kind.PDGA)], now)
    row = await db.get_competition("1")
    line = fmt.comp_line(row, show_kind=True)
    assert "Testi (kisa)" in line and "https://discgolfmetrix.com/1" in line
    assert fmt.competition_embed(row).title
    assert fmt.new_competitions_text([row], now)
