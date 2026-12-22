"""Löytökiekot ja kadonneet kiekot Discordissa.

Löydetyn kiekon ilmoittaminen, kaksi tapaa:

1. Ilmoituskanava (nopein puhelimella): ylläpito lähettää kanavalle "Löytökiekot: ilmoitus"
   kuvan (tai useita) ja kuvauksen samassa viestissä, esim. sanelemalla näppäimistön mikrofonilla
   "Discmania PD punainen, nimi Matti Meikäläinen, väylä 7". Kuvan ja tekstin voi lähettää myös
   peräkkäin kahtena viestinä (2 minuutin sisällä). Botti tekee siistin ilmoituksen julkiselle
   Löytökiekot-kanavalle ja poistaa alkuperäisen viestin. Puhelimeen ei tallennu mitään, jos kuva
   otetaan suoraan Discordin kameralla.
   Vaatii .env: FOUND_DISCS_INBOX=true ja Developer Portal → Bot → Message Content Intent päälle,
   sekä botille oikeuden "Hallitse viestejä" ilmoituskanavalla.
   Ilmoituskanavaksi voi asettaa saman ketjun kuin julkiselle listalle (esim. #löydetyt-kiekot):
   silloin kuvat korvautuvat siisteillä ilmoituksilla ja pelkät tekstiviestit jäävät keskusteluksi.
2. /löysin kuva:<kuva> kuvaus:<teksti> – toimii kaikilla ilman lisäasetuksia.

Kadonneet kiekot -ketju (esim. #kadonneet-kiekot): /kadonnut ilmoita julkaisee ilmoituksen sinne.
Kun FOUND_DISCS_INBOX=true, myös ketjuun suoraan kirjoitettu viesti, jossa on malli, nimi tai
väri ja valmistaja, tallentuu ilmoitukseksi. Kanavat ja ketjut asetetaan /asetukset.

Julkisessa ilmoituksessa on napit:
- "Tämä on minun": ilmoitus ylläpidon kanavalle, painaja saa vastauksen vain itselleen.
- "Palautettu" (vain ylläpito): merkitsee kiekon palautetuksi ja poistaa napit.

Komennot:
    /löytökiekot [haku]         avoimet löytökiekot (vain sinulle)
    /kadonnut ilmoita kuvaus:   oma kadonnut kiekko talteen; botti kertoo heti, jos se on jo löytynyt,
                                ja lähettää yksityisviestin, kun vastaava kiekko ilmoitetaan löydetyksi
    /kadonnut löytyi [numero]   ilman numeroa omat ilmoitukset, numerolla poistaa oman ilmoituksen

Kerran päivässä (klo 10) ylläpidon kanavalle muistutus kiekoista, jotka ovat olleet listalla
yli FOUND_DISCS_KEEP_DAYS päivää (oletus 180), jotta ne voi esim. myydä seuran hyväksi.

Kuvauksen tulkinta ja osumat: found_discs.py.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from .. import schedule as sched
from .. import found_discs as fd
from ..dates import date_fi
from .site import kick as kick_site

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)

INBOX = "loyto_ilmoita"          # kanava-avain: ylläpidon ilmoituskanava
PUBLIC = "loytokiekot"           # kanava-avain: julkinen löytökiekkolista
LOST = "kadonneet"               # kanava-avain: kadonneiden kiekkojen ilmoitukset
PAIR_SECONDS = 120               # kuva ja teksti peräkkäisinä viesteinä yhdistetään näin pitkään
REMINDER_HOUR = 10
LAST_REMINDER_KEY = "found_discs.last_reminder"
COLOR_OPEN = 0xFFCD00            # seuran kulta
COLOR_DONE = 0x5C5C5C
IMAGE_TYPES = ("image/",)


def _images(message: discord.Message) -> list[discord.Attachment]:
    return [a for a in message.attachments if (a.content_type or "").startswith(IMAGE_TYPES)]


def _jump(row: dict, guild_id: int | None) -> str:
    if row.get("message_id") and row.get("channel_id") and guild_id:
        return f"https://discord.com/channels/{guild_id}/{row['channel_id']}/{row['message_id']}"
    return ""


def disc_embed(disc_id: int, info: fd.DiscInfo, found_text: str, returned: bool = False) -> discord.Embed:
    """Julkinen ilmoitus. Puhelinnumerot ja sähköpostit on piilotettu."""
    title = f"Löytökiekko #{disc_id}: {info.title}"
    if returned:
        title = "PALAUTETTU – " + title
    embed = discord.Embed(title=title, color=COLOR_DONE if returned else COLOR_OPEN)
    if info.name:
        embed.add_field(name="Nimi kiekossa", value=info.name, inline=True)
    if info.hole:
        embed.add_field(name="Löytöpaikka", value=f"Väylä {info.hole}", inline=True)
    embed.add_field(name="Löydetty", value=found_text, inline=True)
    if info.public_text:
        embed.description = info.public_text[:1000]
    if not returned:
        embed.set_footer(text="Onko kiekko sinun? Paina \"Tämä on minun\", niin ylläpito ottaa yhteyttä.")
    return embed


class FoundDiscView(discord.ui.View):
    """Pysyvät napit: toimivat myös botin uudelleenkäynnistyksen jälkeen (custom_id + timeout=None).

    Kiekon numero luetaan ilmoituksen otsikosta, joten yksi näkymä palvelee kaikkia ilmoituksia.
    """

    def __init__(self, cog: "FoundDiscs"):
        super().__init__(timeout=None)
        self.cog = cog

    @staticmethod
    def _disc_id(interaction: discord.Interaction) -> int | None:
        embeds = interaction.message.embeds if interaction.message else []
        title = embeds[0].title if embeds else ""
        num = title.split("#", 1)[1].split(":", 1)[0] if "#" in (title or "") else ""
        return int(num) if num.isdigit() else None

    @discord.ui.button(label="Tämä on minun", style=discord.ButtonStyle.primary, custom_id="loyto:minun")
    async def mine(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        disc_id = self._disc_id(interaction)
        if disc_id is None:
            await interaction.response.send_message("Ilmoitusta ei löytynyt.", ephemeral=True)
            return
        await self.cog.bot.db.claim_found_disc(disc_id, interaction.user.id)
        link = interaction.message.jump_url if interaction.message else ""
        await self.cog.bot.send_to(
            "admin", content=f"Löytökiekko #{disc_id}: {interaction.user.mention} sanoo kiekon olevan hänen. {link}")
        await interaction.response.send_message(
            "Kiitos! Ylläpito on saanut tiedon ja sopii kanssasi kiekon palautuksesta.", ephemeral=True)

    @discord.ui.button(label="Palautettu", style=discord.ButtonStyle.secondary, custom_id="loyto:palautettu")
    async def returned(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if not (perms and perms.manage_guild):
            await interaction.response.send_message("Vain ylläpito voi merkitä kiekon palautetuksi.", ephemeral=True)
            return
        disc_id = self._disc_id(interaction)
        row = await self.cog.bot.db.get_found_disc(disc_id) if disc_id else None
        if row is None:
            await interaction.response.send_message("Ilmoitusta ei löytynyt.", ephemeral=True)
            return
        await self.cog.bot.db.close_found_disc(disc_id, self.cog.bot.now())
        kick_site(self.cog.bot, "kiekot")
        embed = disc_embed(disc_id, fd.from_row(row), self.cog.date_text(row["found_at"]), returned=True)
        await interaction.response.edit_message(embed=embed, view=None)


class FoundDiscs(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.view = FoundDiscView(self)
        # Ilmoituskanavalla kuva ilman tekstiä odottaa hetken kuvausta: käyttäjä -> (viesti, ajastin)
        self._pending: dict[int, tuple[discord.Message, asyncio.Task]] = {}

    async def cog_load(self) -> None:
        self.bot.add_view(self.view)
        self.reminder.start()

    def schedule(self, now) -> list[sched.Entry]:
        return [("Vanhojen löytökiekkojen muistutus ylläpidolle", sched.next_at(now, REMINDER_HOUR))]

    async def cog_unload(self) -> None:
        self.reminder.cancel()
        for _msg, task in self._pending.values():
            task.cancel()

    def date_text(self, dt) -> str:
        if not dt:
            return ""
        return date_fi(dt.astimezone(self.bot.config.timezone))

    # -------------------------------------------------------------- #
    # Ilmoituksen teko (yhteinen ilmoituskanavalle ja /löysin-komennolle)
    # -------------------------------------------------------------- #
    async def report(self, text: str, images: list[discord.Attachment], reporter: discord.abc.User | None) -> tuple[int, str]:
        """Tallentaa löytökiekon, julkaisee sen ja ilmoittaa osumista. Palauttaa (numero, linkki)."""
        info = fd.parse(text, await self.bot.db.disc_catalog())
        now = self.bot.now()
        disc_id = await self.bot.db.add_found_disc(info, reporter.id if reporter else None, now)
        kick_site(self.bot, "kiekot")
        files = [await a.to_file() for a in images[:10]]   # kuvat ladataan uudelleen: alkuperäinen viesti poistetaan
        embed = disc_embed(disc_id, info, self.date_text(now))
        if files:
            embed.set_image(url=f"attachment://{files[0].filename}")
        link = ""
        channel = await self._channel(PUBLIC)
        if channel is None:
            log.warning("Löytökiekkojen kanavaa ei ole asetettu (/asetukset → Löytökiekot)")
        else:
            msg = await channel.send(embed=embed, files=files, view=self.view)
            await self.bot.db.set_found_message(disc_id, channel.id, msg.id)
            link = msg.jump_url
        await self.notify_matches(disc_id, info, link)
        return disc_id, link

    async def _channel(self, key: str):
        """Ilmoituskanava tai ketju (thread) avaimella, None jos ei asetettu."""
        channel_id = await self.bot.channel_id(key)
        if not channel_id:
            return None
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except discord.HTTPException:
                log.warning("Kanavaa %s (%s) ei löydy", key, channel_id)
                return None
        return channel

    async def notify_matches(self, disc_id: int, info: fd.DiscInfo, link: str) -> None:
        """Yksityisviesti niille, joiden kadonnut kiekko vastaa löydettyä."""
        for lost in fd.matches(info, await self.bot.db.lost_discs()):
            try:
                user = self.bot.get_user(int(lost["user_id"])) or await self.bot.fetch_user(int(lost["user_id"]))
                await user.send(
                    f"Löytökiekoissa voi olla kadottamasi kiekko ({lost['text']}): "
                    f"Löytökiekko #{disc_id}, {info.title}. {link}\n"
                    "Jos se on sinun, paina ilmoituksessa \"Tämä on minun\".")
            except discord.HTTPException:
                log.info("Yksityisviesti käyttäjälle %s ei mennyt perille", lost["user_id"])

    # -------------------------------------------------------------- #
    # Ilmoituskanava: kuva + kuvaus viestinä
    # -------------------------------------------------------------- #
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not self.bot.config.found_discs_inbox or message.author.bot or message.guild is None:
            return
        channel_id = message.channel.id
        inbox = await self.bot.channel_id(INBOX)
        if channel_id == inbox:
            await self._inbox_message(message, shared=inbox == await self.bot.channel_id(PUBLIC))
        elif channel_id == await self.bot.channel_id(LOST):
            await self._lost_message(message)

    async def _inbox_message(self, message: discord.Message, shared: bool) -> None:
        """Kuva + kuvaus -> löytökiekko.

        `shared`: ilmoituskanava on sama kuin julkinen löytökiekkoketju. Silloin pelkkä teksti
        (esim. "tämä on minun!") jätetään rauhaan, ellei se ole kuvaus juuri lähetettyyn kuvaan.
        """
        images = _images(message)
        text = message.content.strip()
        pending = self._pending.pop(message.author.id, None)
        if pending:
            pending[1].cancel()
            if images and not text:
                # Uusi kuva ennen kuvausta: edellinen julkaistaan ilman kuvausta
                await self._publish([pending[0]], "")
            else:
                await self._publish([pending[0], message], text)
                return
        if images and not text:
            task = asyncio.create_task(self._wait_text(message))
            self._pending[message.author.id] = (message, task)
            return
        if images or (text and not shared):
            await self._publish([message], text)

    async def _lost_message(self, message: discord.Message) -> None:
        """Kadonneet kiekot -ketjuun kirjoitettu viesti tallennetaan ilmoitukseksi, jos siinä on
        kiekon tunnistetietoja (malli, väri tai nimi). Viesti jää ketjuun sellaisenaan."""
        info = fd.parse(message.content, await self.bot.db.disc_catalog())
        if not (info.model or info.name or (info.color and info.manufacturer)):
            return
        lost_id = await self.bot.db.add_lost_disc(message.author.id, info, self.bot.now())
        await self.bot.db.set_lost_message(lost_id, message.channel.id, message.id)
        found = fd.matches_for_lost(info, await self.bot.db.found_discs())
        text = (f"Tallennettu: {info.title}. Saat yksityisviestin, jos vastaava kiekko löytyy. "
                f"Kun kiekko löytyy, poista ilmoitus: /kadonnut löytyi numero:{lost_id}")
        if found:
            text += "\nNämä löytökiekot voivat olla sinun: " + ", ".join(
                f"#{r['id']} {_jump(r, message.guild.id)}".rstrip() for r in found[:3])
        await message.reply(text, mention_author=False, delete_after=120)

    async def _wait_text(self, message: discord.Message) -> None:
        await asyncio.sleep(PAIR_SECONDS)
        if self._pending.get(message.author.id, (None,))[0] is message:
            self._pending.pop(message.author.id, None)
            await self._publish([message], "")

    async def _publish(self, messages: list[discord.Message], text: str) -> None:
        images = [a for m in messages for a in _images(m)]
        try:
            disc_id, link = await self.report(text, images, messages[0].author)
        except Exception:
            log.exception("Löytökiekon ilmoitus epäonnistui")
            await messages[-1].reply("Ilmoitus epäonnistui, viestiä ei poistettu. Yritä uudelleen.", delete_after=60)
            return
        for m in messages:
            try:
                await m.delete()
            except discord.HTTPException:
                log.warning("Alkuperäisen viestin poisto epäonnistui (puuttuuko oikeus Hallitse viestejä?)")
        await messages[-1].channel.send(f"Löytökiekko #{disc_id} ilmoitettu. {link}", delete_after=15)

    # -------------------------------------------------------------- #
    # Komennot
    # -------------------------------------------------------------- #
    @app_commands.command(name="löysin", description="Ilmoita löytämäsi kiekko: kuva ja kuvaus")
    @app_commands.describe(
        kuva="Kuva kiekosta", kuvaus="Esim. Discmania PD punainen, nimi Matti, väylä 7",
        kuva2="Toinen kuva (valinnainen)", kuva3="Kolmas kuva (valinnainen)")
    async def loysin(self, interaction: discord.Interaction, kuva: discord.Attachment, kuvaus: str = "",
                     kuva2: discord.Attachment | None = None, kuva3: discord.Attachment | None = None) -> None:
        await interaction.response.defer(ephemeral=True)
        images = [a for a in (kuva, kuva2, kuva3) if a and (a.content_type or "").startswith(IMAGE_TYPES)]
        disc_id, link = await self.report(kuvaus, images, interaction.user)
        await interaction.followup.send(f"Kiitos! Löytökiekko #{disc_id} on ilmoitettu. {link}", ephemeral=True)

    @app_commands.command(name="löytökiekot", description="Löydetyt kiekot, joita ei ole vielä palautettu")
    @app_commands.describe(haku="Esim. valmistaja, malli, väri tai nimi")
    async def loytokiekot(self, interaction: discord.Interaction, haku: str = "") -> None:
        rows = await self.bot.db.found_discs()
        if haku:
            rows = fd.search(rows, haku)
        if not rows:
            await interaction.response.send_message(
                "Hakuasi vastaavia löytökiekkoja ei ole." if haku else "Löytökiekkoja ei ole tällä hetkellä.", ephemeral=True)
            return
        guild_id = interaction.guild_id
        lines = []
        for r in rows[:20]:
            info = fd.from_row(r)
            extra = f", nimi {info.name}" if info.name else ""
            link = _jump(r, guild_id)
            lines.append(f"#{r['id']} {info.title}{extra} ({self.date_text(r['found_at'])}) {link}".rstrip())
        more = f"\n... ja {len(rows) - 20} muuta. Tarkenna hakua." if len(rows) > 20 else ""
        await interaction.response.send_message("\n".join(lines) + more, ephemeral=True)

    kadonnut = app_commands.Group(name="kadonnut", description="Oma kadonnut kiekko")

    @kadonnut.command(name="ilmoita", description="Ilmoita kadonnut kiekko. Saat viestin, jos vastaava löytyy.")
    @app_commands.describe(kuvaus="Esim. Innova Destroyer sininen, nimi Matti Meikäläinen")
    async def lost_add(self, interaction: discord.Interaction, kuvaus: str) -> None:
        info = fd.parse(kuvaus, await self.bot.db.disc_catalog())
        lost_id = await self.bot.db.add_lost_disc(interaction.user.id, info, self.bot.now())
        channel = await self._channel(LOST)
        if channel is not None:
            embed = discord.Embed(title=f"Kadonnut kiekko: {info.title}", description=info.public_text[:1000],
                                  color=COLOR_OPEN)
            embed.add_field(name="Ilmoittaja", value=interaction.user.mention)
            embed.set_footer(text="Löysitkö tämän? Ilmoita se komennolla /löysin, niin omistaja saa viestin.")
            try:
                msg = await channel.send(embed=embed)
                await self.bot.db.set_lost_message(lost_id, channel.id, msg.id)
            except discord.HTTPException:
                log.exception("Kadonneen kiekon ilmoitus kanavalle epäonnistui")
        found = fd.matches_for_lost(info, await self.bot.db.found_discs())
        text = (f"Tallennettu (numero {lost_id}): {info.title}"
                + (f", nimi {info.name}" if info.name else "")
                + ". Saat yksityisviestin, jos vastaava kiekko ilmoitetaan löydetyksi.")
        if found:
            text += "\n\nNämä löytökiekot voivat olla sinun:\n" + "\n".join(
                f"#{r['id']} {fd.from_row(r).title} {_jump(r, interaction.guild_id)}".rstrip() for r in found[:5])
        if not (info.model or info.color or info.name):
            text += "\n\nVinkki: kerro malli, väri ja kiekkoon kirjoitettu nimi, niin osumat löytyvät paremmin."
        await interaction.response.send_message(text, ephemeral=True)

    @kadonnut.command(name="löytyi", description="Omat ilmoitukset. Valitse numero, kun kiekko on löytynyt, niin ilmoitus poistuu.")
    @app_commands.describe(numero="Ilmoitus, joka poistetaan. Jätä tyhjäksi nähdäksesi omat ilmoituksesi.")
    async def lost_close(self, interaction: discord.Interaction, numero: int | None = None) -> None:
        rows = await self.bot.db.lost_discs(interaction.user.id)
        if numero is None:
            text = ("Sinulla ei ole avoimia ilmoituksia." if not rows else
                    "\n".join(f"{r['id']}: {r['text']}" for r in rows)
                    + "\n\nPoista ilmoitus, kun kiekko löytyi: /kadonnut löytyi numero:<numero>")
            await interaction.response.send_message(text, ephemeral=True)
            return
        row = next((r for r in rows if r["id"] == numero), None)
        ok = await self.bot.db.close_lost_disc(numero, interaction.user.id)
        if ok and row and row.get("message_id"):
            await self._mark_lost_found(row)
        await interaction.response.send_message(
            "Hienoa, ilmoitus poistettu!" if ok else "Ilmoitusta ei löytynyt omista ilmoituksistasi.", ephemeral=True)

    @lost_close.autocomplete("numero")
    async def _own_lost(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[int]]:
        rows = await self.bot.db.lost_discs(interaction.user.id)
        return [app_commands.Choice(name=f"{r['id']}: {r['text']}"[:100], value=int(r["id"]))
                for r in rows if current.lower() in f"{r['id']} {r['text']}".lower()][:25]

    async def _mark_lost_found(self, row: dict) -> None:
        """Merkitsee julkisen kadonneen kiekon ilmoituksen löytyneeksi (botin oma viesti muokataan)."""
        try:
            channel = self.bot.get_channel(int(row["channel_id"])) or await self.bot.fetch_channel(int(row["channel_id"]))
            msg = await channel.fetch_message(int(row["message_id"]))
            if msg.author.id == self.bot.user.id and msg.embeds:
                embed = msg.embeds[0]
                embed.title = "LÖYTYI – " + (embed.title or "")
                embed.color = COLOR_DONE
                embed.set_footer(text=None)
                await msg.edit(embed=embed)
            else:
                await msg.reply("Kiekko on löytynyt.", mention_author=False)
        except discord.HTTPException:
            log.info("Kadonneen kiekon ilmoitusta %s ei voitu merkitä", row["id"])

    # -------------------------------------------------------------- #
    # Muistutus vanhoista löytökiekoista
    # -------------------------------------------------------------- #
    @tasks.loop(minutes=30)
    async def reminder(self) -> None:
        try:
            now = self.bot.now()
            today = now.date().isoformat()
            if now.hour < REMINDER_HOUR or await self.bot.db.get_setting(LAST_REMINDER_KEY) == today:
                return
            await self.bot.db.set_setting(LAST_REMINDER_KEY, today)
            days = self.bot.config.found_discs_keep_days
            old = await self.bot.db.old_found_discs(now - timedelta(days=days))
            if not old:
                return
            guild_id = self.bot.config.guild_id
            lines = [f"#{r['id']} {fd.from_row(r).title} ({self.date_text(r['found_at'])}) {_jump(r, guild_id)}".rstrip()
                     for r in old[:30]]
            text = (f"Nämä löytökiekot ovat olleet listalla yli {days} päivää. "
                    "Merkitse ne palautetuiksi tai päätä, mitä niille tehdään:\n" + "\n".join(lines))
            if await self.bot.send_to("admin", content=text[:1990]):
                await self.bot.db.mark_found_reminded([r["id"] for r in old[:30]])
        except Exception:
            log.exception("Löytökiekkojen muistutus epäonnistui")

    @reminder.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(FoundDiscs(bot))
