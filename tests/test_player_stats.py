"""Pelaajan rating-infoteksti (player_stats.py) ja ratinghistorian jäsennys."""
import asyncio
import json
from datetime import date, datetime, timezone

from lakeusbot import player_stats as ps
from lakeusbot.services.players import MetrixPlayer, RatingRound, parse_rating_history

TODAY = date(2026, 12, 8)


def ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc).timestamp() * 1000)


def test_parse_rating_history_takes_metrix_series_one_per_day():
    quick = [[ms(date(2026, 5, 1)), 999, ""]]
    metrix = [[ms(date(2025, 9, 1)), 840.2, ""], [ms(date(2026, 5, 1)), 850, ""],
              [ms(date(2026, 5, 1)), 852, ""], [ms(date(2026, 9, 8)), 870, ""], ["x", None]]
    text = json.dumps([quick, metrix, []])
    assert parse_rating_history(text) == [(date(2025, 9, 1), 840.2), (date(2026, 5, 1), 852.0), (date(2026, 9, 8), 870.0)]
    # Sama päivä, kaksi kierrosta: paras arvo jää talteen, vaikka toinen kierros laski ratingia.
    peak = [[ms(date(2022, 11, 6)), 923, ""], [ms(date(2022, 11, 6)) + 3600_000, 915, ""]]
    assert parse_rating_history(json.dumps([[], peak, []])) == [(date(2022, 11, 6), 923.0)]
    assert parse_rating_history("<html>login</html>") == []
    assert parse_rating_history("[]") == []


def player(rating=870.0, change=4.0, rounds=(890, 880, 885, 884, 886)):
    return MetrixPlayer(metrix_id="1", url="", name="Testi Pelaaja", rating=rating, rating_change=change,
                        rounds=[RatingRound(date="1.9.2026", competition="Viikkarit", rating=r) for r in rounds])


HISTORY = [(date(2025, 10, 1), 845.0), (date(2026, 6, 1), 880.0), (date(2026, 9, 1), 870.0)]


def test_info_text_own_profile():
    club = ps.club_ratings({"1": 860.0, "2": 900.0, "3": 800.0, "4": 820.0}, "1", 870.0, members=6)
    text = ps.info_text(player(), HISTORY, club, TODAY)
    assert text.startswith("Metrix-ratingisi on **870** (+4).")
    assert "Tänä vuonna nousua on +25 (845 → 870)." in text
    assert "Paras rating 880 (1.6.2026)." in text
    assert "keskiarvo on 885, joten rating on todennäköisesti nousussa" in text
    assert text.endswith("\nSeurassa on 6 jäsentä.\nOlet sijalla 2.\nSeuran keskiarvo 848.")


def test_info_text_other_player_and_falling():
    text = ps.info_text(player(rating=880, change=-2, rounds=(860, 862, 858)), HISTORY, None, TODAY, own=False)
    assert text.startswith("Metrix-rating on **880** (−2).")
    assert "todennäköisesti laskussa" in text
    assert "kaikkien aikojen paras" in text
    assert "Seura" not in text


def test_club_ratings_needs_enough_players_and_non_member_has_no_rank():
    assert ps.club_ratings({"2": 900.0}, "1", 870.0) is None
    c = ps.club_ratings({"2": 900.0, "3": 800.0, "4": 850.0}, "1", 870.0)
    assert c.rank is None and c.count == 3 and c.average == 850


def test_no_rating_no_text():
    assert ps.info_text(player(rating=None), [], None, TODAY) == ""


async def test_ratings_stored_and_latest(db):
    await db.save_ratings("1", [(date(2026, 1, 1), 850.0), (date(2026, 9, 1), 870.0)])
    await db.save_ratings("1", [(date(2026, 9, 1), 871.0)])
    await db.save_ratings("2", [(date(2026, 5, 1), 900.0)])
    assert await db.rating_history("1") == [(date(2026, 1, 1), 850.0), (date(2026, 9, 1), 871.0)]
    assert await db.latest_ratings({"1", "2", "3"}) == {"1": 871.0, "2": 900.0}
    assert await db.latest_ratings(set()) == {}


async def test_weekly_club_ratings_only_on_monday(db, monkeypatch):
    from types import SimpleNamespace
    from lakeusbot import jobs as jobs_mod

    calls = []

    class FakeJobs:
        refresh = jobs_mod.Jobs.refresh_club_members.coro

        def __init__(self, day):
            self.db, self.metrix_lock = db, asyncio.Lock()
            self.bot = SimpleNamespace(now=lambda: datetime(2026, 12, day, 3, tzinfo=timezone.utc), metrix=object())

        async def update_club_members(self):
            return 0

        async def update_ratings(self, ids):
            calls.append(list(ids))

    await db.set_setting("club.metrix_members", "1,2")
    await FakeJobs(8).refresh()    # tiistai
    assert calls == []
    await FakeJobs(7).refresh()    # maanantai
    assert calls == [["1", "2"]]


def test_info_text_no_club_average_for_non_member():
    # Pelaaja ei ole seuran jäsen (ei sijaa): seuran keskiarvoa ei näytetä (Juho 9.12.2026).
    club = ps.club_ratings({"2": 900.0, "3": 800.0, "4": 820.0}, "1", 870.0)
    text = ps.info_text(player(), HISTORY, club, TODAY, own=False)
    assert "keskiarvo on 840" not in text and "Seura" not in text
