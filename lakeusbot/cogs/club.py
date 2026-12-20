"""Seuran jäsenet Discordissa: CLUB-rooli ja jäsenedut.

    /edut        jäsenedut ja alennuskoodit (näkyy vain komennon antajalle, vain CLUB-roolilla)

CLUB-rooli (nimi asetuksessa CLUB_ROLE) annetaan Discord-käyttäjälle, jonka Metrix-numero on
seuran Metrix-jäsenlistalla (METRIX_CLUB_ID). Seuran Metrix-jäsenlista on ainoa totuus: botin
Metrix-tunnus näkee listan, ja se haetaan kerran päivässä (jobs.py). Roolit tarkistetaan samalla.

Metrix-numeron pelaaja linkittää itse: /pelaaja linkita metrix:<numero>. (Metrix ei kerro
pelaajan Discord-tunnusta, joten botti ei voi päätellä numeroa itse.)

Seuran jäsenen palvelinnimeksi asetetaan hänen oikea nimensä Metrixin jäsenlistalta, jotta
muut tietävät, kuka on kyseessä (ei pelkkä nimimerkki). Botti tarvitsee oikeuden "Hallitse lempinimiä".
Nimi palautetaan päivittäisessä tarkistuksessa, jos jäsen vaihtaa sen.

Rooli poistetaan, jos pelaaja ei ole enää seuran Metrix-jäsenlistalla tai poistaa linkityksensä.
Käsin annettuihin rooleihin (ilman Metrix-linkitystä) ei kosketa.

Väärinkäytön estämiseksi:
- Rooli annetaan vain, jos Metrix-numeron on linkittänyt yksi Discord-käyttäjä.
- Jos Metrix-jäsenlistan haku epäonnistuu tai lista on tyhjä, rooleja ei poisteta.
- Jokainen roolin anto ja poisto ilmoitetaan ylläpidon kanavalle (/asetukset admin),
  jotta ylläpito huomaa, jos joku linkittää toisen pelaajan numeron.

Botti tarvitsee oikeudet "Hallitse rooleja" ja "Hallitse lempinimiä", ja sen oman roolin pitää olla roolilistassa
CLUB-roolin yläpuolella.

Kun seuran jäsen linkittää Metrix-numeronsa ja saa roolin, botti vastaa tervehdyksellä
(CLUB_WELCOME) ja jäseneduilla. Vastaus näkyy vain hänelle.

Jäsenedut luetaan .env-tiedoston EDUT-rivistä (muuta riviä ja käynnistä botti uudelleen):

    EDUT=[udisc:KOODI123, upsi:KOODI456, kauppa:Jäsenille -15 %, paikkaX:Katsastuksista -10 %]
"""
from __future__ import annotations

import logging
import os
import re
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

if TYPE_CHECKING:
    from ..bot import LakeusBot

log = logging.getLogger(__name__)



def read_perks(environ: dict[str, str] | None = None) -> list[tuple[str, str, bool]]:
    """Jäsenedut .env-tiedoston EDUT-rivistä: [(nimi, arvo, onko koodi)].

        EDUT=[udisc:KOODI123, upsi:KOODI456, kauppa:Jäsenille -15 %, paikkaX:Katsastuksista -10 %]

    Etu on muotoa nimi:arvo, ja edut erotetaan pilkuilla (hakasulut saa jättää pois).
    Arvossa saa olla pilkkuja; uusi etu alkaa vasta, kun pilkun jälkeen tulee "nimi:".
    Arvo ilman välilyöntejä näytetään koodina.
    """
    env = os.environ if environ is None else environ
    raw = (env.get("EDUT") or "").strip()
    if raw.startswith("[") and raw.endswith("]"):
        raw = raw[1:-1]
    perks = []
    for part in re.split(r",\s*(?=[^,:]{1,40}:)", raw):
        name, sep, value = part.partition(":")
        name, value = name.strip().replace("_", " "), value.strip()
        if sep and name and value:
            perks.append((name, value, " " not in value))
    return perks


def perks_text(perks: list[tuple[str, str, bool]]) -> str:
    lines = ["**Seuran jäsenedut** (älä jaa koodeja eteenpäin)", ""]
    for name, value, is_code in perks:
        lines.append(f"• **{name}**: `{value}`" if is_code else f"• **{name}**: {value}")
    return "\n".join(lines)


MEMBERS_KEY = "club.metrix_members"   # seuran Metrix-jäsenlistan numerot pilkuilla (päivittäinen haku)
NICK_KEY_PREFIX = "club.nick."         # + Discord-id: viimeksi asetettu palvelinnimi (ei ylikirjoiteta joka yö)


