from lakeusbot import season_summary as ss
from lakeusbot.models import Kind
from lakeusbot.records import RecordRound


def row(cid, comp, day, mid, name, cls, to_par, kind=Kind.VIIKKOKISA, holes=18, par=61):
    return ss.Row(cid, comp, day, kind, 18, mid, name, cls, par + to_par, to_par, holes)


def data():
    rows = []
    for i in range(1, 6):   # viisi viikkaria: A voittaa aina, B toinen, C kolmas
        comp = f"Viikkokisat → Ahonkylän viikkarit #{i} ISÄNTÄNÄ: LAKKA"
        day = f"2026-06-{i + 10:02d}"
        rows += [row(f"w{i}", comp, day, "a", "Aa", "Avoin", -5), row(f"w{i}", comp, day, "b", "Bb", "Avoin", -2),
                 row(f"w{i}", comp, day, "c", "Cc", "Avoin", 0)]
    # seuranmestaruus kahdella kierroksella: B voittaa summalla, A:lta puuttuu kierros
    for k, (a, b) in enumerate(((-3, -1), (None, -2)), 1):
        comp = f"Lakeus Disc Golf ry SEURANMESTARUUSKISAT → Kierros {k}"
        rows.append(row(f"sm{k}", comp, "2026-09-19", "b", "Bb", "Avoin", b))
        if a is not None:
            rows.append(row(f"sm{k}", comp, "2026-09-19", "a", "Aa", "Avoin", a))
    rows.append(row("p1", "Viikkokisat → Ahonkylän parikisa #1", "2026-07-01", "", "Dd + Ee", "Pari", -4,
                    kind=Kind.PARIKISA))
    rows.append(row("x1", "Pörriäisten juhannuskisa", "2026-06-20", "z", "Zz", "", -9))   # ei mainita
    return rows


def test_summary_numbers():
    rec = RecordRound("46755", 51, -10, "Aa", "Ahonkylän viikkarit #1", "2026-06-11", "w1", "a")
    s = ss.summarize(2026, "Ahonkylä", data(), [rec])
    assert s.counts == {"viikkari": 5, "parikisa": 1, "pdga": 0, "sm": 1}
    assert s.participations == 5 * 3 + 2 + 2 and s.players == 5      # Zz ei mukana
    assert s.per_event == 19 / 7
    assert s.biggest[1] == 3 and s.busiest_month == ("kesäkuu", 5)


def test_summary_top_lists():
    rec = RecordRound("46755", 51, -10, "Aa", "Ahonkylän viikkarit #1", "2026-06-11", "w1", "a")
    s = ss.summarize(2026, "Ahonkylä", data(), [rec])
    assert s.top_rounds[0][:3] == ("Aa", -5, 56)                      # pelaajan paras kierros
    assert [n for n, *_ in s.top_rounds] == ["Aa", "Bb", "Cc"]
    assert s.record_this_season
    assert s.most_events[:2] == [("Aa", 6), ("Bb", 6)]          # myös kesken jäänyt kisa lasketaan
    assert s.most_podiums[0] == ("Bb", 6, 1) and ("Aa", 5, 5) in s.most_podiums
    assert s.best_average[0] == ("Aa", 1.0, 5)


def test_summary_club_section():
    ratings = {"a": ("Aa", 900.0, 910.0), "b": ("Bb", 880.0, 902.0), "c": ("Cc", 850.0, None), "d": ("Dd", 900, 890)}
    s = ss.summarize(2026, "Ahonkylä", data(), [], ratings=ratings, hosts=["Lakka"])
    assert s.champions == [("Avoin", "Bb", -3, 119)]                  # kierrosten summa, A ei pelannut kaikkia
    assert s.risers == [("Bb", 880.0, 902.0), ("Aa", 900.0, 910.0)]   # laskija ja puuttuva loppu pois
    assert s.best_vs_average[:3] == ("Aa", -5, 56)                     # ka (5×−5 −3) / 6
    assert "(oma keskiarvo −4,7)" in ss.caption(s)
    text = ss.caption(s)
    assert "5 viikkaria, 1 parikisa ja seuranmestaruus." in text
    assert "Avoin: Bb −3 (119)" in text and "Kiitos väyläisännät:\nLakka" in text
    assert "Pörriäisten" not in text
    assert "1. Bb +22 (880 → 902)" in text and "Tiukin" not in text and "luokkavoittaj" not in text


