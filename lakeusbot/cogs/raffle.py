"""Arvonnat Discordissa.

    /arvonta paattyy:<aika> [kanava] [kuva]     (ylläpitäjä)

Komento avaa lomakkeen, johon kirjoitetaan kuvaus (mitä arvotaan). Botti julkaisee arvonnan valitulla
kanavalla (oletus: kanava, jolla komento annettiin) ja lisää viestiin valmiin reaktion.

Arvontaan osallistuu reagoimalla viestiin millä tahansa emojilla. Mukana ovat vain vahvistetut seuran
jäsenet eli CLUB-roolin saaneet (cogs/club.py). Jokaisella on yksi arpa, vaikka reaktioita olisi useita.
Jos joku muu reagoi, botti poistaa reaktion (tarvitsee oikeuden "Hallitse viestejä") ja kertoo
yksityisviestillä, miten mukaan pääsee. Rooli tarkistetaan uudelleen arvontahetkellä.

Kun aika päättyy, botti arpoo voittajan ja ilmoittaa hänet samalla kanavalla. Voittaja tallennetaan ennen
ilmoitusta, joten arvontaa ei tehdä kahdesti, vaikka botti käynnistyisi välissä uudelleen. Jos botti on
kiinni päättymishetkellä, arvonta tehdään heti, kun botti on taas käynnissä. Mukana ovat arvontahetken
reaktiot: Discord ei kerro, milloin reaktio on annettu.

Arvonnan voi perua poistamalla arvontaviestin.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..dates import fmt_date, parse_deadline

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)

EMOJI = "🎟️"
MAX_DAYS = 180                   # arvonta voi päättyä enintään näin monen päivän päästä
DEFAULT_HOUR = 20                # päättymisaika, jos annetaan pelkkä päivä
SUGGEST_DAYS = (1, 3, 7, 14)     # valmiit ehdotukset päättymisajaksi
TEXT_MAX = 1500
COLOR_OPEN = 0xFFCD00            # seuran kulta
COLOR_DONE = 0x5C5C5C
IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}
TIME_HELP = "Anna päättymisaika muodossa 31.12.2026 klo 20:00."


def time_text(dt: datetime) -> str:
    """Kellonaika aina näkyvissä, myös keskiyöllä."""
    return f"{fmt_date(dt, with_time=False)} klo {dt.hour}:{dt.minute:02d}"


def raffle_embed(text: str, ends_at: datetime, role: str) -> discord.Embed:
    embed = discord.Embed(title="🎁 Arvonta", description=text, color=COLOR_OPEN)
    embed.add_field(name="Osallistu", value=f"Reagoi tähän viestiin {EMOJI}", inline=True)
    embed.add_field(name="Päättyy", inline=True,
                    value=f"{discord.utils.format_dt(ends_at, 'f')} ({discord.utils.format_dt(ends_at, 'R')})")
    embed.set_footer(text=f"Mukana arvonnassa ovat vahvistetut seuran jäsenet ({role}-rooli).")
    return embed


def closed_embed(embed: discord.Embed, winner_id: str | None, participants: int) -> discord.Embed:
    """Sama viesti arvonnan jälkeen: kuvaus ja kuva jäävät, osallistumisohjeen tilalle tulee tulos."""
    done = embed.copy()
    done.title = "🎁 Arvonta päättynyt"
    done.color = COLOR_DONE
    done.clear_fields()
    done.add_field(name="Voittaja", value=f"<@{winner_id}>" if winner_id else "Ei osallistujia", inline=True)
    done.add_field(name="Osallistujia", value=str(participants), inline=True)
    done.remove_footer()
    return done


def result_text(winner_id: str | None, participants: int) -> str:
    if not winner_id:
        return "Arvonta päättyi. Mukana ei ollut yhtään seuran jäsentä, joten voittajaa ei arvottu."
    count = "1 seuran jäsen" if participants == 1 else f"{participants} seuran jäsentä"
    return f"🎉 Arvonnan voittaja on <@{winner_id}>, onnea! Arvonnassa oli mukana {count}."


def missing_permissions(channel: discord.TextChannel | discord.Thread, image: bool) -> list[str]:
    """Oikeudet, jotka botilta puuttuvat arvonnan pitämiseen kanavalla."""
    perms = channel.permissions_for(channel.guild.me)
    send = perms.send_messages_in_threads if isinstance(channel, discord.Thread) else perms.send_messages
    needed = [(perms.view_channel, "Näytä kanava"), (send, "Lähetä viestejä"), (perms.embed_links, "Upota linkkejä"),
              (perms.add_reactions, "Lisää reaktioita"), (perms.read_message_history, "Lue viestihistoriaa"),
              (perms.attach_files or not image, "Liitä tiedostoja")]
    return [name for ok, name in needed if not ok]


class RaffleModal(discord.ui.Modal):
    def __init__(self, cog: "Raffles", channel, ends_at: datetime, image: discord.Attachment | None):
        super().__init__(title="Uusi arvonta")
        self.cog, self.channel, self.ends_at, self.image = cog, channel, ends_at, image
        self.text = discord.ui.TextInput(label="Mitä arvotaan?", style=discord.TextStyle.paragraph,
                                         max_length=TEXT_MAX, placeholder="Palkinto ja muut tiedot")
        self.add_item(self.text)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = self.text.value.strip()
        problem = ""
        if not text:
            problem = "Kuvaus puuttuu."
        elif self.ends_at <= self.cog.bot.now():
            problem = "Päättymisaika ehti mennä ohi."
        else:
            try:
                url = await self.cog.publish(self.channel, text, self.ends_at, interaction.user.id, self.image)
            except Exception:
                log.exception("Arvonnan julkaisu epäonnistui")
                problem = "Julkaisu epäonnistui. Yritä uudelleen."
        if problem:
            # Kirjoitettu kuvaus takaisin, jotta sitä ei tarvitse kirjoittaa uudelleen
            await interaction.followup.send(f"Arvontaa ei julkaistu: {problem}\n\n{text}", ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())
            return
        await interaction.followup.send(
            f"Arvonta on julkaistu: {url}\nVoittaja arvotaan {time_text(self.ends_at)}. "
            "Voit perua arvonnan poistamalla viestin.", ephemeral=True)


class Raffles(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db
        self._told: set[tuple[int, int]] = set()     # (viesti, käyttäjä): ohje lähetetty kerran
        self._reported: set[int] = set()             # arvonnat, joiden ongelmasta ylläpito on saanut viestin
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
    @app_commands.command(name="arvonta", description="Uusi arvonta seuran jäsenille (ylläpitäjä)")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        paattyy=f"Päättymisaika, esim. 31.12.2026 klo 20:00 (pelkkä päivä = klo {DEFAULT_HOUR})",
        kanava="Kanava, jolla arvonta julkaistaan ja voittaja kerrotaan (oletus: tämä kanava)",
        kuva="Kuva palkinnosta (valinnainen)")
    async def arvonta(self, interaction: discord.Interaction, paattyy: str,
                      kanava: discord.TextChannel | discord.Thread | None = None,
                      kuva: discord.Attachment | None = None) -> None:
        channel = kanava or interaction.channel
        ends_at = parse_deadline(paattyy, self.bot.now(), DEFAULT_HOUR)
        problem = ""
        if ends_at is None:
            problem = TIME_HELP
        elif ends_at <= self.bot.now():
            problem = f"Päättymisaika {time_text(ends_at)} on jo mennyt."
        elif ends_at > self.bot.now() + timedelta(days=MAX_DAYS):
            problem = f"Päättymisaika {time_text(ends_at)} on yli {MAX_DAYS} päivän päässä."
        elif not isinstance(channel, (discord.TextChannel, discord.Thread)):
            problem = "Valitse arvonnalle tekstikanava tai ketju."
        elif kuva and kuva.content_type not in IMAGE_EXT:
            problem = "Kuvan pitää olla JPG, PNG, GIF tai WebP."
        elif self._role(channel.guild) is None:
            problem = f"Palvelimelta ei löydy roolia {self.bot.config.club_role}, jolla seuran jäsenet tunnistetaan."
        elif missing := missing_permissions(channel, kuva is not None):
            problem = f"Botilta puuttuu oikeuksia kanavalla {channel.mention}: {', '.join(missing)}."
        if problem:
            await interaction.response.send_message(problem, ephemeral=True)
            return
        await interaction.response.send_modal(RaffleModal(self, channel, ends_at, kuva))

    @arvonta.autocomplete("paattyy")
    async def _times(self, _interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        """Näyttää, miten kirjoitettu aika tulkitaan. Tyhjään kenttään valmiit ehdotukset."""
        now = self.bot.now()
        if current.strip():
            at = parse_deadline(current, now, DEFAULT_HOUR)
            times = [at] if at and now < at <= now + timedelta(days=MAX_DAYS) else []
        else:
            times = [(now + timedelta(days=d)).replace(hour=DEFAULT_HOUR, minute=0, second=0, microsecond=0)
                     for d in SUGGEST_DAYS]
        return [app_commands.Choice(name=time_text(t), value=f"{t.day}.{t.month}.{t.year} klo {t.hour}:{t.minute:02d}")
                for t in times]

    async def publish(self, channel, text: str, ends_at: datetime, creator_id: int,
                      image: discord.Attachment | None = None) -> str:
        """Julkaisee arvontaviestin ja tallentaa arvonnan. Palauttaa viestin osoitteen."""
        embed = raffle_embed(text, ends_at, self.bot.config.club_role)
        files = []
        if image:
            name = f"arvonta.{IMAGE_EXT[image.content_type]}"
            files = [await image.to_file(filename=name)]
            embed.set_image(url=f"attachment://{name}")
        msg = await channel.send(embed=embed, files=files)
        try:
            await self.db.add_raffle(text, creator_id, channel.id, msg.id, ends_at, self.bot.now())
        except Exception:
            await msg.delete()          # tallentamatonta arvontaa ei koskaan arvottaisi
            raise
        try:
            await msg.add_reaction(EMOJI)
        except discord.HTTPException:
            log.warning("Arvontaviestiin %s ei voitu lisätä reaktiota", msg.id)     # jäsenet voivat silti reagoida
        return msg.jump_url

    # -------------------------------------------------------------- #
    # Reaktiot: muut kuin seuran jäsenet saavat ohjeen
    # -------------------------------------------------------------- #
    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        member = payload.member          # tuoreet roolit suoraan tapahtumasta
        if member is None or member.bot or not await self.db.is_open_raffle(payload.message_id):
            return
        role = self._role(member.guild)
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
                f"Arvontaan voivat osallistua vain vahvistetut seuran jäsenet ({role.name}-rooli). Jos olet seuran "
                f"{self.bot.config.club_name} jäsen, linkitä Metrix-numerosi palvelimella komennolla /pelaaja linkita "
                "ja reagoi arvontaan sen jälkeen uudelleen.")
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
            members = await self.participants(message)
            winner = str(secrets.choice(members)) if members else None
            participants = len(members)
            await self.db.set_raffle_winner(row["id"], winner, participants)
        original = channel.get_partial_message(int(row["message_id"]))
        if row["id"] not in self._announced:
            await channel.send(
                result_text(winner, participants), reference=original.to_reference(fail_if_not_exists=False),
                allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False))
            self._announced.add(row["id"])
        await self.db.set_raffle_status(row["id"], "done")
        try:
            message = await original.fetch()
            if message.embeds:
                await message.edit(embed=closed_embed(message.embeds[0], winner, participants))
        except Exception as exc:                 # voittaja on jo ilmoitettu
            log.warning("Arvontaviestiä %s ei voitu merkitä päättyneeksi: %s", row["message_id"], exc)

    async def participants(self, message: discord.Message) -> list[int]:
        """Viestiin reagoineet seuran jäsenet, jokainen kerran. Roolit haetaan Discordista arvontahetkellä.

        Jos jonkun tietoja ei saada haettua, virhe nousee ja arvonta yritetään uudelleen: ketään ei jätetä pois
        yhteysvirheen takia.
        """
        guild = message.guild
        role = self._role(guild)
        if role is None:
            raise RuntimeError(f"roolia {self.bot.config.club_role} ei löydy palvelimelta")
        users: set[int] = set()
        for reaction in message.reactions:
            for kind in (discord.ReactionType.normal, discord.ReactionType.burst):
                async for user in reaction.users(type=kind):
                    if not user.bot:
                        users.add(user.id)
        members = []
        for user_id in sorted(users):
            try:
                member = await guild.fetch_member(user_id)
            except discord.NotFound:             # lähtenyt palvelimelta
                continue
            if role in member.roles:
                members.append(user_id)
        return members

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
