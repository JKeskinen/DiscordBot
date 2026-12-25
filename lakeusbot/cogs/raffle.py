"""Arvonnat Discordissa.

    /arvonta     lomake (kuvaus, kanava, osallistujat ja kuva) → esikatselu → Julkaise   (ylläpitäjä)

Esikatselu näkyy vain komennon käyttäjälle, kuten uutisissa (cogs/news.py). Päättymisaika valitaan esikatselun
valikoista, koska lomakkeeseen mahtuu vain viisi kohtaa eikä Discordissa ole päivän valitsinta. Arvonta julkaistaan
valitulla kanavalla (oletus: kanava, jolla komento annettiin) vakiotekstillä (TITLE, INTRO), ja botti lisää viestiin
valmiin reaktion.

Arvontaan osallistuu reagoimalla viestiin millä tahansa emojilla. Jokaisella on yksi arpa, vaikka reaktioita olisi
useita. Osallistujamäärä päivittyy viestiin muutaman sekunnin viiveellä.
Osallistujat valitaan lomakkeessa: Jäsenet = vahvistetut seuran jäsenet eli CLUB-roolin saaneet (cogs/club.py),
Kaikki = kaikki palvelimella olevat. Jos jäsenten arvontaan osallistuu joku muu, botti poistaa reaktion (tarvitsee
oikeuden "Hallitse viestejä") ja kertoo yksityisviestillä, miten mukaan pääsee. Rooli tarkistetaan uudelleen
arvontahetkellä.

Kun aika päättyy, botti arpoo voittajan ja ilmoittaa hänet samalla kanavalla. Voittaja tallennetaan ennen
ilmoitusta, joten arvontaa ei tehdä kahdesti, vaikka botti käynnistyisi välissä uudelleen. Jos botti on
kiinni päättymishetkellä, arvonta tehdään heti, kun botti on taas käynnissä. Mukana ovat arvontahetken
reaktiot: Discord ei kerro, milloin reaktio on annettu.

Arvonnan voi perua poistamalla arvontaviestin.
"""
from __future__ import annotations

import asyncio
import io
import logging
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..dates import fmt_date
from ..services.news_images import MAX_BYTES, NewsImageError, prepare

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)

EMOJI = "🎟️"
TITLE = "ARVONTA!"               # Juhon vakioteksti jokaisessa arvonnassa
INTRO = "Reagoi viestiin osallistuaksesi arvontaan. Onnea kaikille!"
DEFAULT_HOUR = 20                # valmis päättymisaika: viikon päästä klo 20
DEFAULT_DAYS = 7
DAY_CHOICES = 25                 # valittavat päivät tästä päivästä eteenpäin (Discordin valikon yläraja)
MINUTE_STEP = 5
VIEW_SECONDS = 14 * 60           # Discordin vastaus vanhenee 15 minuutissa
TEXT_MAX = 1500
COLOR_OPEN = 0xFFCD00            # seuran kulta
COLOR_DONE = 0x5C5C5C
IMAGE_NAME = "arvonta.jpg"
CHANNEL_TYPES = [discord.ChannelType.text, discord.ChannelType.news, discord.ChannelType.public_thread,
                 discord.ChannelType.private_thread, discord.ChannelType.news_thread]


def time_text(dt: datetime) -> str:
    """Kellonaika aina näkyvissä, myös keskiyöllä."""
    return f"{fmt_date(dt, with_time=False)} klo {dt.hour}:{dt.minute:02d}"


def with_count(embed: discord.Embed, participants: int) -> discord.Embed:
    """Osallistujamäärä alareunaan päättymisajan alle."""
    first = (embed.footer.text or "").split("\n")[0]
    count = f"Osallistujia yht: {participants}"
    return embed.copy().set_footer(text=f"{first}\n{count}" if first and not first.startswith("Osallistujia") else count)


def raffle_embed(text: str, ends_at: datetime) -> discord.Embed:
    embed = discord.Embed(title=TITLE, description=f"{INTRO}\n\n{text}", color=COLOR_OPEN)
    embed.set_footer(text=f"Päättyy {time_text(ends_at)}")
    return with_count(embed, 0)


