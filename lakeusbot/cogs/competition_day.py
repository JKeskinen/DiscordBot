"""Kisapäivän julkaisut: aamun "Onnea kisaan!" ja illan tulokset.

Automaattisesti Discordin tuloskanavalle (/asetukset → Tulokset ja kisat) ja
Instagramiin tarinana vasta, kun COMP_INSTAGRAM=true (aluksi vain Discord, jotta ulkoasu
ehditään tarkistaa):

    klo COMP_MORNING_HOUR (9)     "Onnea kisaan!": tänään alkavat kisat, joihin seuran jäseniä on
                                  ilmoittautunut (PDGA, viikkarit, parikisat), paikkakunta ja sää
    klo COMP_EVENING_HOUR (21)    päivän tulokset kaikista kisoista, joissa jäseniä pelasi. Jos kierros
                                  on vielä kesken, syöte haetaan vielä kerran klo 23 (enintään kaksi hakua illassa).

PDGA-kisat ja viikkarit (myös parikisat) tulevat aina omina videoinaan.

Säännöt ja tekstit: services/competition_day.py. Seurapisteet kirjataan lopputuloksesta
(jobs.py:n pistekisa), mutta ne näkyvät vain Discordissa.

Käsin julkaisu: /julkaisu formaatti:aktiivisuus tai formaatti:tulokset (cogs/social.py).
Pistekisan tilanne: /seura pisteet (cogs/results.py).
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from .. import news_rules, render
from .. import schedule as sched
from ..complist import is_home_weekly
from ..models import CompetitionResults, Kind
from ..services.competition_day import (
    POINTS_DAYS,
    ROUND_GAP_DAYS,
    UPCOMING_DAYS,
    DayCompetition,
    FinishedEvent,
    ResultBlock,
    competitions_on,
    day_range,
    finished_events,
    missing_results,
    morning_competitions,
    result_block,
    split_by_kind,
    upcoming_competitions,
)
from ..services.http import FetchError
from ..services.metrix_activity import ACTIVITY_URL, Activity, parse_activity
from ..services.metrix_lists import classify
from ..records import METRIX_TYPE_PDGA, is_round
from ..services.metrix_results import combine_rounds, fetch_results, in_progress
from ..services.practice import drop_practice
from ..services.weather import fetch_forecast
from ..stories import GREETING_WARM_PER_NIGHT, Story, saavideo_path, warm_backgrounds, competition_evening_story, competition_morning_story, competition_upcoming_story

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from ..db import CompRow

log = logging.getLogger(__name__)

MORNING_KEY = "compday.morning"        # päivä, jolta aamun julkaisu on tehty
EVENING_KEY = "compday.evening"        # päivä, jolta illan julkaisu on tehty
MORNING_TRY_KEY = "comp_day.morning_try"   # päivä, jona aamun syöte on jo haettu (yksi haku aamussa)
MORNING_WINDOW_HOURS = 3               # aamun julkaisu vain tämän ajan sisällä (ei myöhään iltapäivällä)
POINTS_KEY = "compday.points"          # päivä, jolta seurapisteet on päivitetty syötteestä
WARM_KEY = "compday.backgrounds"       # päivä, jolta taustavideot on laskettu valmiiksi
POINTS_HOUR = 3                        # pisteet päivitetään kerran päivässä yöllä tästä tunnista alkaen
LAST_EVENING_HOUR = 23                 # toinen ja viimeinen tarkistus: julkaistaan, vaikka joku kierros olisi kesken
EVENING_TRY_KEY = "comp_day.evening_try"   # illan viimeisin hakukerta (päivä:ilta|myöhä), ettei syötettä haeta useasti
DISCORD_LIMIT = 1900

# Emojit ja niiden yhdistelymerkit (Instagramin saatetekstissä on emojeja, Discordissa ei haluta).
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\uFE0F\u200D\u20E3]")


def discord_text_full(caption: str) -> str:
    """Instagramin saateteksti ilman hashtag-rivejä ja emojeja (Discord ja Facebook-sivu)."""
    lines = (EMOJI_RE.sub("", line).strip() for line in caption.splitlines() if not line.lstrip().startswith("#"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def discord_text(caption: str) -> str:
    """Saateteksti Discordiin yhtenä viestinä (lyhennetään Discordin rajaan)."""
    text = discord_text_full(caption)
    return text if len(text) <= DISCORD_LIMIT else text[:DISCORD_LIMIT] + "…"


class CompetitionDay(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        cfg = bot.config
        if any(h is not None and 0 <= h <= 23 for h in (cfg.comp_morning_hour, cfg.comp_evening_hour)):
            self.tick.start()
        self.points_tick.start()

    def schedule(self, now: datetime) -> list[sched.Entry]:
        cfg = self.bot.config
        return [
            ("Kisapäivän Onnea kisaan! -tarina (jos seuran jäseniä kisaa)", sched.next_at(now, cfg.comp_morning_hour)),
            (f"Kisapäivän tulokset (uusi yritys klo {LAST_EVENING_HOUR})", sched.next_at(now, cfg.comp_evening_hour)),
            ("Seurapisteet ja taustavideot valmiiksi (yöllä)", sched.next_at(now, POINTS_HOUR)),
        ]

    async def cog_unload(self) -> None:
        self.tick.cancel()
        self.points_tick.cancel()

    # -------------------------------------------------------------- #
    # Tiedot
    # -------------------------------------------------------------- #
    async def activities(self) -> list[Activity] | None:
        """Seuran aktiivisuussyöte. None, jos syöte ei aukea (seura-id tai kirjautuminen puuttuu)."""
        cfg = self.bot.config
        if not cfg.metrix_club_id or not self.bot.metrix:
            return None
        text = await self.bot.metrix.fetch_page(ACTIVITY_URL.format(id=cfg.metrix_club_id))
        if text is None:
            return None
        acts = parse_activity(text, cfg.timezone)
        if acts:
            await news_rules.save_member_events(self.db, acts)
        return acts

    async def _without_practice(self, acts: list[Activity], first: date, last: date,
                                skip: set[str] = frozenset()) -> list[Activity]:
        """Syöte ilman päivien `first`–`last` harjoituskierroksia (`skip`: id:t, joita ei tarkisteta).

        Samojen kisojen lähipäivien kierrokset tarkistetaan myös: ne ratkaisevat, onko kyse kisan
        ensimmäisestä vai viimeisestä päivästä.
        """
        names = {a.competition for a in acts if a.start_at and first <= a.start_at.date() <= last}
        gap = timedelta(days=ROUND_GAP_DAYS)
        check = [a for a in acts if a.competition in names and a.start_at and a.competition_id not in skip
                 and first - gap <= a.start_at.date() <= last + gap]
        return await drop_practice(self.bot.http_client, self.db, acts, check)

    async def _enrich(self, comps: list[DayCompetition], day: date) -> dict[str, "CompRow"]:
        """Täydentää kisojen tyypin, paikkakunnan ja pääkisan tietokannasta.

        Palauttaa kisan nimi -> tietokantarivi (pääkisa, jos löytyi), seurapisteitä varten.
        """
        tz = self.bot.config.timezone
        first, last = day_range(day)
        start, end = datetime.combine(first, time(), tz), datetime.combine(last, time(), tz)
        rows: dict[str, "CompRow"] = {}
        for c in comps:
            row = None
            for rid in c.round_ids:
                if row := await self.db.get_competition(rid):
                    break
            parent = await self.db.find_by_name(c.name, start, end)
            info = parent or row
            c.kind = info.kind if info else classify("", f"{c.name} {c.round_name}", "")
            c.city = info.city if info and info.city else (row.city if row else "")
            if parent and parent.id not in c.round_ids:
                c.parent_id = parent.id
                if parent.end_at and parent.end_at.date() > day:
                    c.continues = True
            if info:
                rows[c.name] = info
        return rows

    async def _forecast(self, c: DayCompetition, day: date) -> str:
        if not c.city:
            return ""
        cfg = self.bot.config
        when = datetime.combine(day, time(12), cfg.timezone)
        try:
            return (await fetch_forecast(self.bot.http_client, c.city, when, cfg.timezone)).summary
        except Exception as exc:  # noqa: BLE001 - ennuste jää pois
            log.warning("Ennustetta ei saatu (%s): %s", c.city, exc)
            return ""

    async def _results(self, comp_id: str) -> CompetitionResults | None:
        try:
            return await fetch_results(self.bot.http_client, comp_id)
        except (FetchError, ValueError) as exc:
            log.warning("Kisan %s tulosten haku epäonnistui: %s", comp_id, exc)
            return None

    @property
    def brand(self):
        social = self.bot.get_cog("Social")
        return social.brand if social else None

    # -------------------------------------------------------------- #
    # Aamu ja ilta
    # -------------------------------------------------------------- #
    async def build_morning(self, day: date, acts: list[Activity]) -> list[Story]:
        """Aamun "Onnea kisaan!": PDGA-kisat ja viikkarit omina videoinaan."""
        comps = morning_competitions(competitions_on(await self._without_practice(acts, day, day), day))
        if not comps or self.brand is None:
            return []
        await self._enrich(comps, day)
        for c in comps:
            c.forecast = await self._forecast(c, day)
        return [await render.run(competition_morning_story, self.brand, group, day, True, name)
                for name, group in split_by_kind(comps)]

    async def build_upcoming(self, today: date, acts: list[Activity]) -> list[Story]:
        """Tulevat kisat, joihin jäseniä on ilmoittautunut: PDGA-kisat ja viikkarit omina videoinaan."""
        acts = await self._without_practice([a for a in acts if not a.played], today, today + timedelta(days=UPCOMING_DAYS))
        comps = upcoming_competitions(acts, today)
        if not comps or self.brand is None:
            return []
        for day in sorted({c.start_at.date() for c in comps if c.start_at}):
            await self._enrich([c for c in comps if c.start_at and c.start_at.date() == day], day)
        for c in comps:
            if c.start_at:
                c.forecast = await self._forecast(c, c.start_at.date())
        return [await render.run(competition_upcoming_story, self.brand, group, today, True, name)
                for name, group in split_by_kind(comps)]

    async def build_evening(self, day: date, acts: list[Activity]
                            ) -> tuple[list[Story], list[str], list[tuple["CompRow", CompetitionResults]]]:
        """Illan tulokset: PDGA-kisat ja viikkarit omina videoinaan.

        Palauttaa (videot, kesken olevat pelaajat, lopputulokset pisteitä varten).
        """
        comps = competitions_on(await self._without_practice(acts, day, day), day)
        rows = await self._enrich(comps, day)
        missing: list[str] = []
        finals: list[tuple["CompRow", CompetitionResults]] = []
        stories: list[Story] = []
        home_course = self.bot.config.home_course
        rules = await news_rules.load(self.db)
        for name, group in split_by_kind(comps):
            blocks: list[ResultBlock] = []
            for c in group:
                # Kotiradan viikkarista on oma raporttinsa (klo 21.30), joten se ei tule tähän tarinaan.
                # Pisteet kirjataan silti (finals).
                home = c.name in rows and is_home_weekly(rows[c.name], home_course)
                day_rounds = [await self._results(rid) for rid in c.round_ids]
                kept = [r is None or not rules.blocked(r.name, r.metrix_type, c.kind) for r in day_rounds]
                if not any(kept):
                    continue
                if not all(kept):                       # tyyppi vaihdettu harjoitukseksi listalle tulon jälkeen
                    day_rounds = [r for r, ok in zip(day_rounds, kept) if ok]
                    c.round_ids = [rid for rid, ok in zip(c.round_ids, kept) if ok]
                    if c.name in rows and rows[c.name].id not in (*c.round_ids, c.parent_id):
                        del rows[c.name]                # rivi oli harjoituskierroksen: pisteet kirjaa yöajo
                first = next((r for r in day_rounds if r is not None), None)
                round_res = replace(first, rows=list(first.rows)) if first else None   # kopio: kierrokset ennallaan
                for more in day_rounds:                 # kaksi kierrosta samana päivänä: kaikki jäsenet mukaan
                    if more is not None and more is not first:
                        seen = {x.metrix_id for x in round_res.rows}
                        round_res.rows += [r for r in more.rows if r.metrix_id not in seen]
                waiting = missing_results(c, round_res)
                courses = [r.course for r in day_rounds if r is not None]
                if c.name in rows:
                    courses.append(rows[c.name].course)
                pdga = c.kind is Kind.PDGA or any(r.metrix_type in METRIX_TYPE_PDGA for r in day_rounds if r is not None)
                podium_only = not pdga and news_rules.is_away(c.name, " ".join(courses), c.kind, home_course)
                playing = any(in_progress(r, day) for r in day_rounds if r is not None)
                if not home:
                    missing += waiting or ([c.name] if podium_only and playing else [])   # sija ei ole vielä lopullinen
                total = await self._results(c.parent_id) if not c.continues and c.parent_id else None
                if total is None and not c.continues and len(c.round_ids) > 1 and None not in day_rounds:
                    # Yhden päivän monikierroskisa ilman pääkisan yhteistulosta: lasketaan kierroksista,
                    # ettei näytetä pelkän ensimmäisen kierroksen tulosta ja sijaa.
                    total = combine_rounds(day_rounds)
                block = result_block(c, round_res, total)
                if block is None:
                    continue
                final_res = total or round_res
                # Kesken oleva kisa (joku heittää vielä tänään): sijat eivät ole lopullisia, joten pisteet
                # ja voittoviestit jäävät klo 21.30 tuloshaulle tai yöajolle.
                if (block.final and c.name in rows and final_res and not (home and waiting)
                        and not in_progress(final_res, day)
                        and not any(in_progress(r, day) for r in day_rounds if r is not None)):
                    finals.append((rows[c.name], final_res))
                if podium_only and not (block.final and not playing and any(p.place and p.place <= 3 for p in block.players)):
                    continue                            # tulokset vain, kun jäsen on podiumilla
                if not home:
                    blocks.append(block)
            if blocks and self.brand is not None:
                stories.append(await render.run(competition_evening_story, self.brand, blocks, day, True, name))
        return stories, missing, finals

    async def record_points(self, finals: list[tuple["CompRow", CompetitionResults]]) -> None:
        """Lopputulokset seuran pistekisaan (sama kirjaus kuin jobs.py:n tuloshaussa; ei tuplaa)."""
        jobs = self.bot.get_cog("Jobs")
        if jobs is None:
            return
        members = await self.db.club_member_ids()
        for row, results in finals:
            await jobs._record_club_results(row, results, members)

    async def sync_points(self, acts: list[Activity] | None = None, force: bool = False) -> int:
        """Kirjaa seurapisteet syötteen päättyneistä kisoista (myös kun botti oli kisapäivänä kiinni).

        Monipäiväinen kisa kirjataan pääkisan id:llä ja yhteistuloksella, kuten jobs.py tekee, joten
        sama kisa ei tule kahdesti. Jo kirjattuja kisoja ei haeta uudelleen. Palauttaa uusien tulosten määrän.
        """
        now = self.bot.now()
        if not force and (now.hour < POINTS_HOUR or await self.db.get_setting(POINTS_KEY) == now.date().isoformat()):
            return 0
        jobs = self.bot.get_cog("Jobs")
        if acts is None:
            acts = await self.activities()
        if acts is None or jobs is None:
            return 0
        await self.db.set_setting(POINTS_KEY, now.date().isoformat())
        done = await self.db.club_result_ids()
        members = await self.db.club_member_ids()
        tz = self.bot.config.timezone
        added = 0
        # Kirjattuja kisoja ei tarkisteta uudelleen.
        acts = await self._without_practice(acts, now.date() - timedelta(days=POINTS_DAYS), now.date() - timedelta(days=1), done)
        for ev in finished_events(acts, now.date()):
            first = ev.start_at.date()
            parent = await self.db.find_by_name(ev.name, datetime.combine(first - timedelta(days=ROUND_GAP_DAYS), time(), tz),
                                                datetime.combine(first + timedelta(days=1), time(), tz))
            # Saman päivän kierrokset ilman pääkisaa: yksi kisa (yhteistulos). Eri päivien samanniminen
            # sarja (esim. "Sarja → 5. Kierros" ti ja to) käsitellään kuten ennenkin.
            same_day = len(ev.round_ids) > 1 and ev.start_at.date() == ev.last_day and all(
                is_round(a) for a in ev.round_names)
            if parent and parent.id not in ev.round_ids and parent.start_at and parent.start_at.date() <= first:
                row = parent
            elif same_day:
                # Sama valinta kuin illan julkaisussa (_enrich): ensimmäinen tietokannasta löytyvä kierros.
                row = None
                for rid in ev.round_ids:
                    if row := await self.db.get_competition(rid):
                        break
                row = row or _feed_row(ev)
            else:
                row = await self.db.get_competition(ev.round_ids[-1]) or _feed_row(ev, ev.round_ids[-1])
            if same_day and row.id in ev.round_ids:
                # Pääkisaa ei ole kisalistalla, joten tulosajo ei vaihda tageja: vaihto kierrosten yhteistuloksesta
                # (kerran; myös silloin, kun illan julkaisu on jo kirjannut seurapisteet).
                await jobs.bagtag_from_rounds(ev.name, ev.round_ids, ev.last_day.isoformat())
            if row.id in done or (same_day and done.intersection(ev.round_ids)):
                continue                       # kirjattu jo (myös toisen kierroksen numerolla)
            if same_day and row.id in ev.round_ids:
                # Pääkisaa ei tunneta: yhteistulos kierroksista (ei pelkän yhden kierroksen sijoja).
                rounds = [await self._results(rid) for rid in ev.round_ids]
                results = combine_rounds(rounds) if None not in rounds else None
            else:
                results = await self._results(row.id)
            if results is None:
                continue
            before = await self.db.count_club_results()
            await jobs._record_club_results(row, results, members | set(ev.players))
            added += await self.db.count_club_results() - before
            done.add(row.id)
            await asyncio.sleep(1)             # ei kuormiteta Metrixiä
        if added:
            log.info("Seurapisteet: %d uutta tulosta syötteestä", added)
        return added

    async def publish(self, story: Story, instagram: bool | None = None) -> bool:
        """Discordin tuloskanavalle ja, jos `instagram`, myös Instagramiin tarinana.

        Automaattisissa julkaisuissa `instagram` = COMP_INSTAGRAM (oletus false: aluksi vain Discordiin).
        """
        cfg = self.bot.config
        if instagram is None:
            instagram = cfg.comp_instagram and cfg.instagram_auto
        done = False
        social = self.bot.get_cog("Social")
        if instagram and social is not None and social.can_publish():
            ok, _ = await social.publish_story(story)     # Instagram ja Facebook-sivu
            done = done or ok
        file = discord.File(io.BytesIO(story.data), filename=story.filename)
        if await self.bot.send_to("results", content=discord_text(story.caption), files=[file]):
            done = True
        return done

    async def post_morning(self, now: datetime) -> bool:
        acts = await self.activities()
        if acts is None:
            return False
        stories = await self.build_morning(now.date(), acts)
        await self.db.set_setting(MORNING_KEY, now.date().isoformat())   # ei kisoja = ei julkaisua tänään
        return any([await self.publish(story) for story in stories])

    async def post_evening(self, now: datetime) -> bool:
        acts = await self.activities()
        if acts is None:
            return False
        stories, missing, finals = await self.build_evening(now.date(), acts)
        if missing and now.hour < LAST_EVENING_HOUR:
            log.info("Kisapäivän tulokset odottavat: kierros kesken (%s)", ", ".join(missing))
            return False
        await self.db.set_setting(EVENING_KEY, now.date().isoformat())
        await self.record_points(finals)
        if not stories:
            return False
        return any([await self.publish(story) for story in stories])

    @tasks.loop(minutes=15)
    async def tick(self) -> None:
        cfg = self.bot.config
        now = self.bot.now()
        today = now.date().isoformat()
        try:
            m = cfg.comp_morning_hour
            if (m is not None and 0 <= m <= now.hour < m + MORNING_WINDOW_HOURS
                    and await self.db.get_setting(MORNING_KEY) != today and await self.db.get_setting(MORNING_TRY_KEY) != today):
                await self.db.set_setting(MORNING_TRY_KEY, today)   # syöte haetaan aamulla vain kerran
                await self.post_morning(now)
            e = cfg.comp_evening_hour
            if e is not None and 0 <= e <= now.hour and await self.db.get_setting(EVENING_KEY) != today:
                # Syöte haetaan enintään kahdesti illassa: klo COMP_EVENING_HOUR ja, jos jokin
                # kierros oli silloin kesken, kerran vielä klo LAST_EVENING_HOUR.
                slot = f"{today}:{'myöhä' if now.hour >= LAST_EVENING_HOUR else 'ilta'}"
                if await self.db.get_setting(EVENING_TRY_KEY) != slot:
                    await self.db.set_setting(EVENING_TRY_KEY, slot)
                    await self.post_evening(now)
        except Exception:
            log.exception("Kisapäivän julkaisu epäonnistui")

    @tasks.loop(hours=1)
    async def points_tick(self) -> None:
        try:
            await self.sync_points()
        except Exception:
            log.exception("Seurapisteiden päivitys syötteestä epäonnistui")
        try:
            await self.warm_backgrounds()
        except Exception:
            log.exception("Taustavideoiden esilaskenta epäonnistui")

    async def warm_backgrounds(self) -> int:
        """Kerran yössä: kauden kuvien taustavideot valmiiksi, jotta päivän julkaisut valmistuvat nopeasti.

        Kun saavideo on käytössä, kelitervehdyksen taustoja ei lasketa: saavideo ei tarvitse niitä.
        Muiden tarinoiden taustat lasketaan edelleen."""
        now = self.bot.now()
        if now.hour < POINTS_HOUR or self.brand is None or await self.db.get_setting(WARM_KEY) == now.date().isoformat():
            return 0
        await self.db.set_setting(WARM_KEY, now.date().isoformat())
        greeting_limit = 0 if saavideo_path(getattr(self.bot.config, "saavideo", "")) else GREETING_WARM_PER_NIGHT
        made = await render.run(warm_backgrounds, self.brand, now.date(), ("puolipilvi",), greeting_limit)
        if made:
            log.info("Taustavideoita laskettu valmiiksi: %d", made)
        return made

    @points_tick.before_loop
    async def _points_wait(self) -> None:
        await self.bot.wait_until_ready()

    @tick.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()


def _feed_row(ev: FinishedEvent, rid: str = "") -> "CompRow":
    """Tietokantarivi kisalle, jota ei ole kisalistoilla (esim. viikkari muualla kuin seuratuilla alueilla)."""
    from ..db import CompRow

    rid = rid or ev.round_ids[0]
    return CompRow(rid, ev.name, f"https://discgolfmetrix.com/{rid}", "", classify("", ev.event_name, ""), "",
                   ev.start_at, None, "", "", "", "", None, "", None, None, None, None, "")


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(CompetitionDay(bot))