def test_caption_per_video_and_plain_counts():
    rec = RecordRound("46755", 51, -10, "Aa", "Ahonkylän viikkarit #1", "2026-06-11", "w1", "a")
    s = ss.summarize(2026, "Ahonkylä", data(), [rec])
    one, two = ss.caption(s, video=1), ss.caption(s, video=2)
    assert "Osallistumisia 19" in one and "Rataennätys" not in one
    assert "Rataennätys:\n−10 (51) Aa" in two and "Seuranmestarit" not in two


def test_tied_places_share_rank():
    rows = [row("w1", "Ahonkylän viikkarit #1", "2026-06-01", m, m.upper(), "Avoin", t)
            for m, t in (("a", -2), ("b", -2), ("c", 0))]
    ev = ss.group_events(rows)[0]
    assert sorted(p.place for p in ss.standings(ev)) == [1, 1, 3]


def test_story_lines_have_all_videos():
    s = ss.summarize(2026, "Ahonkylä", data(), [], ratings={"b": ("Bb", 880.0, 902.0)}, hosts=["Lakka"])
    texts = {v: " ".join(left for _, left, _ in ss.story_lines(s, v)) for v in (1, 2, 3)}
    assert "Eri pelaajia" in texts[1]
    assert "Parhaat kierrokset" in texts[2] and "Paras keskiarvosijoitus" in texts[2]
    assert "Seuranmestarit 2026" in texts[3] and "Kiitos väyläisännät!" in texts[3]
    assert "Ratingin nousijat" in texts[3] and "1. Bb" in texts[3]


def test_stories_render():
    from lakeusbot.stories import Brand, season_summary_stories
    s = ss.summarize(2026, "Ahonkylä", data(), [])
    stories = season_summary_stories(Brand.from_config("Lakeus Disc Golf", "#ffcd00", ""), s, animate=False)
    assert [st.filename for st in stories] == ["kausi-2026.png", "kausi-2026-karki.png", "kausi-2026-seura.png"]
    assert all(st.data[:4] == b"\x89PNG" and st.still == st.data for st in stories)


async def test_build_season_summary_command(db, now, monkeypatch):
    """/julkaisu formaatti:Kausikooste: koko ketju tietokannasta tarinoihin (rivit Row-olioina, isännät nimistä)."""
    from types import SimpleNamespace

    from lakeusbot import render
    from lakeusbot.cogs import social
    from lakeusbot.config import Config
    from lakeusbot.models import CompetitionResults, ResultRow

    monkeypatch.setenv("DB_PATH", ":memory:")
    monkeypatch.setenv("RECORD_LAYOUTS", "46755")
    config = Config.load(env_file="/nonexistent", require_token=False)
    for i in range(1, 3):
        res = CompetitionResults(f"w{i}", f"Viikkokisat → Ahonkylän viikkarit #{i} ISÄNTÄNÄ: POP PANKKI LAKEUS",
                                 rows=[ResultRow(1, "Aa", "Avoin", "56", "-5", "a", 18),
                                       ResultRow(2, "Bb", "Avoin", "59", "-2", "b", 18)],
                                 course_id="46755", holes=18, par=61)
        await db.archive_results(res, Kind.VIIKKOKISA, f"2026-06-1{i}", True, now)
    seen = {}

    async def fake_run(fn, brand, summary):
        seen["summary"] = summary
        return ["tarina"]

    monkeypatch.setattr(render, "run", fake_run)
    monkeypatch.setattr(social.Social, "brand", property(lambda self: None))
    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=config, now=lambda: now)
    cog.db = db
    from datetime import date
    await db.set_setting("club.metrix_members", "a,b,new")
    await db.save_ratings("a", [(date(2025, 9, 1), 900.0), (date(2026, 9, 1), 925.0), (date(2027, 1, 5), 990.0)])
    await db.save_ratings("new", [(date(2026, 6, 1), 700.0), (date(2026, 9, 1), 820.0)])   # uusi: ei nousija
    stories, error = await cog.build_season_summary("2026")
    assert stories == ["tarina"] and error == ""
    s = seen["summary"]
    assert s.counts["viikkari"] == 2 and s.hosts == ["POP Pankki Lakeus"]
    assert [(n, a, b) for n, a, b in s.risers] == [("a", 900.0, 925.0)]   # kauden 2027 arvo ei mukana
