"""Harjoituskierroksista ei julkaista mitään eikä kirjata pisteitä.

Data on Metrixistä 25.–31.12.2026: harjoituskierrokset 3855559 (29.12.) ja 3856706 (31.12.) sekä
viikkari 3853362 (26.12.). Tyyppi 1 = Training, 8 = Weekly, 2 = ei valittua tyyppiä.
"""
import json
from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from lakeusbot import jobs as jobs_module
from lakeusbot import news_rules
from lakeusbot.cogs import competition_day as cd
from lakeusbot.cogs import social as social_module
from lakeusbot.models import Competition, Kind
from lakeusbot.news_rules import NewsRules
from lakeusbot.services import practice
from lakeusbot.services.competition_day import evening_caption, morning_caption
from lakeusbot.services.http import FetchError
from lakeusbot.services.metrix_activity import parse_activity
from lakeusbot.services.metrix_results import fetch_results

from .kinkku_data import feed_row
from .test_kinkkukisa import Brand, F, db, jobs_for, make_cog, no_sleep   # noqa: F401 - db on fixture

TZ = ZoneInfo("Europe/Helsinki")
HARRI = "50341"
DAY = date(2026, 12, 29)
NIGHT = datetime(2026, 12, 29, 21, 0, tzinfo=TZ)


def api(cid, name, kind, day, rows=(("50341", "Harri Paavola", 52, -5, 1), ("27663", "Petri Hietaharju", 55, -2, 2))):
    return json.dumps({"Competition": {
        "ID": cid, "Name": name, "Type": kind, "Date": day, "Time": "11:35:00", "CourseName": "Parra", "CourseID": "1",
        "Tracks": [{"Number": "1", "Par": "3"}], "SubCompetitions": [], "WeeklyHC": [],
        "Results": [{"UserID": u, "Name": n, "ClassName": "", "Sum": s, "Diff": d, "Place": p, "DNF": None,
                     "PlayerResults": [{"Result": "1"}]} for u, n, s, d, p in rows]}})


class Http:
    def __init__(self, **pages):
        self.pages, self.calls = {k.lstrip("_"): v for k, v in pages.items()}, []

    async def get_text(self, url):
        cid = url.rsplit("id=", 1)[-1]
        self.calls.append(cid)
        if self.pages.get(cid) is None:
            raise FetchError("ei vastausta")
        return self.pages[cid]


def http():
    return Http(_3855559=api(3855559, "Harjoituskierros", "1", "2026-12-29"),
                _3855560=api(3855560, "Parran ilta", "1", "2026-12-29"),
                _3853362=api(3853362, "FGK viikkarit 2026 &rarr; vko 52", "8", "2026-12-29"))


def feed(text="pelasi kierroksen: -5", *names):
    names = names or (("Harjoituskierros", 3855559), ("Parran ilta", 3855560), ("FGK viikkarit 2026 &rarr; vko 52", 3853362))
    return "<table>" + "".join(feed_row(HARRI, "Harri Paavola", n, c, text, "29.12.2026 11:35") for n, c in names) + "</table>"


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(practice.asyncio, "sleep", no_sleep)

    async def run(fn, brand, items, *a):
        text = "\n".join(p.name for p in items) if fn is social_module.club_week_story else (
            evening_caption(items) if fn is cd.competition_evening_story else morning_caption(items))
        return SimpleNamespace(caption=text, data=b"", filename="x.mp4")

    monkeypatch.setattr(cd.render, "run", run)


def cog_for(db, web, now=NIGHT):
    cog, jobs, bot = make_cog(db, now, [], web)
    return cog, bot


RULES = NewsRules(tuple(news_rules.DEFAULT))


@pytest.mark.parametrize("kind, name, expected", [
    ("1", "Parran ilta", True), ("2", "Harjoituskierros", True), ("", "Harjoituskierros → Kierros 1", True), ("1", "Viikkarit", True),
    ("8", "Ähtärin sunnuntaiheittelyt → Harrasteradan sunnuntaiheittelyt", True), ("2", "Tapaninpäivän heittelyt", True),
    ("2", "Hupineppailut", True), ("2", "Treenikiessit", True), ("8", "Tiistain treenailut", True),
    ("8", "FGK viikkarit 2026 → vko 52", False), ("8", "Heittelyseuran viikkokisat", False), ("2", "KINKKUKISA 2026", False),
    ("10", "Treeni Open", False), ("8", "Lakeus Disc Golf ry SEURANMESTARUUSKISAT", False),
])
def test_blocked(kind, name, expected):
    assert RULES.blocked(name, kind) is expected