def closed_embed(embed: discord.Embed, participants: int) -> discord.Embed:
    """Sama viesti arvonnan jälkeen: otsikko, kuvaus, kuva ja osallistujamäärä. Voittaja kerrotaan omassa viestissään."""
    done = embed.copy()
    done.title = "ARVONTA PÄÄTTYNYT"
    done.description = (embed.description or "").removeprefix(INTRO).strip()
    done.color = COLOR_DONE
    done.clear_fields()
    done.remove_footer()
    return with_count(done, participants)


def result_text(winner_id: str | None) -> str:
    return f"🎉 Voittaja on <@{winner_id}>. Onnea!" if winner_id else "Arvontaan ei tullut osallistujia."


def missing_permissions(channel: discord.TextChannel | discord.Thread, image: bool) -> list[str]:
    """Oikeudet, jotka botilta puuttuvat arvonnan pitämiseen kanavalla."""
    perms = channel.permissions_for(channel.guild.me)
    send = perms.send_messages_in_threads if isinstance(channel, discord.Thread) else perms.send_messages
    needed = [(perms.view_channel, "Näytä kanava"), (send, "Lähetä viestejä"), (perms.embed_links, "Upota linkkejä"),
              (perms.add_reactions, "Lisää reaktioita"), (perms.read_message_history, "Lue viestihistoriaa"),
              (perms.attach_files or not image, "Liitä tiedostoja")]
    return [name for ok, name in needed if not ok]


@dataclass
class RaffleDraft:
    """Keskeneräinen arvonta."""

    when: datetime
    channel: discord.TextChannel | discord.Thread | None
    text: str = ""
    members_only: bool = True
    image: bytes = b""
    notes: list[str] = field(default_factory=list)      # kuvan tai julkaisun virhe
    busy: bool = False                                  # käsitellään, julkaistu tai peruttu: napit eivät toimi
    view: "RafflePreview | None" = None                 # näkyvissä oleva esikatselu


@contextmanager
def editing(draft: RaffleDraft):
    """Muutoksen ajan napit eivät toimi. Jos muutos ei näy käyttäjälle asti, luonnos palaa ennalleen,
    jotta Julkaise vie aina sen, mitä esikatselussa näkyy."""
    before = (draft.when, draft.channel, draft.text, draft.members_only, draft.image, draft.notes)
    draft.busy = True
    try:
        yield
    except BaseException:
        draft.when, draft.channel, draft.text, draft.members_only, draft.image, draft.notes = before
        raise
    finally:
        draft.busy = False


