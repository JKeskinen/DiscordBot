"""Monikierroksisen kisan yhteistulos kierroksista (KINKKUKISA 2026, Metrix 3842644).

Metrix ei antanut pääkisalle yhteistulosta (Results tyhjä), joten botti näytti 1. kierroksen
tuloksen ja sijan. Odotetut sijat ovat Metrixin tulossivulta 19.12.2026.
"""
import json

import pytest

from lakeusbot.services.metrix_results import combine_rounds, parse_results_json, total_from_rounds

AVOIN = "Avoin"
AM = "Amatöörit Metrixrating =<900"
# nimi, id, luokka, kierros 1, kierros 2
PLAYERS = [
    ("Jukka Nimell", 54691, AVOIN, 47, 49), ("Julius Ollikkala", 125529, AVOIN, 52, 46),
    ("Niko Kinnunen", 81103, AVOIN, 52, 47), ("Petja Koivisto", 38867, AVOIN, 50, 50),
    ("Harri Paavola", 50341, AVOIN, 53, 48), ("Marko Jokimäki", 9634, AVOIN, 50, 55),
    ("Tommy Backman", 38780, AVOIN, 53, 54), ("Touko Sinisalmi", 130711, AVOIN, 55, 53),
    ("Jiri Harjula", 223188, AVOIN, 57, 53), ("Sami Yli-villamo", 36615, AVOIN, 55, 55),
    ("Jesse Kuusisto", 212449, AVOIN, 58, 53), ("Elmeri Lähdes", 60775, AVOIN, 56, 57),
    ("Janne Hakanen", 41224, AVOIN, 58, 56), ("Timo Seppälä", 29333, AVOIN, 57, 58),
    ("Jani Ollikkala", 195910, AVOIN, 59, 59), ("Petri Hietaharju", 27663, AVOIN, 58, 62),
    ("Harri Salonen", 178033, AM, 53, 58), ("Jari Hangas", 99737, AM, 58, 56),
    ("Jan-Erik Niemi", 225441, AM, 61, 54), ("Jukka Harjula", 48096, AM, 57, 59),
    ("Markku(Paappa) Vuoto", 38453, AM, 59, 59), ("Vesa Hakala", 40975, AM, 64, 60),
    ("Jarmo Penttilä", 85319, AM, 63, 62),
]
PAR = 54
HOLES = 16


def round_json(cid, name, day, idx, players=PLAYERS):
    """Kierroksen API-vastaus. Metrixin Place lasketaan luokittain kierroksen heitoista."""
    results = []
    for n, uid, cls, *scores in players:
        s = scores[idx]
        if s is None:
            continue
        same = [p for p in players if p[2] == cls and p[3 + idx] is not None]
        place = 1 + sum(1 for p in same if p[3 + idx] < s)
        holes = [{"Result": "3"}] * HOLES
        results.append({"UserID": str(uid), "Name": n, "ClassName": cls, "Sum": s, "Diff": s - PAR,
                        "Place": place, "DNF": None, "PlayerResults": holes})
    tracks = [{"Par": 3}] * 10 + [{"Par": 4}] * 6
    return json.dumps({"Competition": {"ID": cid, "Name": f"KINKKUKISA 2026 &rarr; {name}", "Date": day,
                                       "Type": "2", "Results": results, "Tracks": tracks, "SubCompetitions": []}})


PARENT = json.dumps({"Competition": {"ID": "3842644", "Name": "KINKKUKISA 2026", "Results": [], "Tracks": [],
                                     "SubCompetitions": [{"ID": "3851330"}, {"ID": "3851461"}]}})


def kinkku_rounds():
    return [parse_results_json(round_json("3851330", "Kierros 1", "2026-12-19", 0)),
            parse_results_json(round_json("3851461", "2. Kierros", "2026-12-19", 1))]


def test_parent_without_results_is_none():
    assert parse_results_json(PARENT) is None


def test_combined_places_match_metrix():
    total = combine_rounds(kinkku_rounds(), "3842644", "KINKKUKISA 2026")
    assert total.rounds == 2 and total.name == "KINKKUKISA 2026" and total.par == 108
    got = [(r.place, r.name, r.total, r.to_par) for r in total.rows if r.class_name == AVOIN]
    assert got[:6] == [
        (1, "Jukka Nimell", "96", "-12"), (2, "Julius Ollikkala", "98", "-10"), (3, "Niko Kinnunen", "99", "-9"),
        (4, "Petja Koivisto", "100", "-8"), (5, "Harri Paavola", "101", "-7"), (6, "Marko Jokimäki", "105", "-3"),
    ]
    assert (8, "Touko Sinisalmi", "108", "E") in got
    # jaettu 9. sija, seuraava on 11.
    assert {(p, n) for p, n, *_ in got if p == 9} == {(9, "Jiri Harjula"), (9, "Sami Yli-villamo")}
    assert (11, "Jesse Kuusisto", "111", "+3") in got
    am = [(r.place, r.name) for r in total.rows if r.class_name == AM]
    assert am == [(1, "Harri Salonen"), (2, "Jari Hangas"), (3, "Jan-Erik Niemi"), (4, "Jukka Harjula"),
                  (5, "Markku(Paappa) Vuoto"), (6, "Vesa Hakala"), (7, "Jarmo Penttilä")]
    podium = total.podium_by_class()
    assert [r.name for r in podium[AVOIN]] == ["Jukka Nimell", "Julius Ollikkala", "Niko Kinnunen"]


def test_player_missing_a_round_has_no_place():
    players = PLAYERS[:3] + [("Keskeyttäjä", 1, AVOIN, 40, None)]
    rounds = [parse_results_json(round_json("1", "Kierros 1", "2026-12-19", 0, players)),
              parse_results_json(round_json("2", "2. Kierros", "2026-12-19", 1, players))]
    total = combine_rounds(rounds)
    quitter = next(r for r in total.rows if r.name == "Keskeyttäjä")
    assert quitter.place is None and total.rows[-1] is quitter
    assert total.rows[0].place == 1 and total.rows[0].name == "Jukka Nimell"


class FakeHttp:
    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    async def get_text(self, url):
        self.urls.append(url)
        return self.pages[url.rsplit("=", 1)[1]]


@pytest.mark.asyncio
async def test_total_from_rounds_fetches_rounds():
    http = FakeHttp({"3851330": round_json("3851330", "Kierros 1", "2026-12-19", 0),
                     "3851461": round_json("3851461", "2. Kierros", "2026-12-19", 1)})
    total = await total_from_rounds(http, PARENT, "3842644", delay=0)
    assert total.competition_id == "3842644" and total.rows[0].name == "Jukka Nimell"


@pytest.mark.asyncio
async def test_total_from_rounds_waits_for_unplayed_round():
    unplayed = json.dumps({"Competition": {"ID": "3851461", "Results": []}})
    http = FakeHttp({"3851330": round_json("3851330", "Kierros 1", "2026-12-19", 0), "3851461": unplayed})
    assert await total_from_rounds(http, PARENT, "3842644", delay=0) is None


@pytest.mark.asyncio
async def test_series_is_not_combined():
    """Sarjan osakisat (viikkarit eri viikoilla) eivät ole saman kisan kierroksia."""
    http = FakeHttp({"3851330": round_json("3851330", "vko 1", "2026-05-04", 0),
                     "3851461": round_json("3851461", "vko 2", "2026-05-11", 1)})
    assert await total_from_rounds(http, PARENT, "3842644", delay=0) is None
