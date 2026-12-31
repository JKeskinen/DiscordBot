"""Ajastetut taustatehtävät ja automaattiset ilmoitukset.

| Tehtävä              | Milloin (oletus)     | Mitä tekee                                                |
|----------------------|----------------------|-----------------------------------------------------------|
| fetch_competitions   | kerran päivässä klo 3| hakee Metrixistä kisalistat ja kisasivut (ilmoittautumis- |
|                      | (FETCH_TIME)         | ajat, paikat, luokat), yksi haku 10 sekunnissa. Muulloin  |
|                      |                      | kisalistoja ja -sivuja EI haeta. Ei lähetä viestejä.      |
| morning_announcements| joka päivä klo 10.00 | tekstiviestit: "rekisteröinti aukeaa pian" (REG_SOON_DAYS |
|                      | (ANNOUNCE_HOUR)      | = 7 pv ennen). Ti ja pe (ANNOUNCE_DAYS) myös uudet kisat  |
|                      |                      | ja vähissä olevat paikat.                                 |
| registration_opened  | 15 min välein        | "Rekisteröityä voit näihin kilpailuihin" heti kun         |
|                      |                      | ilmoittautuminen aukeaa. Vain tietokannasta, EI verkkoa.  |
| refresh_results      | kerran päivässä      | hakee pelattujen viikkareiden ja PDGA-kisojen tulokset,   |
|                      | klo 21.30            | kirjaa seuran pelaajien tulokset pistekisaan. Voitoista   |
|                      | (RESULTS_HOUR/MINUTE)| ja holareista pieni viesti tuloskanavalle. Kesken oleva   |
|                      |                      | kisa ja puuttuvat tulokset yritetään seuraavana iltana    |
|                      |                      | uudelleen (enintään 5 vrk). Lopuksi pelanneiden seuran    |
|                      |                      | jäsenten Metrix-ratingit (1 haku/pelaaja, 3 s välein).    |
|                      |                      | Bagtagit vaihtuvat tuloksista (bagtag.py, ei verkkoa).    |
| refresh_club_members | kerran päivässä klo 3| seuran Metrix-jäsenlista ja CLUB-roolit. Maanantaisin     |
|                      |                      | lisäksi kaikkien jäsenten Metrix-ratingit (3 s välein).   |
|                      |                      | Käynnistyksessä heti, jos edellisestä on yli vuorokausi.  |
| refresh_discs        | KERRAN PÄIVÄSSÄ      | kaikki PDGA-haut: kiekkolista (uudet kiekot ja niiden     |
|                      | (klo PDGA_HOUR)      | kuvat) ja linkitettyjen pelaajien PDGA-profiilit. Jos     |
|                      |                      | PDGA ei vastaa, yritetään tunnin päästä (max 3 kertaa).   |
| nightly_backup       | joka yö klo 4        | tietokannan varmuuskopio data/varmuuskopiot/ (14 uusinta) |

Päivittäistä koostetta (sama lista joka aamu) ei ole: uusista kisoista ilmoitetaan kerran
otsikolla "Uudet kisat", ja koko listan saa komennolla /kisat.

Metrixin kisasivustoa ei siis "haistella" jatkuvasti: kisat haetaan kerran yössä,
ja ilmoittautumisten avautumiset lasketaan tallennetuista ajoista. Jos botti on ollut
kiinni hakuhetkellä tai tietokanta on tyhjä, haku tehdään käynnistyksen yhteydessä.

Ensimmäisellä käynnistyksellä (tyhjä tietokanta) kaikki tallennetaan hiljaa,
ettei kanavalle tule satoja vanhoja ilmoituksia.

Jokainen tehtävä on myös kutsuttavissa käsin (esim. `/paivita`).

PDGA:n palveluihin (pdga.com, api.pdga.com) saa tehdä hakuja vain KERRAN PÄIVÄSSÄ
(PDGA:n vaatimus 5.12.2026). Viimeisimmän haun päivä tallennetaan tietokantaan
(`pdga.last_run`), joten uudelleenkäynnistyskään ei aiheuta uutta hakua. Komennot
/pdga ja /kiekko näyttävät vain tallennettuja tietoja.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from datetime import time as dtime
from typing import TYPE_CHECKING

from discord.ext import commands, tasks

from . import news_rules, schedule as sched
from . import formatting as fmt
from .cogs.site import kick as kick_site
from .models import Kind
from .scoring import ClubResult
from .services import metrix_lists, pdga_cache, pdga_discs
from .services.metrix_lists import LAST_FETCH_KEY, LAST_PDGA_FETCH_KEY
from .services.metrix_club import fetch_club_members
from .services.http import FetchError
from .services.metrix_competition import parse_competition_page
from .news_rules import announceable, on_podium
from .services.metrix_results import fetch_end_date, fetch_results, fetch_results_with_rounds, in_progress
from . import bagtag, dbfiles, records
from .names import player_name
from .calendar_sync import category
from .config import WEEKDAY_NAMES
from .complist import SERIES_DAYS, drop_event_rounds, is_home_weekly
from .records import RecordNews
from .weekly_report import clean_title

if TYPE_CHECKING:
    from .bot import LakeusBot
    from .db import CompRow

CLUB_MEMBERS_HOUR = 3   # seuran Metrix-jäsenlista haetaan kerran yössä tähän aikaan
BACKUP_HOUR = 4          # tietokannan varmuuskopio joka yö (dbfiles.py)
CLUB_RATINGS_WEEKDAY = 0   # maanantaina jäsenlistan jälkeen haetaan kaikkien jäsenten ratingit
log = logging.getLogger(__name__)

DETAILS_HORIZON_DAYS = 120       # kuinka pitkälle eteenpäin kisasivuja tarkistetaan
DETAILS_RECHECK_S = 12 * 3600    # samaa kisasivua ei haeta uudelleen 12 tunnin sisällä
ENDS_PER_RUN = 50                # loppupäiviä haetaan enintään näin monta yhdellä hakukerralla
ENDS_RECHECK_DAYS = 14           # sama loppupäivä tarkistetaan uudelleen aikaisintaan näin monen päivän päästä
ENDS_MAX_FAILURES = 3            # näin monta epäonnistunutta hakua peräkkäin: Metrix ei vastaa, yritetään ensi kerralla
ENDS_RUNNING_DAYS = 7            # näin monta päivää sitten alkanut kisa voi olla vielä käynnissä
DETAILS_PER_RUN = 300            # kisasivuja enintään ilmoituspäivän yönä (muina öinä vain uudet kisat)
MANUAL_DETAILS = 100             # kisasivuja enintään /paivita-komennolla
LATE_OPEN_S = 13 * 3600          # yöllä löytynyt, illalla tai yöllä auennut ilmoittautuminen kerrotaan vasta aamulla
METRIX_PAUSE_S = 10              # yöhaun tauko kahden Metrix-haun välissä (s)
MANUAL_PAUSE_S = 3               # sama, kun ylläpitäjä hakee komennolla /paivita (vastaus 15 minuutissa)
MANUAL_ENDS = 20                 # loppupäiviä enintään /paivita-komennolla, loput yöllä
LAST_ANNOUNCE_KEY = "competitions.last_announce"   # milloin uudet kisat viimeksi ilmoitettiin aamulla
LAST_CLUB_KEY = "club.last_run"   # seuran jäsenlistan viimeisin onnistunut haku
CLUB_CATCHUP_HOURS = 24           # käynnistyksessä haetaan heti, jos edellisestä on näin kauan
PROFILE_DELAY_S = 3              # tuntemattomien palkintosijoittuneiden profiilihakujen väli (s)
SPOTS_LEVELS = (50, 25, 10, 5)   # paikkahälytysten rajat (% paikoista jäljellä)
# "Uudet kisat" -viestin viimeinen rivi: komento, jolla saa koko listan (kanavittain).
FULL_LIST_COMMANDS = {
    "pdga": "/kisat tyyppi:PDGA alue:Koko Suomi",
    "weekly": "/kisat tyyppi:Viikkokisat alue:{region}",
    "home": "/kisat alue:{region}",
}


def spots_level(remaining: int, max_players: int) -> int | None:
    """Pienin raja, jonka alle paikkamäärä on pudonnut. Esim. 8/100 jäljellä -> 10."""
    if max_players <= 0 or remaining <= 0:
        return None
    pct = 100 * remaining / max_players
    hit = [lvl for lvl in SPOTS_LEVELS if pct <= lvl]
    return min(hit) if hit else None


class Jobs(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        self.fetch_competitions.change_interval(time=cfg.fetch_time.replace(tzinfo=cfg.timezone))
        self.morning_announcements.change_interval(
            time=dtime(cfg.announce_hour, cfg.announce_minute, tzinfo=cfg.timezone)
        )
        self.refresh_results.change_interval(time=dtime(cfg.results_hour, cfg.results_minute, tzinfo=cfg.timezone))
        self.refresh_club_members.change_interval(time=dtime(CLUB_MEMBERS_HOUR, 0, tzinfo=cfg.timezone))
        self.nightly_backup.change_interval(time=dtime(BACKUP_HOUR, 0, tzinfo=cfg.timezone))
        self._lists_lock = asyncio.Lock()
        self.metrix_lock = asyncio.Lock()     # yön kisahaku, jäsenlista ja /paivita-haut eivät ole käynnissä yhtä aikaa
        self._pdga_lock = asyncio.Lock()

    def _loops(self) -> tuple:
        return (
            self.fetch_competitions, self.morning_announcements, self.registration_opened,
            self.refresh_results, self.refresh_discs, self.refresh_club_members, self.nightly_backup,
        )

    def schedule(self, now: datetime) -> list[sched.Entry]:
        """Ajastetut haut ja ilmoitukset /tila-komentoa varten."""
        cfg = self.bot.config
        days = " ja ".join(WEEKDAY_NAMES[d] for d in cfg.announce_days)
        return [
            ("Kisahaku Metrixistä", sched.next_at(now, cfg.fetch_time.hour, cfg.fetch_time.minute)),
            (f"Uudet kisat ja vähät paikat ({days})",
             sched.next_at(now, cfg.announce_hour, cfg.announce_minute, sched.weekdays(*cfg.announce_days))),
            ("Pian aukeavat ilmoittautumiset", sched.next_at(now, cfg.announce_hour, cfg.announce_minute)),
            ("Tulokset Metrixistä", sched.next_at(now, cfg.results_hour, cfg.results_minute)),
            ("Seuran jäsenlista (ma myös ratingit)", sched.next_at(now, CLUB_MEMBERS_HOUR)),
            ("Tietokannan varmuuskopio", sched.next_at(now, BACKUP_HOUR)),
            ("PDGA-haku (kerran päivässä)", sched.next_at(now, cfg.pdga_hour)),
            ("Auenneet ilmoittautumiset (tietokannasta, ei verkkohakua)", self.registration_opened.next_iteration),
        ]

    async def cog_load(self) -> None:
        for loop in self._loops():
            loop.start()

    async def cog_unload(self) -> None:
        for loop in self._loops():
            loop.cancel()

    # ------------------------------------------------------------------ #
    # 1. Haku Metrixistä (kerran yössä)
    # ------------------------------------------------------------------ #
    async def update_competitions(self, pause: float = METRIX_PAUSE_S, ends: int = ENDS_PER_RUN) -> tuple[int, int]:
        """Hakee kaikki kisalistat ja tallentaa ne. Palauttaa (kisoja yhteensä, uusia).

        Uusia kisoja ei ilmoiteta tässä, vaan seuraavassa aamun julkaisussa (ti ja pe klo 10).
        """
        cfg = self.bot.config
        async with self._lists_lock:
            now = self.bot.now()
            sources = metrix_lists.build_sources(
                cfg.country, cfg.watched_regions, cfg.pdga_lookahead_days, cfg.area_lookahead_days, cfg.finland_lookahead_days,
                cfg.home_region,
            )
            report = await metrix_lists.fetch_all(self.bot.http_client, sources, now.date(), cfg.timezone, pause)
            if not report.competitions:
                log.warning("Metrix ei palauttanut kisoja (epäonnistuneet lähteet: %s)", report.failed_sources)
                return 0, 0
            first_run = await self.db.count_competitions() == 0
            silent = first_run and not cfg.announce_on_first_run
            new_ids = await self.db.upsert_competitions(report.competitions, now, mark_announced=silent)
            await self.db.set_setting(LAST_FETCH_KEY, now.isoformat())
            if "sfl" in report.found_sources:
                await self.db.set_setting(LAST_PDGA_FETCH_KEY, now.isoformat())
            log.info("Kisalistat päivitetty: %d kisaa, %d uutta", len(report.competitions), len(new_ids))
            await self.update_end_dates(ends, pause)
            return len(report.competitions), len(new_ids)

    async def update_end_dates(self, limit: int = ENDS_PER_RUN, pause: float = METRIX_PAUSE_S) -> int:
        """Hakee monipäiväisten kisojen viimeisen päivän, kun kisalista antoi vain alkupäivän. Palauttaa haettujen määrän.

        Mukana ovat kalenterien ja nettisivun kisat sekä PDGA-kisat. Kalenterien kisat haetaan ensin.
        """
        cfg, now = self.bot.config, self.bot.now()
        rows = await self.db.needs_end(now - timedelta(days=ENDS_RUNNING_DAYS), now + timedelta(days=cfg.calendar_days),
                                       now - timedelta(days=ENDS_RECHECK_DAYS))
        shown = [r for r in rows if category(r, cfg.home_course, cfg.home_region, tuple(cfg.big_names))]
        ids = {r.id for r in shown}
        todo = shown + [r for r in rows if r.kind is Kind.PDGA and r.id not in ids]
        # Viikkosarjan osakisa on lähes aina yhden päivän kisa, joten ne tarkistetaan viimeisenä.
        todo.sort(key=lambda r: r.kind is not Kind.PDGA and "→" in r.name)
        done = failures = 0
        for row in [r for r in todo if not records.is_round(r.name)][:limit]:     # kierros on aina yksi päivä
            try:
                last = await fetch_end_date(self.bot.http_client, row.id)
            except (FetchError, ValueError) as exc:
                log.warning("Kisan %s loppupäivän haku epäonnistui: %s", row.id, exc)
                failures = failures + 1 if isinstance(exc, FetchError) else 0
                if failures >= ENDS_MAX_FAILURES:
                    break
                await asyncio.sleep(pause)
                continue
            failures = 0
            end = datetime.combine(last, dtime(), cfg.timezone) if last and last > row.start_at.date() else None
            await self.db.save_end(row, end, now)
            done += 1
            await asyncio.sleep(pause)
        return done

    async def update_details(self, limit: int = DETAILS_PER_RUN, pause: float = METRIX_PAUSE_S,
                             recheck_s: int | None = DETAILS_RECHECK_S) -> int:
        """Hakee kisasivuja ja tallentaa ilmoittautumis- ja paikkatiedot. Palauttaa haettujen määrän.

        `recheck_s` None = vain sivut, joita ei ole haettu kertaakaan.
        """
        now = self.bot.now()
        todo = await self.db.needs_details(
            now, now + timedelta(days=DETAILS_HORIZON_DAYS), int(now.timestamp()) if recheck_s is None else recheck_s,
            limit, self.bot.config.watched_regions
        )
        done = 0
        for row in todo:
            try:
                page = parse_competition_page(await self.bot.http_client.get_text(row.url), self.bot.config.timezone)
            except FetchError as exc:
                log.warning("Kisasivun %s haku epäonnistui: %s", row.id, exc)
                await asyncio.sleep(pause)
                continue
            await self.db.save_details(row.id, page.details, page.classes, now)
            done += 1
            await asyncio.sleep(pause)
        return done

    async def fetch_all(self) -> tuple[int, int, int]:
        """Koko haku: kisalistat ja kisasivut. Ei lähetä viestejä. Palauttaa (kisoja, uusia, kisasivuja)."""
        async with self.metrix_lock:
            total, new = await self.update_competitions()
            # Paikkatilanne päivitetään ilmoituspäivän yönä. Muina öinä haetaan vain uusien kisojen sivut.
            recheck = DETAILS_RECHECK_S if await self.is_announce_day() else None
            pages = await self.update_details(recheck_s=recheck)
        kick_site(self.bot, "kisat", "pdga")   # uudet kisat ja paikkatilanne myös nettisivuille
        return total, new, pages

    async def needs_catchup(self) -> bool:
        """Pitääkö hakea heti: hakua ei ole tehty koskaan tai viimeisin yöhaku jäi väliin (botti oli kiinni)."""
        now, at = self.bot.now(), self.bot.config.fetch_time
        slot = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
        if slot > now:
            slot -= timedelta(days=1)
        try:
            return datetime.fromisoformat(await self.db.get_setting(LAST_FETCH_KEY) or "") < slot
        except ValueError:
            return True

    @tasks.loop(time=dtime(3, 0))
    async def fetch_competitions(self) -> None:
        """Kisat haetaan kerran päivässä (FETCH_TIME, oletus klo 3)."""
        try:
            await self.fetch_all()
        except Exception:
            log.exception("Kisojen haku epäonnistui")

    # ------------------------------------------------------------------ #
    # 2. Tekstimuotoiset ilmoitukset: uudet kisat ja ilmoittautumiset
    # ------------------------------------------------------------------ #
    async def _to_announce(self, now: datetime) -> list["CompRow"]:
        """Ilmoittamatta olevat kisat.

        Oman maakunnan viikkarit haetaan koko kaudeksi kalenteria varten, mutta ilmoitetaan vasta lähempänä.
        Raja on keskiyö, jotta saman päivän kierrokset käsitellään yhdessä.
        """
        far = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=self.bot.config.area_lookahead_days + 2)
        return [r for r in await self.db.unannounced() if r.kind is Kind.PDGA or r.start_at is None or r.start_at < far]

    async def announce_new_competitions(self) -> int:
        """Ilmoittaa uudet PDGA-kisat (koko Suomi) ja oman maakunnan viikko- ja parikisat.

        Palauttaa ilmoitettujen kisojen määrän. Jos ilmoittautuminen on jo auki tai aukeaa
        REG_SOON_DAYS päivän sisällä, se näkyy rivillä, eikä samasta kisasta tule erillistä
        "aukeaa pian"- tai "voit rekisteröityä" -viestiä.
        """
        now = self.bot.now()
        all_rows = await self._to_announce(now)
        # Monikierroksisen kisan kierrokset ("Kinkkukisa → Round 1") merkitään hiljaa: pääkisa riittää.
        allowed = await announceable(self.db, all_rows, self.bot.config.home_course)
        rows = await self._without_event_rounds(allowed, new_only=True)
        pdga = [r for r in rows if r.kind is Kind.PDGA and r.start_at and r.start_at > now]
        weekly = [
            r for r in rows
            if r.kind in (Kind.VIIKKOKISA, Kind.PARIKISA) and r.region == self.bot.config.home_region
            and r.start_at and r.start_at > now
        ]
        sent: list["CompRow"] = []
        region = self.bot.config.home_region
        if pdga and await self._send_text("pdga", fmt.new_competitions_text(pdga, now, FULL_LIST_COMMANDS["pdga"])):
            sent += pdga
        # Kotiradan viikkarit myös kotiradan kanavalle (esim. #ahonkylän-kilpailut).
        home = [r for r in weekly if self._is_home(r)]
        home_sent = bool(home) and await self._send_text(
            "home", fmt.new_competitions_text(home, now, FULL_LIST_COMMANDS["home"].format(region=region)))
        if weekly and await self._send_text(
                "weekly", fmt.new_competitions_text(weekly, now, FULL_LIST_COMMANDS["weekly"].format(region=region))):
            sent += weekly
        elif home_sent:
            sent += home
        await self.db.mark([r.id for r in sent], "announced")
        soon_limit = now + timedelta(days=self.bot.config.reg_soon_days)
        await self.db.mark([r.id for r in sent if r.reg_opens_at and r.reg_opens_at <= soon_limit], "reg_soon_notified")
        await self.db.mark([r.id for r in sent if r.reg_opens_at and r.reg_opens_at <= now], "reg_open_notified")
        # Muut (menneet, muiden maakuntien viikkarit) merkitään hiljaa käsitellyiksi.
        posted = {r.id for r in pdga + weekly}
        # Muualla pelattava kisa jää odottamaan: siitä kerrotaan, jos jäsen ilmoittautuu myöhemmin.
        rules = await news_rules.load(self.db)
        waiting = {r.id for r in all_rows if r.id not in {x.id for x in allowed} and not rules.row_blocked(r)
                   and r.region == region and r.start_at and r.start_at > now}
        rest = [r.id for r in all_rows if r.id not in posted | waiting]
        if rest:
            await self.db.mark(rest, "announced")
        return len(sent)

    async def announce_registrations_soon(self) -> int:
        """"Rekisteröinti aukeaa pian": kisat, joiden ilmoittautuminen aukeaa REG_SOON_DAYS päivän sisällä."""
        rows = await self.db.registrations_soon_unnotified(self.bot.now(), self.bot.config.reg_soon_days * 86400)
        return await self._announce_grouped(rows, fmt.reg_soon_text, "reg_soon_notified")

    async def announce_registrations_open(self) -> int:
        """"Rekisteröityä voit näihin kilpailuihin": juuri auenneet ilmoittautumiset.

        Yöhaku voi löytää jo aiemmin auenneen ilmoittautumisen. Se kerrotaan vasta aamulla (ANNOUNCE_HOUR).
        """
        now, morning = self.bot.now(), self.bot.config.announce_hour
        age = 1800 if now.hour < morning else LATE_OPEN_S if now.hour == morning else 6 * 3600
        rows = await self.db.registrations_opened_unnotified(now, age)
        return await self._announce_grouped(rows, fmt.reg_open_text, "reg_open_notified")

    async def _without_event_rounds(self, rows: list["CompRow"], new_only: bool = False) -> list["CompRow"]:
        """Jättää pois monikierroksisen kisan kierrokset ja lohkot, joiden pääkisa on listalla tai tietokannassa.

        Jos pääkisaa ei ole lainkaan, tapahtuma ilmoitetaan sen päivän ensimmäisellä kierroksella.
        """
        mains = []       # lohkot tulevat Metrixiin usein vasta pääkisan ilmoittamisen jälkeen
        for r in rows:
            parts = [p.strip() for p in r.name.split("→")]
            if r.start_at is None or len(parts) < 2 or records.is_round(r.name):
                continue
            for i in range(1, len(parts)):
                mains.append(await self.db.find_by_name(" → ".join(parts[:i]), r.start_at - timedelta(days=SERIES_DAYS),
                                                        r.start_at + timedelta(days=2)))
        out = []
        for r in drop_event_rounds(rows, also=[m for m in mains if m is not None]):
            if r.start_at is not None and records.is_round(r.name):
                day = r.start_at.replace(hour=0, minute=0, second=0, microsecond=0)
                from .services.competition_day import ROUND_GAP_DAYS
                parent = await self.db.find_by_name(records.round_base(r.name), day - timedelta(days=ROUND_GAP_DAYS),
                                                    day + timedelta(days=1))
                if parent is not None and parent.id != r.id:
                    continue
                if new_only:
                    # Uudet kisat: saman päivän toinen kierros on jo ilmoitettu aiemmin, joten ei uudestaan.
                    listed = {x.id for x in rows}
                    same_day = await self.db.rounds_named(records.round_base(r.name), day, day + timedelta(days=1))
                    if any(x.id != r.id and x.id not in listed for x in same_day):
                        continue
            out.append(r)
        return out

    async def _announce_grouped(self, rows: list["CompRow"], formatter, column: str) -> int:
        """Lähettää kisat yhtenä viestinä kanavittain (PDGA / viikkarit / kotirata) ja merkitsee ne.

        Monikierroksisen kisan kierroksista ei ilmoiteta erikseen (pääkisa riittää), vaan ne merkitään hiljaa.
        """
        listed = {r.id for r in await announceable(self.db, await self._without_event_rounds(rows), self.bot.config.home_course)}
        followed = [r for r in rows if r.id in listed and self._is_followed(r)]
        ignored = [r.id for r in rows if r.id not in {f.id for f in followed}]
        if ignored:
            await self.db.mark(ignored, column)
        sent: set[str] = set()
        for channel in ("pdga", "weekly"):
            group = [r for r in followed if self._channel_for(r) == channel]
            if group and await self._send_text(channel, formatter(group)):
                sent.update(r.id for r in group)
        home = [r for r in followed if self._is_home(r)]
        if home and await self._send_text("home", formatter(home)):
            sent.update(r.id for r in home)
        if sent:
            await self.db.mark(sorted(sent), column)
        return len(sent)

    async def _send_text(self, key: str, messages: list[str]) -> bool:
        """Lähettää tekstiviestit kanavalle. True, jos kaikki menivät perille."""
        ok = True
        for text in messages:
            ok = await self.bot.send_to(key, content=text) and ok
        return ok

    async def announce_low_spots(self) -> None:
        """Hälyttää, kun kisan vapaat paikat putoavat alle 50/25/10/5 %."""
        alerts: list["CompRow"] = []
        found = await self.db.spots_alert_candidates(self.bot.now())
        shown = {r.id for r in await announceable(self.db, [r for r, _ in found], self.bot.config.home_course)}
        for row, last_level in found:
            if row.id not in shown:
                continue
            level = spots_level(row.remaining or 0, row.max_players or 0)
            if level is not None and (last_level is None or level < last_level):
                alerts.append(row)
                await self.db.mark([row.id], "spots_alert_level", level)
        if alerts:
            alerts.sort(key=lambda r: (r.remaining or 0) / (r.max_players or 1))
            pages = fmt.paginate("Vähiin käyvät paikat näissä kisoissa!", [fmt.spots_line(r) for r in alerts], fmt.WARNING)
            await self.bot.send_to("spots", embeds=pages)

    def _is_followed(self, row: "CompRow") -> bool:
        """Ilmoitetaanko tästä kisasta: PDGA-kisat aina, muut vain omasta maakunnasta."""
        return row.kind is Kind.PDGA or row.region == self.bot.config.home_region

    def _is_home(self, row: "CompRow") -> bool:
        """Kotiradan viikko- tai parikisa (HOME_COURSE)."""
        return is_home_weekly(row, self.bot.config.home_course)

    @staticmethod
    def _channel_for(row: "CompRow") -> str:
        return "pdga" if row.kind is Kind.PDGA else "weekly"

    async def is_announce_day(self) -> bool:
        """Ilmoitetaanko tänään uudet kisat: ilmoituspäivä (ANNOUNCE_DAYS) tai edellinen ilmoituspäivä jäi väliin."""
        days, now = self.bot.config.announce_days, self.bot.now()
        if now.weekday() in days:
            return True
        previous = now.date() - timedelta(days=min((now.weekday() - d) % 7 for d in days))
        last = await self.db.get_setting(LAST_ANNOUNCE_KEY)
        return bool(last) and datetime.fromisoformat(last).date() < previous

    @tasks.loop(time=dtime(10, 0))
    async def morning_announcements(self) -> None:
        """Klo 10: lähipäivinä aukeavat ilmoittautumiset, ti ja pe myös uudet kisat ja vähissä olevat paikat."""
        try:
            if await self.is_announce_day():
                async with self.metrix_lock:       # käynnistyksessä alkanut haku ensin loppuun
                    await self.announce_new_competitions()
                    await self.announce_low_spots()
                now = self.bot.now()
                if not await announceable(self.db, await self._to_announce(now), self.bot.config.home_course):     # jos viesti ei mennyt perille, yritetään huomenna uudelleen
                    await self.db.set_setting(LAST_ANNOUNCE_KEY, now.isoformat())
            await self.announce_registrations_soon()
        except Exception:
            log.exception("Aamun kisailmoitukset epäonnistuivat")

    @tasks.loop(minutes=15)
    async def registration_opened(self) -> None:
        """Tarkistaa tietokannasta (ei verkosta), onko jonkin kisan ilmoittautuminen auennut."""
        try:
            await self.announce_registrations_open()
        except Exception:
            log.exception("Ilmoittautumisilmoitus epäonnistui")

    # ------------------------------------------------------------------ #
    # 3. Tulokset (teksti viikkokanavalle, videot ja onnittelut tuloskanavalle)
    # ------------------------------------------------------------------ #
    async def update_results(self) -> int:
        """Hakee pelattujen kisojen tulokset (lähimaakuntien viikkarit ja PDGA-kisat).

        Palauttaa löytyneiden tulosten määrän.
        """
        now = self.bot.now()
        found = 0
        rules = await news_rules.load(self.db)
        members = await self.db.club_member_ids()
        played: set[str] = set()   # seuran jäsenet, joiden tulokset löytyivät (ratingit päivitetään lopuksi)
        for row in await self.db.needs_results(now, self.bot.config.watched_regions):
            rounds: list[str] = []
            try:
                results, rounds = await fetch_results_with_rounds(self.bot.http_client, row.id)
            except (FetchError, ValueError) as exc:
                log.warning("Tulosten haku epäonnistui (%s): %s", row.id, exc)
                results = None
            await self.db.mark([row.id], "results_checked_at", int(now.timestamp()))
            if results is not None and rules.blocked(row.name, results.metrix_type, row.kind):
                await self.db.mark([row.id], "results_posted")   # harjoitus tai hupikisa: ei julkaisuja, arkistoa eikä pisteitä
                continue
            round_news = await self._archive_rounds(row, rounds, now) if rounds else []
            for news in round_news:
                await self.bot.send_to("results", content=news)
            if results is None:
                if rounds and all([await self.db.is_archived(r) for r in rounds]):
                    await self.db.mark([row.id], "results_posted")   # kierrokset on arkistoitu
                    await self._bagtag(row, None, rounds, now)
                continue
            found += 1
            played.update(r.metrix_id for r in results.rows if r.metrix_id in members)
            if in_progress(results, now.date()):
                # Joku pelaa vielä (väyliä heittämättä): ei tallenneta eikä julkaista keskeneräistä,
                # vaan yritetään seuraavana iltana uudelleen.
                log.info("Kisa %s on vielä kesken, tulokset haetaan myöhemmin", row.id)
                continue
            event_round = await self.is_event_round(row, results.name)
            if not event_round:
                await self.db.save_results(results, now)
            if event_round:
                # Monikierroksisen kisan kierros omana kisanaan listalla: vain arkistoon (rataennätys).
                # Seurapisteet, onnittelut, tulosjulkaisut ja bagtagit tulevat pääkisan yhteistuloksesta
                # (tai yön seurapisteajosta kierrosten yhteistuloksella, jos pääkisaa ei ole listalla).
                # Tuloksia ei tallenneta tuloslistoihin (/tulokset), ettei kierroksen sijoja näytetä kisan sijoina.
                news = None if await self.db.is_archived(row.id) else await self._archive(row, results, now)
                await self.db.mark([row.id], "results_posted")
                if news and (news.new or news.tied):
                    await self.bot.send_to("results", content=f"{clean_title(results.name or row.name)}: {news.line}")
                continue
            # Kierroksista laskettua yhteistulosta ei arkistoida: kierrokset on jo arkistoitu erikseen.
            news = await self._archive(row, results, now) if results.rounds == 1 else None
            await self.db.mark([row.id], "results_posted")
            await self._bagtag(row, results, rounds, now)
            await self._record_club_results(row, results, members)
            social = self.bot.get_cog("Social")
            home_weekly = social is not None and social.is_home_weekly(row)
            if home_weekly:   # kotiradan viikkarin raportti Discordiin, Instagramiin ja Facebook-sivulle
                try:
                    await social.publish_weekly_results(row, results)
                except Exception:
                    log.exception("Viikkariraportin julkaisu epäonnistui (%s)", row.id)
            elif (row.region == self.bot.config.home_region and row.kind is not Kind.PDGA
                    and (not news_rules.is_away(row.name, row.course, row.kind, self.bot.config.home_course) or on_podium(results, members))):
                try:
                    await self.bot.send_to("weekly", embeds=[fmt.results_embed(row, results, members)])
                except Exception:                        # yhden kisan virhe ei estä muiden tulosten julkaisua
                    log.exception("Kisan tulosten julkaisu epäonnistui (%s)", row.id)
            if drafts := self.bot.get_cog("NewsDrafts"):     # kotiradan viralliset kisat: uutisluonnos ylläpidolle
                try:
                    await drafts.add(row)
                except Exception:
                    log.exception("Uutisluonnosta ei saatu jonoon (%s)", row.id)
            if news and (news.new or news.tied) and not home_weekly:
                # kotiradan viikkarin raportissa ennätys on jo mukana (weekly_report.py)
                await self.bot.send_to("results", content=f"{clean_title(results.name or row.name)}: {news.line}")
            await asyncio.sleep(1)
        if played and self.bot.metrix is not None:
            await self.update_ratings(played)
        return found

    async def update_ratings(self, metrix_ids: set[str] | list[str], delay: float = 3.0) -> int:
        """Hakee pelaajien Metrix-ratinghistorian ja tallentaa sen (player_stats.py).

        Yksi kevyt haku pelaajaa kohden, `delay` sekuntia väliä. Kutsutaan tulosten haun
        jälkeen niille seuran jäsenille, jotka pelasivat. Palauttaa onnistuneiden määrän.
        """
        done = 0
        for i, metrix_id in enumerate(sorted(metrix_ids)):
            if i:
                await asyncio.sleep(delay)
            points = await self.bot.metrix.fetch_rating_history(metrix_id)
            if points:
                await self.db.save_ratings(metrix_id, points)
                done += 1
        log.info("Ratingit päivitetty: %d / %d pelaajaa", done, len(metrix_ids))
        return done

    async def _archive_rounds(self, row: "CompRow", round_ids: list[str], now, limit: int = 6) -> list[str]:
        """Monikierroksisen kisan kierrokset arkistoon (esim. seuranmestaruus). Palauttaa ennätysrivit.

        Jokainen kierros haetaan vain kerran (arkistoidut ohitetaan), enintään `limit` kierrosta.
        Sarjan (esim. viikkarisarjan) osakisoja ei haeta: ne ovat kisalistalla omina kisoinaan.
        """
        if len(round_ids) > limit:
            return []
        lines = []
        for rid in round_ids:
            if await self.db.is_archived(rid):
                continue
            await asyncio.sleep(2)
            try:
                res = await fetch_results(self.bot.http_client, rid)
            except (FetchError, ValueError) as exc:
                log.warning("Kierroksen tulosten haku epäonnistui (%s): %s", rid, exc)
                continue
            if res is None or in_progress(res, now.date()) or records.is_practice(res.metrix_type, res.name):
                continue                       # kesken olevaa kierrosta ei arkistoida (haetaan uudelleen myöhemmin)
            news = await self._archive(row, res, now)
            if news and (news.new or news.tied):
                lines.append(f"{clean_title(res.name or row.name)}: {news.line}")
        return lines

    async def _bagtag(self, row: "CompRow", results, rounds: list[str], now) -> None:
        """Bagtagien vaihto kisan tuloksista (bagtag.py). Monikierroksisessa kisassa yhteistulos."""
        if row.kind is Kind.PARIKISA or (results is not None and results.metrix_type in records.METRIX_TYPE_DOUBLES):
            return
        if await self.is_event_round(row, results.name if results else ""):
            # Monikierroksisen kisan kierros: tagit vaihtuvat vain pääkisan yhteistuloksesta, ei kierroksittain.
            return
        try:
            played_on = (results.date if results else "") or (
                row.start_at.date().isoformat() if row.start_at else now.date().isoformat())
            name = clean_title((results.name if results else "") or row.name)
            archived = rounds and all([await self.db.is_archived(r) for r in rounds])
            if archived:
                totals = await self.db.round_totals(rounds)
                entries_for = lambda members, tags, ratings: bagtag.entries_from_totals(totals, members, tags, ratings)
            elif results is not None:
                entries_for = lambda members, tags, ratings: bagtag.entries_from_rows(
                    results.rows, results.holes, members, tags, ratings)
            else:
                return
            # Kierrokset merkitään samalla käsitellyiksi (ei vaihtoa myöhemmin yksittäisestä kierroksesta).
            text = await bagtag.process(self.db, ",".join([row.id, *rounds]), name, played_on, entries_for)
            if text:
                await self.bot.send_to("results", content=text)
        except Exception:
            log.exception("Bagtagien päivitys epäonnistui (%s)", row.id)

    async def is_event_round(self, row: "CompRow", name: str = "") -> bool:
        """Onko kisalistan rivi monikierroksisen kisan kierros (eikä viikkosarjan osakisa).

        Nimi on kierroksen muotoa ("X → Kierros 1", "X → 2. Kierros") ja lisäksi joko pääkisa X on
        kisalistalla lähipäivinä tai X:llä on toinen kierros samana päivänä. Viikkosarjan osakisa
        ("Marttilan ledikisat 2026-2027 → 5. Kierros") ei täytä kumpaakaan: sarjan pääkisa alkaa
        kauden alussa, ja osakisat ovat eri päivinä.
        """
        name = name or row.name
        if not records.is_round(name) or row.start_at is None:
            return False
        base = records.round_base(name)
        day = row.start_at.replace(hour=0, minute=0, second=0, microsecond=0)
        from .services.competition_day import ROUND_GAP_DAYS
        parent = await self.db.find_by_name(base, day - timedelta(days=ROUND_GAP_DAYS), day + timedelta(days=1))
        if parent is not None and parent.id != row.id:
            return True
        same_day = await self.db.rounds_named(base, day, day + timedelta(days=1))
        return any(r.id != row.id for r in same_day)

    async def bagtag_from_rounds(self, name: str, round_ids: list[str], played_on: str) -> None:
        """Bagtagit monikierroksisen kisan kierrosten yhteistuloksesta, kun pääkisaa ei ole kisalistalla.

        Vaatii, että kaikki kierrokset on arkistoitu. Kisa käsitellään vain kerran (ensimmäisen kierroksen numerolla).
        """
        try:
            if not all([await self.db.is_archived(r) for r in round_ids]):
                return
            totals = await self.db.round_totals(round_ids)
            text = await bagtag.process(self.db, ",".join(round_ids), clean_title(name), played_on,
                                        lambda members, tags, ratings: bagtag.entries_from_totals(totals, members, tags, ratings))
            if text:
                await self.bot.send_to("results", content=text)
        except Exception:
            log.exception("Bagtagien päivitys epäonnistui (%s)", name)

    async def _archive(self, row: "CompRow", results, now) -> "RecordNews | None":
        """Tulosarkisto ja rataennätys (records.py). Virhe ei estä tulosten julkaisua."""
        played_on = results.date or (row.start_at.date().isoformat() if row.start_at else now.date().isoformat())
        try:
            return await records.archive(self.db, self.bot.config, results, row.kind, played_on, now)
        except Exception:
            log.exception("Tulosten arkistointi epäonnistui (%s)", row.id)
            return None

    async def _record_club_results(self, row: "CompRow", results, members: set[str]) -> list[ClubResult]:
        """Kirjaa seuran pelaajien tulokset pistekisaan. Palauttaa uudet palkintosijat.

        Uusista voitoista ja holareista lähtee pieni viesti tuloskanavalle (vain Discordiin). Viesti
        lähtee siitä ajosta, joka kirjaa tuloksen ensimmäisenä (klo 21 kisapäivän julkaisu, klo 21.30
        tuloshaku tai yön seurapisteajo), joten sama asia ei tule kahdesti eikä jää tulematta.

        Palkintosijalle päässeen tuntemattoman pelaajan seura tarkistetaan Metrix-profiilista kerran
        (tieto tallessa tietokannassa) ja seuran pelaaja lisätään jäsenlistaan.
        """
        if (await news_rules.load(self.db)).blocked(row.name, results.metrix_type, row.kind):
            return []                    # harjoitus- ja hupikierroksista ei pisteitä, voittoja eikä holareita
        cfg = self.bot.config
        fetched = 0
        for podium in results.podium_by_class().values():
            for r in podium:
                if (r.metrix_id and r.metrix_id not in members and self.bot.metrix is not None
                        and self.bot.metrix.configured and not await self.db.player_checked(r.metrix_id)):
                    if fetched:
                        await asyncio.sleep(PROFILE_DELAY_S)   # kohtelias tahti Metrixille
                    fetched += 1
                    profile = await self.bot.metrix.fetch_player(r.metrix_id)
                    if not profile.available:
                        continue             # kirjautuminen tai haku ei onnistunut: yritetään myöhemmin uudelleen
                    await self.db.mark_player_checked(r.metrix_id, self.bot.now())
                    if any(cfg.club_name.lower() in c.lower() for c in profile.clubs):
                        await self.db.add_club_member(r.metrix_id, r.name, self.bot.now())
                        members.add(r.metrix_id)

        new_podiums = []
        highlights: list[tuple] = []          # (tulosrivi, voitettu luokka tai None, holarit)
        played_at = int(row.start_at.timestamp()) if row.start_at else None
        for r in results.rows:
            if not r.metrix_id or r.metrix_id not in members:
                continue
            result = ClubResult(
                r.metrix_id, r.name, row.id, row.name, row.kind, r.class_name or "Kaikki", r.place, r.to_par, played_at
            )
            is_new = await self.db.add_club_result(result)
            if result.is_podium:
                await self.db.add_podium(r.metrix_id, r.name, row, result.class_name, r.place or 0)
                if is_new:
                    new_podiums.append(result)
            if is_new and r.aces:
                highlights.append((r, None, sorted(set(r.aces))))
            if is_new and r.place == 1:       # jaettu 1. sija (T1) on voitto; uusinnassa hävinnyt on 2.
                highlights.append((r, r.class_name, []))
        if highlights:
            await self.announce_highlights(row, results, highlights)
        return new_podiums

    async def announce_highlights(self, row: "CompRow", results, highlights: list[tuple]) -> None:
        """Voitot ja holarit pieninä viesteinä tuloskanavalle. Linkittäneet jäsenet mainitaan (@)."""
        discord_ids = await self.db.discord_ids_for([r.metrix_id for r, _, _ in highlights])
        texts = []
        for r, won_class, aces in highlights:
            mention = f"<@{discord_ids[r.metrix_id]}>" if r.metrix_id in discord_ids else ""
            texts.append(fmt.highlight_text(row, player_name(r.name), won_class=won_class, aces=aces,
                                             mention=mention))
        for text in fmt.text_chunks(texts):
            await self.bot.send_to("results", content=text)

    @tasks.loop(time=dtime(21, 30))
    async def refresh_results(self) -> None:
        try:
            await self.update_results()
        except Exception:
            log.exception("Tulosten päivitys epäonnistui")

    # ------------------------------------------------------------------ #
    # 4. PDGA-kiekot
    # ------------------------------------------------------------------ #
    async def update_discs(self) -> tuple[int, int] | None:
        async with self._pdga_lock:          # tuntiajo ja /paivita eivät hae PDGA:sta yhtä aikaa
            return await self._update_discs()

    async def _update_discs(self) -> tuple[int, int] | None:
        """PDGA:n päivittäinen haku: kiekkolista, uusien kiekkojen kuvat ja pelaajaprofiilit.

        Tehdään enintään kerran päivässä (PDGA:n vaatimus). Palauttaa (kiekkoja, uusia)
        tai None, jos tämän päivän haku on jo tehty.
        """
        now = self.bot.now()
        if not await pdga_cache.may_run_today(self.db, now):
            log.info("PDGA-haku ohitettu: tämän päivän haku on jo tehty")
            return None
        total = new_count = 0
        try:
            discs = await pdga_discs.fetch_discs(self.bot.http_client)
        except FetchError as exc:
            if exc.responded:              # PDGA vastasi (virheellä): päivän haku on käytetty
                await pdga_cache.mark_daily_run(self.db, now)
                raise
            tries = await pdga_cache.note_failed_try(self.db, now)
            log.warning("PDGA ei vastannut (%s/%s), yritetään tunnin päästä: %s",
                        tries, pdga_cache.MAX_TRIES_PER_DAY, exc)
            return None
        await pdga_cache.mark_daily_run(self.db, now)   # vasta kun PDGA on vastannut
        if discs:
            first_run = await self.db.count_discs() == 0
            new = await self.db.upsert_discs(discs, now, mark_announced=first_run)
            total, new_count = len(discs), len(new)
            if not first_run:
                await pdga_cache.fetch_disc_images(self.db, self.bot.http_client, new)
            pending = await self.db.unannounced_discs()
            if pending and await self.bot.send_to("discs", embeds=[fmt.new_discs_embed(pending)]):
                await self.db.mark_discs_announced([d.cert_number for d in pending])
        await pdga_cache.refresh_players(self.db, self.bot.http_client, self.bot.pdga_api, now)
        return total, new_count

    @tasks.loop(minutes=60)
    async def refresh_discs(self) -> None:
        """Tarkistaa tunnin välein, onko PDGA_HOUR ohitettu; itse haku kerran päivässä."""
        try:
            if self.bot.now().hour >= self.bot.config.pdga_hour:
                await self.update_discs()
        except Exception:
            log.exception("PDGA:n päivittäinen haku epäonnistui")

    async def update_club_members(self) -> int:
        """Lisää seuran Metrix-jäsenlistan pelaajat botin jäsenlistaan. Palauttaa uusien määrän.

        Ketään ei poisteta botin jäsenlistasta (tilastot säilyvät), mutta CLUB-rooli seuraa
        Metrixin nykyistä jäsenlistaa: seurasta lähtenyt menettää roolin.
        """
        club_id = self.bot.config.metrix_club_id
        if not club_id:
            return 0
        known = await self.db.club_member_ids()
        members = await fetch_club_members(self.bot.http_client, club_id, account=self.bot.metrix,
                                           exclude=frozenset(self.bot.config.club_exclude_members))
        if not members:   # haku tai sivun lukeminen epäonnistui: ei muuteta jäsenyyksiä eikä rooleja
            log.warning("Seuran Metrix-jäsenlista oli tyhjä, rooleja ei tarkisteta")
            return 0
        # Nykyinen Metrix-jäsenlista ratkaisee CLUB-roolin (cogs/club.py).
        await self.db.set_setting("club.metrix_members", ",".join(i for i, _ in members))
        new = 0
        for metrix_id, name in members:
            if metrix_id not in known:
                new += 1
            await self.db.add_club_member(metrix_id, name, self.bot.now())
        log.info("Seuran jäsenlista päivitetty: %d jäsentä, %d uutta", len(members), new)
        await self.db.set_setting(LAST_CLUB_KEY, self.bot.now().isoformat())
        club = self.bot.get_cog("Club")
        if club is not None:   # CLUB-roolit jäsenlistan mukaan
            await club.sync_roles()
        return new

    @tasks.loop(time=dtime(BACKUP_HOUR, 0))
    async def nightly_backup(self) -> None:
        """Tietokannan varmuuskopio kansioon data/varmuuskopiot (14 uusinta tallessa)."""
        try:
            await dbfiles.backup(self.db, self.bot.now())
        except Exception:
            log.exception("Tietokannan varmuuskopio epäonnistui")

    @tasks.loop(time=dtime(CLUB_MEMBERS_HOUR, 0))
    async def refresh_club_members(self) -> None:
        async with self.metrix_lock:
            try:
                await self.update_club_members()
            except Exception:
                log.exception("Seuran jäsenlistan päivitys epäonnistui")
            if self.bot.now().weekday() == CLUB_RATINGS_WEEKDAY and self.bot.metrix is not None:
                # Kerran viikossa kaikkien nykyisten jäsenten ratingit (seuran keskiarvo ja sijat).
                try:
                    ids = [i for i in (await self.db.get_setting("club.metrix_members") or "").split(",") if i]
                    await self.update_ratings(ids)
                except Exception:
                    log.exception("Seuran ratingien päivitys epäonnistui")

    # ------------------------------------------------------------------ #
    @fetch_competitions.before_loop
    async def _wait_ready_and_catch_up(self) -> None:
        """Ennen ensimmäistä ajastettua hakua: jos tietokanta on tyhjä tai haku on jäänyt väliin
        (botti kiinni yöllä), haetaan kerran heti käynnistyksessä."""
        await self.bot.wait_until_ready()
        try:
            if await self.needs_catchup():
                log.info("Kisahaku jäi väliin: haetaan nyt")
                await self.fetch_all()
        except Exception:
            log.exception("Käynnistyksen kisahaku epäonnistui")

    @refresh_club_members.before_loop
    async def _wait_ready_club(self) -> None:
        """Jos jäsenlistan yöajo on jäänyt väliin (yli vuorokausi edellisestä), haetaan heti käynnistyksessä."""
        await self.bot.wait_until_ready()
        try:
            last = await self.db.get_setting(LAST_CLUB_KEY)
            old = not last or self.bot.now() - datetime.fromisoformat(last) > timedelta(hours=CLUB_CATCHUP_HOURS)
            if old and self.bot.config.metrix_club_id:
                log.info("Seuran jäsenlistan haku jäi väliin: haetaan nyt")
                async with self.metrix_lock:
                    await self.update_club_members()
        except Exception:
            log.exception("Käynnistyksen jäsenlistan haku epäonnistui")

    @morning_announcements.before_loop
    @registration_opened.before_loop
    @refresh_discs.before_loop
    @refresh_results.before_loop
    @nightly_backup.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()



async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Jobs(bot))