async def test_evening_only_real_competition(db):
    await db.add_club_member(HARRI, "Harri Paavola", NIGHT)
    cog, bot = cog_for(db, http())
    stories, missing, finals = await cog.build_evening(DAY, parse_activity(feed(), TZ))
    await cog.record_points(finals)
    text = "\n".join(s.caption for s in stories)
    assert "FGK viikkarit" in text and "Harjoitus" not in text and "Parran" not in text
    assert not missing


async def test_morning_and_upcoming_only_real_competition(db):
    cog, _ = cog_for(db, http())
    acts = parse_activity(feed("pelaa:"), TZ)
    for stories in (await cog.build_morning(DAY, acts), await cog.build_upcoming(DAY, acts)):
        text = "\n".join(s.caption for s in stories)
        assert "FGK viikkarit" in text and "Harjoitus" not in text and "Parran" not in text


async def test_only_practice_publishes_nothing(db):
    cog, bot = cog_for(db, http())
    acts = parse_activity(feed("pelasi kierroksen: -5", ("Harjoituskierros", 3855559), ("Parran ilta", 3855560)), TZ)
    assert await cog.build_morning(DAY, acts) == []
    assert await cog.build_evening(DAY, acts) == ([], [], [])
    assert bot.sent == []


async def test_night_points_skip_practice_and_fetch_type_once(db):
    await db.add_club_member(HARRI, "Harri Paavola", NIGHT)
    web = http()
    cog, bot = cog_for(db, web, datetime(2026, 12, 30, 4, 0, tzinfo=TZ))
    acts = parse_activity(feed(), TZ)
    assert await cog.sync_points(acts, force=True) == 1
    [res] = await db.club_results_between(None, None)
    assert res.competition_id == "3853362"
    texts = [t for _, t in bot.sent]
    assert texts and all("FGK viikkarit" in t or "vko 52" in t for t in texts)
    web.calls.clear()
    assert await cog.sync_points(acts, force=True) == 0
    assert web.calls == []


async def test_club_week_skips_practice(db, monkeypatch):
    web = http()

    async def page(_url):
        return feed()

    social = social_module.Social.__new__(social_module.Social)
    social.bot = SimpleNamespace(config=SimpleNamespace(metrix_club_id="1", timezone=TZ, home_course="Ahonkylä Disc Golf"), http_client=web,
                                 metrix=SimpleNamespace(fetch_page=page), now=lambda: NIGHT)
    social.db = db
    monkeypatch.setattr(social_module.Social, "brand", Brand("Lakeus Disc Golf"))
    story, _ = await social.club_week(NIGHT)
    assert story.caption == "FGK viikkarit 2026"
    web.pages["3853362"] = api(3853362, "Ilta", "1", "2026-12-29")
    await db.set_setting(practice.TYPES_KEY, "{}")
    story, reason = await social.club_week(NIGHT)
    assert story is None and reason.startswith("Syöte toimii")


async def test_unknown_type_keeps_competition(db):
    acts = parse_activity(feed("pelaa:", ("Lakeus Open", 1234567)), TZ)
    assert await practice.practice_ids(Http(), db, acts) == set()
    assert await db.get_setting(practice.TYPES_KEY) is None


async def test_type_before_round_is_not_saved(db):
    acts = parse_activity(feed("pelaa:", ("Parran ilta", 3855560)), TZ)
    assert await practice.practice_ids(http(), db, acts) == {"3855560"}
    assert await db.get_setting(practice.TYPES_KEY) is None


async def test_result_search_skips_competition_changed_to_practice(db, monkeypatch):
    """Kisa on listalla, mutta järjestäjä on vaihtanut tyypiksi harjoituksen."""
    start = datetime(2026, 12, 29, 11, 35, tzinfo=TZ)
    await db.upsert_competitions([Competition("3855560", "Parran ilta", "https://discgolfmetrix.com/3855560", "", Kind.VIIKKOKISA,
                                              start_at=start, region="Etelä-Pohjanmaa")], NIGHT)
    await db.add_club_member(HARRI, "Harri Paavola", NIGHT)
    jobs, bot = jobs_for(db, monkeypatch, NIGHT)
    bot.http_client = http()
    assert await jobs.update_results() == 0
    assert bot.sent == [] and await db.club_results_between(None, None) == []
    assert not await db.is_archived("3855560")
    bot.http_client.calls.clear()
    await jobs.update_results()
    assert bot.http_client.calls == []


