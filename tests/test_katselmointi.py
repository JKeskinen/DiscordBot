"""Katselmoinnin 12/2026 korjaukset (K1, T1–T8, P1–P8, P10). Ei verkkoa eikä Discordia."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from lakeusbot import formatting as fmt
from lakeusbot.complist import drop_event_rounds, is_home_weekly, kind_label
from lakeusbot.db import Database
from lakeusbot.models import CompetitionResults, Kind, ResultRow
from lakeusbot.names import comp_name, strip_mentions
from lakeusbot.services.metrix_results import combine_rounds, parse_results_json

from .conftest import TZ
from .test_announcements import make_jobs
from .test_db import comp


# --------------------------------------------------------------------------- #
# P7: osakisan nimi ilman nuolia
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name, expected", [
    ("Ahonkylän viikkarit 2026 → Ahonkylän viikkarit #11", "Ahonkylän viikkarit #11"),
    ("Ahonkylän viikkarit 2026 &rarr; Ahonkylän viikkarit #11 ISÄNTÄNÄ: Ideapark", "Ahonkylän viikkarit #11"),
    ("KINKKUKISA 2026 → 2. Kierros", "KINKKUKISA 2026 2. Kierros"),
    ("Kauhajoen kinkkukisa → Round 1", "Kauhajoen kinkkukisa Round 1"),
    ("FGK viikkarit 2026 → vko 49", "FGK viikkarit 2026 vko 49"),
    ("Karvalakki tour → Korsholm open 2026 → Round 2", "Korsholm open 2026 Round 2"),
    ("Lakeus Open", "Lakeus Open"),
])
def test_comp_name(name, expected):
    assert comp_name(name) == expected
    assert "→" not in comp_name(name)


def test_comp_name_drop_round():
    assert comp_name("Karvalakki tour → Korsholm open 2026 → Round 2", drop_round=True) == "Korsholm open 2026"


def test_lists_have_no_arrows(now):
    rows = [comp("1", "Sarja 2026 → Sarja #5", now + timedelta(days=1))]
    from lakeusbot.db import CompRow
    row = CompRow(id="1", name=rows[0].name, url="u", tier="Weekly", kind=Kind.VIIKKOKISA, series="",
                  start_at=now, end_at=None, date_raw="", course="", region="Etelä-Pohjanmaa", city="Seinäjoki",
                  players=None, registration_status="", reg_opens_at=None, reg_closes_at=None, max_players=None,
                  registered=None, tjing_url="")
    texts = [fmt.comp_line(row, show_kind=True), fmt.comp_text_line(row), fmt.spots_line(row),
             fmt.competition_embed(row).title, *fmt.new_competitions_text([row], now)]
    joined = "\n".join(texts)
    assert "→" not in joined and "Sarja #5" in joined
    assert "Weekly" not in fmt.comp_line(row, show_kind=True) and "Viikkokisa" in fmt.comp_line(row, show_kind=True)
    assert kind_label(row) == "Viikkokisa"


# --------------------------------------------------------------------------- #
# T2: kierrosrivit pois listoista, kun pääkisa on listalla
# --------------------------------------------------------------------------- #
def _row(id_, name, start, **kw):
    return SimpleNamespace(id=id_, name=name, start_at=start, end_at=None, **kw)


def test_drop_event_rounds(now):
    rows = [
        _row("1", "Kauhajoen kinkkukisa", now),
        _row("2", "Kauhajoen kinkkukisa → Round 1", now),
        _row("3", "Kauhajoen kinkkukisa → Round 2", now + timedelta(days=1)),
        _row("4", "Marttilan ledikisat 2026-2027 → 5. Kierros", now),     # sarjan osakisa: pääkisa ei listalla
        _row("5", "Toinen kisa → Kierros 1", now),                        # pääkisaa ei listalla
    ]
    assert [r.id for r in drop_event_rounds(rows)] == ["1", "4", "5"]
    # pääkisa kaukana (eri tapahtuma samalla nimellä): kierros jää
    far = [_row("1", "Kisa", now), _row("2", "Kisa → Round 1", now + timedelta(days=30))]
    assert [r.id for r in drop_event_rounds(far)] == ["1", "2"]


@pytest.mark.usefixtures("all_as_home")
async def test_new_competitions_skip_rounds_silently(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([
        comp("1", "Kauhajoen kinkkukisa", now + timedelta(days=3)),
        comp("2", "Kauhajoen kinkkukisa → Round 1", now + timedelta(days=3)),
        comp("3", "Kauhajoen kinkkukisa → Round 2", now + timedelta(days=3, hours=3)),
    ], now)
    assert await jobs.announce_new_competitions() == 1
    text = dict(bot.sent)["weekly"]
    assert "Round" not in text and text.count("kinkkukisa") == 1
    assert await db.unannounced() == []                      # kierrokset merkitty hiljaa
    # Pääkisa ilmoitettiin jo aiemmin: myöhemmin tuleva kierros ei tule erikseen (tietokannasta)
    await db.upsert_competitions([comp("4", "Kauhajoen kinkkukisa → Round 3", now + timedelta(days=4))], now)
    bot.sent.clear()
    assert await jobs.announce_new_competitions() == 0 and bot.sent == []


# --------------------------------------------------------------------------- #
# T1: ei aamukoostetta
# --------------------------------------------------------------------------- #
async def test_no_daily_digest(db, now, monkeypatch):
    jobs, _ = make_jobs(db, now, monkeypatch)
    assert not hasattr(jobs, "daily_digest") and not hasattr(jobs, "build_digest")
    assert all("kooste" not in name.lower() for name, _ in jobs.schedule(now))


# --------------------------------------------------------------------------- #
# K1 / T3: kesän määrät eivät katkaise listoja
# --------------------------------------------------------------------------- #
async def test_upcoming_no_cut_in_summer(db, now):
    many = [comp(str(i), f"Viikkari {i}", now + timedelta(hours=i), region="Uusimaa") for i in range(400)]
    many.append(comp("koti", "Ahonkylän viikkarit #1", now + timedelta(days=20)))
    many.append(comp("pdga", "Iso PDGA", now + timedelta(days=21), kind=Kind.PDGA, region="Lappi"))
    await db.upsert_competitions(many, now)
    rows = await db.upcoming(now, now + timedelta(days=30))
    assert len(rows) == 402
    # /kisat ilman aluetta: PDGA koko Suomesta ja muut vain seuratuista maakunnista, rajaus SQL:ssä
    rows = await db.upcoming(now, now + timedelta(days=30), pdga_or_regions=["Etelä-Pohjanmaa"])
    assert [r.id for r in rows] == ["koti", "pdga"]


async def test_calendar_keeps_events_when_db_empty(db, now):
    from lakeusbot.cogs.calendar import Calendar

    deleted = []

    class FakeCal:
        configured = True

        async def bot_events(self):
            start = (now + timedelta(days=5)).isoformat()
            return {"lakeus1": {"start": {"dateTime": start}, "extendedProperties": {"private": {"hash": "x"}}}}

        async def upsert(self, eid, body, exists):
            pass

        async def delete(self, eid):
            deleted.append(eid)

    cog = Calendar.__new__(Calendar)
    cfg = SimpleNamespace(calendar_days=365, home_course="Ahonkylä Disc Golf", home_region="Etelä-Pohjanmaa",
                          big_names=(), timezone=TZ)
    cog.bot = SimpleNamespace(config=cfg, db=db, now=lambda: now)
    cog.calendars = lambda: {"koti": FakeCal()}
    await cog.sync()
    assert deleted == []
    # Haku on toiminut (muualla on kisoja), mutta tämä kisa on poistunut: tapahtuma poistetaan
    await db.upsert_competitions([comp("77", "Mukkulan viikkarit", now + timedelta(days=2), region="Päijät-Häme")], now)
    await cog.sync()
    assert deleted == ["lakeus1"]


# --------------------------------------------------------------------------- #
# T5: holarit tuloksista
# --------------------------------------------------------------------------- #
def _api(comp_id, results, tracks=3):
    return json.dumps({"Competition": {
        "ID": comp_id, "Name": "Kisa", "Date": "2026-06-01",
        "Tracks": [{"Number": str(i + 1), "Par": "3"} for i in range(tracks)],
        "Results": results,
    }})


def _player(uid, name, place, holes, cls="MA3"):
    return {"UserID": uid, "Name": name, "ClassName": cls, "Place": place, "Sum": sum(holes), "Diff": sum(holes) - 9,
            "PlayerResults": [{"Result": str(h)} for h in holes]}


def test_aces_parsed_and_combined():
    r1 = parse_results_json(_api("1", [_player("10", "Aino", 1, [1, 3, 3]), _player("11", "Bertta", 2, [3, 3, 4])]))
    assert r1.rows[0].aces == [1] and r1.rows[1].aces == []
    r2 = parse_results_json(_api("2", [_player("10", "Aino", 1, [3, 3, 1]), _player("11", "Bertta", 2, [3, 1, 3])]))
    total = combine_rounds([r1, r2])
    by = {r.metrix_id: r for r in total.rows}
    assert by["10"].aces == [1, 3] and by["11"].aces == [2]


async def test_highlights_once_for_win_and_ace(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    bot.metrix = None
    await db.upsert_competitions([comp("50", "Sarja → Kauhajoen kinkkukisa", now, city="Kauhajoki")], now)
    row = await db.get_competition("50")
    for mid, name in (("10", "Aino Esimerkki"), ("11", "Bertta"), ("12", "Cecilia")):
        await db.add_club_member(mid, name, now)
    results = CompetitionResults("50", "Kauhajoen kinkkukisa", [
        ResultRow(1, "Aino Esimerkki", "MA3", "50", "-4", "10", 18, [7]),
        ResultRow(1, "Bertta", "MA3", "50", "-4", "11", 18),          # jaettu 1. sija = voitto
        ResultRow(2, "Cecilia", "MA3", "50", "-4", "12", 18),         # uusinnan jälkeen 2.: ei voittoa
    ])
    members = await db.club_member_ids()
    await jobs._record_club_results(row, results, members)
    texts = "\n".join(c for k, c in bot.sent if k == "results")
    assert "Upea holari väylällä 7! Aino Esimerkki, Kauhajoen kinkkukisa, Kauhajoki pe 4.12.2026" in texts
    assert "Upea voitto! Aino Esimerkki voitti luokan MA3: Kauhajoen kinkkukisa" in texts
    assert "Upea voitto! Bertta voitti luokan MA3" in texts
    assert "Cecilia" not in texts and "→" not in texts
    assert "<https://discgolfmetrix.com/50>" in texts
    bot.sent.clear()
    await jobs._record_club_results(row, results, members)      # toinen ajo (esim. klo 21.30 tai yöllä)
    assert bot.sent == []


# --------------------------------------------------------------------------- #
# T4: kesken oleva kisa ei julkaise tuloksia
# --------------------------------------------------------------------------- #
async def test_results_wait_while_someone_still_plays(db, now, monkeypatch):
    from lakeusbot import jobs as jobs_module

    jobs, bot = make_jobs(db, now, monkeypatch)
    bot.metrix = None
    played = now - timedelta(hours=3)
    await db.upsert_competitions([comp("60", "Tiistaiviikkari", played)], now)
    res = CompetitionResults("60", "Tiistaiviikkari", [ResultRow(1, "A", "MA3", "40", "-2", "", 18),
                                                       ResultRow(None, "B", "MA3", "30", "+1", "", 12)],
                             date=now.date().isoformat(), holes=18)

    async def fake_fetch(http, comp_id):
        return res, []

    monkeypatch.setattr(jobs_module, "fetch_results_with_rounds", fake_fetch)
    bot.http_client = None
    await jobs.update_results()
    assert await db.get_results("60") is None
    assert (await db.get_competition("60")) is not None
    assert not [k for k, _ in bot.sent if k in ("weekly", "results")]


# --------------------------------------------------------------------------- #
# T6: botin oma tunnus täydellä sivulla ei katkaise jäsenlistaa
# --------------------------------------------------------------------------- #
async def test_club_members_exclude_on_full_page():
    from lakeusbot.services import metrix_club

    def page(ids):
        return "<div id='club_members'>" + "".join(
            f"<a href='/player/{i}'><h2>P {i}</h2></a>" for i in ids) + "</div>"

    pages = [list(range(1, 31)), [252094, *range(31, 60)], list(range(60, 84))]

    class Http:
        async def get_text(self, url):
            n = 0 if "from=" not in url else (1 if "from=31" in url else 2)
            return page(pages[n])

    members = await metrix_club.fetch_club_members(Http(), "2047", exclude=frozenset({"252094"}))
    assert len(members) == 83 and "252094" not in dict(members)


# --------------------------------------------------------------------------- #
# T8: tarkistetut tuntemattomat pelaajat tallessa
# --------------------------------------------------------------------------- #
async def test_checked_players_persist(db, now):
    assert not await db.player_checked("5")
    await db.mark_player_checked("5", now)
    assert await db.player_checked("5")


# --------------------------------------------------------------------------- #
# P1: @-merkinnät pois somesta, sähköposti ja aihetunnisteet jäävät
# --------------------------------------------------------------------------- #
def test_strip_mentions():
    text = "Kiitos @popPankki! Lisätiedot info@lakeusdiscgolf.com #discgolf #lakeusdg"
    assert strip_mentions(text) == "Kiitos popPankki! Lisätiedot info@lakeusdiscgolf.com #discgolf #lakeusdg"


async def test_instagram_caption_has_no_mentions(monkeypatch):
    from lakeusbot.services.instagram import InstagramClient as Instagram

    sent = {}
    ig = Instagram.__new__(Instagram)

    async def fake_publish(video, fields):
        sent.update(fields)
        return "1"

    ig._publish_video = fake_publish
    await ig.publish_feed_video(b"", "Hei @lakeus ja info@lakeusdiscgolf.com")
    assert sent["caption"] == "Hei lakeus ja info@lakeusdiscgolf.com"


def test_home_weekly_shared():
    row = SimpleNamespace(kind=Kind.VIIKKOKISA, course="Ahonkylä Disc Golf → NEW 2026")
    assert is_home_weekly(row, "Ahonkylä Disc Golf")
    assert not is_home_weekly(SimpleNamespace(kind=Kind.PDGA, course=row.course), "Ahonkylä Disc Golf")


# --------------------------------------------------------------------------- #
# P2: väliin jääneet ajot
# --------------------------------------------------------------------------- #
async def test_fetch_catchup_after_missed_slot(db, monkeypatch):
    friday = datetime(2026, 12, 18, 12, 0, tzinfo=TZ)        # hakuhetki klo 3 ohitettu
    jobs, bot = make_jobs(db, friday, monkeypatch)
    await db.set_setting("metrix.last_fetch", datetime(2026, 12, 17, 3, 0, tzinfo=TZ).isoformat())   # edellisen yön haku tehty
    assert await jobs.needs_catchup()
    await db.set_setting("metrix.last_fetch", datetime(2026, 12, 18, 3, 1, tzinfo=TZ).isoformat())
    assert not await jobs.needs_catchup()
    bot.clock = datetime(2026, 12, 19, 2, 59, tzinfo=TZ)      # seuraava haku vasta klo 3
    assert not await jobs.needs_catchup()


async def test_weekly_results_retry_hourly_until_published(db):
    from lakeusbot.cogs.social import LAST_CLUB_WEEK_KEY, Social

    clock = {"now": None}
    calls = []
    cog = Social.__new__(Social)
    cog.db = db
    cog.bot = SimpleNamespace(now=lambda: clock["now"], config=SimpleNamespace(club_week_hour=20))

    async def post(now):
        calls.append(now.strftime("%H:%M"))
        if now.hour == 22:
            await db.set_setting(LAST_CLUB_WEEK_KEY, now.date().isoformat())
        return now.hour == 22

    cog.post_club_week = post
    for hh, mm in [(19, 45), (20, 0), (20, 15), (21, 0), (22, 0), (23, 0)]:
        clock["now"] = datetime(2026, 12, 20, hh, mm, tzinfo=TZ)
        await Social.weekly_results.coro(cog)
    assert calls == ["20:00", "21:00", "22:00"]


# --------------------------------------------------------------------------- #
# P4: tietokannan nimi ja varmuuskopio
# --------------------------------------------------------------------------- #
def test_migrate_legacy_db_name(tmp_path):
    from lakeusbot.dbfiles import migrate_legacy_name

    data = tmp_path / "data"
    data.mkdir()
    (data / "test2.sqlite3").write_bytes(b"db")
    (data / "test2.sqlite3-wal").write_bytes(b"wal")
    assert migrate_legacy_name(data / "lakeusbot.sqlite3")
    assert (data / "lakeusbot.sqlite3").read_bytes() == b"db"
    assert (data / "lakeusbot.sqlite3-wal").read_bytes() == b"wal"
    assert not (data / "test2.sqlite3").exists()
    # uusi on jo olemassa: ei tehdä mitään (eikä poisteta mitään)
    (data / "test2.sqlite3").write_bytes(b"old")
    assert not migrate_legacy_name(data / "lakeusbot.sqlite3")
    assert (data / "test2.sqlite3").read_bytes() == b"old"


async def test_backup_keeps_14(tmp_path):
    from lakeusbot import dbfiles

    db = Database(tmp_path / "data" / "lakeusbot.sqlite3", TZ)
    await db.open()
    try:
        await db.set_setting("x", "1")
        start = datetime(2026, 12, 1, 4, tzinfo=TZ)
        for i in range(16):
            await dbfiles.backup(db, start + timedelta(days=i))
        files = sorted((tmp_path / "data" / "varmuuskopiot").glob("*.sqlite3"))
        assert len(files) == 14 and files[-1].name == "lakeusbot-2026-12-16.sqlite3"
        copy = Database(files[-1], TZ)
        await copy.open()
        assert await copy.get_setting("x") == "1"
        await copy.close()
    finally:
        await db.close()


def test_relative_db_path_from_repo_root(monkeypatch):
    from lakeusbot.config import REPO_ROOT, Config

    monkeypatch.setenv("DB_PATH", "data/lakeusbot.sqlite3")
    monkeypatch.chdir("/")
    cfg = Config.load(env_file="/nonexistent", require_token=False)
    assert cfg.db_path == REPO_ROOT / "data" / "lakeusbot.sqlite3"
    assert Path(REPO_ROOT / "asetukset.env").is_file()


# --------------------------------------------------------------------------- #
# P6: PDGA-päivän haku käytetään vasta, kun PDGA vastaa
# --------------------------------------------------------------------------- #
async def test_pdga_retry_on_connection_error(db, now, monkeypatch):
    from lakeusbot import jobs as jobs_module
    from lakeusbot.services import pdga_cache
    from lakeusbot.services.http import FetchError

    jobs, bot = make_jobs(db, now, monkeypatch)
    bot.http_client = None
    calls = []

    async def no_connection(http):
        calls.append(1)
        raise FetchError("ei yhteyttä")

    monkeypatch.setattr(jobs_module.pdga_discs, "fetch_discs", no_connection)
    for _ in range(5):
        assert await jobs.update_discs() is None
    assert len(calls) == pdga_cache.MAX_TRIES_PER_DAY
    # Seuraavana päivänä uusi yritys; PDGA vastaa virheellä -> päivä käytetty
    bot.clock = now + timedelta(days=1)

    async def http_500(http):
        calls.append(2)
        raise FetchError("500", responded=True)

    monkeypatch.setattr(jobs_module.pdga_discs, "fetch_discs", http_500)
    with pytest.raises(FetchError):
        await jobs.update_discs()
    assert await jobs.update_discs() is None and calls.count(2) == 1


# --------------------------------------------------------------------------- #
# P10: Mietaan Kierros kuudentena lähiratana
# --------------------------------------------------------------------------- #
def test_six_nearby_courses(monkeypatch):
    from lakeusbot.config import Config
    from lakeusbot.stories import greeting_texts

    monkeypatch.setenv("DB_PATH", ":memory:")
    cfg = Config.load(env_file="/nonexistent", require_token=False)
    assert cfg.nearby_courses[-1] == "Mietaan Kierros (Kurikka)" and len(cfg.nearby_courses) == 6
    g = greeting_texts("Ahonkylä", False, None, None, list(cfg.nearby_courses))
    assert g.items[-1] == "Mietaan Kierros (Kurikka)" and len(g.items) == 7


# --------------------------------------------------------------------------- #
# P1: kotiradan viikkari ei tule klo 21 jäsentarinaan, mutta pisteet kirjataan
# --------------------------------------------------------------------------- #
class WeeklyHttp:
    async def get_text(self, url):
        return '{"Competition": {"Type": "8"}}'


async def test_home_weekly_not_in_evening_story(db, monkeypatch):
    from datetime import date

    from lakeusbot.cogs import competition_day as cd
    from lakeusbot.models import Competition
    from lakeusbot.services.metrix_activity import parse_activity
    from lakeusbot.services.competition_day import evening_caption
    from lakeusbot.stories import Brand

    from .test_club_week import row

    page = "<table>" + row(1, "Harri Paavola", "Ahonkylän viikkarit 2026 &rarr; Ahonkylän viikkarit #11", 901,
                           "pelasi kierroksen: -3", "8.6.2026 18:00") + row(
        1, "Harri Paavola", "Sällin Viikkarit", 902, "pelasi kierroksen: -1", "8.6.2026 10:00") + "</table>"
    acts = parse_activity(page, TZ)
    when = datetime(2026, 6, 8, 18, tzinfo=TZ)
    await db.upsert_competitions([
        Competition(id="901", name="Ahonkylän viikkarit 2026 → Ahonkylän viikkarit #11", url="u901", kind=Kind.VIIKKOKISA,
                    start_at=when, region="Etelä-Pohjanmaa", city="Ilmajoki", course="Ahonkylä Disc Golf → NEW 2026"),
        Competition(id="902", name="Sällin Viikkarit", url="u902", kind=Kind.VIIKKOKISA,
                    start_at=when.replace(hour=10), region="Etelä-Pohjanmaa", city="Kurikka", course="Sälli"),
    ], when)
    captured = []

    async def fake_run(fn, brand, blocks, day, animate, name):
        captured.append(blocks)
        return SimpleNamespace(caption=evening_caption(blocks), data=b"", filename="x.mp4")

    async def fake_results(self, comp_id):
        return CompetitionResults(comp_id, "x", [ResultRow(1, "Harri Paavola", "MA3", "50", "-3", "1", 18)],
                                  date="2026-06-08", holes=18)

    monkeypatch.setattr(cd.render, "run", fake_run)
    monkeypatch.setattr(cd.CompetitionDay, "_results", fake_results)
    cog = cd.CompetitionDay.__new__(cd.CompetitionDay)
    cog.db = db
    cog.bot = SimpleNamespace(config=SimpleNamespace(timezone=TZ, home_course="Ahonkylä Disc Golf"), http_client=WeeklyHttp(),
                              get_cog=lambda n: SimpleNamespace(brand=Brand("Lakeus")) if n == "Social" else None)
    stories, missing, finals = await cog.build_evening(date(2026, 6, 8), acts)
    text = "\n".join(s.caption for s in stories)
    assert "Sällin" in text and "Ahonkylän viikkarit" not in text
    assert sorted(r.id for r, _ in finals) == ["901", "902"]        # kotiviikkarin pisteet kirjataan silti


@pytest.mark.parametrize("part", ["1-Kierros", "1st Round", "2nd Round", "Kierros #5", "1. lisäkierros", "1.kierros",
                                  "Kierros 1 - Ahonkylä"])
def test_round_name_variants(part):
    from lakeusbot.records import is_round
    assert is_round(f"Kisa → {part}")
    assert comp_name(f"Kisa → {part}").startswith("Kisa ")


async def test_rounds_without_main_announced_once(db, now, monkeypatch):
    """Tapahtuma ilman pääkisaa (vain kierrokset samana päivänä) ilmoitetaan kerran, ei hukata."""
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([
        comp("1", "Karjaa Open → Kierros 1", now + timedelta(days=3), kind=Kind.PDGA),
        comp("2", "Karjaa Open → Kierros 2", now + timedelta(days=3, hours=4), kind=Kind.PDGA),
    ], now)
    assert await jobs.announce_new_competitions() == 1
    text = dict(bot.sent)["pdga"]
    assert "Karjaa Open Kierros 1" in text and "Kierros 2" not in text


async def test_unknown_player_not_marked_when_profile_unavailable(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)

    async def fetch_player(mid):
        return SimpleNamespace(available=False, clubs=[])

    bot.metrix = SimpleNamespace(configured=True, fetch_player=fetch_player)
    await db.upsert_competitions([comp("70", "Kisa", now)], now)
    row = await db.get_competition("70")
    res = CompetitionResults("70", "Kisa", [ResultRow(1, "Tuntematon", "MA3", "50", "-2", "99", 18)])
    await jobs._record_club_results(row, res, set())
    assert not await db.player_checked("99")


async def test_evening_waits_for_multi_round_in_progress(db, monkeypatch):
    """Yhden päivän monikierroskisa: jos 2. kierros on kesken, pisteitä ei kirjata klo 21."""
    from datetime import date

    from lakeusbot.cogs import competition_day as cd
    from lakeusbot.models import Competition
    from lakeusbot.services.metrix_activity import parse_activity
    from lakeusbot.services.competition_day import evening_caption
    from lakeusbot.stories import Brand

    from .test_club_week import row

    page = "<table>" + row(1, "Harri Paavola", "Sälli Open &rarr; Kierros 1", 911, "pelasi kierroksen: -3",
                           "8.6.2026 10:00") + row(1, "Harri Paavola", "Sälli Open &rarr; Kierros 2", 912,
                                                   "pelasi kierroksen: -1", "8.6.2026 14:00") + "</table>"
    acts = parse_activity(page, TZ)
    when = datetime(2026, 6, 8, 10, tzinfo=TZ)
    await db.upsert_competitions([
        Competition(id=i, name=f"Sälli Open → Kierros {n}", url=f"u{i}", kind=Kind.VIIKKOKISA, start_at=when,
                    region="Etelä-Pohjanmaa", city="Kurikka", course="Sälli") for i, n in (("911", 1), ("912", 2))], when)

    async def fake_results(self, comp_id):
        holes = 18 if comp_id == "911" else 9
        return CompetitionResults(comp_id, "x", [ResultRow(1, "Harri Paavola", "MA3", "50", "-3", "1", holes),
                                                 ResultRow(2, "Muu", "MA3", "52", "-1", "2", 18)],
                                  date="2026-06-08", holes=18)

    async def fake_run(fn, brand, blocks, day, animate, name):
        return SimpleNamespace(caption=evening_caption(blocks), data=b"", filename="x.mp4")

    monkeypatch.setattr(cd.render, "run", fake_run)
    monkeypatch.setattr(cd.CompetitionDay, "_results", fake_results)
    cog = cd.CompetitionDay.__new__(cd.CompetitionDay)
    cog.db = db
    cog.bot = SimpleNamespace(config=SimpleNamespace(timezone=TZ, home_course="Ahonkylä Disc Golf"), http_client=WeeklyHttp(),
                              get_cog=lambda n: SimpleNamespace(brand=Brand("Lakeus")) if n == "Social" else None)
    _, _, finals = await cog.build_evening(date(2026, 6, 8), acts)
    assert finals == []


async def test_late_sibling_round_not_reannounced(db, now, monkeypatch):
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([comp("1", "Karjaa Open → Kierros 1", now + timedelta(days=3), kind=Kind.PDGA)], now)
    assert await jobs.announce_new_competitions() == 1
    await db.upsert_competitions([comp("2", "Karjaa Open → Kierros 2", now + timedelta(days=3, hours=4), kind=Kind.PDGA)], now)
    bot.sent.clear()
    assert await jobs.announce_new_competitions() == 0 and bot.sent == []


async def test_round_registration_reminder_not_suppressed_by_sibling(db, now, monkeypatch):
    from .test_announcements import set_reg
    jobs, bot = make_jobs(db, now, monkeypatch)
    await db.upsert_competitions([
        comp("1", "Karjaa Open → Kierros 1", now + timedelta(days=30), kind=Kind.PDGA),
        comp("2", "Karjaa Open → Kierros 2", now + timedelta(days=30, hours=4), kind=Kind.PDGA),
    ], now)
    await jobs.announce_new_competitions()
    await set_reg(db, "1", now + timedelta(days=3), now)
    bot.sent.clear()
    assert await jobs.announce_registrations_soon() == 1