class RaffleModal(discord.ui.Modal):
    """Uuden arvonnan tiedot yhdellä lomakkeella."""

    def __init__(self, cog: "Raffles", draft: RaffleDraft):
        super().__init__(title="Uusi arvonta", timeout=60 * 60)
        self.cog, self.draft = cog, draft
        self.text = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=TEXT_MAX,
                                         default=draft.text or None, placeholder="Palkinto ja muut tiedot")
        self.where = discord.ui.ChannelSelect(channel_types=CHANNEL_TYPES, required=True, placeholder="Valitse kanava",
                                              default_values=[draft.channel] if draft.channel else [])
        self.who = discord.ui.RadioGroup(options=[
            discord.RadioGroupOption(label="Jäsenet", value="jasenet", default=draft.members_only,
                                     description=f"Seuran jäsenet ({cog.bot.config.club_role}-rooli)"),
            discord.RadioGroupOption(label="Kaikki", value="kaikki", default=not draft.members_only)])
        self.picture = discord.ui.FileUpload(required=False, max_values=1)
        self.add_item(discord.ui.Label(text="Kuvaus", description="Mitä arvotaan?", component=self.text))
        self.add_item(discord.ui.Label(text="Kanava", description="Arvonta julkaistaan ja voittaja kerrotaan täällä.",
                                       component=self.where))
        self.add_item(discord.ui.Label(text="Osallistujat", component=self.who))
        self.add_item(discord.ui.Label(text="Kuva (valinnainen)", component=self.picture,
                                       description="Uusi kuva korvaa edellisen." if draft.image else None))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        draft = self.draft
        if draft.busy:                    # lomake oli auki, kun Julkaise painettiin
            await interaction.response.send_message(
                "Arvonta on jo julkaistu tai peruttu, tai sitä käsitellään parhaillaan, joten muutosta ei tallennettu.", ephemeral=True)
            return
        with editing(draft):
            await self._save(interaction)

    async def _save(self, interaction: discord.Interaction) -> None:
        draft = self.draft
        if interaction.message is None:
            await interaction.response.defer(ephemeral=True, thinking=True)      # uusi esikatselu
        else:
            await interaction.response.defer()                                   # sama esikatselu päivittyy
        draft.text, draft.notes = self.text.value.strip(), []
        draft.members_only = self.who.value != "kaikki"
        try:
            chosen = next(iter(self.where.values), None)
            draft.channel = (chosen.resolve() or await chosen.fetch()) if chosen else None
        except discord.HTTPException:
            draft.channel = None
            draft.notes.append("Botti ei näe valittua kanavaa.")
        if self.picture.values:
            try:
                draft.image = await self.cog.load_image(self.picture.values[0])
            except NewsImageError as exc:
                draft.notes.append(str(exc))
        await RafflePreview(self.cog, draft).show(interaction)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        log.error("Arvontalomake epäonnistui", exc_info=error)
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(f"Lomakkeen käsittely epäonnistui. Tekstisi on tässä:\n\n{self.text.value}", ephemeral=True,
                   allowed_mentions=discord.AllowedMentions.none())


class TimeSelect(discord.ui.Select):
    """Päättymisajan osa valikkona. `values` on (nimi, mitä ajasta muuttuu); muut osat pysyvät ennallaan."""

    def __init__(self, draft: RaffleDraft, placeholder: str, row: int, values: list[tuple[str, dict[str, int]]]):
        super().__init__(placeholder=placeholder, row=row, options=[
            discord.SelectOption(label=label, value=str(i), default=all(getattr(draft.when, k) == v for k, v in change.items()))
            for i, (label, change) in enumerate(values)])
        self.draft = draft
        self.changes = [change for _, change in values]

    async def callback(self, interaction: discord.Interaction) -> None:
        with editing(self.draft):
            await interaction.response.defer()
            at = self.draft.when.replace(**self.changes[int(self.values[0])], fold=0)
            self.draft.when = datetime.fromtimestamp(at.timestamp(), at.tzinfo)     # kesäaikaan siirryttäessä puuttuva tunti
            self.draft.notes = []
            await RafflePreview(self.view.cog, self.draft).show(interaction)


def day_options(now: datetime) -> list[tuple[str, dict[str, int]]]:
    out = []
    for i in range(DAY_CHOICES):
        d = now.date() + timedelta(days=i)
        name = {0: "Tänään ", 1: "Huomenna "}.get(i, "") + fmt_date(datetime(d.year, d.month, d.day))
        out.append((name, {"year": d.year, "month": d.month, "day": d.day}))
    return out


