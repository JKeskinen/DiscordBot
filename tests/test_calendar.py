"""Nettisivun kisakalenterit (calendar_sync.py): kisojen jako kalentereihin ja tapahtumat."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from lakeusbot.calendar_sync import (
    category,
    event_body,
    event_id,
    home_kind,
    parse_calendars,
    plan,
    split,
    tier_letter,
)
from lakeusbot.db import CompRow
from lakeusbot.models import Kind

TZ = ZoneInfo("Europe/Helsinki")
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=TZ)


def comp(cid, name, kind=Kind.PDGA, tier="C - PDGA", course="Jokin rata", region="Etelä-Pohjanmaa",
         start=datetime(2026, 12, 13, 14, 0, tzinfo=TZ), end=None):
    return CompRow(id=cid, name=name, url=f"https://discgolfmetrix.com/{cid}", tier=tier, kind=kind, series="",
                   start_at=start, end_at=end, date_raw="", course=course, region=region, city="Seinäjoki",
                   players=None, registration_status="", reg_opens_at=None, reg_closes_at=None, max_players=72,
                   registered=None, tjing_url="")


HOME = "Ahonkylä Disc Golf"
REGION = "Etelä-Pohjanmaa"


def test_categories():
    assert category(comp("1", "Ahonkylän viikkarit → vko 50", Kind.VIIKKOKISA, "Weekly", "Ahonkylä"), HOME, REGION) == "koti"
    assert category(comp("2", "Lakeus Open", tier="A - PDGA", region="Uusimaa"), HOME, REGION) == "isot"
    assert category(comp("3", "Frisbeegolfin SM-kilpailut 2027", tier="B - PDGA", region="Pirkanmaa"), HOME, REGION) == "isot"
    assert category(comp("4", "Nokia Open 2027", tier="B - PDGA", region="Pirkanmaa"), HOME, REGION) == "isot"
    assert category(comp("5", "Seinäjoki Cup", tier="C - PDGA"), HOME, REGION) == "pdga"
    assert category(comp("6", "Tampereen viikkari", Kind.VIIKKOKISA, "Weekly", region="Pirkanmaa"), HOME, REGION) is None
    assert category(comp("8", "Törnävän viikkari", Kind.VIIKKOKISA, "Weekly"), HOME, REGION) == "viikkarit"
    assert category(comp("7", "Smash Cup", tier="C - PDGA", region="Uusimaa"), HOME, REGION) is None   # "Smash" ei ole SM
    assert tier_letter("XM - PDGA") == "XM" and tier_letter("") == ""
    groups = split([comp("5", "Seinäjoki Cup"), comp("2", "Lakeus Open", tier="A - PDGA")], HOME, REGION)
    assert [r.id for r in groups["pdga"]] == ["5"] and [r.id for r in groups["isot"]] == ["2"] and groups["koti"] == []


def test_home_kind():
    """Nimet ja tyypit Metrixistä (Ahonkylä, kesä 2026)."""
    def kind(name, tier="", k=Kind.VIIKKOKISA):
        return home_kind(comp("1", name, k, tier, HOME))
    assert kind("Ahonkylä Open 2026", "C - PDGA", Kind.PDGA) == "koti_pdga"
    assert kind("Viikkokisat → Ahonkylän viikkarit #5", "Weekly") == "koti_viikkarit"
    assert kind("Viikkokisat → Ahonkylän Parikisat #2", "Double", Kind.PARIKISA) == "koti_viikkarit"
    assert kind("Ahonkylän viikkarit #1") == "koti_viikkarit"
    assert kind("Lakeus Disc Golf ry SEURANMESTARUUSKISAT", "Weekly") == "koti"
    assert kind("Lakeus Seuranmestaruuskisat 2027") == "koti"
    assert kind("Amatöörien SM-osakilpailu") == "koti"
    assert kind("Aamun virkku") == kind("Opetan poikia pelaamaan") == ""


def test_parse_calendars():
    assert parse_calendars("koti=a@group.calendar.google.com, pdga=, isot=b@x,muu=c") == {
        "koti": "a@group.calendar.google.com", "isot": "b@x"}


def test_event_bodies():
    body = event_body(comp("3796390", "Ahonkylän viikkarit 2026 → vko 50", Kind.VIIKKOKISA, "Weekly", "Ahonkylä"))
    assert event_id("3796390") == "lakeus3796390"
    assert body["summary"] == "Ahonkylän viikkarit 2026 vko 50"     # ei nuolia: lyhyt osakisan nimi sarjan kanssa
    assert body["start"] == {"dateTime": "2026-12-13T14:00:00+02:00", "timeZone": "Europe/Helsinki"}
    assert body["end"]["dateTime"] == "2026-12-13T17:00:00+02:00"
    assert "https://discgolfmetrix.com/3796390" in body["description"]
    assert body["extendedProperties"]["private"]["lakeusbot"] == "1"
    # Kellonajaton monipäiväinen kisa = koko päivän tapahtuma kaikille päiville
    multi = event_body(comp("9", "Iso kisa", start=datetime(2027, 6, 5, tzinfo=TZ), end=datetime(2027, 6, 6, tzinfo=TZ)))
    assert multi["start"] == {"date": "2027-06-05"} and multi["end"] == {"date": "2027-06-07"}


def test_plan_updates_only_changes_and_deletes_future_only():
    row = comp("5", "Seinäjoki Cup")
    body = event_body(row)
    existing = {
        "lakeus5": body,                                                        # ennallaan: ei päivitetä
        "lakeus6": {"status": "confirmed", "start": {"dateTime": "2026-12-20T10:00:00+02:00"}},   # peruttu tuleva
        "lakeus7": {"status": "confirmed", "start": {"date": "2026-11-01"}},                       # mennyt: jää
    }
    upserts, deletes = plan([row], existing, NOW)
    assert upserts == {} and deletes == ["lakeus6"]
    changed = comp("5", "Seinäjoki Cup (siirretty)")
    upserts, _ = plan([changed], existing, NOW)
    assert list(upserts) == ["lakeus5"]
    upserts, _ = plan([row], {"lakeus5": {**body, "status": "cancelled"}}, NOW)    # käsin poistettu palautetaan
    assert list(upserts) == ["lakeus5"]
