"""/uutinen: uutisen kirjoitus, korjaus, piilotus ja poisto nettisivulla (ylläpitäjä).

    /uutinen                      lomake (otsikko, teksti, päivä) → esikatselu → Julkaise
    /uutinen kuva:<kuva>          sama kuvan kanssa (vaatii kuvarepon, docs/UUTISET.md)
    /uutinen kisa:<Metrix-linkki> Claude kirjoittaa kisan tuloksista luonnoksen samaan esikatseluun (news_drafts.py)
    /uutinen muokkaa:<uutinen>    julkaistu uutinen tai viikkariraportti: muokkaa, vaihda kuva, piilota, palauta tai poista

Esikatselu näkyy vain komennon käyttäjälle, eikä mitään viedä ennen painallusta. Uutinen menee samaan jonoon
kuin viikkariraportit (cogs/site.py), joten se ei katoa, vaikka Google ei vastaisi. Sisältö ja tarkistukset: news.py.
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import time
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from .. import news
from ..dates import date_fi
from ..news_facts import NewsFactsError
from ..services.news_images import MAX_BYTES, NewsImageError, NewsImages, prepare
from ..services.news_writer import NewsWriterError
from ..services.site_sync import SiteSyncError

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from .site import Site

log = logging.getLogger(__name__)

VIEW_SECONDS = 14 * 60            # Discordin vastaus vanhenee 15 minuutissa
CACHE_SECONDS = 60                # ehdotuslista haetaan taulukosta enintään kerran minuutissa
SUGGEST_SECONDS = 2.5             # Discord odottaa ehdotuksia 3 sekuntia
TYPE_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in news.TYPES.items()]
NO_SHEET = "Nettisivun taulukkoa ei ole asetettu, joten uutista ei voi julkaista. Ohje: docs/SIVUSTO.md"


def preview(d: news.Draft, state: str, twin: str = "") -> discord.Embed:
    """Uutinen Discordissa: teksti, etusivun teksti ja huomiot. `twin` = huomio samasta uutisesta sivulla."""
    embed = discord.Embed(title=d.title[:256], description=d.text[:4096], colour=0x173326)
    embed.set_footer(text=f"{news.TYPES.get(d.kind, d.kind.capitalize())} · {date_fi(d.day)} · {state}"
                     + (f" · {d.price}" if d.price else ""))
    notes = d.notes + d.checks + news.warnings(d.title, f"{d.text}\n{d.lead}")
    if twin and twin not in notes:
        notes.insert(0, twin)
    if len(d.text) > 4096:
        notes.insert(0, "Teksti on pitkä: tässä näkyy vain sen alku, mutta sivulle menee koko teksti.")
    if d.image and d.picture_count:
        notes.append(f"Uusi kuva korvaa uutisen vanhat kuvat ({d.picture_count}).")
    elif d.picture_count > 1:
        notes.append(f"Uutisessa on {d.picture_count} kuvaa, joista tässä näkyy ensimmäinen.")
    if d.host:
        embed.add_field(name="Väyläisäntä", value=d.host[:1024], inline=False)
    if d.lead:
        embed.add_field(name="Etusivun teksti", value=d.lead[:1024], inline=False)
    if notes:
        lines, shown = [f"- {n}"[:500] for n in notes], []
        while lines and len("\n".join(shown + lines[:1])) <= 980:
            shown.append(lines.pop(0))
        if lines:
            shown.append(f"… ja {len(lines)} muuta huomiota")
        embed.add_field(name="Huomaa", value="\n".join(shown), inline=False)
    return embed


class NewsModal(discord.ui.Modal):
    """Lomake: otsikko, teksti, etusivun teksti, päivä ja väyläisäntä."""

    def __init__(self, editor: "NewsEditor"):
        super().__init__(title="Uutinen nettisivulle", timeout=60 * 60)
        self.editor = editor
        draft = editor.draft
        self.headline = discord.ui.TextInput(label="Otsikko", default=draft.title or None,
                                             max_length=max(news.TITLE_MAX, len(draft.title)),
                                             placeholder="Mitä tapahtui: tekijä ja teko")
        self.body = discord.ui.TextInput(
            label="Teksti", style=discord.TextStyle.paragraph, default=draft.text or None, max_length=news.TEXT_MAX,
            placeholder="Tärkein asia ensin. Linkki: [teksti](https://osoite)")
        self.lead = discord.ui.TextInput(
            label="Etusivun teksti (tyhjä = 1. kappale)", style=discord.TextStyle.paragraph, required=False,
            default=draft.lead or None, max_length=max(news.SUMMARY_MAX, len(draft.lead)))
        self.day = discord.ui.TextInput(label="Päivä", default=date_fi(draft.day) or None, max_length=20)
        self.host = discord.ui.TextInput(label="Väyläisäntä (viikkokisa)", required=False, default=draft.host or None,
                                         max_length=max(news.TITLE_MAX, len(draft.host)), placeholder="Yrityksen nimi")
        for item in (self.headline, self.body, self.lead, self.day, self.host):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if self.editor.closed():          # lomake oli auki, kun Julkaise painettiin
            await self._return_text(interaction, "Uutinen on jo viety tai poistettu, tai sitä käsitellään parhaillaan, joten tätä muutosta "
                                                 "ei tallennettu. Tekstisi on tässä.")
            return
        self.fill()
        await self.editor.show(interaction)

    def fill(self) -> None:
        self.editor.draft.fill(self.headline.value, self.body.value, self.day.value, self.lead.value, self.host.value)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("Uutislomake epäonnistui", exc_info=error)
        await self._return_text(interaction, "Lomakkeen käsittely epäonnistui. Tekstisi on tässä.")

    async def _return_text(self, interaction: discord.Interaction, why: str) -> None:
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        text = discord.Embed(title=self.headline.value[:256], description=self.body.value[:4096])
        await send(why, embed=text, ephemeral=True)


class NewsEditor(discord.ui.View):
    """Esikatselu ja napit. Vain komennon käyttäjä näkee ne."""

    def __init__(self, cog: "News", draft: news.Draft):
        super().__init__(timeout=VIEW_SECONDS)
        self.cog, self.draft = cog, draft
        self.last: discord.Interaction | None = None      # viimeisin vastaus, jolla esikatselua voi päivittää
        self._buttons()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.draft.busy:               # vienti on alkanut: nappi ehti lähteä ennen kuin napit poistuivat
            await interaction.response.send_message("Uutista viedään jo sivulle.", ephemeral=True)
        return not self.draft.busy

    async def on_timeout(self) -> None:
        if self.last is not None and not self.draft.busy:
            try:
                await self.last.edit_original_response(
                    content="Esikatselu vanheni, eikä sitä viety sivulle. Aloita uudelleen: /uutinen", view=None)
            except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError):
                pass                      # vastaus ehti vanhentua tai yhteys katkesi

    def closed(self) -> bool:
        return self.draft.busy

    def _buttons(self) -> None:
        d = self.draft
        self.clear_items()
        new = d.original is None
        self.publish.label = "Julkaise" if new else "Tallenna muutokset"
        self.publish.disabled = not d.ready or not (new or d.changes() or d.image)
        self.add_item(self.publish)
        self.add_item(self.edit)
        if d.image or d.images:
            old = d.picture_count
            self.no_image.label = f"Poista kuvat ({old})" if old > 1 and not d.image else "Poista kuva"
            self.add_item(self.no_image)
        if not new:
            self.visibility.label = "Palauta sivulle" if news.is_hidden(d.original) else "Piilota sivulta"
            self.visibility.disabled = not d.ready
            self.add_item(self.visibility)
            self.add_item(self.delete)
        self.add_item(self.cancel)

    def embed(self) -> discord.Embed:
        d = self.draft
        state = "Esikatselu, ei vielä julkaistu"
        if d.original is not None:
            state = "Piilotettu sivulta" if news.is_hidden(d.original) else "Sivulla"
            if d.changes() or d.image:
                state += ", muutoksia ei ole tallennettu"
        embed = preview(d, state, news.twin_note(d, self.cog.known) if d.original is None else "")
        if d.image:
            embed.set_image(url="attachment://kuva.jpg")
        elif first := d.images.split("|")[0].strip():
            if not first.startswith("https://"):
                first = f"{self.cog.bot.config.site_url}/{first.removeprefix('./')}"
            embed.set_image(url=first)
        return embed

    def files(self) -> list[discord.File]:
        return [discord.File(io.BytesIO(self.draft.image), "kuva.jpg")] if self.draft.image else []

    async def show(self, interaction: discord.Interaction) -> None:
        """Esikatselu: ensimmäisellä kerralla uusi viesti, sen jälkeen sama viesti päivittyy.

        Napit tehdään aina uudelleen, koska vanhat ovat voineet vanhentua lomakkeen ollessa auki."""
        if self.last is not None:
            fresh = NewsEditor(self.cog, self.draft)
            fresh.last = interaction
            await interaction.response.edit_message(content=None, embed=fresh.embed(), attachments=fresh.files(), view=fresh)
            self.stop()                   # vasta nyt: jos päivitys epäonnistuu, vanhat napit toimivat yhä
            return
        self._buttons()
        self.last = interaction
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(embed=self.embed(), files=self.files(), view=self, ephemeral=True)

    async def _finish(self, interaction: discord.Interaction, text: str) -> None:
        self.stop()
        await interaction.edit_original_response(content=text, embed=None, attachments=[], view=None)

    async def _save(self, interaction: discord.Interaction, extra: dict | None = None) -> None:
        """Vie muutokset ja kentät `extra` (piilotus tai palautus). Napit ovat poissa viennin ajan."""
        self.draft.busy = True
        try:
            await interaction.response.edit_message(content="Viedään sivulle…", view=None)
        except Exception:                 # myös verkkovirhe: mitään ei ole viety, joten napit toimivat yhä
            self.draft.busy = False
            raise
        self.last = interaction
        d = self.draft
        try:
            if d.image:
                d.images = await self.cog.images.upload(d.id, d.image)
                d.image = b""
            changes = d.changes() | (extra or {})
            reason = await self.cog.site.save_news(d.id, changes)
        except Exception as exc:  # noqa: BLE001 - teksti ei saa kadota: esikatselu jää auki
            if not isinstance(exc, NewsImageError):
                log.exception("Uutista ei saatu vietyä (%s)", d.id)
            d.busy = False
            d.notes = [str(exc) if isinstance(exc, NewsImageError) else "Vienti epäonnistui. Yritä uudelleen."]
            self._buttons()
            await interaction.edit_original_response(content=None, embed=self.embed(), attachments=self.files(), view=self)
            return
        self.cog.forget()
        link = f"{self.cog.bot.config.site_url}/uutiset/#{d.id}"
        hidden = changes.get("julkaistu", "TRUE" if d.original is None else d.original.get("julkaistu"))
        what = f"Uutinen on viety sivulle: {link}\n{news.DELAY}"
        if news.is_hidden({"julkaistu": hidden}):
            what = (f"Uutinen on piilotettu. {news.DELAY}" if "julkaistu" in changes
                    else "Muutokset on tallennettu. Uutinen on yhä piilotettu sivulta.")
        if reason:
            what = reason[:1900]
        await self._finish(interaction, what)

    @discord.ui.button(label="Julkaise", style=discord.ButtonStyle.success)
    async def publish(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._save(interaction)

    @discord.ui.button(label="Muokkaa", style=discord.ButtonStyle.primary)
    async def edit(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if len(self.draft.text) > news.TEXT_MAX:
            await interaction.response.send_message("Teksti on liian pitkä Discordin lomakkeeseen. Muokkaa julkaistua "
                                                    "uutista taulukossa LakeusSiteData, välilehti Raportit.", ephemeral=True)
            return
        await interaction.response.send_modal(NewsModal(self))

    @discord.ui.button(label="Poista kuva", style=discord.ButtonStyle.secondary)
    async def no_image(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        # Ensin pois uusi, vielä viemätön kuva, sitten uutisen vanhat kuvat
        if self.draft.image:
            self.draft.image = b""
        else:
            self.draft.images = ""
        await self.show(interaction)

    @discord.ui.button(label="Piilota sivulta", style=discord.ButtonStyle.secondary)
    async def visibility(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._save(interaction, {"julkaistu": "TRUE" if news.is_hidden(self.draft.original) else "FALSE"})

    @discord.ui.button(label="Poista uutinen", style=discord.ButtonStyle.danger)
    async def delete(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.edit_message(
            content="Poistetaanko tämä uutinen pysyvästi? Poistettua uutista ei voi palauttaa botilla. "
                    "Jos haluat sen ehkä takaisin, valitse Takaisin ja Piilota sivulta.", view=ConfirmDelete(self))
        self.last = interaction

    async def remove(self, interaction: discord.Interaction) -> None:
        """Poistaa uutisen taulukosta. Kutsutaan vasta vahvistuksen jälkeen."""
        self.draft.busy = True
        try:
            await interaction.response.edit_message(content="Poistetaan…", view=None)
        except Exception:                 # mitään ei ole poistettu, joten napit toimivat yhä
            self.draft.busy = False
            raise
        self.last = interaction
        try:
            reason = await self.cog.site.delete_news(self.draft.id)
        except Exception:  # noqa: BLE001 - esikatselu ja napit palaavat
            log.exception("Uutista ei saatu poistettua (%s)", self.draft.id)
            self.draft.busy = False
            self.draft.notes = ["Poisto epäonnistui. Yritä uudelleen."]
            self._buttons()
            await interaction.edit_original_response(content=None, embed=self.embed(), attachments=self.files(), view=self)
            return
        self.cog.forget(self.draft.id)
        await self._finish(interaction, reason[:1900] or f"Uutinen on poistettu: {self.draft.title}\n{news.DELAY}")

    @discord.ui.button(label="Peruuta", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="Peruttu. Sivulle ei viety mitään.", embed=None,
                                                attachments=[], view=None)
        self.stop()


class ConfirmDelete(discord.ui.View):
    """Vahvistus ennen poistoa. Vanhenemisen hoitaa esikatselun oma ajastin (NewsEditor.on_timeout)."""

    def __init__(self, editor: NewsEditor):
        super().__init__(timeout=VIEW_SECONDS + 60)
        self.editor = editor

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.editor.interaction_check(interaction)

    @discord.ui.button(label="Poista pysyvästi", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self.editor.remove(interaction)
        self.stop()

    @discord.ui.button(label="Takaisin", style=discord.ButtonStyle.secondary)
    async def back(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self.editor.show(interaction)
        self.stop()


class News(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        cfg = bot.config
        self.images = NewsImages(bot._session, cfg.news_image_repo, cfg.news_image_token)
        self._rows: list[dict] = []
        self._read_at = 0.0
        self._version = 0                 # kasvaa, kun uutisia muutetaan
        self._reading: asyncio.Task | None = None

    @property
    def site(self) -> "Site | None":
        return self.bot.get_cog("Site")

    @property
    def known(self) -> list[dict]:
        """Viimeksi luetut taulukon rivit (uuden uutisen vertailuun)."""
        return self._rows

    def _read(self) -> asyncio.Task:
        """Lukee taulukon taustalla, ellei luku ole jo käynnissä."""
        if self._reading is None or self._reading.done():
            self._reading = asyncio.create_task(self.rows())
            self._reading.add_done_callback(lambda t: t.cancelled() or t.exception())   # virheen näkee vain odottaja
        return self._reading

    def forget(self, removed: str = "") -> None:
        """Lista luetaan seuraavalla kerralla uudelleen. `removed` = juuri poistettu uutinen."""
        self._read_at = 0.0
        self._version += 1
        self._rows = [r for r in self._rows if str(r["id"]).strip() != removed]

    async def rows(self, fresh: bool = False) -> list[dict]:
        if fresh or not self._read_at or time.monotonic() - self._read_at > CACHE_SECONDS:
            version = self._version
            rows = await self.site.news_rows()
            if version != self._version:         # uutisia muutettiin luvun aikana: luetaan uudelleen
                return await self.rows(fresh=True)
            self._rows, self._read_at = rows, time.monotonic()
        return self._rows

    @app_commands.command(name="uutinen", description="Kirjoita uutinen nettisivulle tai korjaa, piilota tai poista vanha (ylläpitäjä)")
    @app_commands.guild_only()             # yksityisviestissä oikeuksia ei tarkisteta
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        kuva="Uutisen kuva (JPG tai PNG)",
        muokkaa="Julkaistu uutinen, jota korjataan tai joka piilotetaan tai poistetaan. Tyhjä = uusi uutinen",
        tyyppi="Uuden uutisen tyyppi (oletus Uutinen)",
        kisa="Metrix-kisan linkki tai numero: Claude kirjoittaa tuloksista luonnoksen",
    )
    @app_commands.choices(tyyppi=TYPE_CHOICES)
    async def uutinen(self, interaction: discord.Interaction, kuva: discord.Attachment | None = None,
                      muokkaa: str | None = None, tyyppi: app_commands.Choice[str] | None = None,
                      kisa: str | None = None) -> None:
        async def refuse(text: str) -> None:
            await interaction.response.send_message(text, ephemeral=True)

        if self.site is None or not self.site.sheet.configured:
            return await refuse(NO_SHEET)
        if kuva is not None:
            if not self.images.configured:
                return await refuse("Kuvien vienti ei ole vielä käytössä (NEWS_IMAGE_REPO ja NEWS_IMAGE_TOKEN). "
                                    "Uutisen voi julkaista ilman kuvaa. Ohje: docs/UUTISET.md")
            if not (kuva.content_type or "").startswith("image/") or kuva.size > MAX_BYTES:
                return await refuse(f"Liitteen pitää olla kuva, enintään {MAX_BYTES // 1_000_000} Mt.")
        if kisa is not None:
            return await self._from_competition(interaction, kisa, kuva)
        if muokkaa is None:
            self._read()                   # lista on valmis, kun lomake lähetetään: huomio samasta uutisesta sivulla
            draft = news.Draft.new(self.bot.now(), tyyppi.value if tyyppi else "uutinen")
            editor = NewsEditor(self, draft)
            if kuva is None:
                await interaction.response.send_modal(NewsModal(editor))
                return
            # Kuvan haku voi kestää yli 3 sekuntia, eikä lomaketta voi avata sen jälkeen: kuva haetaan rinnalla.
            loading = asyncio.create_task(self._load(kuva))
            await interaction.response.send_modal(PictureModal(editor, loading))
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            row = next((r for r in await self.rows(fresh=True) if str(r["id"]).strip() == muokkaa.strip()), None)
            if row is None:
                await interaction.followup.send("Uutista ei löytynyt. Valitse se ehdotuksista.", ephemeral=True)
                return
            draft = news.Draft.from_row(row)
            if kuva is not None:
                draft.image = await self._load(kuva)
        except (SiteSyncError, NewsImageError) as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        await NewsEditor(self, draft).show(interaction)

    async def _from_competition(self, interaction: discord.Interaction, kisa: str,
                                kuva: discord.Attachment | None) -> None:
        """/uutinen kisa: — luonnos kisan tuloksista samaan esikatseluun kuin itse kirjoitettu uutinen."""
        drafts = self.bot.get_cog("NewsDrafts")
        number = re.fullmatch(r"\s*(?:https?://(?:www\.)?discgolfmetrix\.com/)?(\d+)\S*\s*", kisa)
        if drafts is None or number is None:
            await interaction.response.send_message("Anna kisan Metrix-linkki tai numero, esim. 3751598.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            image = await self._load(kuva) if kuva is not None else b""      # ensin kuva: luonnos maksaa
            draft = await drafts.write(number.group(1))
            draft.image = image
        except (NewsFactsError, NewsWriterError, NewsImageError) as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        await NewsEditor(self, draft).show(interaction)

    @staticmethod
    async def _load(attachment: discord.Attachment) -> bytes:
        try:
            data = await attachment.read()
        except (discord.DiscordException, aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise NewsImageError("Kuvaa ei saatu haettua Discordista. Liitä se uudelleen.") from exc
        return await asyncio.to_thread(prepare, data)

    @uutinen.autocomplete("muokkaa")
    async def _suggest(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        if self.site is None or not self.site.sheet.configured:
            return []
        reading = self._read()
        try:                    # haku jatkuu taustalla, ja seuraava kirjain saa valmiin listan
            rows = await asyncio.wait_for(asyncio.shield(reading), SUGGEST_SECONDS)
        except (SiteSyncError, asyncio.TimeoutError):
            rows = self._rows
        names = [f"{date_fi(news.row_date(row))} {row.get('otsikko', '')}" for row in rows]
        out = []
        for row, name in zip(rows, names):
            full = name
            if names.count(name) > 1:      # sama päivä ja otsikko: lähde erottaa uutiset toisistaan
                name = f"{name[:55]} ({news.origin(str(row['id']).strip())})"
            if news.is_hidden(row):
                name = f"(piilotettu) {name}"
            if current.lower() not in f"{full} {name}".lower() or len(str(row["id"])) > 100:
                continue
            out.append(app_commands.Choice(name=name[:100], value=str(row["id"]).strip()))
        return out[:25]


class PictureModal(NewsModal):
    """Lomake, jonka aikana kuva haetaan. Kuvan virhe näkyy esikatselussa, eikä teksti katoa."""

    def __init__(self, editor: NewsEditor, loading: asyncio.Task):
        super().__init__(editor)
        self.loading = loading
        loading.add_done_callback(lambda t: t.cancelled() or t.exception())   # lomake suljettu: virhettä ei lue kukaan

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        draft = self.editor.draft
        self.fill()
        try:
            draft.image = await self.loading
        except NewsImageError as exc:
            draft.notes.append(str(exc))
        await self.editor.show(interaction)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(News(bot))
