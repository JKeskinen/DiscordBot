"""Bagtag-säännöt (bagtag.py), tallennus ja kuva."""
from lakeusbot import bagtag as bt
from lakeusbot.bagtag_image import render_tag
from lakeusbot.models import ResultRow


def tags_of(changes):
    return {c.metrix_id: c.new for c in changes}


def test_juho_example_tie_goes_to_better_rating():
    # P1..P5 omistavat tagit 1..5. P3 voittaa, P4 toinen, P2 kolmas, P1 ja P5 tasan.
    entries = [
        bt.Entry("p1", "P1", 60, tag=1, rating=850),
        bt.Entry("p2", "P2", 57, tag=2, rating=900),
        bt.Entry("p3", "P3", 52, tag=3, rating=880),
        bt.Entry("p4", "P4", 55, tag=4, rating=870),
        bt.Entry("p5", "P5", 60, tag=5, rating=860),
    ]
    assert tags_of(bt.redistribute(entries, 6)) == {"p3": 1, "p4": 2, "p2": 3, "p5": 4, "p1": 5}


def test_tie_without_ratings_keeps_tags_in_place():
    entries = [bt.Entry("a", "A", 55, tag=7), bt.Entry("b", "B", 55, tag=3)]
    assert tags_of(bt.redistribute(entries, 10)) == {"b": 3, "a": 7}


def test_only_pot_tags_move_and_newcomers_add_next_free_numbers():
    entries = [bt.Entry("a", "A", 58, tag=4), bt.Entry("b", "B", 54, tag=9), bt.Entry("new", "Uusi", 50)]
    # kori = 4, 9 ja seuraava vapaa 12
    assert tags_of(bt.redistribute(entries, 12)) == {"new": 4, "b": 9, "a": 12}


def test_first_competition_hands_out_tags_by_result():
    entries = [bt.Entry("a", "A", 61), bt.Entry("b", "B", 55), bt.Entry("c", "C", 58)]
    assert tags_of(bt.redistribute(entries, 1)) == {"b": 1, "c": 2, "a": 3}


def test_incomplete_round_goes_last_and_single_player_changes_nothing():
    entries = [bt.Entry("a", "A", 40, complete=False, tag=1), bt.Entry("b", "B", 66, tag=2)]
    assert tags_of(bt.redistribute(entries, 3)) == {"b": 1, "a": 2}
    assert bt.redistribute([bt.Entry("a", "A", 50, tag=5)], 6) == []


def test_entries_from_rows_members_only_and_full_round():
    rows = [ResultRow(1, "A", "MPO", total="55", metrix_id="a", holes=18),
            ResultRow(2, "B", "MA3", total="48", metrix_id="b", holes=16),
            ResultRow(3, "X", "MA3", total="50", metrix_id="x", holes=18)]
    e = bt.entries_from_rows(rows, 18, {"a", "b"}, {"a": 2}, {"b": 900.0})
    assert [(x.metrix_id, x.result, x.complete, x.tag, x.rating) for x in e] == [
        ("a", 55, True, 2, None), ("b", 48, False, None, 900.0)]


def test_changes_text_lists_only_moved_tags():
    changes = [bt.Change("a", "A", 1, 1), bt.Change("b", "B", 3, 2), bt.Change("c", "C", None, 3)]
    text = bt.changes_text("Viikkarit #3", changes)
    assert "B: #3 → #2" in text and "C: uusi tagi #3" in text and "A:" not in text
    assert bt.changes_text("X", [bt.Change("a", "A", 1, 1)]) == ""


