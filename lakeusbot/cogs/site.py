"""Uuden nettisivuston tiedot: ajastus ja kytkennät (docs/SIVUSTO.md).

Botti päivittää Google-taulukon LakeusSiteData (SITE_SHEET_ID) 3 tunnin välein:
    tila        radan tila, päivän sääennuste ja rataennätys
    kisat       tulevat kisat samoista neljästä ryhmästä kuin Google-kalenterit
    pdga        koko Suomen PDGA-kisat sijainteineen (fribakalenteri.fi)
    kiekot      palauttamattomat löytökiekot (vain malli, väri, väylä ja päivä)
    isannat     väyläisännät ja logotiedostot
    vaylat      väylätilastot ja yhden heiton arvo Metrixistä kerran päivässä
    kavijat     kävijälaskurin kooste kerran päivässä (talvitauolla vain marraskuun alussa)
    nimet       luetaan taulukosta: mistä kisoista uutisoidaan (news_rules.py)
    raportit    raportit, joiden vienti ei ole vielä onnistunut

Lisäksi heti, kun jokin muuttuu: /rata aseta, /rataennatys aseta ja poista, uusi tai palautettu löytökiekko,
viikkariraportti ja kalenterien päivitys. Ylläpitäjä voi päivittää kaiken: /paivita mita:Nettisivun tiedot.

Vienti ajetaan taustalla, eikä sen virhe vaikuta komentoihin tai julkaisuihin. Viikkariraportti
tallennetaan ensin tietokantaan jonoon, joten se ei katoa, vaikka Google ei vastaisi.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from discord.ext import commands, tasks

from .. import schedule as sched
from .. import news_rules, pdga_map, site_data
from ..calendar_sync import load_groups
from ..models import Kind
from ..news import row_date
from ..records import current_record
from ..services import site_sync
from ..services.fgr import WINTER_MONTHS
from ..services.http import FetchError
from ..services.metrix_course import CourseStatsError, fetch_course_stats
from ..services.metrix_courses import fetch_courses
from ..services.metrix_lists import LAST_PDGA_FETCH_KEY

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)

SYNC_HOURS = 3
RUNNING_DAYS = 7                          # näin monta päivää sitten alkanut kisa voi olla vielä käynnissä
PENDING_KEY = "site.pending_reports"      # vientiä odottavat raportit (JSON-lista)
VISITORS_KEY = "site.visitors_day"        # päivä, jolloin kävijät on viimeksi viety
HOLES_KEY = "site.hole_stats_day"         # päivä, jolloin väylätilastot on viimeksi viety
COURSES_KEY = "metrix.courses"            # Suomen radat ja koordinaatit (JSON: haettu, radat)
COURSES_TRY_KEY = "metrix.courses_try"    # milloin ratalistaa on viimeksi yritetty hakea
COURSES_DAYS = 30                         # ratalista haetaan uudelleen näin vanhana
GONE_DAYS = 3                             # tuleva kisa pois, kun se on puuttunut Metrixin listalta näin kauan
AHEAD_DAYS = 3 * 365                      # kaikki tulevat PDGA-kisat

REMOVED = "Uutinen on poistettu, joten muutosta ei tallennettu."

PARTS = {"tila": "Radan tila, sää ja rataennätys", "kisat": "Kisat", "pdga": "PDGA-kisat (fribakalenteri.fi)",
         "kiekot": "Löytökiekot",
         "isannat": "Väyläisännät", "vaylat": "Väylätilastot", "kavijat": "Kävijät", "raportit": "Uutiset ja viikkariraportit",
         "nimet": "Uutisoitavat kisat"}


class Site(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        self.sheet = site_sync.SiteSheet(bot._session, cfg.site_sheet_id, cfg.google_service_account_file)
        self._lock = asyncio.Lock()       # yksi vienti kerrallaan: rivinumerot eivät muutu kesken kirjoituksen
        self._gone: set[str] = set()      # muutokset, joiden rivi oli poistettu taulukosta
        self._queue = asyncio.Lock()      # raporttijono: luku ja tallennus yhdessä, ettei uusi raportti katoa
        self._tasks: set[asyncio.Task] = set()
        if cfg.site_sheet_id and not self.sheet.configured:
            log.warning("SITE_SHEET_ID on asetettu, mutta palvelutilin avainta ei löydy (%s)", cfg.google_service_account_file)

    async def cog_load(self) -> None:
        if self.sheet.configured:
            self.sync_loop.start()

    async def cog_unload(self) -> None:
        self.sync_loop.cancel()
        for task in self._tasks:
            task.cancel()

    def schedule(self, now) -> list[sched.Entry]:
        return [(f"Nettisivun tiedot Google-taulukkoon ({SYNC_HOURS} h välein)",
                 self.sync_loop.next_iteration if self.sheet.configured else None)]

    # -------------------------------------------------------------- #
    # Osat: jokainen palauttaa lyhyen tekstin siitä, mitä tehtiin
    # -------------------------------------------------------------- #
    async def _tila(self, force: bool) -> str:
        now = self.bot.now()
        values: dict[str, str] = {}
        note = ""
        social = self.bot.get_cog("Social")
        if social is not None:
            status, course = await social.course_status()
            known = course is not None and course.slug     # tyhjä vastaus ei ole tieto avoimesta radasta
            if known or status.source == "ylläpitäjä":
                values |= site_data.course_values(status)
            else:                         # frisbeegolfradat.fi ei vastannut: tilaa ei tiedetä, vanha tieto jää
                note = " Radan tilaa ei saatu, joten sitä ei muutettu."
            values |= site_data.weather_values(await social.forecast(course), now)
        layouts = self.bot.config.record_layouts
        record = current_record(await self.db.record_rounds(layouts[0])) if layouts else None
        values |= site_data.record_values(record)
        return f"{await self.sheet.sync_status(values, site_data.stamp(now))} riviä päivitetty.{note}"

    async def _kisat(self, force: bool) -> str:
        now = self.bot.now()
        # Metrixissä on aina tulevia kisoja jossain päin Suomea. Jos tietokannassa ei ole yhtään, haku ei ole
        # onnistunut, eikä sivua tyhjennetä. Jos muualla on kisoja mutta näissä ryhmissä ei, lista on oikeasti tyhjä.
        if not await self.db.upcoming(now, now + timedelta(days=self.bot.config.calendar_days), limit=1):
            return "ei tulevia kisoja tietokannassa, taulukkoa ei muutettu."
        groups, _ = await load_groups(self.db, self.bot.config, now - timedelta(days=RUNNING_DAYS), now)
        rows = site_data.competition_rows(groups, await self.db.signups_checked(), now.date())
        changed = await self.sheet.replace(site_sync.COMPETITIONS, rows,
                                           merge=lambda old: site_data.merge_competitions(rows, old, now.date()))
        return self._done(changed, f"{len(rows)} kisaa Metrixistä")

    async def _pdga(self, force: bool) -> str:
        now = self.bot.now()
        since = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)      # kuluva vuosi alusta asti
        comps = await self.db.upcoming(since - timedelta(days=RUNNING_DAYS), now + timedelta(days=AHEAD_DAYS),
                                       kinds=[Kind.PDGA], limit=100_000)
        if not any(c.start_at > now for c in comps):         # haku ei ole onnistunut: vanha lista jää
            return "ei tulevia PDGA-kisoja tietokannassa, taulukkoa ei muutettu."
        courses = await self._courses(now)
        if not courses:
            return "Metrixin ratalistaa ei saatu, taulukkoa ei muutettu."
        missing = await self.db.not_seen_since(await self._last_pdga_fetch(now) - timedelta(days=GONE_DAYS))
        gone = {c.id for c in comps if c.start_at > now and c.id in missing}
        rows = await asyncio.to_thread(pdga_map.rows, comps, pdga_map.Places(courses), since.date(), gone)
        await self.sheet.ensure_tab(site_sync.PDGA)
        changed = await self.sheet.replace(site_sync.PDGA, rows)
        lost = sum(not r["maakunta"] for r in rows)
        return self._done(changed, f"{len(rows)} kisaa" + (f" ({lost} ilman paikkaa)" if lost else ""))

    async def _last_pdga_fetch(self, now: datetime) -> datetime:
        """Milloin PDGA-lista on viimeksi saatu. Kisat eivät katoa siksi, että botti oli kiinni tai haku epäonnistui."""
        try:
            return datetime.fromisoformat(await self.db.get_setting(LAST_PDGA_FETCH_KEY) or "")
        except ValueError:
            return now - timedelta(days=AHEAD_DAYS)

    async def _courses(self, now: datetime) -> list[list]:
        """Suomen radat tietokannasta, kerran kuussa Metrixistä. Jos haku ei onnistu, vanha lista kelpaa."""
        try:
            saved = json.loads(await self.db.get_setting(COURSES_KEY) or "{}")
        except ValueError:
            saved = {}
        if saved and now - datetime.fromisoformat(saved["haettu"]) < timedelta(days=COURSES_DAYS):
            return saved["radat"]
        tried = await self.db.get_setting(COURSES_TRY_KEY)
        if tried and now - datetime.fromisoformat(tried) < timedelta(days=1):     # epäonnistunut haku uudelleen vasta seuraavana päivänä
            return saved.get("radat", [])
        await self.db.set_setting(COURSES_TRY_KEY, now.isoformat())
        try:
            courses = await fetch_courses(self.bot.http_client)
        except (FetchError, ValueError) as exc:
            log.warning("Metrixin ratalistaa ei saatu: %s", exc)
            return saved.get("radat", [])
        await self.db.set_setting(COURSES_KEY, json.dumps({"haettu": now.isoformat(), "radat": courses}, ensure_ascii=False))
        return courses

    async def _kiekot(self, force: bool) -> str:
        rows = site_data.disc_rows(await self.db.found_discs(limit=100_000), self.bot.config.timezone)
        return self._done(await self.sheet.replace(site_sync.DISCS, rows), f"{len(rows)} kiekkoa")

    async def _isannat(self, force: bool) -> str:
        social = self.bot.get_cog("Social")
        folder = await social.sponsor_folder() if social is not None else None
        if folder is None or not folder.sponsors:
            return "isäntiä ei löytynyt kansiosta, taulukkoa ei muutettu."
        changed = await self.sheet.sync_sponsors(site_data.sponsor_cells(folder.holes))
        return f"{len(folder.holes)} isännöityä väylää, {changed} muuttui."

    async def _vaylat(self, force: bool) -> str:
        layouts = self.bot.config.record_layouts
        if not layouts:
            return "radan layoutia ei ole asetettu."
        today = self.bot.now().date()
        if not force and await self.db.get_setting(HOLES_KEY) == today.isoformat():
            return "jo viety."
        try:
            stats = await fetch_course_stats(self.bot.http_client, layouts[0])
        except (FetchError, CourseStatsError) as exc:      # vanhat tilastot jäävät sivulle
            log.warning("Väylätilastoja ei saatu Metrixistä: %s", exc)
            return f"Metrixistä ei saatu tilastoja, taulukkoa ei muutettu ({exc})."
        await self.sheet.sync_status(site_data.hole_stats_values(stats, today), site_data.stamp(self.bot.now()))
        await self.db.set_setting(HOLES_KEY, today.isoformat())
        return f"{stats.rounds} kisakierrosta viety."

    async def _kavijat(self, force: bool) -> str:
        visitors = self.bot.get_cog("Visitors")
        if visitors is None or not visitors.configured:
            return "kävijälaskuria ei ole asetettu."
        today = self.bot.now().date()
        last = await self.db.get_setting(VISITORS_KEY) or ""
        # Marraskuun alku viedään vielä päivittäin: lokakuun viimeinen päivä voi tulla laskurista myöhässä.
        winter = today.month in WINTER_MONTHS and not (today.month == 11 and today.day <= 7)
        winter_done = winter and bool(last) and int(last[5:7]) in WINTER_MONTHS
        if not force and (last == today.isoformat() or winter_done):
            return "jo viety."            # kerran päivässä, talvitauolla (laskuri pois) kerran talvessa
        rows = site_data.visitor_rows(await visitors.days(), today)
        if not rows:
            return "laskurissa ei ole tietoja, taulukkoa ei muutettu."
        changed = await self.sheet.replace(site_sync.VISITORS, rows)
        await self.db.set_setting(VISITORS_KEY, today.isoformat())
        return self._done(changed, f"{len(rows)} riviä")

    async def _raportit(self, force: bool) -> str:
        done = []
        while pending := await self._pending():
            report = pending[0]
            if report.get(site_sync.DELETE):
                state = await self.sheet.delete_report(report["id"])
            else:
                state = await self.sheet.upsert_report(report)
            if state == site_sync.GONE or report.get(site_sync.DELETE):
                self._gone.add(report["id"])
            done.append(f"{report['id'] if state == site_sync.GONE else report.get('otsikko') or report['id']} {state}")
            async with self._queue:       # jono luetaan uudelleen: viennin aikana on voinut tulla uusi raportti
                await self._save_pending([r for r in await self._pending() if r != report])
        return ", ".join(done) + "." if done else "ei odottavia raportteja."

    async def _nimet(self, force: bool) -> str:
        """Lukee välilehden Uutisoitavat. Kun välilehteä ei ole vielä luettu, botti täyttää sen oletuksilla."""
        await self.sheet.ensure_tab(site_sync.NAMES, repair=False)
        header, rows = await self.sheet.table(site_sync.NAMES)
        cells = [[str(row[i]) if i < len(row) else "" for i in map(header.index, site_sync.COLUMNS[site_sync.NAMES])]
                 for row in rows]
        cells = [c for c in cells if any(v.strip() for v in c)]
        if not cells and await self.db.get_setting(news_rules.SETTING_KEY) is None:
            cells = [list(r) for r in news_rules.DEFAULT]
            await self.sheet.append(site_sync.NAMES, [[dict(zip(site_sync.COLUMNS[site_sync.NAMES], c)).get(h, "")
                                                       for h in header] for c in cells])
        names = news_rules.clean(cells)
        await self.db.set_setting(news_rules.SETTING_KEY, json.dumps(names, ensure_ascii=False))
        if not names:
            return "välilehti on tyhjä, käytössä ovat oletusnimet."
        bad = len(cells) - len(names)
        return f"{len(names)} nimeä luettu." + (f" {bad} riviä ohitettu: arvon pitää olla kyllä tai ei." if bad else "")

    @staticmethod
    def _done(changed: bool, what: str) -> str:
        return f"{what} viety." if changed else f"{what}, ei muutoksia."

    async def _pending(self) -> list[dict]:
        try:
            return json.loads(await self.db.get_setting(PENDING_KEY) or "[]")
        except ValueError:
            return []

    async def _save_pending(self, reports: list[dict]) -> None:
        await self.db.set_setting(PENDING_KEY, json.dumps(reports, ensure_ascii=False))

    # -------------------------------------------------------------- #
    # Ajo
    # -------------------------------------------------------------- #
    async def sync(self, *parts: str, force: bool = False) -> dict[str, str]:
        """Vie annetut osat (oletus kaikki). Yhden osan virhe ei estä muita. Palauttaa {osa: tulos}."""
        out: dict[str, str] = {}
        if not self.sheet.configured:
            return out
        async with self._lock:
            for part in parts or PARTS:
                try:
                    out[part] = await getattr(self, f"_{part}")(force)
                except site_sync.SiteSyncError as exc:
                    log.warning("Nettisivun tietoja ei saatu vietyä (%s): %s", part, exc)
                    out[part] = f"epäonnistui: {exc}"
                except Exception as exc:  # noqa: BLE001 - sivun vienti ei saa kaataa muuta
                    log.exception("Nettisivun tietojen vienti epäonnistui (%s)", part)
                    out[part] = f"epäonnistui: {exc}"
        return out

    def kick(self, *parts: str) -> None:
        """Vie osat taustalla: kutsuja ei odota eikä saa virhettä."""
        if self.sheet.configured:
            task = asyncio.create_task(self.sync(*parts))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def add_report(self, row, results, report: str, hosts) -> None:
        """Viikkariraportti jonoon ja vienti taustalla. Uusi raportti voi muuttaa myös rataennätystä."""
        if not self.sheet.sheet_id:       # jonoon myös, kun avain puuttuu: raportti menee sivulle, kun avain on kunnossa
            return
        item = site_data.report_row(row, results, report, hosts)
        async with self._queue:
            pending = await self._pending()
            # Odottava /uutinen-muutos (esim. piilotus tai kuva) ei katoa, vaikka raportti julkaistaan uudelleen.
            for old in pending:
                if old["id"] == item["id"] and old.get(site_sync.OVERWRITE):
                    item |= {k: old[k] for k in (*site_sync.REPORT_KEEP, site_sync.OVERWRITE) if k in old}
                    if "kuvat" not in old or "julkaistu" not in old:      # muuttamaton kenttä säilyy taulukossa
                        item = {k: v for k, v in item.items() if k in old or k not in site_sync.REPORT_KEEP}
            await self._save_pending([r for r in pending if r["id"] != item["id"]] + [item])
        self.kick("raportit", "tila")

    async def save_news(self, news_id: str, changes: dict) -> str:
        """Uutinen tai sen muutos (/uutinen) jonoon ja heti taulukkoon. Palauttaa "" tai kertoo, miksi sitä ei viety."""
        async with self._queue:
            pending = await self._pending()
            waiting = next((r for r in pending if r["id"] == news_id), {})
            if waiting.get(site_sync.DELETE):
                if "tyyppi" not in changes:              # vain muutos: poisto pysyy voimassa
                    return REMOVED
                waiting = {}                             # koko uutinen julkaistaan uudelleen
            item = {**waiting, **changes, "id": news_id, site_sync.OVERWRITE: True}
            if waiting and not waiting.get(site_sync.OVERWRITE):
                # Odottavan viikkariraportin kuvat ja julkaistu ovat oletuksia: vain tämän muutoksen arvot korvaavat
                item = {k: v for k, v in item.items() if k in changes or k not in site_sync.REPORT_KEEP}
            await self._save_pending([r for r in pending if r["id"] != news_id] + [item])
            self._gone.discard(news_id)
        result = (await self.sync("raportit")).get("raportit", "")
        if any(r["id"] == news_id for r in await self._pending()):
            return (f"Vienti {result or 'epäonnistui'}\nMuutos on jonossa, ja botti yrittää uudelleen "
                    f"{SYNC_HOURS} tunnin välein.")
        if news_id in self._gone:         # myös silloin, kun toinen käynnissä ollut vienti käsitteli jonon
            return REMOVED
        return ""

    async def delete_news(self, news_id: str) -> str:
        """Uutisen poisto jonoon ja heti taulukosta. Palauttaa "" tai kertoo, miksi sitä ei vielä poistettu."""
        async with self._queue:                      # poisto korvaa saman uutisen odottavat muutokset
            pending = [r for r in await self._pending() if r["id"] != news_id]
            await self._save_pending(pending + [{"id": news_id, site_sync.DELETE: True}])
        result = (await self.sync("raportit")).get("raportit", "")
        if any(r["id"] == news_id for r in await self._pending()):
            return (f"Poisto {result or 'epäonnistui'}\nPoisto on jonossa, ja botti yrittää uudelleen "
                    f"{SYNC_HOURS} tunnin välein.")
        return ""

    async def news_rows(self) -> list[dict]:
        """Raportit-välilehden rivit, joilla on id, uusin ensin. Jonossa odottavat muutokset ovat mukana."""
        header, rows = await self.sheet.table(site_sync.REPORTS)
        found = {}
        for row in rows:
            item = {name: row[i] if i < len(row) else "" for i, name in enumerate(header)}
            if key := str(item["id"]).strip():
                found.setdefault(key, item)         # sama id kahdesti: vienti päivittää ensimmäisen rivin
        for item in await self._pending():
            if item.get(site_sync.DELETE):
                found.pop(item["id"], None)
                continue
            old = found.get(item["id"], {})
            keep = () if item.get(site_sync.OVERWRITE) or not old else site_sync.REPORT_KEEP
            found[item["id"]] = {**old, **{k: v for k, v in item.items() if k not in keep and k != site_sync.OVERWRITE}}
        return sorted(found.values(), key=row_date, reverse=True)

    async def refresh_text(self) -> str:
        """Kaikki heti (/paivita mita:Nettisivun tiedot)."""
        if not self.sheet.configured:
            return ("Nettisivun taulukkoa ei ole asetettu: tarvitaan SITE_SHEET_ID ja palvelutilin avain "
                    "(GOOGLE_SERVICE_ACCOUNT_FILE). Ohje: docs/SIVUSTO.md")
        result = await self.sync(force=True)
        return "\n".join(f"{PARTS[part]}: {text}" for part, text in result.items())[:1900]

    @tasks.loop(hours=SYNC_HOURS)
    async def sync_loop(self) -> None:
        await self.sync()

    @sync_loop.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()


def kick(bot, *parts: str) -> None:
    """Muiden osien kutsu: vie nettisivun tiedot taustalla, jos sivusto on käytössä."""
    site = bot.get_cog("Site")
    if site is not None:
        site.kick(*parts)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Site(bot))