async def test_evening_skips_listed_competition_changed_to_practice(db):
    await db.upsert_competitions([Competition("3855560", "Parran ilta", "https://discgolfmetrix.com/3855560", "", Kind.VIIKKOKISA,
                                              start_at=datetime(2026, 12, 29, 11, 35, tzinfo=TZ))], NIGHT)
    cog, _ = cog_for(db, http())
    acts = parse_activity(feed("pelasi kierroksen: -5", ("Parran ilta", 3855560)), TZ)
    assert await cog.build_evening(DAY, acts) == ([], [], [])


async def test_practice_day_before_does_not_hide_greeting(db):
    """Harjoituskierros perjantaina ja kisa lauantaina: tsemppi tulee lauantaina, tulos on lopullinen."""
    web = Http(_1=api(1, "Lakeus Open &rarr; Aamurinki", "1", "2026-12-28"), _2=api(2, "Lakeus Open &rarr; Kierros 1", "10", "2026-12-29"),
               _3=api(3, "Lakeus Open &rarr; Iltarinki", "1", "2026-12-30"))
    page = "".join(feed_row(HARRI, "Harri Paavola", f"Lakeus Open &rarr; {n}", f"{c}", "pelasi kierroksen: -5", f"{d}.12.2026 10:00")
                   for n, c, d in (("Aamurinki", 1, 28), ("Kierros 1", 2, 29), ("Iltarinki", 3, 30)))
    acts = parse_activity(f"<table>{page}</table>", TZ)
    cog, _ = cog_for(db, web)
    assert await cog.build_morning(date(2026, 12, 28), acts) == []
    [story] = await cog.build_morning(DAY, acts)
    assert "Lakeus Open" in story.caption
    stories, _, _ = await cog.build_evening(DAY, acts)
    assert "1. Harri Paavola" in stories[0].caption and "huomisen" not in stories[0].caption


async def test_listed_competition_changed_to_practice_gets_no_greeting(db):
    await db.upsert_competitions([Competition("3855560", "Parran ilta", "https://discgolfmetrix.com/3855560", "", Kind.VIIKKOKISA,
                                              start_at=datetime(2026, 12, 29, 11, 35, tzinfo=TZ))], NIGHT)
    cog, _ = cog_for(db, http())
    acts = parse_activity(feed("pelaa:", ("Parran ilta", 3855560)), TZ)
    assert await cog.build_morning(DAY, acts) == [] and await cog.build_upcoming(DAY, acts) == []


@pytest.mark.parametrize("types, total", [(("1", "8"), "52"), (("1", "1"), None), (("8", "8"), "104")])
async def test_total_leaves_out_practice_rounds(types, total):
    parent = json.dumps({"Competition": {"ID": 9, "Name": "Lakeus Open", "Type": "2", "Results": [],
                                         "SubCompetitions": [{"ID": 1}, {"ID": 2}]}})
    web = Http(_9=parent, _1=api(1, "Lakeus Open &rarr; Aamu", types[0], "2026-12-29"),
               _2=api(2, "Lakeus Open &rarr; Kierros 1", types[1], "2026-12-29"))
    res = await fetch_results(web, "9")
    assert (res and res.rows[0].total) == total
    assert res is None or res.rounds == 2


AHTARI = [("Ähtärin viikkokisat", 3860001)]


def ahtari_http(place):
    return Http(_3860001=api(3860001, "Ähtärin viikkokisat", "8", "2026-12-29",
                             (("50341", "Harri Paavola", 52, -5, place), ("8440", "Esa Aittolampi", 50, -7, 1))))


async def seed_ahtari(db):
    await db.upsert_competitions([Competition("3860001", "Ähtärin viikkokisat", "https://discgolfmetrix.com/3860001", "Weekly",
                                              Kind.VIIKKOKISA, start_at=datetime(2026, 12, 29, 11, 35, tzinfo=TZ),
                                              region="Etelä-Pohjanmaa", city="Ähtäri")], NIGHT)
    await db.add_club_member(HARRI, "Harri Paavola", NIGHT)


