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


def test_summary_counts_champions_and_players():
    rec = RecordRound("46755", 51, -10, "Aa", "Ahonkylän viikkarit #1", "2026-06-11", "w1", "a")
    s = ss.summarize(2026, "Ahonkylä", data(), [rec])
    assert s.counts == {"viikkari": 5, "parikisa": 1, "pdga": 0, "sm": 1}
    assert s.participations == 5 * 3 + 2 + 2 and s.players == 5      # Zz ei mukana
    assert s.champions == [("Avoin", "Bb", -3)]                         # kierrosten summa, A ei pelannut kaikkia
    assert s.best_average[0] == ("Aa", 1.0, 5)
    assert s.most_active[0] == ("Bb", 6)
    assert s.most_wins[0] == ("Aa", 5)
    text = ss.caption(s)
    assert "5 viikkaria, 1 parikisa ja seuranmestaruus." in text
    assert "Rataennätys: −10 (51), Aa" in text and "Avoin: Bb −3" in text
    assert "Pörriäisten" not in text


def test_tied_places_share_rank():
    rows = [row("w1", "Ahonkylän viikkarit #1", "2026-06-01", m, m.upper(), "Avoin", t)
            for m, t in (("a", -2), ("b", -2), ("c", 0))]
    ev = ss.group_events(rows)[0]
    assert sorted(p for *_, p, _ in ss.standings(ev)) == [1, 1, 3]


def test_stories_render():
    from lakeusbot.stories import Brand, season_summary_stories
    s = ss.summarize(2026, "Ahonkylä", data(), [])
    stories = season_summary_stories(Brand.from_config("Lakeus Disc Golf", "#ffcd00", ""), s, animate=False)
    assert [st.filename for st in stories] == ["kausi-2026.png", "kausi-2026-pelaajat.png"]
    assert all(st.data[:4] == b"\x89PNG" for st in stories)
