from lakeusbot import found_discs as fd

CATALOG = [
    ("Discmania", "PD"), ("Discmania", "PD2"), ("Innova Champion Discs", "Destroyer"),
    ("Innova Champion Discs", "Wraith"), ("Latitude 64", "River"), ("Dynamic Discs", "Judge"),
    ("Prodigy Disc", "PA-3"), ("MVP Disc Sports", "Volt"), ("Axiom Discs", "Envy"),
]


def test_parse_dictated_text():
    info = fd.parse("Discmania PD punainen, nimi matti meikäläinen 040 123 4567, väylä 7", CATALOG)
    assert (info.manufacturer, info.model, info.color, info.hole) == ("Discmania", "PD", "punainen", 7)
    assert info.name == "Matti Meikäläinen"
    assert "040" not in info.public_text and "040" in info.text
    assert info.title == "Discmania PD, punainen"


def test_longest_model_and_inflected_colour():
    info = fd.parse("sinisen värinen pd2 löytyi vesiesteestä", CATALOG)
    assert info.model == "PD2" and info.color == "sininen"


def test_brand_only_and_unknown():
    assert fd.parse("Innova jokin draiveri, keltainen", CATALOG).manufacturer == "Innova Champion Discs"
    info = fd.parse("valkoinen kiekko", CATALOG)
    assert info.model == "" and info.title == "Kiekko, valkoinen"


def test_scrub_email():
    assert "@" not in fd.scrub("soita tai mailaa matti@example.com")


def test_match_score():
    found = fd.parse("Innova Destroyer sininen nimi Matti Virtanen", CATALOG)
    same = fd.parse("Destroyer sininen, nimi Matti Virtanen", CATALOG)
    other_colour = fd.parse("Destroyer punainen", CATALOG)
    vague = fd.parse("sininen kiekko", CATALOG)
    assert fd.match_score(found, same) >= 8
    assert fd.match_score(found, other_colour) == 0
    assert fd.match_score(found, vague) < fd.MATCH_LIMIT
    rows = [{"id": 1, "text": same.text, "manufacturer": same.manufacturer, "model": same.model,
             "color": same.color, "name": same.name}]
    assert fd.matches(found, rows) == rows


def test_search():
    rows = [{"text": "Destroyer sininen", "manufacturer": "Innova", "model": "Destroyer", "color": "sininen", "name": ""},
            {"text": "PD punainen", "manufacturer": "Discmania", "model": "PD", "color": "punainen", "name": ""}]
    assert fd.search(rows, "destroyer") == rows[:1]
    assert fd.search(rows, "") == rows


def test_commands_and_db(tmp_path):
    import asyncio
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from lakeusbot.cogs.found_discs import FoundDiscs, disc_embed
    from lakeusbot.db import Database

    names = {c.name for c in FoundDiscs.__cog_app_commands__}
    assert names == {"löysin", "löytökiekot", "kadonnut"}

    async def run():
        tz = ZoneInfo("Europe/Helsinki")
        db = Database(":memory:", tz)
        await db.open()
        now = datetime(2026, 6, 1, 12, tzinfo=tz)
        info = fd.parse("PD punainen nimi Matti", CATALOG)
        disc_id = await db.add_found_disc(info, 1, now)
        await db.set_found_message(disc_id, 10, 20)
        assert (await db.found_discs())[0]["model"] == "PD"
        assert [r["id"] for r in await db.old_found_discs(now + timedelta(days=200))] == [disc_id]
        lost = await db.add_lost_disc(5, fd.parse("PD punainen, nimi Matti Meikäläinen", CATALOG), now)
        await db.set_lost_message(lost, 30, 40)
        assert (await db.lost_discs(5))[0]["message_id"] == "40"
        assert fd.matches(info, await db.lost_discs())[0]["id"] == lost
        assert await db.close_found_disc(disc_id, now) and await db.found_discs() == []
        assert await db.close_lost_disc(lost, 5) and await db.lost_discs() == []
        await db.close()

    asyncio.run(run())
    embed = disc_embed(7, info := fd.parse("PD punainen 0401234567", CATALOG), "1.6.2026")
    assert embed.title == "Löytökiekko #7: Discmania PD, punainen" and "0401234567" not in embed.description