@pytest.mark.parametrize("place, shown", [(3, True), (4, False)])
async def test_ahtari_only_with_member_on_podium(db, monkeypatch, place, shown):
    await seed_ahtari(db)
    web = ahtari_http(place)
    cog, _ = cog_for(db, web)
    stories, missing, finals = await cog.build_evening(DAY, parse_activity(feed("pelasi kierroksen: -5", *AHTARI), TZ))
    assert bool(stories) is shown and not missing
    assert [r.id for r, _ in finals] == ["3860001"]            # seurapisteet kirjataan aina

    async def page(_url):
        return feed("pelasi kierroksen: -5", *AHTARI)

    social = social_module.Social.__new__(social_module.Social)
    social.bot = SimpleNamespace(config=SimpleNamespace(metrix_club_id="1", timezone=TZ, home_course="Ahonkylä Disc Golf"), http_client=web,
                                 metrix=SimpleNamespace(fetch_page=page), now=lambda: NIGHT)
    social.db = db
    monkeypatch.setattr(social_module.Social, "brand", Brand("Lakeus Disc Golf"))
    assert bool((await social.club_week(NIGHT))[0]) is shown

    jobs, bot = jobs_for(db, monkeypatch, NIGHT)
    bot.http_client = web
    bot.config = replace(bot.config, home_region="Etelä-Pohjanmaa")
    await jobs.update_results()
    assert any(k == "weekly" and e for k, e in bot.embeds) is shown


async def test_names_from_sheet_change_rules(db):
    await db.set_setting(news_rules.SETTING_KEY, json.dumps([["Tapaninpäivän heittelyt", "kyllä"], ["heittely", "ei"], ["parran", "EI"]]))
    rules = await news_rules.load(db)
    assert not rules.blocked("Tapaninpäivän heittelyt") and rules.blocked("Sunnuntaiheittelyt") and rules.blocked("Parran ilta")


async def test_away_competitions_announced_only_with_member(db, monkeypatch):
    now = datetime(2026, 12, 29, 10, 0, tzinfo=TZ)
    start = datetime(2027, 1, 2, 11, 0, tzinfo=TZ)
    rows = [("1", "Sunnuntaiheittelyt", "Parra", Kind.VIIKKOKISA), ("2", "FGK viikkarit", "Uimahallinpuisto", Kind.VIIKKOKISA),
            ("3", "Ähtärin viikkokisat", "Mustikkavuori", Kind.VIIKKOKISA), ("4", "Viikkarit #1", "Ahonkylä Disc Golf", Kind.VIIKKOKISA),
            ("5", "Tampere Open", "Vihioja", Kind.PDGA), ("6", "Kurikan kisa", "Säläisjärvi", Kind.VIIKKOKISA)]
    await db.upsert_competitions([Competition(i, n, f"https://discgolfmetrix.com/{i}", "Weekly", k, start_at=start, course=c,
                                              region="Etelä-Pohjanmaa") for i, n, c, k in rows], now)
    cog, bot = cog_for(db, http())
    page = "<table>" + "".join(feed_row(HARRI, "Harri Paavola", n, c, "pelaa:", "02.01.2027 11:00")
                               for n, c in (("FGK viikkarit", 2), ("Sunnuntaiheittelyt", 1), ("Kurikan kisa &rarr; Kierros 1", 77))) + "</table>"

    async def fetch(_url):
        return page

    bot.config.metrix_club_id, bot.metrix = "1", SimpleNamespace(fetch_page=fetch)
    await cog.activities()
    jobs, bot = jobs_for(db, monkeypatch, now)
    bot.config = replace(bot.config, home_region="Etelä-Pohjanmaa")
    await jobs.announce_new_competitions()
    text = "".join(t or "" for _, t in bot.sent)
    assert all(n in text for n in ("FGK viikkarit", "Viikkarit #1", "Tampere Open", "Kurikan kisa"))
    assert "heittelyt" not in text and "Ähtärin" not in text
    assert [r.id for r in await db.unannounced()] == ["3"]     # odottaa, ilmoittautuuko jäsen
    bot.sent.clear()
    await jobs.announce_new_competitions()
    assert bot.sent == []
    page = "<table>" + feed_row(HARRI, "Harri Paavola", "Ähtärin viikkokisat", 3, "pelaa:", "02.01.2027 11:00") + "</table>"
    await news_rules.save_member_events(db, parse_activity(page, TZ))
    await jobs.announce_new_competitions()
    assert "Ähtärin viikkokisat" in bot.sent[0][1] and await db.unannounced() == []
    bot.sent.clear()
    await news_rules.save_member_events(db, parse_activity(feed("pelaa:", ("FGK viikkarit", 2)), TZ))
    await jobs._announce_grouped([await db.get_competition(i) for i in "1234"], lambda g: [r.name for r in g], "reg_open_notified")
    assert {t for _, t in bot.sent} == {"FGK viikkarit", "Viikkarit #1"}