async def test_process_saves_once_per_competition_and_season(db):
    await db.set_setting(bt.MEMBERS_KEY, "a,b,c")
    rows = [ResultRow(1, "A", "", total="52", metrix_id="a", holes=18),
            ResultRow(2, "B", "", total="55", metrix_id="b", holes=18)]
    for_rows = lambda rws: (lambda m, t, r: bt.entries_from_rows(rws, 18, m, t, r))
    text = await bt.process(db, "100", "Viikkarit #1", "2027-06-01", for_rows(rows))
    assert "A: uusi tagi #1" in text and "B: uusi tagi #2" in text
    assert await bt.process(db, "100", "Viikkarit #1", "2027-06-01", for_rows(rows)) == ""   # ei kahdesti
    rows2 = [ResultRow(1, "B", "", total="50", metrix_id="b", holes=18),
             ResultRow(2, "C", "", total="51", metrix_id="c", holes=18),
             ResultRow(3, "A", "", total="60", metrix_id="a", holes=18)]
    await bt.process(db, "101", "Viikkarit #2", "2027-06-08", for_rows(rows2))
    assert [(t, i) for t, i, _, _ in await db.bagtags(2027)] == [(1, "b"), (2, "c"), (3, "a")]
    assert await db.bagtags(2028) == []   # uusi kausi alkaa tyhjästä


def test_render_tag_size_and_opaque_face():
    img = render_tag(12, 2027, "", size=200)
    assert img.size == (200, 200) and img.mode == "RGBA"
    assert img.getpixel((100, 100))[3] == 255   # pinta ei saa olla läpikuultava (reuna näkyisi läpi)


def test_animation_loops_and_front_is_visible():
    from lakeusbot.bagtag_image import animation_frames
    frames = animation_frames(5, 2027, "", size=160, fps=4, seconds=1.0)
    assert len(frames) == 5                   # alku + 4 ruutua, viimeinen edestä
    r, g, b = frames[0].getpixel((80, 80))     # ensimmäinen ruutu: tumma etupinta, ei kultainen reuna
    assert max(r, g, b) < 120


async def test_round_totals_sum_rounds(db, now):
    from lakeusbot.models import CompetitionResults, Kind
    for rid, a, b_holes in (("r1", "50", 18), ("r2", "52", 12)):
        res = CompetitionResults(rid, "SM", holes=18, par=61, rows=[
            ResultRow(1, "A", "", total=a, to_par="-9", metrix_id="a", holes=18),
            ResultRow(2, "B", "", total="55", to_par="-6", metrix_id="b", holes=b_holes)])
        await db.archive_results(res, Kind.MUU, "2027-08-01", False, now)
    totals = sorted(await db.round_totals(["r1", "r2"]))
    assert totals == [("a", "A", 102, True), ("b", "B", 110, False)]


def test_season_groups_merge_rounds_and_skip_doubles():
    comps = [
        ("1", "Viikkokisat 2026 → Viikkarit #1", "2026-06-16", "VIIKKOKISA"),
        ("2", "Viikkokisat 2026 → Parikisa", "2026-06-23", "PARIKISA"),
        ("10", "Ahonkylä Open 2026", "2026-07-04", "PDGA"),
        ("11", "Ahonkylä Open 2026 → Kierros 1", "2026-07-04", "PDGA"),
        ("12", "Ahonkylä Open 2026 → Kierros 2", "2026-07-05", "PDGA"),
        ("3", "Viikkokisat 2026 → Viikkarit #3", "2026-06-30", "VIIKKOKISA"),
    ]
    groups = bt.season_groups(comps)
    assert [(ids, day) for ids, _, day in groups] == [
        (["1"], "2026-06-16"), (["3"], "2026-06-30"), (["11", "12"], "2026-07-05")]


async def test_historical_ratings_and_multi_round_marking(db):
    from datetime import date
    await db.save_ratings("a", [(date(2026, 5, 1), 850.0), (date(2026, 9, 1), 900.0)])
    assert await db.ratings_on(["a", "b"], "2026-06-01") == {"a": 850.0}
    await db.set_setting(bt.MEMBERS_KEY, "a,b")
    entries = lambda m, t, r: [bt.Entry("a", "A", 100, rating=r.get("a")), bt.Entry("b", "B", 100, rating=r.get("b"))]
    await bt.process(db, "11,12", "Open", "2026-06-01", entries, historical=True)
    assert await db.bagtag_processed("12")
    assert [(t, i) for t, i, _, _ in await db.bagtags(2026)] == [(1, "a"), (2, "b")]
    await db.reset_bagtags(2026)
    assert await db.bagtags(2026) == [] and not await db.bagtag_processed("11")


