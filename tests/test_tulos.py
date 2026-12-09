"""Tulosten muoto: ± parista ensin, heitot suluissa (Juho 8.12.2026)."""
from lakeusbot import tulos


def test_par_and_score():
    assert [tulos.par_text(v) for v in (-10, 0, 3)] == ["−10", "E", "+3"]
    assert tulos.score(51, -10) == "−10 (51)"
    assert tulos.score_text("58", "-3") == "−3 (58)"
    assert tulos.score_text("62", "0") == "E (62)"
    assert tulos.score_text("", "+2") == "+2" and tulos.score_text("60", "") == "60"


def test_par_value_and_label():
    assert [tulos.par_value(t) for t in ("E", "0", "-3", "−3", "+2", "DNF")] == [0, 0, -3, -3, 2, 999]
    assert tulos.par_label("-3") == "−3" and tulos.par_label("DNF") == "DNF"


def test_signed():
    assert [tulos.signed(v) for v in (4, -2, 0.01, 12.5)] == ["+4", "−2", "±0", "+12.5"]


def test_rank_and_place_texts():
    from lakeusbot.tulos import place_texts, rank_texts
    assert place_texts([1, 2, 2, 4]) == ["1", "T2", "T2", "4"]
    assert rank_texts([-11, -11, -9, -8]) == ["T1", "T1", "3", "4"]
