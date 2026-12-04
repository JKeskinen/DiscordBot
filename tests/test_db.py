"""Tietokannan haut, joita komennot ja taustatehtävät käyttävät."""
from datetime import timedelta

from lakeusbot.models import Competition, CompetitionDetails, CompetitionResults, Kind, ResultRow
from lakeusbot.services.metrix_competition import ClassInfo
from lakeusbot.services.pdga_discs import parse_discs_csv

from .conftest import sample


def comp(id_, name, start, kind=Kind.VIIKKOKISA, region="Etelä-Pohjanmaa", city="Seinäjoki"):
    return Competition(id=id_, name=name, url=f"https://discgolfmetrix.com/{id_}", kind=kind,
                       start_at=start, region=region, city=city, course="Joupiska")


async def test_upsert_and_search(db, now):
    new = await db.upsert_competitions([comp("1", "Lakeus Viikkari", now + timedelta(days=1))], now)
    assert new == ["1"]
    assert await db.upsert_competitions([comp("1", "Lakeus Viikkari", now + timedelta(days=1))], now) == []
    assert [r.id for r in await db.search("lakeu", now)] == ["1"]
    assert [r.id for r in await db.search("seinajoki", now)] == ["1"]  # ääkköset ohitetaan


async def test_upcoming_filters(db, now):
    await db.upsert_competitions([
        comp("1", "A", now + timedelta(days=1)),
        comp("2", "B", now + timedelta(days=2), kind=Kind.PDGA, region="Uusimaa"),
        comp("3", "C", now + timedelta(days=30)),
    ], now)
    rows = await db.upcoming(now, now + timedelta(days=7))
    assert [r.id for r in rows] == ["1", "2"]
    rows = await db.upcoming(now, now + timedelta(days=7), [Kind.PDGA])
    assert [r.id for r in rows] == ["2"]
    rows = await db.upcoming(now, now + timedelta(days=7), regions=["Etelä-Pohjanmaa"])
    assert [r.id for r in rows] == ["1"]


async def test_details_classes_and_spots(db, now):
    await db.upsert_competitions([comp("1", "PDGA Open", now + timedelta(days=10), kind=Kind.PDGA)], now)
    details = CompetitionDetails(max_players=72, registered=60)
    classes = [ClassInfo("MA3", "Mixed Amateur 3", 900, 10), ClassInfo("MPO", "Mixed Pro Open", None, 20)]
    await db.save_details("1", details, classes, now)
    row = await db.get_competition("1")
    assert row.remaining == 12 and len(row.classes) == 2
    assert [r.id for r, _ in await db.with_class(now, code="ma3")] == ["1"]
    assert [r.id for r, _ in await db.with_class(now, rating=880)] == ["1"]
    # Rating 950 on liian suuri MA3:lle (raja 900), joten MA3 ei saa näkyä osumissa.
    assert all(c.code != "MA3" for _, cs in await db.with_class(now, rating=950) for c in cs)
    assert [r.id for r in await db.low_spots(now, 25)] == ["1"]


async def test_results_and_club_ranking(db, now):
    played = now - timedelta(hours=5)
    await db.upsert_competitions([comp("1", "Viikkari", played)], now)
    results = CompetitionResults("1", "Viikkari", [ResultRow(1, "Pelaaja 1", "Avoin", 50, "-4", "11")])
    await db.save_results(results, now)
    found = await db.results_between(now - timedelta(days=1), now, ["Etelä-Pohjanmaa"])
    assert found[0][1].rows[0].name == "Pelaaja 1"

    row = await db.get_competition("1")
    assert await db.add_podium("11", "Pelaaja 1", row, "Avoin", 1) is True
    assert await db.add_podium("11", "Pelaaja 1", row, "Avoin", 1) is False  # ei tuplia
    assert (await db.club_ranking())[0][:3] == ("Pelaaja 1", 1, 1)


async def test_players(db):
    await db.set_player(42, pdga="1234")
    await db.set_player(42, metrix="5678")
    assert await db.get_player(42) == ("1234", "5678")
    await db.set_player(42, pdga=None)
    assert await db.get_player(42) == (None, "5678")


async def test_discs(db, now):
    discs = parse_discs_csv(sample("discs.csv"))
    assert len(await db.upsert_discs(discs, now, mark_announced=True)) == len(discs)
    assert await db.unannounced_discs() == []
    assert (await db.search_discs("destro"))[0].model == "Destroyer"
    await db.set_flight_numbers("Destroyer", 12, 5, -1, 3)
    assert await db.get_flight_numbers("destroyer") == (12, 5, -1, 3)
