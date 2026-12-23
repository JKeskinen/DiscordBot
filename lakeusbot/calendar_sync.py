"""Kisat seuran Google-kalenteriin (nettisivun kalenteri).

Botti pitää julkista Google-kalenteria ajan tasalla botin tietokannan kisoista. Kalenteri
näytetään seuran Google Sites -sivulla tavallisella kalenterilohkolla (Lisää → Kalenteri),
ja kuka tahansa voi tilata sen omaan kalenteriinsa. Käyttöönotto: docs/KALENTERI.md.

Kisat jaetaan erillisiin kalentereihin, jotta jokainen voi tilata vain haluamansa
(GOOGLE_CALENDARS=koti=<tunnus>,pdga=<tunnus>,isot=<tunnus>,viikkarit=<tunnus>; jonkin voi jättää pois):
    koti   kotiradan kisat (HOME_COURSE, esim. Ahonkylän viikkarit) ilman porukoiden omia kierroksia
    pdga   oman maakunnan (HOME_REGION) PDGA-kisat
    isot   isot kisat koko Suomesta: PDGA A-, M-, XM-, ES- ja NT-kisat sekä SM-kisat
           ja nimetyt isot kisat (BIG_NAMES, esim. European Open, Nokia Open)
    viikkarit  oman maakunnan muiden ratojen viikko- ja parikisat
Kisa menee yhteen kalenteriin: kotiradan kisa kotiin, iso kisa isoihin, muu PDGA-kisa pdga:han
ja maakunnan viikkari viikkareihin. Nettisivun kalenterisivu (docs/kalenteri.html) näyttää
kaikki, ja katsoja voi valita näkyvät kalenterit.

Botti merkitsee omat tapahtumansa (yksityinen lisätieto lakeusbot=1), joten kalenteriin voi
lisätä käsin myös omia tapahtumia: botti ei koske niihin. Tapahtuman tunnus on "lakeus" +
Metrixin kisan numero, joten sama kisa päivittyy eikä tule kahdesti. Kisa, joka katoaa
tietokannasta (esim. peruttu), poistetaan kalenterista, jos se ei ole vielä alkanut.

Tämä tiedosto tekee vain tapahtumien sisällön; Googlen rajapinta on services/gcal.py.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from .complist import SERIES_DAYS, drop_rounds_from, is_series
from .models import Kind
from .names import comp_name

if TYPE_CHECKING:
    from .db import CompRow

EVENT_PREFIX = "lakeus"          # tapahtuman tunnus: lakeus3796390 (Googlen sallimat merkit a–v ja 0–9)
DEFAULT_HOURS = 3                # kisan kesto, jos loppuaikaa ei tiedetä


def event_id(comp_id: str) -> str:
    return EVENT_PREFIX + "".join(ch for ch in comp_id if ch.isdigit())


def is_home(row: "CompRow", home_course: str) -> bool:
    """Onko kisa kotiradalla? Verrataan kotiradan nimen ensimmäiseen sanaan ("Ahonkylä")."""
    key = (home_course.split() or [""])[0].lower()
    return bool(key) and key in (row.course or "").lower()


CATEGORIES = {"koti": "Kotirata", "pdga": "PDGA-kisat lähialueella", "isot": "Isot kisat",
              "viikkarit": "Viikkarit lähialueella"}
BIG_TIERS = {"A", "M", "XM", "ES", "NT", "XA", "XB"}     # PDGA-tasot, jotka ovat "isoja"
BIG_NAMES = ("European Open", "Nokia Open", "Finnish Open")
_SM_RE = re.compile(r"(^|[^0-9A-Za-zÄÖÅäöå])SM([^0-9A-Za-zÄÖÅäöå]|$)|SM-|suomen mestaruu", re.I)


def tier_letter(tier: str) -> str:
    """Metrixin tyyppiteksti PDGA-tasoksi: "A - PDGA" -> "A", "XM - PDGA" -> "XM"."""
    return (tier or "").split("-")[0].split()[0].upper() if (tier or "").strip() else ""


def is_big(row: "CompRow", names: tuple[str, ...] = BIG_NAMES) -> bool:
    """Iso kisa: korkea PDGA-taso, SM-kisa tai nimetty iso kisa."""
    if row.kind == Kind.PDGA and tier_letter(row.tier) in BIG_TIERS:
        return True
    name = row.name or ""
    return bool(_SM_RE.search(name)) or any(n.lower() in name.lower() for n in names if n)


_WEEKLY_RE = re.compile(r"viikkar|viikkokis|parikis", re.I)


def home_kind(row: "CompRow") -> str:
    """Kotiradan kisan ryhmä nettisivulla: "koti_pdga", "koti_viikkarit", "koti" (muu kisa) tai "" (ei näytetä).

    Metrixissä kisa ilman tyyppiä on yleensä porukan oma kierros (esim. "Aamun virkku"): se jätetään pois,
    ellei nimi kerro viikko-, pari-, SM- tai mestaruuskisasta.
    """
    if row.kind == Kind.PDGA:
        return "koti_pdga"
    if row.kind == Kind.PARIKISA or _WEEKLY_RE.search(row.name or ""):
        return "koti_viikkarit"
    return "koti" if (row.tier or "").strip() or is_big(row) or "mestaruu" in (row.name or "").lower() else ""


def category(row: "CompRow", home_course: str, home_region: str, names: tuple[str, ...] = BIG_NAMES) -> str | None:
    """Mihin kalenteriin kisa kuuluu: "koti", "isot", "pdga", "viikkarit" tai None (ei mihinkään)."""
    if not row.start_at or not event_id(row.id).removeprefix(EVENT_PREFIX):
        return None
    if is_home(row, home_course):
        return "koti"
    if is_big(row, names):
        return "isot"
    if row.kind == Kind.PDGA and row.region == home_region:
        return "pdga"
    if row.kind in (Kind.VIIKKOKISA, Kind.PARIKISA) and row.region == home_region:
        return "viikkarit"
    return None


def split(rows: list["CompRow"], home_course: str, home_region: str,
          names: tuple[str, ...] = BIG_NAMES) -> dict[str, list["CompRow"]]:
    """Kisat kalentereittain {"koti": [...], "pdga": [...], "isot": [...], "viikkarit": [...]}."""
    out: dict[str, list["CompRow"]] = {key: [] for key in CATEGORIES}
    for row in rows:
        key = category(row, home_course, home_region, names)
        if key:
            out[key].append(row)
    return out


async def load_groups(db, cfg, start: datetime, now: datetime) -> tuple[dict[str, list["CompRow"]], int]:
    """(kisat ryhmittäin, aikavälin kisoja tietokannassa yhteensä). Google-kalenterit ja nettisivun taulukko
    käyttävät samaa listaa. Yhteismäärä 0 = haku ei ole tuottanut mitään: silloin ei poisteta mitään."""
    # Kaikki aikavälin kisat ilman rajaa: kesällä niitä on yli tuhat, ja raja tyhjensi kalenterit.
    rows = await db.upcoming(start - timedelta(days=SERIES_DAYS), now + timedelta(days=cfg.calendar_days), limit=100_000)
    names = tuple(cfg.big_names)
    # Sarjan pääkisa peittäisi koko kesän: sen osakisat ovat kalenterissa omina kisoinaan. Kierrokset ja lohkot
    # pois vain, kun pääkisa itse tulee kalenteriin.
    events = [r for r in rows if not is_series(r) and category(r, cfg.home_course, cfg.home_region, names)]
    # Porukan oma kierros pois vasta tässä, jotta sen osakierros ei jää listalle ilman pääkisaa
    shown = [r for r in drop_rounds_from(events, start) if not is_home(r, cfg.home_course) or home_kind(r)]
    return (split(shown, cfg.home_course, cfg.home_region, names),
            sum(r.start_at >= start for r in rows))


def parse_calendars(spec: str) -> dict[str, str]:
    """"koti=abc@group.calendar.google.com,isot=def@…" -> {"koti": "abc@…", "isot": "def@…"}."""
    out = {}
    for part in (spec or "").split(","):
        key, _, value = part.partition("=")
        if key.strip().lower() in CATEGORIES and value.strip():
            out[key.strip().lower()] = value.strip()
    return out


def _title(row: "CompRow") -> str:
    """Kisan nimi ilman nuolia: "Ahonkylän viikkarit 2026 → Ahonkylän viikkarit #11" -> "Ahonkylän viikkarit #11"."""
    return comp_name(row.name) or row.name


def _description(row: "CompRow") -> str:
    lines = [row.kind.label + (f" ({row.tier})" if row.tier and row.kind == Kind.PDGA else "")]
    if row.max_players:
        lines.append(f"Paikkoja {row.max_players}")
    if row.reg_opens_at:
        lines.append(f"Ilmoittautuminen aukeaa {row.reg_opens_at.day}.{row.reg_opens_at.month}. klo {row.reg_opens_at:%H.%M}")
    lines.append(f"Ilmoittautuminen ja tiedot: {row.url}")
    if row.tjing_url:
        lines.append(f"Tjing: {row.tjing_url}")
    return "\n".join(lines)


def event_body(row: "CompRow", tz_name: str = "Europe/Helsinki") -> dict:
    """Googlen kalenteritapahtuma kisasta.

    Kellonajaton kisa (00.00) on koko päivän tapahtuma; monipäiväinen kisa kattaa kaikki päivänsä.
    Jos monipäiväisen kisan päättymisaikaa ei tiedetä, se on koko päivän tapahtuma ja alkamisaika on kuvauksessa.
    """
    start: datetime = row.start_at
    end: datetime | None = row.end_at if row.end_at and row.end_at > start else None
    timed = (start.hour, start.minute) != (0, 0)
    open_end = end is not None and end.date() > start.date() and (end.hour, end.minute) == (0, 0)
    if not timed or open_end:
        last = (end or start).date()
        when = {"start": {"date": start.date().isoformat()},
                "end": {"date": (last + timedelta(days=1)).isoformat()}}
    else:
        end = end if end and end.date() == start.date() else start + timedelta(hours=DEFAULT_HOURS)
        when = {"start": {"dateTime": start.isoformat(), "timeZone": tz_name},
                "end": {"dateTime": end.isoformat(), "timeZone": tz_name}}
        if row.end_at and row.end_at.date() > start.date():    # monipäiväinen kisa kellonajalla
            when["end"] = {"dateTime": row.end_at.isoformat(), "timeZone": tz_name}
    body = {
        "summary": _title(row),
        "location": ", ".join(p for p in (row.course, row.city) if p),
        "description": (f"Alkaa klo {start:%H.%M}\n" if timed and open_end else "") + _description(row),
        "source": {"title": "Disc Golf Metrix", "url": row.url},
        "transparency": "transparent",          # ei näy varattuna tilaajien omissa kalentereissa
        "status": "confirmed",
        **when,
    }
    body["extendedProperties"] = {"private": {"lakeusbot": "1", "hash": content_hash(body)}}
    return body


def content_hash(body: dict) -> str:
    """Tapahtuman sisällön tiiviste: tapahtumaa päivitetään vain, kun jokin muuttuu."""
    data = {k: v for k, v in body.items() if k != "extendedProperties"}
    return hashlib.sha1(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def plan(rows: list["CompRow"], existing: dict[str, dict], now: datetime,
         tz_name: str = "Europe/Helsinki") -> tuple[dict[str, dict], list[str]]:
    """Mitä kalenteriin tehdään: (lisättävät tai päivitettävät {tunnus: tapahtuma}, poistettavat tunnukset).

    `existing` = kalenterissa jo olevat botin tapahtumat {tunnus: Googlen tapahtuma}.
    Alkaneita tai menneitä tapahtumia ei poisteta (kalenteriin jää historia).
    """
    wanted = {event_id(r.id): event_body(r, tz_name) for r in rows}
    upserts = {eid: body for eid, body in wanted.items()
               if existing.get(eid, {}).get("extendedProperties", {}).get("private", {}).get("hash")
               != body["extendedProperties"]["private"]["hash"] or existing.get(eid, {}).get("status") == "cancelled"}
    deletes = []
    for eid, event in existing.items():
        if eid in wanted or event.get("status") == "cancelled":
            continue
        start = event.get("start", {})
        when = start.get("dateTime") or start.get("date")
        try:
            begun = datetime.fromisoformat(when) if "T" in (when or "") else None
            if begun is None and when:
                begun = datetime.fromisoformat(when + "T00:00:00").replace(tzinfo=now.tzinfo)
        except ValueError:
            begun = None
        if begun is not None and begun > now:
            deletes.append(eid)
    return upserts, deletes