async def test_podium_waits_for_unfinished_round(db):
    """Klo 21 jäsen on vielä kentällä: podium julkaistaan klo 23, ei väliaikaista sijaa eikä unohdeta tulosta."""
    await seed_ahtari(db)
    web = ahtari_http(2)
    data = json.loads(web.pages["3860001"])
    data["Competition"]["Tracks"] *= 2
    web.pages["3860001"] = json.dumps(data)                 # yksi väylä kahdesta heitetty
    cog, _ = cog_for(db, web)
    acts = parse_activity(feed("pelasi kierroksen: -5", *AHTARI), TZ)
    assert await cog.build_evening(DAY, acts) == ([], ["Ähtärin viikkokisat"], [])
    web.pages["3860001"] = ahtari_http(2).pages["3860001"]
    acts += parse_activity("<table>" + feed_row("60775", "Elmeri Lähdes", *AHTARI[0], "pelaa:", "29.12.2026 11:35") + "</table>", TZ)
    stories, missing, _ = await cog.build_evening(DAY, acts)   # toinen jäsen ei aloittanut
    assert missing == ["Elmeri Lähdes"] and "2. Harri Paavola" in stories[0].caption


async def test_unlisted_pdga_is_published_without_podium(db):
    web = Http(_700001=api(700001, "Tampere Open", "10", "2026-12-29", (("50341", "Harri Paavola", 52, -5, 9),)))
    cog, _ = cog_for(db, web)
    [story], _, _ = await cog.build_evening(DAY, parse_activity(feed("pelasi kierroksen: -5", ("Tampere Open", 700001)), TZ))
    assert "9. Harri Paavola" in story.caption


async def test_old_name_does_not_match_new_competition(db):
    await news_rules.save_member_events(db, parse_activity(feed("pelasi kierroksen: -5", ("Pyhäniemen viikkokisat", 1)), TZ))
    new = Competition("9", "Pyhäniemen viikkokisat", "https://discgolfmetrix.com/9", "Weekly", Kind.VIIKKOKISA, start_at=NIGHT)
    await db.upsert_competitions([new], NIGHT)
    assert await news_rules.announceable(db, [await db.get_competition("9")], "Ahonkylä Disc Golf") == []


async def test_one_failing_result_does_not_stop_others(db, monkeypatch):
    start = datetime(2026, 12, 29, 11, 35, tzinfo=TZ)
    await db.upsert_competitions([Competition(i, n, f"https://discgolfmetrix.com/{i}", "Weekly", Kind.VIIKKOKISA, start_at=start,
                                              region="Etelä-Pohjanmaa") for i, n in (("1", "A viikkarit"), ("2", "B viikkarit"))], NIGHT)
    await db.add_club_member(HARRI, "Harri Paavola", NIGHT)
    jobs, bot = jobs_for(db, monkeypatch, NIGHT)
    bot.http_client = Http(_1=api(1, "A viikkarit", "8", "2026-12-29"), _2=api(2, "B viikkarit", "8", "2026-12-29"))
    bot.config = replace(bot.config, home_region="Etelä-Pohjanmaa")
    real = jobs_module.fmt.results_embed

    def embed(row, *a):
        if row.id == "1":
            raise KeyError(-3)
        return real(row, *a)

    monkeypatch.setattr(jobs_module.fmt, "results_embed", embed)
    assert await jobs.update_results() == 2
    assert [e[0][0] for k, e in bot.embeds if k == "weekly" and e] == ["Tulokset: B viikkarit"]
