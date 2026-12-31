"""KINKKUKISA 2026 (Metrix 3842644): kaksi kierrosta samana päivänä, pääkisalla ei yhteistulosta.

Kaikki tuloksia käyttävät polut ajetaan Metrixin oikealla datalla ja verrataan Metrixin lopputuloksiin.
"""
import importlib.util
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest


from . import kinkku_data as F  # noqa: E402
from lakeusbot import bagtag, formatting as fmt, jobs as jobs_module  # noqa: E402
from lakeusbot.cogs import competition_day as cd  # noqa: E402
from lakeusbot.db import Database  # noqa: E402
from lakeusbot.models import Competition, Kind  # noqa: E402
from lakeusbot.services import metrix_results as mr  # noqa: E402
from lakeusbot.services.competition_day import evening_caption  # noqa: E402
from lakeusbot.services.metrix_activity import build_week, parse_activity, played_between, week_start, winners  # noqa: E402
from lakeusbot.stories import Brand, club_week_caption  # noqa: E402
from .test_announcements import make_jobs  # noqa: E402

TZ = ZoneInfo("Europe/Helsinki")
DAY = datetime(2026, 12, 19, tzinfo=TZ).date()
EVENING = datetime(2026, 12, 19, 21, 30, tzinfo=TZ)
NIGHT = datetime(2026, 12, 20, 3, 30, tzinfo=TZ)
OUT = []


def log(*a):
    OUT.append(" ".join(str(x) for x in a))
    print(*a)


async def no_sleep(_s):
    return None