class RafflePreview(discord.ui.View):
    """Esikatselu ja napit. Vain komennon käyttäjä näkee ne, eikä mitään julkaista ennen painallusta."""

    def __init__(self, cog: "Raffles", draft: RaffleDraft):
        super().__init__(timeout=VIEW_SECONDS)
        self.cog, self.draft = cog, draft
        self.last: discord.Interaction | None = None
        self.publish.disabled = bool(cog.problems(draft))
        if not draft.image:
            self.remove_item(self.no_image)
        self.add_item(TimeSelect(draft, "Päättymispäivä", 0, day_options(cog.bot.now())))
        self.add_item(TimeSelect(draft, "Tunti", 1, [(f"Klo {h}", {"hour": h}) for h in range(24)]))
        self.add_item(TimeSelect(draft, "Minuutit", 2, [(f"{m:02d} minuuttia", {"minute": m}) for m in range(0, 60, MINUTE_STEP)]))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.draft.busy:
            await interaction.response.send_message("Arvontaa käsitellään parhaillaan.", ephemeral=True)
        return not self.draft.busy

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item) -> None:
        log.error("Arvonnan esikatselun toiminto epäonnistui", exc_info=error)
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send("Arvonta on jo julkaistu tai peruttu, mutta esikatselua ei voitu päivittää." if self.draft.busy
                   else "Toiminto ei onnistunut. Yritä uudelleen.", ephemeral=True)

    async def on_timeout(self) -> None:
        if self.last is not None and not self.draft.busy:
            try:
                await self.last.edit_original_response(
                    content="Esikatselu vanheni, eikä arvontaa julkaistu. Aloita uudelleen: /arvonta", view=None)
            except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError):
                pass                      # vastaus ehti vanhentua tai yhteys katkesi

    async def show(self, interaction: discord.Interaction) -> None:
        """Näyttää esikatselun viestissä, johon on jo vastattu (defer)."""
        self.last = interaction
        draft = self.draft
        embed, files = self.cog.build(draft)
        where = f" Kanava: {draft.channel.mention}" if draft.channel else ""
        who = "Jäsenet" if draft.members_only else "Kaikki"
        lines = [f"Esikatselu, ei vielä julkaistu.{where} · Osallistujat: {who}", "Valitse päättymisaika valikoista."]
        lines += [f"⚠️ {n}" for n in draft.notes + self.cog.problems(draft)]
        await interaction.edit_original_response(content="\n".join(lines), embed=embed, attachments=files, view=self)
        if draft.view is not None:        # vasta nyt: jos päivitys epäonnistuu, vanhat napit toimivat yhä
            draft.view.stop()
        draft.view = self

    @discord.ui.button(label="Julkaise", row=3, style=discord.ButtonStyle.success)
    async def publish(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        draft = self.draft
        draft.busy, draft.notes = True, []
        try:
            await interaction.response.edit_message(content="Julkaistaan…", view=None)
        except Exception:                 # mitään ei ole julkaistu, joten napit toimivat yhä
            draft.busy = False
            raise
        url = ""
        if not self.cog.problems(draft):  # aika tai oikeudet ovat voineet muuttua esikatselun aikana
            try:
                url = await self.cog.publish(draft, interaction.user.id)
            except Exception:             # noqa: BLE001 - tiedot eivät saa kadota: esikatselu jää auki
                log.exception("Arvonnan julkaisu epäonnistui")
                draft.notes = ["Julkaisu epäonnistui. Yritä uudelleen."]
        if not url:
            draft.busy = False
            await RafflePreview(self.cog, draft).show(interaction)
            return
        self.stop()
        await interaction.edit_original_response(
            content=f"Arvonta on julkaistu: {url}\nVoittaja arvotaan {time_text(draft.when)}. "
                    "Voit perua arvonnan poistamalla viestin.", embed=None, attachments=[], view=None)

    @discord.ui.button(label="Muokkaa", row=3, style=discord.ButtonStyle.primary)
    async def edit(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(RaffleModal(self.cog, self.draft))

    @discord.ui.button(label="Poista kuva", row=3, style=discord.ButtonStyle.secondary)
    async def no_image(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        with editing(self.draft):
            await interaction.response.defer()
            self.draft.image = b""
            await RafflePreview(self.cog, self.draft).show(interaction)

    @discord.ui.button(label="Peruuta", row=3, style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.draft.busy = True            # auki jäänyt lomake ei herätä peruttua arvontaa
        self.stop()
        await interaction.response.edit_message(content="Peruttu. Arvontaa ei julkaistu.", embed=None, attachments=[], view=None)


class Raffles(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        self._told: set[tuple[int, int]] = set()     # (viesti, käyttäjä): ohje lähetetty kerran
        self._reported: set[int] = set()             # arvonnat, joiden ongelmasta ylläpito on saanut viestin
        self._changed: set[int] | None = None        # viestit, joiden reaktiot ovat muuttuneet; None = tarkista kaikki
        self._is_member: dict[int, bool] = {}        # käyttäjä -> onko CLUB-rooli, vain näytettävää määrää varten
        self._announced: set[int] = set()            # ilmoitetut arvonnat: ei toista viestiä, jos tallennus epäonnistuu

    async def cog_load(self) -> None:
        self.draw_due.start()

    async def cog_unload(self) -> None:
        self.draw_due.cancel()

    def _role(self, guild: discord.Guild) -> discord.Role | None:
        return discord.utils.get(guild.roles, name=self.bot.config.club_role)

    # -------------------------------------------------------------- #
    # Uusi arvonta
    # -------------------------------------------------------------- #
    @app_commands.command(name="arvonta", description="Uusi arvonta (ylläpitäjä)")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def arvonta(self, interaction: discord.Interaction) -> None:
        here = interaction.channel if isinstance(interaction.channel, (discord.TextChannel, discord.Thread)) else None
        end = (self.bot.now() + timedelta(days=DEFAULT_DAYS)).replace(hour=DEFAULT_HOUR, minute=0, second=0, microsecond=0)
        draft = RaffleDraft(when=end, channel=here)
        await interaction.response.send_modal(RaffleModal(self, draft))

    def problems(self, draft: RaffleDraft) -> list[str]:
        """Syyt, joiden takia arvontaa ei voi julkaista. Tyhjä lista = valmis."""
        out = []
        if not draft.text:
            out.append("Kuvaus puuttuu.")
        if draft.when.timestamp() <= self.bot.now().timestamp():     # oikein myös, kun kellon tunti toistuu syksyllä
            out.append(f"Päättymisaika {time_text(draft.when)} on jo mennyt.")
        if draft.channel is None:
            out.append("Valitse kanava, jonka botti näkee.")
        elif draft.members_only and self._role(draft.channel.guild) is None:
            out.append(f"Palvelimelta ei löydy roolia {self.bot.config.club_role}, jolla seuran jäsenet tunnistetaan.")
        elif missing := missing_permissions(draft.channel, bool(draft.image)):
            out.append(f"Botilta puuttuu oikeuksia kanavalla {draft.channel.mention}: {', '.join(missing)}.")
        return out

    def build(self, draft: RaffleDraft) -> tuple[discord.Embed, list[discord.File]]:
        """Arvontaviesti: sama esikatselussa ja kanavalla."""
        embed = raffle_embed(draft.text, draft.when)
        if not draft.image:
            return embed, []
        embed.set_image(url=f"attachment://{IMAGE_NAME}")
        return embed, [discord.File(io.BytesIO(draft.image), IMAGE_NAME)]

    @staticmethod
    async def load_image(attachment: discord.Attachment) -> bytes:
        if attachment.size > MAX_BYTES:
            raise NewsImageError(f"Kuva saa olla enintään {MAX_BYTES // 1_000_000} Mt.")
        try:
            data = await attachment.read()
        except (discord.DiscordException, aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            raise NewsImageError("Kuvaa ei saatu haettua Discordista. Liitä se uudelleen.") from exc
        return await asyncio.to_thread(prepare, data)

    async def publish(self, draft: RaffleDraft, creator_id: int) -> str:
        """Julkaisee arvontaviestin ja tallentaa arvonnan. Palauttaa viestin osoitteen."""
        embed, files = self.build(draft)
        msg = await draft.channel.send(embed=embed, files=files)
        try:
            await self.db.add_raffle(draft.text, creator_id, draft.channel.id, msg.id, draft.when, self.bot.now(),
                                     draft.members_only)
        except Exception:
            await msg.delete()          # tallentamatonta arvontaa ei koskaan arvottaisi
            raise
        try:
            await msg.add_reaction(EMOJI)
        except (discord.HTTPException, aiohttp.ClientError, asyncio.TimeoutError, OSError):
            log.warning("Arvontaviestiin %s ei voitu lisätä reaktiota", msg.id)     # viestiin voi silti reagoida
        return msg.jump_url

    # -------------------------------------------------------------- #
    # Reaktiot: muut kuin seuran jäsenet saavat ohjeen
    # -------------------------------------------------------------- #
    @commands.Cog.listener()
    async def on_ready(self) -> None:
        self._changed = None             # yhteys alkoi alusta: katkon aikaisista reaktioista ei tullut tapahtumia

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent) -> None:
        self._mark(payload.message_id)

    @commands.Cog.listener()
    async def on_raw_reaction_clear(self, payload: discord.RawReactionClearEvent) -> None:
        self._mark(payload.message_id)

    @commands.Cog.listener()
    async def on_raw_reaction_clear_emoji(self, payload: discord.RawReactionClearEmojiEvent) -> None:
        self._mark(payload.message_id)

    def _mark(self, message_id: int) -> None:
        """Viestin osallistujamäärä lasketaan uudelleen seuraavalla kierroksella."""
        if self._changed is not None:
            self._changed.add(message_id)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        member = payload.member          # tuoreet roolit suoraan tapahtumasta
        if member is None or member.bot:
            return
        role = self._role(member.guild)
        self._is_member[member.id] = role in member.roles
        self._mark(payload.message_id)
        if not await self.db.is_open_members_raffle(payload.message_id):
            return
        if role is None or role in member.roles:
            return
        channel = self.bot.get_channel(payload.channel_id)
        if channel is not None:
            try:
                await channel.get_partial_message(payload.message_id).remove_reaction(payload.emoji, member)
            except discord.HTTPException:
                log.warning("Reaktiota ei voitu poistaa arvonnasta %s (puuttuuko oikeus Hallitse viestejä?)", payload.message_id)
        key = (payload.message_id, member.id)
        if key in self._told:
            return
        self._told.add(key)
        try:
            await member.send(
                "Tämä arvonta on seuran jäsenille. Jos olet jäsen, linkitä Metrix-numerosi komennolla /pelaaja linkita "
                "ja reagoi sitten uudelleen.")
        except discord.HTTPException:
            log.info("Yksityisviesti käyttäjälle %s ei mennyt perille", member.id)

    # -------------------------------------------------------------- #
    # Arpominen
    # -------------------------------------------------------------- #
    @tasks.loop(seconds=10)
    async def draw_due(self) -> None:
        try:
            rows = await self.db.due_raffles(self.bot.now())
        except Exception:
            log.exception("Arvontojen haku tietokannasta epäonnistui")
            return
        for row in rows:
            try:
                await self.finish(row)
            except Exception as exc:             # yritetään uudelleen seuraavalla kierroksella
                log.exception("Arvonta %s epäonnistui", row["id"])
                await self._report(row, exc)
        try:
            await self.update_counts()
        except Exception:
            log.exception("Arvontojen osallistujamäärien päivitys epäonnistui")

    async def update_counts(self) -> None:
        """Päivittää osallistujamäärän niihin avoimiin arvontoihin, joiden reaktiot ovat muuttuneet."""
        if self._changed is not None and not self._changed:
            return
        rows = await self.db.open_raffles()
        changed, self._changed = self._changed, set()
        for row in rows:
            message_id = int(row["message_id"])
            if changed is not None and message_id not in changed:
                continue
            try:
                channel = self.bot.get_channel(int(row["channel_id"])) or await self.bot.fetch_channel(int(row["channel_id"]))
                message = await channel.fetch_message(message_id)
                if not message.embeds:
                    continue
                count = await self.current_count(message, row["members_only"])
                embed = with_count(message.embeds[0], count)
                if embed.footer.text != message.embeds[0].footer.text:
                    await message.edit(embed=embed)
            except (discord.NotFound, discord.Forbidden) as exc:
                log.info("Arvonnan %s osallistujamäärää ei voi päivittää: %s", row["id"], exc)
            except Exception as exc:             # yhteysvirhe: yritetään uudelleen seuraavalla kierroksella
                log.warning("Arvonnan %s osallistujamäärän päivitys epäonnistui: %s", row["id"], exc)
                self._mark(message_id)

    async def current_count(self, message: discord.Message, members_only: bool) -> int:
        """Osallistujia tällä hetkellä. Roolit tulevat reaktiotapahtumista; Discordista haetaan vain tuntemattomat."""
        users = await self.reacted_users(message)
        if not members_only:
            return len(users)
        for user_id in users - self._is_member.keys():
            try:
                member = await message.guild.fetch_member(user_id)
                self._is_member[user_id] = self._role(message.guild) in member.roles
            except discord.NotFound:             # lähtenyt palvelimelta
                self._is_member[user_id] = False
        return sum(self._is_member[u] for u in users)

    @draw_due.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def finish(self, row: dict) -> None:
        """Arpoo voittajan (kerran) ja ilmoittaa hänet kanavalla."""
        message = None
        try:
            channel = self.bot.get_channel(int(row["channel_id"])) or await self.bot.fetch_channel(int(row["channel_id"]))
            if row["status"] == "open":
                message = await channel.fetch_message(int(row["message_id"]))
        except discord.NotFound:
            log.info("Arvonta %s peruttu: viesti tai kanava on poistettu", row["id"])
            await self.db.set_raffle_status(row["id"], "cancelled")
            return
        winner, participants = row["winner_id"], row["participants"]
        if message is not None:
            members = await self.participants(message, row["members_only"])
            winner = str(secrets.choice(members)) if members else None
            participants = len(members)
            await self.db.set_raffle_winner(row["id"], winner, participants)
        original = channel.get_partial_message(int(row["message_id"]))
        if row["id"] not in self._announced:
            await channel.send(
                result_text(winner), reference=original.to_reference(fail_if_not_exists=False),
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False))
            self._announced.add(row["id"])
        await self.db.set_raffle_status(row["id"], "done")
        try:
            message = await original.fetch()
            if message.embeds:
                await message.edit(embed=closed_embed(message.embeds[0], participants))
        except Exception as exc:                 # voittaja on jo ilmoitettu
            log.warning("Arvontaviestiä %s ei voitu merkitä päättyneeksi: %s", row["message_id"], exc)

    async def participants(self, message: discord.Message, members_only: bool) -> list[int]:
        """Arvontaan osallistuneet. Vain palvelimella olevat, ja jäsenten arvonnassa vain jäsenet.

        Roolit haetaan Discordista arvontahetkellä.

        Jos jonkun tietoja ei saada haettua, virhe nousee ja arvonta yritetään uudelleen: ketään ei jätetä pois
        yhteysvirheen takia.
        """
        guild = message.guild
        role = self._role(guild)
        if members_only and role is None:
            raise RuntimeError(f"roolia {self.bot.config.club_role} ei löydy palvelimelta")
        members = []
        for user_id in sorted(await self.reacted_users(message)):
            try:
                member = await guild.fetch_member(user_id)
            except discord.NotFound:             # lähtenyt palvelimelta
                continue
            if not members_only or role in member.roles:
                members.append(user_id)
        return members

    @staticmethod
    async def reacted_users(message: discord.Message) -> set[int]:
        """Viestiin reagoineet, jokainen kerran, ilman botteja."""
        users: set[int] = set()
        for reaction in message.reactions:
            for kind in (discord.ReactionType.normal, discord.ReactionType.burst):
                async for user in reaction.users(type=kind):
                    if not user.bot:
                        users.add(user.id)
        return users

    async def _report(self, row: dict, exc: Exception) -> None:
        """Ylläpidolle kerran viesti arvonnasta, joka ei onnistu."""
        if row["id"] in self._reported:
            return
        self._reported.add(row["id"])
        text = (f"⚠️ Arvonta kanavalla <#{row['channel_id']}> on päättynyt, mutta sitä ei saatu vietyä loppuun: {exc}. "
                "Botti yrittää uudelleen automaattisesti.")
        try:
            await self.bot.send_to("admin", content=text[:1990])
        except Exception:                        # virhe ei saa pysäyttää arvontojen silmukkaa
            log.exception("Ylläpidon viesti arvonnasta %s ei mennyt perille", row["id"])


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Raffles(bot))