async def test_jaa_bagtagit_script_runs(tmp_path, monkeypatch, capsys, now):
    """Kertajakoskripti päästä päähän ilman verkkoa (ei Metrix-kirjautumista)."""
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace
    from lakeusbot.db import Database
    from lakeusbot.models import CompetitionResults, Kind
    from tests.conftest import TZ

    path = tmp_path / "botti.sqlite3"
    db = Database(path, TZ)
    await db.open()
    await db.set_setting(bt.MEMBERS_KEY, "a,b")
    for cid, day, a, b in (("1", "2026-06-16", "52", "55"), ("2", "2026-06-23", "58", "54")):
        res = CompetitionResults(cid, f"Viikkokisat 2026 → Viikkarit #{cid}", holes=18, par=61, rows=[
            ResultRow(1, "A", "", total=a, metrix_id="a", holes=18), ResultRow(2, "B", "", total=b, metrix_id="b", holes=18)])
        await db.archive_results(res, Kind.VIIKKOKISA, day, False, now)
    await db.close()

    spec = importlib.util.spec_from_file_location("jaa", Path(__file__).parent.parent / "scripts" / "jaa_bagtagit.py")
    jaa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(jaa)
    cfg = SimpleNamespace(db_path=path, timezone=TZ, metrix_email="", metrix_password="", metrix_cookie="")
    monkeypatch.setattr(jaa.Config, "load", staticmethod(lambda **kw: cfg))
    await jaa.run(2026, False)
    out = capsys.readouterr().out
    assert "#1   B" in out and "#2   A" in out


async def test_bagtag_command_only_for_linked_and_private(db, now, tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from lakeusbot.cogs.bagtag import NOT_LINKED, Bagtag

    sent = []

    class Resp:
        async def send_message(self, content=None, *, embed=None, view=None, ephemeral=False):
            sent.append((content, embed, ephemeral))

        async def defer(self, ephemeral=False, **kw):
            pass

        async def send(self, content=None, *, file=None, view=None, ephemeral=False):
            sent.append(("file", file, ephemeral))

    resp = Resp()
    inter = SimpleNamespace(user=SimpleNamespace(id=1), response=resp, followup=resp)
    bot = SimpleNamespace(db=db, now=lambda: now, config=SimpleNamespace(club_logo="", db_path=tmp_path / "b.sqlite3"))
    from lakeusbot import bagtag_image

    def fake_gif(number, season, logo, cache):
        p = Path(cache) / f"bagtag-{season}-{number}.gif"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"GIF89a")
        return p
    monkeypatch.setattr(bagtag_image, "animation_gif", fake_gif)
    cog = Bagtag(bot)
    await cog.bagtag.callback(cog, inter)
    assert sent[-1] == (NOT_LINKED, None, True)          # ei linkitystä: ei listaa
    await db.set_player(1, metrix="a")
    from discord import app_commands
    await cog.bagtag.callback(cog, inter, nayta=app_commands.Choice(name="Lista", value="lista"))
    content, embed, ephemeral = sent[-1]
    assert embed is not None and not ephemeral            # lista näkyy kanavalla kaikille
    await cog.bagtag.callback(cog, inter)                 # ei tagia vielä: teksti, ei listaa
    assert sent[-1][1] is None and "ei ole vielä bagtagia" in sent[-1][0]
    await db.set_setting(bt.MEMBERS_KEY, "a,b")
    await bt.process(db, "1", "Viikkarit #1", f"{now.year}-06-01",
                     lambda m, t, r: [bt.Entry("a", "A", 50), bt.Entry("b", "B", 55)])
    await cog.bagtag.callback(cog, inter)                 # oma tagi pelkkänä kuvana
    kind, file, ephemeral = sent[-1]
    assert kind == "file" and file.filename == "bagtag-1.gif" and not ephemeral