@pytest.fixture(autouse=True)
def _nosleep(monkeypatch):
    monkeypatch.setattr(mr.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(jobs_module.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(cd.asyncio, "sleep", no_sleep)


@pytest.fixture
async def db():
    d = Database(":memory:", TZ)
    await d.open()
    yield d
    await d.close()


def comp(cid, name, hh, mm):
    return Competition(id=cid, name=name, url=f"https://discgolfmetrix.com/{cid}", kind=Kind.VIIKKOKISA,
                       start_at=datetime(2026, 12, 19, hh, mm, tzinfo=TZ), region="Etelä-Pohjanmaa",
                       city="Seinäjoki", course="Kinkkurata")


PARENT_ROW = lambda: comp(F.PARENT, "KINKKUKISA 2026", 9, 52)  # noqa: E731
R1_ROW = lambda: comp(F.R1, "KINKKUKISA 2026 → Kierros 1", 9, 52)  # noqa: E731
R2_ROW = lambda: comp(F.R2, "KINKKUKISA 2026 → 2. Kierros", 12, 40)  # noqa: E731

SCENARIOS = {
    "parent+rounds": [PARENT_ROW, R1_ROW, R2_ROW],
    "rounds+parent(order)": [R1_ROW, R2_ROW, PARENT_ROW],
    "parent only": [PARENT_ROW],
    "rounds only": [R1_ROW, R2_ROW],
    "none": [],
}


async def seed(db, now, rows, members=True):
    if rows:
        await db.upsert_competitions([r() for r in rows], now - timedelta(days=3))
    if members:
        for mid, name in F.MEMBERS.items():
            await db.add_club_member(mid, name, now)
        await db.set_setting(bagtag.MEMBERS_KEY, ",".join(F.MEMBERS))


def expected_rows():
    return {name: (place, total, par) for cls in F.EXPECTED.values() for name, place, total, par in cls}


# 1 ---------------------------------------------------------------------------
async def test_1_fetch_results():
    http = F.FakeHttp()
    res = await mr.fetch_results(http, F.PARENT)
    res2, rounds = await mr.fetch_results_with_rounds(F.FakeHttp(), F.PARENT)
    exp = expected_rows()
    got = {r.name: (r.place, int(r.total), r.to_par.replace("−", "-")) for r in res.rows}
    log("[1] name", res.name, "rounds", res.rounds, "par", res.par, "holes", res.holes, "subs", rounds)
    bad = {k: (got.get(k), v) for k, v in exp.items() if got.get(k) != v}
    log("[1] mismatches", bad)
    assert not bad and len(res.rows) == 23 and res.rounds == 2 and rounds == [F.R1, F.R2]
    assert res.name == "KINKKUKISA 2026" and res.competition_id == F.PARENT and res.par == 108
    assert [r.name for r in res2.rows] == [r.name for r in res.rows]
    # rivijärjestys luokittain sijan mukaan
    for cls, rows in F.EXPECTED.items():
        assert [r.name for r in res.rows if r.class_name == cls] == [n for n, *_ in rows]


# 2 ---------------------------------------------------------------------------
def make_cog(db, now, captured, http=None):
    jobs = jobs_module.Jobs.__new__(jobs_module.Jobs)
    bot = SimpleNamespace(db=db, now=lambda: now, http_client=http or F.FakeHttp(),
                          metrix=SimpleNamespace(configured=False),
                          config=SimpleNamespace(timezone=TZ, club_name="Lakeus Disc Golf", comp_morning_hour=None,
                                                 comp_evening_hour=None, metrix_club_id="", comp_instagram=False,
                                                 home_course="Ahonkylä Disc Golf"))
    bot.sent = []

    async def send_to(key, *, content=None, embeds=None, files=None):
        bot.sent.append((key, content))
        return True

    bot.send_to = send_to
    jobs.bot, jobs.db = bot, db
    social = SimpleNamespace(brand=Brand("Lakeus Disc Golf"))
    bot.get_cog = lambda n: {"Jobs": jobs, "Social": social}.get(n)
    cog = cd.CompetitionDay.__new__(cd.CompetitionDay)
    cog.bot, cog.db = bot, db
    return cog, jobs, bot


@pytest.mark.usefixtures("all_as_home")
@pytest.mark.parametrize("scenario", list(SCENARIOS))
async def test_2_evening(db, monkeypatch, scenario):
    captured = []

    async def fake_run(fn, brand, blocks, day, animate, name):
        captured.append(blocks)
        return SimpleNamespace(caption=evening_caption(blocks), data=b"", filename="x.mp4")

    monkeypatch.setattr(cd.render, "run", fake_run)
    await seed(db, EVENING, SCENARIOS[scenario])
    cog, jobs, bot = make_cog(db, EVENING, captured)
    acts = parse_activity(F.FEED, TZ)
    stories, missing, finals = await cog.build_evening(DAY, acts)
    text = "\n".join(s.caption for s in stories)
    log(f"[2:{scenario}] caption:\n" + text)
    log(f"[2:{scenario}] finals:", [(r.id, res.rounds, len(res.rows)) for r, res in finals], "missing", missing)
    await cog.record_points(finals)
    cr = await db.club_results_between(None, None)
    log(f"[2:{scenario}] club_results:", sorted((c.competition_id, c.name, c.place, c.to_par) for c in cr))
    assert "5. Harri Paavola (Avoin) −7" in text
    assert "8. Touko Sinisalmi (Avoin) E" in text
    assert "4. Jukka Harjula (Amatöörit Metrixrating =<900) +8" in text
    assert text.count("Harri Paavola") == 1 and not missing
    assert "🏆" not in text and "Onnittelut" not in text


# 3 ---------------------------------------------------------------------------
async def test_3_week():
    acts = parse_activity(F.FEED, TZ)
    now = datetime(2026, 12, 20, 20, 0, tzinfo=TZ)
    week = played_between(acts, week_start(now), now)
    http = F.FakeHttp()
    results = {cid: await mr.fetch_results(http, cid) for cid in {a.competition_id for a in week}}
    blocks = build_week(week, results)
    cap = club_week_caption(Brand("Lakeus Disc Golf"), blocks, winners(blocks))
    log("[3] caption:\n" + cap)
    assert len(blocks) == 1
    assert "KINKKUKISA 2026 la 19.12.\nAvoin\n5. Harri Paavola −7\n8. Touko Sinisalmi E\n\n" \
           "Amatöörit Metrixrating =<900\n4. Jukka Harjula +8\n" in cap
    assert "Onnittelut" not in cap
    # Jos toinen kierros ei aukea: syötteestä summa ilman sijaa
    results[F.R2] = None
    cap2 = club_week_caption(Brand("L"), build_week(week, results), [])
    log("[3] R2 missing:\n" + cap2)
    assert "Harri Paavola −7" in cap2 and "Touko Sinisalmi E" in cap2 and "Jukka Harjula +8" in cap2


async def test_3b_week_caption_exact_with_pyhaniemi():
    """Viikkokooste 19.12.2026 täsmälleen Juhon pyytämässä muodossa (luokka otsikkorivinä)."""
    from lakeusbot.models import CompetitionResults, ResultRow
    pyha = F.feed_row("31337", "Markku Nikitin", "Pyhäniemen viikkokisat", "3830001", "pelasi kierroksen: +7",
                      "13.12.2026 12:00")
    acts = parse_activity(f"<table>{pyha}</table>" + F.FEED, TZ)
    now = datetime(2026, 12, 19, 23, 0, tzinfo=TZ)
    week = played_between(acts, now - timedelta(days=7), now)
    http = F.FakeHttp()
    results = {cid: await mr.fetch_results(http, cid) for cid in {a.competition_id for a in week} if cid in F.API}
    results["3830001"] = CompetitionResults("3830001", "Pyhäniemen viikkokisat", [
        ResultRow(1, "Voittaja", "Noviisit (alle 850)", "50", "+2", "1"),
        ResultRow(2, "Markku Nikitin", "Noviisit (alle 850)", "55", "+7", "31337")])
    blocks = build_week(week, results)
    cap = club_week_caption(Brand("Lakeus Disc Golf"), blocks, winners(blocks))
    log("[3b] caption:\n" + cap)
    assert cap == (
        "Tämän viikon tuloksia seuran jäseniltä.\n\n"
        "Pyhäniemen viikkokisat su 13.12.\n"
        "Noviisit (alle 850)\n"
        "2. Markku Nikitin +7\n\n"
        "KINKKUKISA 2026 la 19.12.\n"
        "Avoin\n"
        "5. Harri Paavola −7\n"
        "8. Touko Sinisalmi E\n\n"
        "Amatöörit Metrixrating =<900\n"
        "4. Jukka Harjula +8\n\n"
        "Hienoa suorittamista!\n\n"
        "#frisbeegolf #discgolf #lakeusdiscgolf")


# 4 ---------------------------------------------------------------------------
class Sent(list):
    pass


def jobs_for(db, monkeypatch, now):
    jobs, bot = make_jobs(db, now, monkeypatch)
    bot.http_client = F.FakeHttp()
    bot.metrix = SimpleNamespace(configured=False, fetch_rating_history=lambda mid: no_list())
    bot.embeds = []

    async def send_to(key, *, content=None, embeds=None, files=None):
        bot.sent.append((key, content))
        bot.embeds.append((key, [(e.title, e.description) for e in embeds or []]))
        return True

    bot.send_to = send_to
    return jobs, bot


async def no_list():
    return []


@pytest.mark.usefixtures("all_as_home")
@pytest.mark.parametrize("scenario", ["parent+rounds", "rounds+parent(order)", "parent only", "rounds only"])
@pytest.mark.parametrize("pretags", [False, True])
async def test_4_update_results(db, monkeypatch, scenario, pretags):
    await seed(db, EVENING, SCENARIOS[scenario])
    if pretags:   # vanhat tagit: Harjula #1, Sinisalmi #2, Paavola #3
        await db.save_bagtag_changes(2026, "1", "vanha", "2026-12-01", [
            bagtag.Change("48096", "Jukka Harjula", None, 1), bagtag.Change("130711", "Touko Sinisalmi", None, 2),
            bagtag.Change("50341", "Harri Paavola", None, 3)])
    jobs, bot = jobs_for(db, monkeypatch, EVENING)
    found = await jobs.update_results()
    found2 = await jobs.update_results()
    bot.clock = EVENING + timedelta(days=1)
    found3 = await jobs.update_results()
    cr = sorted((c.competition_id, c.name, c.place, c.to_par) for c in await db.club_results_between(None, None))
    pods = await db.club_ranking(limit=50)
    tags = await db.bagtags(2026)
    changes = [r for r in bot.sent if r[1] and "Bagtag" in r[1]]
    archived = {cid: await db.is_archived(cid) for cid in (F.PARENT, F.R1, F.R2)}
    log(f"[4:{scenario}:{pretags}] found", found, found2, found3, "http", bot.http_client.calls)
    log(f"[4:{scenario}:{pretags}] sent", bot.sent)
    for k, es in bot.embeds:
        for t, d in es:
            log(f"[4:{scenario}:{pretags}] embed {k}: {t}\n{d}")
    log(f"[4:{scenario}:{pretags}] club_results", cr)
    log(f"[4:{scenario}:{pretags}] podiums", pods)
    log(f"[4:{scenario}:{pretags}] tags", tags)
    log(f"[4:{scenario}:{pretags}] archived", archived)
    assert all(c[0] not in (F.R1, F.R2) for c in cr), "kierrosrivi antoi seurapisteitä"
    assert pods == [], "palkintosija kierroksesta"
    assert not any(k == "results" and c and "Onnittelut" in c for k, c in bot.sent)
    if scenario != "rounds only":
        assert cr == sorted([(F.PARENT, "Harri Paavola", 5, "-7"), (F.PARENT, "Touko Sinisalmi", 8, "E"),
                             (F.PARENT, "Jukka Harjula", 4, "+8")])
        assert archived == {F.PARENT: False, F.R1: True, F.R2: True}
        assert len(changes) <= 1
        assert [(t, n) for t, _, n, _ in tags] == [(1, "Harri Paavola"), (2, "Touko Sinisalmi"), (3, "Jukka Harjula")]
        weekly = [es for k, es in bot.embeds if k == "weekly" and es]
        assert len(weekly) == 1
    else:
        assert archived[F.R1] and archived[F.R2]
        assert not [k for k, _ in bot.sent if k == "weekly"]
        # Ei pääkisaa: tagit eivät vaihdu lainkaan (tai jos vaihtuvat, yhteistuloksesta)
        if tags and not pretags:
            assert [(t, n) for t, _, n, _ in tags] == [(1, "Harri Paavola"), (2, "Touko Sinisalmi"), (3, "Jukka Harjula")]


# 5 ---------------------------------------------------------------------------
@pytest.mark.parametrize("scenario", list(SCENARIOS))
async def test_5_sync_points(db, monkeypatch, scenario):
    await seed(db, NIGHT, SCENARIOS[scenario])
    cog, jobs, bot = make_cog(db, NIGHT, [])
    acts = parse_activity(F.FEED, TZ)
    added = await cog.sync_points(acts, force=True)
    again = await cog.sync_points(acts, force=True)
    cr = sorted((c.competition_id, c.name, c.place, c.to_par) for c in await db.club_results_between(None, None))
    log(f"[5:{scenario}] added", added, again, cr, "podiums", await db.club_ranking(limit=50))
    assert added == 3 and again == 0
    assert sorted((n, p, t) for _, n, p, t in cr) == sorted([("Harri Paavola", 5, "-7"), ("Touko Sinisalmi", 8, "E"),
                                                             ("Jukka Harjula", 4, "+8")])


# 5b: ilta + yö + tulosajo yhdessä: ei tuplakirjauksia ---------------------------
@pytest.mark.parametrize("scenario", list(SCENARIOS))
async def test_5b_evening_then_night_then_results(db, monkeypatch, scenario):
    async def fake_run(fn, brand, blocks, day, animate, name):
        return SimpleNamespace(caption=evening_caption(blocks), data=b"", filename="x.mp4")

    monkeypatch.setattr(cd.render, "run", fake_run)
    await seed(db, EVENING, SCENARIOS[scenario])
    cog, jobs, bot = make_cog(db, EVENING, [])
    acts = parse_activity(F.FEED, TZ)
    _, _, finals = await cog.build_evening(DAY, acts)
    await cog.record_points(finals)
    j2, bot2 = jobs_for(db, monkeypatch, EVENING)
    await j2.update_results()
    cog.bot.now = lambda: NIGHT
    await cog.sync_points(acts, force=True)
    cr = sorted((c.competition_id, c.name, c.place, c.to_par) for c in await db.club_results_between(None, None))
    log(f"[5b:{scenario}] club_results", cr)
    per_player = {}
    for cid, n, p, t in cr:
        per_player.setdefault(n, []).append(cid)
    assert all(len(v) == 1 for v in per_player.values()), f"tuplakirjaus: {per_player}"


# 6 ---------------------------------------------------------------------------
async def test_6_season_groups_and_jaa_bagtagit(db, monkeypatch):
    await seed(db, EVENING, SCENARIOS["parent+rounds"])
    jobs, bot = jobs_for(db, monkeypatch, EVENING)
    await jobs.update_results()
    season = await db.archived_season(2026)
    groups = bagtag.season_groups(season)
    log("[6] archived", season)
    log("[6] groups", groups)
    assert groups == [([F.R1, F.R2], "KINKKUKISA 2026", "2026-12-19")]
    totals = await db.round_totals(groups[0][0])
    mine = sorted((t, i, n, full) for i, n, t, full in totals if i in F.MEMBERS)
    log("[6] member totals", mine)
    assert [(t, n) for t, _, n, _ in mine] == [(101, "Harri Paavola"), (108, "Touko Sinisalmi"), (116, "Jukka Harjula")]
    # jaa_bagtagit --alusta logiikka
    await db.reset_bagtags(2026)
    for ids, name, played_on in groups:
        tot = await db.round_totals(ids)
        text = await bagtag.process(db, ",".join(ids), name, played_on,
                                    lambda m, t, r, tot=tot: bagtag.entries_from_totals(tot, m, t, r), historical=True)
        log("[6] jaa_bagtagit:", text)
    tags = [(t, n) for t, _, n, _ in await db.bagtags(2026)]
    assert tags == [(1, "Harri Paavola"), (2, "Touko Sinisalmi"), (3, "Jukka Harjula")]
    # Kausikooste: standings kierroksista
    from lakeusbot import season_summary as ss
    rows = [ss.Row(*r) if False else None for r in []]
    raw = []
    async with db.db.execute(
        "SELECT c.competition_id, c.name, c.played_on, c.kind, c.holes, r.metrix_id, r.name, r.class_name, "
        "r.total, r.to_par, r.holes FROM archived_results r JOIN archived_competitions c USING (competition_id)") as cur:
        raw = await cur.fetchall()
    rows = [ss.Row(cid, name, day, Kind(kind), ch, mid, n, cls, tot, tp, h) for cid, name, day, kind, ch, mid, n, cls, tot, tp, h in raw]
    monkeypatch.setattr(ss, "category", lambda kind, name: ss.VIIKKARI)
    evs = ss.group_events(rows)
    log("[6] season events", [(e.title, e.rounds) for e in evs])
    assert len(evs) == 1 and sorted(evs[0].rounds) == [F.R1, F.R2]
    st = {p.name: (p.place, p.to_par, p.total) for p in ss.standings(evs[0])}
    exp = expected_rows()
    bad = {n: (st.get(n), (pl, tot)) for n, (pl, tot, _) in exp.items() if not st.get(n) or st[n][0] != pl or st[n][2] != tot}
    log("[6] season standings mismatches", bad)
    assert not bad


# 7 ---------------------------------------------------------------------------
async def test_7_results_embed(db, monkeypatch):
    await seed(db, EVENING, SCENARIOS["parent+rounds"])
    res = await mr.fetch_results(F.FakeHttp(), F.PARENT)
    row = await db.get_competition(F.PARENT)
    e = fmt.results_embed(row, res, set(F.MEMBERS))
    log("[7] embed:\n" + e.description)
    assert "Jukka Nimell −12 (96)" in e.description and "Julius Ollikkala −10 (98)" in e.description
    assert "Niko Kinnunen −9 (99)" in e.description
    assert "Harri Salonen +3 (111)" in e.description and "Jari Hangas +6 (114)" in e.description
    assert "Jan-Erik Niemi +7 (115)" in e.description and "Petja Koivisto" not in e.description
    # Tietokannasta (/tulokset kisa:3842644 tallennetun jälkeen)
    await db.save_results(res, EVENING)
    stored = await db.get_results(F.PARENT)
    e2 = fmt.results_embed(row, stored, set(F.MEMBERS))
    log("[7] embed from db:\n" + e2.description)
    assert e2.description == e.description


# 8 ---------------------------------------------------------------------------
async def test_8_korjaa_seurapisteet(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("korjaa", "/home/user/discordbot/scripts/korjaa_seurapisteet.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    path = str(tmp_path / "bot.db")
    d = Database(path, TZ)
    await d.open()
    await seed(d, EVENING, SCENARIOS["parent+rounds"])
    # Vanhat väärät kirjaukset (kierroksen sijat)
    from lakeusbot.scoring import ClubResult
    r1 = await d.get_competition(F.R1)
    parent = await d.get_competition(F.PARENT)
    ts = int(parent.start_at.timestamp())
    await d.add_club_result(ClubResult("50341", "Harri Paavola", F.PARENT, parent.name, Kind.VIIKKOKISA, "Avoin", 3, "-6", ts))
    await d.add_podium("50341", "Harri Paavola", parent, "Avoin", 3)
    await d.add_club_result(ClubResult("130711", "Touko Sinisalmi", F.R1, r1.name, Kind.VIIKKOKISA, "Avoin", 6, "+1", ts))
    await d.close()

    class Cfg:
        db_path = path
        timezone = TZ

    monkeypatch.setattr(mod.Config, "load", staticmethod(lambda **kw: Cfg))

    class Sess:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(mod, "new_session", lambda: Sess())
    monkeypatch.setattr(mod, "HttpClient", lambda session, concurrency=1: F.FakeHttp())
    await mod.run(F.PARENT, dry=False)
    out = capsys.readouterr().out
    log("[8] script out:\n" + out)
    d = Database(path, TZ)
    await d.open()
    cr = sorted((c.competition_id, c.name, c.place, c.to_par) for c in await d.club_results_between(None, None))
    pods = await d.club_ranking(limit=50)
    log("[8] club_results", cr, "podiums", pods)
    await d.close()
    assert cr == sorted([(F.PARENT, "Harri Paavola", 5, "-7"), (F.PARENT, "Touko Sinisalmi", 8, "E"),
                         (F.PARENT, "Jukka Harjula", 4, "+8")])
    assert pods == []


async def test_rounds_only_full_flow_points_once_and_tags_once(db, monkeypatch):
    async def fake_run(fn, brand, blocks, day, animate, name):
        return SimpleNamespace(caption=evening_caption(blocks), data=b"", filename="x.mp4")
    monkeypatch.setattr(cd.render, "run", fake_run)
    await seed(db, EVENING, SCENARIOS["rounds only"])
    cog, jobs, bot = make_cog(db, EVENING, [])
    acts = parse_activity(F.FEED, TZ)
    _, _, finals = await cog.build_evening(DAY, acts)
    await cog.record_points(finals)
    j2, bot2 = jobs_for(db, monkeypatch, EVENING)
    await j2.update_results()
    cog.bot.now = lambda: NIGHT
    monkeypatch.setattr(cog.bot, "get_cog", lambda name: j2 if name == "Jobs" else None)
    await cog.sync_points(acts, force=True)
    await cog.sync_points(acts, force=True)
    cr = sorted((c.competition_id, c.name, c.place, c.to_par) for c in await db.club_results_between(None, None))
    print("CR", cr)
    assert [(n, p, t) for _, n, p, t in cr] == [("Harri Paavola", 5, "-7"), ("Jukka Harjula", 4, "+8"), ("Touko Sinisalmi", 8, "E")]
    tags = [(t, n) for t, _, n, _ in await db.bagtags(2026)]
    print("TAGS", tags, "SENT", [c for k, c in bot2.sent])
    assert tags == [(1, "Harri Paavola"), (2, "Touko Sinisalmi"), (3, "Jukka Harjula")]


async def test_partial_round2_is_not_final(db, monkeypatch):
    monkeypatch.setattr(mr, "_today", lambda: DAY)
    d = json.loads(F.ROUND2)
    for i, r in enumerate(d["Competition"]["Results"]):
        if i % 2:
            for h in r["PlayerResults"][8:]:
                h["Result"] = ""
    monkeypatch.setitem(F.API, F.R2, json.dumps(d))
    await seed(db, EVENING, SCENARIOS["parent+rounds"])
    jobs, bot = jobs_for(db, monkeypatch, EVENING)
    await jobs.update_results()
    cr = await db.club_results_between(None, None)
    pending = [r.id for r in await db.needs_results(EVENING + timedelta(days=1), bot.config.watched_regions)]
    print("CR", cr, "PENDING", pending, "SENT", bot.sent, "TAGS", await db.bagtags(2026))
    assert cr == [] and await db.bagtags(2026) == [] and F.PARENT in pending


async def test_3c_week_story_rows_by_class():
    """Tarinan kuva samassa muodossa kuin teksti: luokka omana rivinään, pelaajarivit ilman luokkaa."""
    from lakeusbot.stories import _week_lines, club_week_story
    acts = parse_activity(F.FEED, TZ)
    now = datetime(2026, 12, 19, 23, 0, tzinfo=TZ)
    week = played_between(acts, now - timedelta(days=7), now)
    http = F.FakeHttp()
    results = {cid: await mr.fetch_results(http, cid) for cid in {a.competition_id for a in week}}
    blocks = build_week(week, results)
    assert _week_lines(blocks, winners(blocks)) == [
        ("comp", "KINKKUKISA 2026", "la 19.12."),
        ("class", "Avoin", ""), ("player", "5. Harri Paavola", "−7"), ("player", "8. Touko Sinisalmi", "E"),
        ("gap", "", ""),
        ("class", "Amatöörit Metrixrating =<900", ""), ("player", "4. Jukka Harjula", "+8"),
        ("gap", "", ""), ("cheer", "Hienoa suorittamista!", ""),
    ]
    story = club_week_story(Brand("Lakeus Disc Golf"), blocks, winners(blocks), now.date(), animate=False)
    assert story.data[:8] == b"\x89PNG\r\n\x1a\n"
