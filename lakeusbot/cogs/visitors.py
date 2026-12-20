"""Kotiradan kävijät: viikko- ja kuukausiraportti sekä laskurin tilanne /rata-komentoon.

    /rata                          radan tila ja kävijälaskurin tilanne (vain sinulle, cogs/social.py)
    /julkaisu formaatti:Kävijät (viikko|kuukausi|kausi)   raportti tai kauden yhteenveto (cogs/social.py)

Automaattiset raportit (klo VISITOR_REPORT_HOUR, oletus 10):
- maanantaisin edellisen viikon (ma–su) raportti
- kuun 1. päivänä edellisen kuukauden laajempi raportti

Raportti julkaistaan tarinana Instagramiin ja Facebook-sivulle (samat *_AUTO_PUBLISH-asetukset
kuin muissa tarinoissa) ja Discordin Keli ja rata -kanavalle (/asetukset → Keli ja rata).
Kuukausiraportti julkaistaan lisäksi Facebook-sivulle tavallisena julkaisuna (kuva ja teksti).

Talvitauko: marras–maaliskuussa automaattisia raportteja ei tehdä eikä taulukkoa lueta
(laskuri ei ole käytössä). Raportit jatkuvat huhtikuussa itsestään.

Jos jakson viimeisen päivän tieto ei ole vielä taulukossa, odotetaan kaksi tuntia, ja sen jälkeen
raportti tehdään niillä tiedoilla, jotka on. Jos botti oli kiinni tai julkaisu epäonnistui, yritetään
kerran tunnissa päivän loppuun asti. Taulukkoa ei lueta, kun päivän raportit on jo julkaistu. Alle
20 kävijän jaksosta (esim. talvella) ei tehdä raporttia.

Tiedot ja tekstit: visitors.py. Kuva: stories.py (visitors_story).
"""
from __future__ import annotations

import asyncio
import io
import logging
from datetime import date, datetime
from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from .. import schedule as sched
from .competition_day import discord_text, discord_text_full
from ..services.fgr import WINTER_MONTHS   # talvitauko: sama talvikausi kuin radoilla
from ..stories import Story, visitors_story
from ..visitors import (
    Day,
    VisitorError,
    fetch_days,
    month_range,
    month_report,
    previous_month,
    previous_week,
    season_report,
    STALE_DAYS,
    status_text,
    week_report,
    week_start,
)

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from .social import Social

log = logging.getLogger(__name__)

LAST_WEEK_KEY = "visitors.last_week"      # viimeksi raportoidun viikon maanantai (ISO-päivä)
LAST_MONTH_KEY = "visitors.last_month"    # viimeksi raportoitu kuukausi, esim. "2026-07"
WAIT_DATA_HOURS = 2                       # puuttuvaa jakson viimeistä päivää odotetaan näin monta tuntia
REPORT_TRY_KEY = "visitors.report_try"    # viimeisin lukukerta (päivä:tunti): taulukko luetaan enintään kerran tunnissa