class Club(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    # -------------------------------------------------------------- #
    def _guild(self) -> discord.Guild | None:
        gid = self.bot.config.guild_id
        return self.bot.get_guild(gid) if gid else (self.bot.guilds[0] if self.bot.guilds else None)

    def _role(self, guild: discord.Guild) -> discord.Role | None:
        return discord.utils.get(guild.roles, name=self.bot.config.club_role)

    async def _member(self, guild: discord.Guild, discord_id: str, fresh: bool = False) -> discord.Member | None:
        """Jäsen välimuistista tai Discordista. fresh=True hakee aina ajantasaiset roolit
        (botilla ei ole Server Members -oikeutta, joten välimuisti ei päivity itsestään)."""
        member = None if fresh else guild.get_member(int(discord_id))
        if member is None:
            try:
                member = await guild.fetch_member(int(discord_id))
            except (discord.NotFound, discord.HTTPException):
                return None
        return member

    async def member_ids(self) -> set[str]:
        """Seuran jäsenten Metrix-numerot roolia varten: seuran Metrix-jäsenlista, jos se on haettu.

        Ilman METRIX_CLUB_ID:tä käytetään botin omaa jäsenlistaa (/seura lisaa).
        """
        raw = await self.db.get_setting(MEMBERS_KEY)
        if self.bot.config.metrix_club_id and raw:
            return set(raw.split(","))
        return await self.db.club_member_ids()

    async def sync_roles(self, only_discord_id: str | None = None) -> tuple[int, int]:
        """Antaa ja poistaa CLUB-roolin seuran Metrix-jäsenlistan mukaan. Palauttaa (annettu, poistettu)."""
        guild = self._guild()
        if guild is None or not self.bot.config.club_role:
            return 0, 0
        role = self._role(guild)
        if role is None:
            log.warning("Discordista ei löydy roolia '%s' (CLUB_ROLE)", self.bot.config.club_role)
            return 0, 0
        members = await self.member_ids()
        names = dict(await self.db.club_members())              # Metrix-ID -> oikea nimi Metrixistä
        links = await self.db.metrix_links()                   # [(discord_id, metrix_id)]
        counts: dict[str, int] = {}
        for _, metrix_id in links:
            counts[metrix_id] = counts.get(metrix_id, 0) + 1
        added = removed = failed = 0
        for discord_id, metrix_id in links:
            if only_discord_id and discord_id != only_discord_id:
                continue
            # Jokainen jäsen omana kokonaisuutenaan: yhden virhe ei keskeytä muiden tarkistusta.
            try:
                member = await self._member(guild, discord_id, fresh=only_discord_id is not None)
                if member is None:
                    continue
                should_have = metrix_id in members and counts[metrix_id] == 1
                has = role in member.roles
                if should_have:
                    await self._update_name(member, discord_id, names.get(metrix_id, ""), new_role=not has)
                if should_have and not has:
                    await member.add_roles(role, reason=f"Seuran Metrix-jäsen ({metrix_id})")
                    added += 1
                    await self._notify(f"✅ {member.mention} sai roolin {role.name} (Metrix {metrix_id}).")
                elif has and not should_have:
                    await member.remove_roles(role, reason="Ei seuran Metrix-jäsenlistalla")
                    removed += 1
                    why = "sama Metrix-numero usealla käyttäjällä" if counts[metrix_id] > 1 else "ei seuran jäsenlistalla"
                    await self._notify(f"➖ {member.mention}: rooli {role.name} poistettu ({why}, Metrix {metrix_id}).")
            except discord.Forbidden:
                failed += 1
                log.warning("Ei oikeutta muuttaa roolia %s käyttäjälle %s: anna botille 'Hallitse rooleja' ja nosta "
                            "sen rooli ylemmäs", role.name, discord_id)
            except discord.HTTPException as exc:
                failed += 1
                log.warning("Roolin tarkistus epäonnistui käyttäjälle %s: %s", discord_id, exc)
        if failed:
            log.warning("CLUB-roolien tarkistus: %d käyttäjän kohdalla virhe", failed)
        return added, removed

    async def _update_name(self, member: discord.Member, discord_id: str, name: str, new_role: bool) -> None:
        """Oikea nimi palvelinnimeksi vain, kun rooli annetaan tai nimi Metrixissä muuttuu.

        Viimeksi asetettu nimi on tallessa, joten jäsenen itse vaihtamaa nimeä ei kirjoiteta yli joka yö.
        """
        name = name.strip()[:32]
        key = f"{NICK_KEY_PREFIX}{discord_id}"
        last = await self.db.get_setting(key)
        if not name:
            return
        if last is None and not new_role:
            await self.db.set_setting(key, name)    # vanha jäsen: nimi on jo asetettu aiemmin, ei muuteta nyt
            return
        if new_role or name != last:
            await self._set_real_name(member, name)
            await self.db.set_setting(key, name)

    async def _set_real_name(self, member: discord.Member, name: str) -> None:
        """Seuran jäsenen palvelinnimeksi oikea nimi Metrixistä, jotta muut tietävät, kuka on kyseessä.

        Discordin nimen raja on 32 merkkiä. Palvelimen omistajan ja botin roolia ylempien nimeä
        Discord ei anna vaihtaa: silloin nimi jää ennalleen.
        """
        name = name.strip()[:32]
        if not name or member.nick == name:
            return
        try:
            await member.edit(nick=name, reason="Seuran jäsen: oikea nimi Metrixistä")
        except discord.HTTPException as exc:   # Forbidden: ei oikeutta "Hallitse lempinimiä" tai omistaja
            log.info("Nimeä ei voitu vaihtaa käyttäjälle %s: %s", member, exc)

    async def remove_role(self, discord_id: str) -> None:
        """Linkitys poistettiin: rooli pois, jos sillä oli se."""
        guild = self._guild()
        role = self._role(guild) if guild else None
        member = await self._member(guild, discord_id) if role else None
        if member and role in member.roles:
            try:
                await member.remove_roles(role, reason="Metrix-linkitys poistettu")
                await self._notify(f"➖ {member.mention}: rooli {role.name} poistettu (Metrix-linkitys poistettu).")
            except discord.Forbidden:
                log.warning("Ei oikeutta poistaa roolia %s", role.name)

    async def _notify(self, text: str) -> None:
        await self.bot.send_to("admin", content=text)

    async def check_new_link(self, discord_id: int, metrix_id: str) -> None:
        """/pelaaja linkita: jos pelaaja ei ole vielä botin jäsenlistalla, tarkistetaan hänen
        Metrix-profiilinsa seurat (yksi haku) ja annetaan rooli heti, jos seura täsmää."""
        if metrix_id not in await self.db.club_member_ids() and self.bot.metrix and self.bot.metrix.configured:
            profile = await self.bot.metrix.fetch_player(metrix_id)
            club = self.bot.config.club_name.lower()
            if profile.available and any(club in c.lower() for c in profile.clubs):
                await self.db.add_club_member(metrix_id, profile.name, self.bot.now())
                raw = await self.db.get_setting(MEMBERS_KEY)
                if raw:   # mukaan heti, ennen seuraavaa päivittäistä jäsenlistan hakua
                    await self.db.set_setting(MEMBERS_KEY, f"{raw},{metrix_id}")
        await self.sync_roles(str(discord_id))

    async def welcome_for(self, discord_id: int) -> str | None:
        """Tervehdys ja jäsenedut, jos käyttäjällä on CLUB-rooli (näytetään /pelaaja linkita -komennon jälkeen)."""
        guild = self._guild()
        role = self._role(guild) if guild else None
        member = await self._member(guild, str(discord_id), fresh=True) if role else None
        if member is None or role not in member.roles:
            return None
        cfg = self.bot.config
        text = cfg.club_welcome.replace("{seura}", cfg.club_name).replace("{nimi}", member.display_name)
        perks = read_perks()
        return f"{text}\n\n{perks_text(perks)}" if perks else text

    # -------------------------------------------------------------- #
    @app_commands.command(name="edut", description="Seuran jäsenedut ja alennuskoodit (vain seuran jäsenille)")
    async def edut(self, interaction: discord.Interaction) -> None:
        role_name = self.bot.config.club_role
        member = interaction.user if isinstance(interaction.user, discord.Member) else None
        if member is None or not any(r.name == role_name for r in member.roles):
            await interaction.response.send_message(
                f"Jäsenedut näkyvät seuran jäsenille ({role_name}-rooli). Rooli tulee automaattisesti, kun "
                "linkität Metrix-numerosi komennolla `/pelaaja linkita` ja olet seuran jäsenlistalla Metrixissä.",
                ephemeral=True)
            return
        perks = read_perks()
        if not perks:
            await interaction.response.send_message("Jäsenetuja ei ole vielä lisätty.", ephemeral=True)
            return
        await interaction.response.send_message(perks_text(perks), ephemeral=True)


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Club(bot))
