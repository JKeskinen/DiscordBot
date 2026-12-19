"""Tulosarkisto ja rataennätykset (records.py, db.py, weekly_report.py)."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from lakeusbot import records
from lakeusbot.cogs.records import parse_date, record_embed
from lakeusbot.models import Kind
from lakeusbot.records import RecordRound, current_record, history, record_eligible, record_news
from lakeusbot.services.metrix_results import parse_results_json, sub_competition_ids
from lakeusbot.weekly_report import build_report

from .conftest import sample

CONFIG = SimpleNamespace(record_layouts=("46755",), record_competitions=("viikkari", "seuranmestaruus"))


def results(**changes):
    res = parse_results_json(sample("results_record.json"))
    return replace(res, **changes) if changes else res


def rnd(total: int, day: str, cid: str, name: str = "Pelaaja") -> RecordRound:
    return RecordRound("46755", total, total - 61, name, f"Viikkokisat → Viikkari {cid}", day, cid)


# --------------------------------------------------------------------------- #
# Jäsennys
# --------------------------------------------------------------------------- #
def test_parse_course_and_holes():
    res = results()
    assert res.course_id == "46755"
    assert res.holes == 18
    assert res.par == 61
    assert res.metrix_type == "8"
    assert [r.holes for r in res.rows] == [18, 18, 18, 16]


def test_sub_competition_ids():
    text = '{"Competition": {"ID": 1, "Results": [], "SubCompetitions": [{"ID": 11}, {"ID": 12}]}}'
    assert sub_competition_ids(text) == ["11", "12"]
    assert parse_results_json(text) is None


# --------------------------------------------------------------------------- #
# Säännöt
# --------------------------------------------------------------------------- #
def test_record_eligible_rules():
    layouts, names = CONFIG.record_layouts, CONFIG.record_competitions
    assert record_eligible(Kind.VIIKKOKISA, "Viikkokisat → Ahonkylän viikkarit #9", "46755", layouts, names)
    assert record_eligible(Kind.VIIKKOKISA, "Lakeus Disc Golf ry SEURANMESTARUUSKISAT → Kierros 1", "46755", layouts, names)
    assert record_eligible(Kind.PDGA, "Ahonkylä Open 2026 → Kierros 1", "46755", layouts, names)
    # parikisa, höntsäkierros, muu tapahtuma ja väärä layout eivät kelpaa
    assert not record_eligible(Kind.PARIKISA, "Viikkokisat → Ahonkylän Parikisat", "46755", layouts, names)
    assert not record_eligible(Kind.VIIKKOKISA, "Kökkäväen rataetkot", "46755", layouts, names)
    assert not record_eligible(Kind.VIIKKOKISA, "Prodiscus Team-kisailut 2026: Ahonkylä", "46755", layouts, names)
    assert not record_eligible(Kind.VIIKKOKISA, "Ahonkylän viikkarit #1", "37668", layouts, names)


def test_kind_from_metrix_type():
    assert records.kind_from_metrix_type("10", "Ahonkylä Open") is Kind.PDGA
    assert records.kind_from_metrix_type("6", "Parikisat") is Kind.PARIKISA
    assert records.kind_from_metrix_type("8", "Ahonkylän viikkarit") is Kind.VIIKKOKISA


def test_score_text_to_par_first():
    assert records.score(51, -10) == "−10 (51)"
    assert records.score(61, 0) == "E (61)"
    assert records.score(130, 8) == "+8 (130)"


def test_competition_title_keeps_round():
    assert records.competition_title("Ahonkylä Open 2026 → Kierros 1") == "Ahonkylä Open 2026, kierros 1"
    assert records.competition_title("Viikkokisat → Ahonkylän viikkarit #10 ISÄNTÄNÄ: Grillisepät") == "Ahonkylän viikkarit #10"


# --------------------------------------------------------------------------- #
# Ennätyksen laskenta
# --------------------------------------------------------------------------- #
def test_record_news_new_tie_and_none():
    rounds = [rnd(56, "2026-06-16", "1", "A"), rnd(52, "2026-07-04", "2", "B"), rnd(52, "2026-09-01", "3", "C"),
              rnd(51, "2026-09-08", "4", "D"), rnd(55, "2026-09-20", "5", "E")]
    assert [r.name for r in record_news(rounds, "2").new] == ["B"]
    tie = record_news(rounds, "3")
    assert not tie.new and [r.name for r in tie.tied] == ["C"]
    assert "tasoitti rataennätyksen −9 (52)" in tie.line
    assert record_news(rounds, "4").line == "Uusi rataennätys! D −10 (51). Onnittelut!"
    later = record_news(rounds, "5")
    assert not later.new and not later.tied
    assert later.line == "Rataennätys: −10 (51), D, Viikkari 4, 8.9.2026"


def test_current_record_first_holder_keeps_tie_and_history():
    rounds = [rnd(52, "2026-09-01", "3", "C"), rnd(52, "2026-07-04", "2", "B"), rnd(56, "2026-06-16", "1", "A")]
    assert current_record(rounds).name == "B"
    assert [(r.name, tied) for r, tied in history(rounds)] == [("A", False), ("B", False), ("C", True)]


def test_manual_record_counts():
    manual = RecordRound("46755", 50, -11, "Vanha Ennätys", "Seuranmestaruus 2025", "2025-09-10")
    rounds = [manual, rnd(51, "2026-09-08", "4", "D")]
    news = record_news(rounds, "4")
    assert not news.new and not news.tied
    assert news.current is manual


# --------------------------------------------------------------------------- #
# Arkisto (tietokanta)
# --------------------------------------------------------------------------- #
async def test_archive_and_record_rounds(db, now):
    res = results()
    news = await records.archive(db, CONFIG, res, Kind.VIIKKOKISA, res.date, now)
    assert news is not None
    assert [r.name for r in news.new] == ["Testi Pelaaja"]
    assert news.line == "Uusi rataennätys! Testi Pelaaja −10 (51). Onnittelut!"
    rounds = await db.record_rounds("46755")
    # 16 väylää pelannut ei ole mukana
    assert sorted(r.total for r in rounds) == [51, 54, 55]
    assert await db.archived_info(res.competition_id) == ("46755", True)
    assert await db.course_par("46755") == (61, "Testirata → NEW 2026")
    # sama kisa uudelleen: rivit korvataan, ei tuplata
    await records.archive(db, CONFIG, res, Kind.VIIKKOKISA, res.date, now)
    assert len(await db.record_rounds("46755")) == 3
    assert (await records.news_for(db, res.competition_id)).new[0].name == "Testi Pelaaja"


async def test_archive_doubles_not_in_record(db, now):
    res = results(competition_id="9000002", name="Viikkokisat → Testiradan Parikisat")
    assert await records.archive(db, CONFIG, res, Kind.PARIKISA, res.date, now) is None
    assert await db.is_archived("9000002")
    assert await db.record_rounds("46755") == []
    assert await records.news_for(db, "9000002") is None


async def test_manual_record_in_db(db):
    await db.add_manual_record(RecordRound("46755", 50, -11, "Vanha Ennätys", "", "2025-09-10"))
    rounds = await db.record_rounds("46755")
    assert current_record(rounds).text == "−11 (50), Vanha Ennätys, 10.9.2025"
    assert await db.remove_manual_records("46755") == 1


# --------------------------------------------------------------------------- #
# Raportti ja komento
# --------------------------------------------------------------------------- #
def test_report_record_lines():
    res = results()
    new = build_report(res, record="Uusi rataennätys! Testi Pelaaja −10 (51). Onnittelut!")
    lines = new.splitlines()
    assert lines[4] == "Uusi rataennätys! Testi Pelaaja −10 (51). Onnittelut!"   # heti kiitosrivin jälkeen
    old = build_report(res, record="Rataennätys: −10 (51), Testi Pelaaja, Testiradan viikkarit #10, 8.9.2026")
    assert old.splitlines()[-1].startswith("Rataennätys: −10 (51)")
    assert "Rataennätys" not in build_report(res)


def test_record_embed_and_date():
    rounds = [rnd(56, "2026-06-16", "1", "A"), rnd(51, "2026-09-08", "4", "D")]
    e = record_embed(rounds, "Ahonkylä Disc Golf → NEW 2026", 61, "46755")
    assert e.title == "Rataennätys – Ahonkylä Disc Golf → NEW 2026 (par 61)"
    assert e.description.startswith("**−10 (51), D, Viikkari 4, 8.9.2026**")
    assert "Ennätystä ei ole" in record_embed([], "", None, "46755").description
    assert parse_date("8.9.2026").isoformat() == "2026-09-08"
    assert parse_date("huomenna") is None


def test_layout_names_from_settings(monkeypatch):
    from lakeusbot import config as cfg
    monkeypatch.setenv("RECORD_LAYOUTS", "46755=Ahonkylä NEW 2026, 18711")
    assert cfg._layouts("RECORD_LAYOUTS", cfg.DEFAULT_LAYOUTS) == (("46755", "Ahonkylä NEW 2026"), ("18711", ""))
    assert "layout" not in record_embed([], "", None, "46755").title


def test_round_names_both_orders():
    assert records.competition_title("KINKKUKISA 2026 → 2. Kierros") == "KINKKUKISA 2026, kierros 2"
    assert records.competition_title("KINKKUKISA 2026 &rarr; Kierros 1") == "KINKKUKISA 2026, kierros 1"
    assert records.is_round("KINKKUKISA 2026 → 2. Kierros") and records.is_round("Ahonkylä Open 2026 → Kierros 1")
    assert not records.is_round("Viikkokisat → Ahonkylän viikkarit #10") and not records.is_round("KINKKUKISA 2026")