class Visitors(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        hour = bot.config.visitor_report_hour
        if bot.config.visitor_sheet_id and hour is not None and 0 <= hour <= 23:
            self.report_tick.start()

    def schedule(self, now: datetime) -> list[sched.Entry]:
        cfg = self.bot.config
        if not cfg.visitor_sheet_id:
            return [("Kävijäraportit", None)]
        ok = lambda d: d.month not in WINTER_MONTHS   # noqa: E731 - talvitauko marras–maaliskuu
        return [
            ("Kävijöiden viikkoraportti (ma, ei talvella)",
             sched.next_at(now, cfg.visitor_report_hour, day_ok=lambda d: d.weekday() == 0 and ok(d))),
            ("Kävijöiden kuukausiraportti (kuun 1., ei talvella)",
             sched.next_at(now, cfg.visitor_report_hour, day_ok=lambda d: d.day == 1 and ok(d))),
        ]

    async def cog_unload(self) -> None:
        self.report_tick.cancel()

    @property
    def configured(self) -> bool:
        return bool(self.bot.config.visitor_sheet_id)

    @property
    def social(self) -> "Social | None":
        return self.bot.get_cog("Social")

    async def days(self) -> list[Day]:
        """Kaikki päivät taulukosta (haetaan aina tuoreena). Heittää VisitorError."""
        cfg = self.bot.config
        return await fetch_days(self.bot.http_client, cfg.visitor_sheet_id, cfg.visitor_sheet_gid)

    def _story(self, report, today: date) -> Story:
        brand = self.social.brand if self.social else None
        if brand is None:
            raise RuntimeError("Social-osa puuttuu, tarinaa ei voi tehdä")
        return visitors_story(brand, report, today)

    # -------------------------------------------------------------- #
    # Tarinat (myös /julkaisu -testiin)
    # -------------------------------------------------------------- #
    async def week_story(self, start: date | None = None, days: list[Day] | None = None) -> tuple[Story | None, str]:
        """Viikon raportti tarinana. Ilman `start`-päivää edellinen viikko, tai jos siltä ei ole
        tietoja (esim. talvella), viimeisin viikko, jolta tietoja on. Palauttaa (tarina, syy)."""
        days = days if days is not None else await self.days()
        today = self.bot.now().date()
        if start is None:
            start, _ = previous_week(today)
            if week_report(days, start, self.bot.config.home_course) is None:
                # viimeisin viikko, jolla oli tarpeeksi kävijöitä
                weeks = sorted({week_start(d.day) for d in days}, reverse=True)
                start = next((w for w in weeks if week_report(days, w) is not None), start)
        report = week_report(days, start, self.bot.config.home_course)
        if report is None:
            return None, f"Viikolla {start.isocalendar()[1]} kävijöitä oli alle 20, joten raporttia ei tehty."
        return await asyncio.to_thread(self._story, report, today), ""

    async def season_story(self, days: list[Day] | None = None) -> tuple[Story | None, str]:
        """Viimeisimmän kauden yhteenveto tarinana (esim. talvella)."""
        days = days if days is not None else await self.days()
        if not days:
            return None, "Kävijälaskurin taulukossa ei ole tietoja."
        today = self.bot.now().date()
        ended = (today - days[-1].day).days > STALE_DAYS
        report = season_report(days, days[-1].day.year, self.bot.config.home_course, ended)
        if report is None:
            return None, "Kaudelta ei ole tarpeeksi kävijätietoja."
        return await asyncio.to_thread(self._story, report, today), ""

    async def month_story(self, year: int | None = None, month: int | None = None,
                          days: list[Day] | None = None) -> tuple[Story | None, str]:
        """Kuukauden raportti tarinana. Ilman kuukautta edellinen kuukausi, tai viimeisin, jolta on tietoja."""
        days = days if days is not None else await self.days()
        today = self.bot.now().date()
        if year is None or month is None:
            year, month = previous_month(today)
            if month_report(days, year, month, self.bot.config.home_course) is None:
                months = sorted({(d.day.year, d.day.month) for d in days}, reverse=True)
                year, month = next((m for m in months if month_report(days, *m) is not None), (year, month))
        report = month_report(days, year, month, self.bot.config.home_course)
        if report is None:
            return None, f"Kuukaudelta {month}/{year} kävijöitä oli alle 20, joten raporttia ei tehty."
        return await asyncio.to_thread(self._story, report, today), ""

    # -------------------------------------------------------------- #
    # Automaattiset raportit
    # -------------------------------------------------------------- #
    @tasks.loop(minutes=15)
    async def report_tick(self) -> None:
        now = self.bot.now()
        hour = self.bot.config.visitor_report_hour
        if not (now.weekday() == 0 or now.day == 1) or now.hour < hour:
            return
        if now.month in WINTER_MONTHS:   # talvitauko (marras–maaliskuu): laskuri ei ole käytössä, taulukkoa ei lueta
            return
        if not await self._reports_due(now):
            return                       # tämän päivän raportit on jo julkaistu: taulukkoa ei lueta
        # Taulukko luetaan klo VISITOR_REPORT_HOUR ja, jos jakson viimeinen päivä puuttui tai botti oli
        # kiinni, kerran tunnissa päivän loppuun asti (julkaistu jakso tallessa: ei tuplia).
        slot = f"{now.date().isoformat()}:{now.hour}"
        if await self.db.get_setting(REPORT_TRY_KEY) == slot:
            return
        await self.db.set_setting(REPORT_TRY_KEY, slot)
        try:
            days = await self.days()
        except VisitorError as exc:
            log.warning("Kävijäraportti: %s", exc)
            return
        late = now.hour >= hour + WAIT_DATA_HOURS       # ei odoteta enää puuttuvaa päivää
        try:
            if now.weekday() == 0:
                await self.post_week(now, days, late)
            if now.day == 1:
                await self.post_month(now, days, late)
        except Exception:
            log.exception("Kävijäraportti epäonnistui, yritetään uudelleen kahden tunnin päästä")

    async def _reports_due(self, now: datetime) -> bool:
        """Onko tänään vielä julkaisematon viikko- tai kuukausiraportti."""
        if now.weekday() == 0 and await self.db.get_setting(LAST_WEEK_KEY) != previous_week(now.date())[0].isoformat():
            return True
        if now.day == 1:
            year, month = previous_month(now.date())
            return await self.db.get_setting(LAST_MONTH_KEY) != f"{year}-{month:02d}"
        return False

    async def post_week(self, now: datetime, days: list[Day], late: bool = True) -> bool:
        """Edellisen viikon raportti (kerran viikossa)."""
        start, end = previous_week(now.date())
        if await self.db.get_setting(LAST_WEEK_KEY) == start.isoformat():
            return False
        if days and days[-1].day < end and not late:
            log.info("Kävijäraportti odottaa viikon viimeisen päivän tietoa (%s)", end)
            return False
        report = week_report(days, start, self.bot.config.home_course)
        if report is None:
            log.info("Kävijäraportti ohitettu: viikolla %s alle 20 kävijää", start)
            await self.db.set_setting(LAST_WEEK_KEY, start.isoformat())
            return False
        story = await asyncio.to_thread(self._story, report, now.date())
        await self.db.set_setting(LAST_WEEK_KEY, start.isoformat())   # ennen julkaisua: ei uusintaa, ei tuplia
        return await self._publish_once(story, page_post=False, what="Kävijöiden viikkoraportti")

    async def post_month(self, now: datetime, days: list[Day], late: bool = True) -> bool:
        """Edellisen kuukauden raportti (kerran kuussa), myös Facebook-sivun julkaisuksi."""
        year, month = previous_month(now.date())
        key = f"{year}-{month:02d}"
        if await self.db.get_setting(LAST_MONTH_KEY) == key:
            return False
        _, end = month_range(year, month)
        if days and days[-1].day < end and not late:
            log.info("Kuukausiraportti odottaa kuun viimeisen päivän tietoa")
            return False
        report = month_report(days, year, month, self.bot.config.home_course)
        if report is None:
            log.info("Kuukausiraportti ohitettu: %s alle 20 kävijää", key)
            await self.db.set_setting(LAST_MONTH_KEY, key)
            return False
        story = await asyncio.to_thread(self._story, report, now.date())
        await self.db.set_setting(LAST_MONTH_KEY, key)   # ennen julkaisua: ei uusintaa, ei tuplia
        return await self._publish_once(story, page_post=True, what="Kävijöiden kuukausiraportti")

    async def _publish_once(self, story: Story, page_post: bool, what: str) -> bool:
        """Julkaisee kerran. Epäonnistumisesta ilmoitetaan ylläpidolle, uutta yritystä ei tehdä."""
        try:
            done = await self._publish(story, page_post=page_post)
        except Exception:
            log.exception("%s: julkaisu kaatui", what)
            done = False
        if not done:
            try:
                await self.bot.send_to("admin", content=f"{what} ei mennyt läpi, eikä sitä yritetä uudelleen. "
                                                        "Julkaise tarvittaessa käsin: /julkaisu formaatti:Kävijät.")
            except Exception:
                log.warning("%s: ylläpidon ilmoitus epäonnistui", what)
        return done

    async def _publish(self, story: Story, page_post: bool) -> bool:
        """Tarina Instagramiin ja Facebook-sivulle, kuva ja teksti Discordin Keli ja rata -kanavalle.

        `page_post` = lisäksi Facebook-sivulle tavallisena julkaisuna (kuva ja teksti).
        """
        done = False
        social = self.social
        if social is not None and social.can_publish():
            done, _ = await social.publish_story(story)
            cfg = self.bot.config
            if page_post and cfg.facebook_auto and social.facebook.configured:
                try:
                    await social.facebook.publish_photo_post(story.still or story.data, discord_text_full(story.caption))
                    done = True
                except Exception as exc:  # noqa: BLE001 - tarina on jo julkaistu, julkaisun virhe vain lokiin
                    log.warning("Kuukausiraportin Facebook-julkaisu epäonnistui: %s", exc)
        file = discord.File(io.BytesIO(story.data), filename=story.filename)
        if await self.bot.send_to("social", content=discord_text(story.caption), files=[file]):
            done = True
        return done

    @report_tick.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()

    # -------------------------------------------------------------- #
    # Kävijälaskurin tilanne /rata-komennon vastaukseen (cogs/social.py)
    # -------------------------------------------------------------- #
    async def counter_text(self) -> str:
        """Kävijälaskurin tilanne viimeisimmän tiedon mukaan. Ei kaadu, vaikka taulukko ei aukea."""
        try:
            return status_text(await self.days(), self.bot.config.home_course, self.bot.now().date())
        except VisitorError as exc:
            return f"Kävijälaskurin tietoja ei saatu: {exc}"

async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Visitors(bot))
