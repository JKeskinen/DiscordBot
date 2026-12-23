"""Kisauutisten luonnokset: kisan tulokset -> Claude kirjoittaa -> tarkistus -> ylläpidon kanavalle hyväksyttäväksi.

Luonnos tulee automaattisesti vain kotiradan virallisista kisoista (`is_official`). Mitään ei mene sivulle ennen
kuin ylläpitäjä painaa Julkaise. Jono, avoimet luonnokset ja vuoden hinta ovat tietokannan asetuksissa, joten
napit toimivat myös botin uudelleenkäynnistyksen jälkeen.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import asdict
from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from .. import news, news_facts, records
from ..complist import course_matches
from ..names import name_parts, player_name
from ..news_facts import NewsFactsError
from ..services.http import FetchError
from ..services.metrix_results import API_URL, MAX_ROUNDS, parse_results_json, sub_competition_ids
from ..services.news_writer import MAX_CALL_USD, Article, Reading, NewsWriter, NewsWriterError
from ..services.site_sync import SiteSyncError
from .news import NewsModal, preview

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from ..db import CompRow

log = logging.getLogger(__name__)

STATE_KEY = "uutisluonnokset"
COST_KEY = "uutisluonnokset.hinta"       # {"2027": 0.4321}
MAX_FIXES = 2
MAX_TRIES = 5                            # tunnin välein
DRAFT_FIELDS = ("id", "title", "text", "day", "kind", "lead", "host", "checks", "price")
_WEEKLY_RE = re.compile(r"viikkari|viikkokisa|parikisa", re.I)


def is_official(row: "CompRow", home_course: str) -> bool:
    """Kotiradan virallinen kisa: seuran viikkari tai parikisa, PDGA-kisa tai seuranmestaruus.

    Kuka tahansa voi tehdä Metrixiin kisan kotiradalle (harjoituskierros, porukan oma kisa). Ne jäävät pois,
    koska niiden tyyppi ei ole PDGA eikä nimi ole seuran viikkarin, parikisan tai seuranmestaruuden.
    """
    if not course_matches(row.course, home_course) or records.is_round(row.name):
        return False
    if "pdga" in (row.tier or "").lower():
        return True
    if "seuranmestaruus" in row.name.lower():
        return "lakeus" in row.name.lower()
    if (row.tier or "").lower() not in ("weekly", "double", "double weekly"):
        return False
    name = (name_parts(row.name) or [""])[-1]
    return bool(_WEEKLY_RE.search(name)) and course_matches(row.name, home_course)


class DraftEditor:
    """Lomakkeen (NewsModal) vastapuoli ylläpidon kanavan luonnokselle."""

    def __init__(self, cog: "NewsDrafts", key: str, draft: news.Draft):
        self.cog, self.key, self.draft = cog, key, draft

    def closed(self) -> bool:
        return self.key in self.cog.busy or self.key not in self.cog.open

    async def show(self, interaction: discord.Interaction) -> None:
        await self.cog.keep(self.key, self.draft)        # ensin talteen: Julkaise vie aina viimeisimmän tekstin
        await interaction.response.edit_message(content=None, embed=self.cog.embed(self.draft), view=self.cog.view)


class DraftView(discord.ui.View):
    """Pysyvät napit (custom_id + timeout=None). Luonnos löytyy viestin numerolla."""

    def __init__(self, cog: "NewsDrafts"):
        super().__init__(timeout=None)
        self.cog = cog

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        perms = getattr(interaction.user, "guild_permissions", None)
        key = str(interaction.message.id)
        text = ""
        if not (perms and perms.manage_guild):
            text = "Vain ylläpito voi käsitellä luonnoksen."
        elif key in self.cog.busy:
            text = "Luonnosta käsitellään jo."
        elif key not in self.cog.open:
            text = "Luonnos on jo käsitelty."
        if text:
            await interaction.response.send_message(text, ephemeral=True)
        return not text

    @discord.ui.button(label="Julkaise", style=discord.ButtonStyle.success, custom_id="uutisluonnos:julkaise")
    async def publish(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self.cog.publish(interaction, str(interaction.message.id))

    @discord.ui.button(label="Muokkaa", style=discord.ButtonStyle.primary, custom_id="uutisluonnos:muokkaa")
    async def edit(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        key = str(interaction.message.id)
        if len(self.cog.open[key]["text"]) > news.TEXT_MAX:
            await interaction.response.send_message("Teksti on liian pitkä Discordin lomakkeeseen. Julkaise se ensin ja "
                                                    "muokkaa taulukossa LakeusSiteData, välilehti Raportit.", ephemeral=True)
            return
        await interaction.response.send_modal(NewsModal(DraftEditor(self.cog, key, self.cog.draft(key))))

    @discord.ui.button(label="Hylkää", style=discord.ButtonStyle.danger, custom_id="uutisluonnos:hylkaa")
    async def reject(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        key = str(interaction.message.id)
        self.cog.busy.add(key)
        try:
            await interaction.response.edit_message(content="Luonnos on hylätty. Sivulle ei viety mitään.", view=None)
            await self.cog.keep(key, None)
        finally:
            self.cog.busy.discard(key)


class NewsDrafts(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot, self.db = bot, bot.db
        self.writer = NewsWriter(bot.config.anthropic_api_key)
        self.view = DraftView(self)
        self._writing = asyncio.Lock()           # yksi luonnos kerrallaan, jotta hinta kuuluu oikealle luonnokselle
        self._written: dict[str, tuple[float, Article]] = {}   # (vuoden summa ennen, teksti), joiden tarkistus on kesken
        self.busy: set[str] = set()              # luonnokset, joita viedään sivulle
        self.queue: list[dict] = []              # {"id", "tries", "draft"?}
        self.done: list[str] = []                # kisat, joista luonnos on jo tehty tai jonossa
        self.open: dict[str, dict] = {}          # viestin numero -> luonnoksen kentät
        self._work = asyncio.Lock()              # yksi luonnos kerrallaan
        self._spend = asyncio.Lock()             # hinta kirjataan ennen seuraavaa kutsua
        self._tasks: set[asyncio.Task] = set()

    async def cog_load(self) -> None:
        await self.load()
        self.bot.add_view(self.view)
        self.loop.start()

    async def cog_unload(self) -> None:
        self.loop.cancel()

    @property
    def site(self):
        return self.bot.get_cog("Site")

    # -------------------------------------------------------------- #
    # Tila tietokannassa
    # -------------------------------------------------------------- #
    async def load(self) -> None:
        state = json.loads(await self.db.get_setting(STATE_KEY) or "{}")
        self.queue, self.done, self.open = state.get("jono", []), state.get("tehdyt", []), state.get("avoimet", {})

    async def save(self) -> None:
        await self.db.set_setting(STATE_KEY, json.dumps(
            {"jono": self.queue, "tehdyt": self.done[-200:], "avoimet": self.open}, ensure_ascii=False))

    async def keep(self, key: str, draft: news.Draft | None) -> None:
        """Tallentaa avoimen luonnoksen tai poistaa käsitellyn (None)."""
        if draft is None:
            self.open.pop(key, None)
        else:
            self.open[key] = _fields(draft)
        await self.save()

    def draft(self, key: str) -> news.Draft:
        return news.Draft(**self.open[key])

    async def spent(self) -> float:
        costs = json.loads(await self.db.get_setting(COST_KEY) or "{}")
        return float(costs.get(str(self.bot.now().year), 0.0))

    async def _pay(self, cost: float, year: int) -> None:
        costs = json.loads(await self.db.get_setting(COST_KEY) or "{}")
        costs[str(year)] = round(float(costs.get(str(year), 0.0)) + cost, 6)
        await self.db.set_setting(COST_KEY, json.dumps(costs))

    # -------------------------------------------------------------- #
    # Kirjoitus
    # -------------------------------------------------------------- #
    async def _facts(self, comp_id: str) -> news_facts.Facts:
        async def get(cid: str) -> str:
            try:
                return await self.bot.http_client.get_text(API_URL.format(id=cid))
            except FetchError as exc:
                raise NewsFactsError("Kisan tietoja ei saatu haettua Metrixistä.") from exc

        text = await get(comp_id)
        try:
            comp = json.loads(text).get("Competition") or {}
            texts, ids = [text], [comp_id]
            if parse_results_json(text) is None:           # monikierroksinen kisa: tulokset ovat kierroksilla
                ids = sub_competition_ids(text)
                if not 1 <= len(ids) <= MAX_ROUNDS:
                    raise NewsFactsError("Kisalla ei ole tuloksia Metrixissä.")
                texts = []
                for cid in ids:
                    if texts:
                        await asyncio.sleep(1)             # ei kuormiteta Metrixiä
                    texts.append(await get(cid))
        except (ValueError, AttributeError) as exc:
            raise NewsFactsError("Metrixin vastausta ei voitu lukea.") from exc
        home = self.bot.config.home_course
        at_home = course_matches(str(comp.get("CourseName") or ""), home)
        name = str(comp.get("Name") or "").replace("&rarr;", "→")
        return news_facts.build(texts, name, f"{home}, Ilmajoki" if at_home else "", self.bot.now().date(),
                                await self._record(ids))

    async def _record(self, ids: list[str]) -> str:
        """Kisassa syntynyt tai tasoitettu rataennätys (records.py), tyhjä = ei ennätystä."""
        best = None
        for cid in ids:
            found = await records.news_for(self.db, cid)
            for rounds, word in ((found.new, "uusi"), (found.tied, "tasoitettu")) if found else ():
                if rounds and (best is None or rounds[0].total < best[0][0].total):
                    best = rounds, word
        return f"{best[1]}: {', '.join(player_name(r.name) for r in best[0])} {best[0][0].score}" if best else ""

    async def _earlier(self) -> list[str]:
        """Kolme viimeisintä uutista, jotta seuraava alkaa eri tavalla."""
        rows = []
        if self.site is not None and self.site.sheet.configured:
            try:
                rows = await self.site.news_rows()
            except SiteSyncError as exc:
                log.warning("Aiempia uutisia ei saatu luettua: %s", exc)
        found = [(str(r.get("otsikko") or ""), news.summary(str(r.get("teksti") or ""))) for r in rows
                 if r.get("tyyppi") == "uutinen" and not news.is_hidden(r)]
        found = [(d["title"], news.summary(d["text"])) for d in reversed(self.open.values())] + found
        return [f"- {title}. {start}" for title, start in found[:3]]

    async def _call(self, ask, *args) -> Article | Reading:
        async with self._spend:
            limit, spent = self.bot.config.news_budget_usd, await self.spent()
            if spent + MAX_CALL_USD > limit:
                raise NewsWriterError(f"Luonnosten vuosikatto {limit:g} $ on täynnä (käytetty {_usd(spent)}). "
                                      "Katto on asetus NEWS_BUDGET_USD.")
            year = self.bot.now().year           # sama vuosi varaukselle ja hyvitykselle
            await self._pay(MAX_CALL_USD, year)        # varaus: jää voimaan, jos botti sammuu kesken kutsun
            try:
                answer = await ask(*args)
            except NewsWriterError as exc:
                await self._pay(exc.cost - MAX_CALL_USD, year)
                raise
            await self._pay(answer.cost - MAX_CALL_USD, year)
            return answer

    async def write(self, comp_id: str) -> news.Draft:
        """Luonnos kisan tuloksista. Teksti korjataan enintään kahdesti, ja jäljelle jääneet virheet näytetään huomioina."""
        if not self.writer.configured:
            raise NewsWriterError("Kisauutisten kirjoitus ei ole käytössä (ANTHROPIC_API_KEY). Ohje: docs/UUTISET.md")
        facts = await self._facts(comp_id)
        earlier = await self._earlier()
        # Jos tarkistus ei onnistu, seuraava yritys jatkaa samasta tekstistä eikä maksa sitä uudelleen
        async with self._writing:
            before, article = self._written.get(comp_id, (await self.spent(), None))
            if article is None:
                article = await self._call(self.writer.write, facts.data, earlier)
                self._written[comp_id] = before, article
            return await self._finish(comp_id, facts, earlier, article, before)

    async def _finish(self, comp_id: str, facts: news_facts.Facts, earlier: list[str], article: Article, before: float) -> news.Draft:
        problems, count = await self._check(article, facts)
        self._written.pop(comp_id, None)
        for _ in range(MAX_FIXES):
            if not problems:
                break
            log.info("Uutisluonnoksen %s huomiot: %s", comp_id, problems)
            try:
                fixed = await self._call(self.writer.write, facts.data, earlier, article, problems)
                left, checked = await self._check(fixed, facts)
            except NewsWriterError as exc:
                log.warning("Uutisluonnosta %s ei saatu korjattua: %s", comp_id, exc)
                break
            if len(left) <= len(problems):
                article, problems, count = fixed, left, checked
        draft = news.Draft(id=f"uutinen_metrix_{comp_id}", day=facts.day, host=facts.host)
        draft.fill(article.title, f"{article.text}\n\nLähde: [Metrix](https://discgolfmetrix.com/{comp_id})", "")
        draft.notes = []
        draft.checks = problems
        spent = await self.spent()
        draft.price = (("" if problems else f"{count} tietoa tarkistettu Metrixistä, ")
                       + f"hinta {_usd(max(spent - before, 0))}, tänä vuonna {_usd(spent)}")
        rows = await self._site_rows()
        if any(str(r.get("id")) == draft.id for r in rows):
            draft.checks.insert(0, "Tästä kisasta on jo uutinen. Julkaise korvaa sen.")
        elif note := news.twin_note(draft, rows):
            draft.checks.insert(0, note)
        return draft

    async def _check(self, article: Article, facts: news_facts.Facts) -> tuple[list[str], int]:
        """Virheet ja tarkistettujen väitteiden määrä. Lukijan pitää onnistua: tarkistamatonta luonnosta ei näytetä."""
        args = article.title, article.text, news_facts.roster(facts), facts.data["kierroksia"]
        try:
            reading = await self._call(self.writer.read, *args)
        except NewsWriterError as exc:
            log.warning("Uutisluonnosta ei saatu tarkistettua, yritetään kerran uudelleen: %s", exc)
            reading = await self._call(self.writer.read, *args)
        claims = reading.claims
        if news_facts.uncovered(article.title, article.text, facts, claims):
            log.info("Lukijalta jäi kohtia väliin, luetaan uudelleen")
            try:                                  # molempien lukukertojen väitteet tarkistetaan
                claims = claims + (await self._call(self.writer.read, *args)).claims
            except NewsWriterError as exc:
                log.warning("Toinen lukukerta ei onnistunut: %s", exc)
        return news_facts.check(article.title, article.text, facts, claims), len(
            {(c.target, c.kind, c.round, c.value, c.extra, c.other) for c in claims})

    async def _site_rows(self) -> list[dict]:
        if self.site is None or not self.site.sheet.configured:
            return []
        try:
            return await self.site.news_rows()
        except SiteSyncError:
            return []

    # -------------------------------------------------------------- #
    # Jono ja ylläpidon kanava
    # -------------------------------------------------------------- #
    async def add(self, row: "CompRow") -> None:
        """Kisa jonoon, kun tulokset ovat valmiit (jobs.update_results). Muut kuin kotiradan viralliset ohitetaan."""
        if not (self.bot.config.news_drafts and self.writer.configured and is_official(row, self.bot.config.home_course)):
            return
        if row.id in self.done:
            return
        self.done.append(row.id)
        self.queue.append({"id": row.id, "name": row.name, "tries": 0})
        await self.save()
        task = asyncio.create_task(self.work())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def work(self) -> None:
        """Käy jonon läpi kerran. Epäonnistunut kisa yritetään uudelleen tunnin päästä."""
        async with self._work:
            for item in list(self.queue):
                try:
                    if "draft" not in item:          # valmista tekstiä ei makseta uudelleen, jos Discord ei vastannut
                        item["draft"] = _fields(await self.write(item["id"]))
                        await self.save()
                    await self._post(news.Draft(**item["draft"]))
                except Exception as exc:  # noqa: BLE001 - yhden kisan virhe ei pysäytä muita
                    known = isinstance(exc, (NewsFactsError, NewsWriterError))
                    log.warning("Uutisluonnos %s ei onnistunut: %s", item["id"], exc, exc_info=not known)
                    item["tries"] += 1
                    if item["tries"] >= MAX_TRIES:
                        self.queue.remove(item)
                        await self.save()
                        reason = str(exc) if known else "Tekninen virhe, katso botin loki."
                        try:
                            await self.bot.send_to("admin", content=(
                                f"Uutisluonnosta ei saatu kisasta {item['name']}: {reason} "
                                f"Voit yrittää uudelleen: /uutinen kisa:{item['id']}")[:1990])
                        except Exception:
                            log.exception("Ylläpidolle ei saatu ilmoitettua uutisluonnoksesta %s", item["id"])
                else:
                    self.queue.remove(item)
                await self.save()

    async def _post(self, draft: news.Draft) -> None:
        channel_id = await self.bot.channel_id("admin")
        if not channel_id:
            raise NewsWriterError("Ylläpidon kanavaa ei ole asetettu (/asetukset).")
        channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        message = await channel.send(embed=self.embed(draft), view=self.view)
        self.open[str(message.id)] = _fields(draft)

    def embed(self, draft: news.Draft) -> discord.Embed:
        return preview(draft, "Luonnos, ei vielä julkaistu")

    async def publish(self, interaction: discord.Interaction, key: str) -> None:
        draft = self.draft(key)
        self.busy.add(key)
        try:
            await interaction.response.edit_message(content="Viedään sivulle…")   # napit jäävät, jos yhteys katkeaa
            try:
                if not draft.ready or self.site is None or not self.site.sheet.configured:
                    raise SiteSyncError("Otsikko tai teksti puuttuu tai nettisivun taulukkoa ei ole asetettu.")
                reason = await self.site.save_news(draft.id, draft.changes())
            except Exception as exc:  # noqa: BLE001 - luonnos ei saa kadota: napit palaavat
                log.exception("Uutisluonnosta ei saatu vietyä (%s)", draft.id)
                text = str(exc) if isinstance(exc, SiteSyncError) else "Yritä uudelleen."
                await interaction.edit_original_response(content=f"Vienti epäonnistui. {text}"[:1990], view=self.view)
                return
            await self.keep(key, None)
            if cog := self.bot.get_cog("News"):
                cog.forget()
            link = f"{self.bot.config.site_url}/uutiset/#{draft.id}"
            await interaction.edit_original_response(
                content=reason[:1990] or f"Uutinen on viety sivulle: {link}\n{news.DELAY}", view=None)
        finally:
            self.busy.discard(key)

    @tasks.loop(hours=1)
    async def loop(self) -> None:
        if self.queue:
            await self.work()

    @loop.before_loop
    async def _ready(self) -> None:
        await self.bot.wait_until_ready()


def _fields(draft: news.Draft) -> dict:
    return {k: v for k, v in asdict(draft).items() if k in DRAFT_FIELDS}


def _usd(value: float) -> str:
    return f"{value:.2f} $".replace(".", ",")


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(NewsDrafts(bot))
