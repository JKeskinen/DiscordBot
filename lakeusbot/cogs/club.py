"""Seuran jäsenet Discordissa: CLUB-rooli ja jäsenedut.

    /edut        jäsenedut ja alennuskoodit (näkyy vain komennon antajalle, vain CLUB-roolilla)

CLUB-rooli (nimi asetuksessa CLUB_ROLE) annetaan Discord-käyttäjälle, jonka Metrix-numero on
seuran Metrix-jäsenlistalla (METRIX_CLUB_ID). Seuran Metrix-jäsenlista on ainoa totuus: botin
Metrix-tunnus näkee listan, ja se haetaan kerran päivässä (jobs.py). Roolit tarkistetaan samalla.

Metrix-numero saadaan kahdella tavalla:
1. Automaattisesti (CLUB_AUTO_MATCH=true): botti vertaa palvelimen jäsenten nimiä (palvelinnimi,
   näyttönimi tai käyttäjänimi) seuran Metrix-jäsenlistan nimiin. Kun nimi täsmää täsmälleen yhteen
   jäseneen eikä kukaan muu ole jo linkittänyt sitä numeroa, botti linkittää numeron itse.
   Pelaajan ei tarvitse tehdä mitään, kunhan Discord-nimi on sama kuin Metrixissä (esim. "Matti Meikäläinen").
2. Pelaaja itse: /pelaaja linkita metrix:<numero> (jos nimi ei täsmää).

Rooli poistetaan, jos pelaaja ei ole enää seuran Metrix-jäsenlistalla tai poistaa linkityksensä.
CLUB_AUTO_MATCH=true:n kanssa rooli poistetaan myös kaikilta muilta, joilla se on (esim. käsin
annettu rooli ilman Metrix-jäsenyyttä). Tämä vaatii Discord Developer Portal → Bot → Server Members
Intent -valinnan, muuten botti ei käynnisty.

Väärinkäytön estämiseksi:
- Rooli annetaan vain, jos Metrix-numeron on linkittänyt yksi Discord-käyttäjä.
- Jos Metrix-jäsenlistan haku epäonnistuu tai lista on tyhjä, rooleja ei poisteta.
- Jokainen roolin anto ja poisto ilmoitetaan ylläpidon kanavalle (/asetukset admin),
  jotta ylläpito huomaa, jos joku linkittää toisen pelaajan numeron.

Botti tarvitsee oikeuden "Hallitse rooleja", ja sen oman roolin pitää olla roolilistassa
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


def normalize_name(name: str) -> str:
    """Nimien vertailuun: kirjainkoko ja ylimääräiset välilyönnit eivät haittaa."""
    return " ".join((name or "").casefold().split())


def match_by_name(
    discord_members: list[tuple[str, list[str]]], metrix_members: list[tuple[str, str]], taken: set[str]
) -> dict[str, str]:
    """Discord-käyttäjät, joiden nimi täsmää yksiselitteisesti seuran Metrix-jäseneen: {discord_id: metrix_id}.

    `discord_members` = [(discord_id, [palvelinnimi, näyttönimi, käyttäjänimi])],
    `metrix_members` = [(metrix_id, nimi)], `taken` = jo linkitetyt Metrix-numerot (ei linkitetä toiselle).
    Kaksi samannimistä Metrix-jäsentä tai kaksi samannimistä Discord-käyttäjää jätetään väliin.
    """
    by_name: dict[str, list[str]] = {}
    for metrix_id, name in metrix_members:
        by_name.setdefault(normalize_name(name), []).append(metrix_id)
    found: dict[str, str] = {}
    claimed: dict[str, int] = {}
    for discord_id, names in discord_members:
        hits: set[str | None] = set()
        for name in filter(None, names):
            ids = by_name.get(normalize_name(name), [])
            if ids:
                hits.add(ids[0] if len(ids) == 1 else None)   # None = kaksi samannimistä Metrix-jäsentä
        if len(hits) == 1 and (metrix_id := hits.pop()) is not None and metrix_id not in taken:
            found[discord_id] = metrix_id
            claimed[metrix_id] = claimed.get(metrix_id, 0) + 1
    return {d: m for d, m in found.items() if claimed[m] == 1}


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
        """Antaa ja poistaa CLUB-roolin seuran Metrix-jäsenlistan mukaan. Palauttaa (annettu, poistettu).

        Koko palvelimen tarkistus (only_discord_id=None) ja CLUB_AUTO_MATCH=true: ensin linkitetään
        nimen perusteella tunnistetut jäsenet, ja lopuksi rooli poistetaan kaikilta, joilla ei ole
        seuran Metrix-jäsenyyttä.
        """
        guild = self._guild()
        if guild is None or not self.bot.config.club_role:
            return 0, 0
        role = self._role(guild)
        if role is None:
            log.warning("Discordista ei löydy roolia '%s' (CLUB_ROLE)", self.bot.config.club_role)
            return 0, 0
        members = await self.member_ids()
        full = only_discord_id is None and self.bot.config.club_auto_match and bool(members)
        everyone: list[discord.Member] = []
        if full:
            everyone = [m async for m in guild.fetch_members(limit=None) if not m.bot]
            await self._link_by_name(everyone)
        links = await self.db.metrix_links()                   # [(discord_id, metrix_id)]
        counts: dict[str, int] = {}
        for _, metrix_id in links:
            counts[metrix_id] = counts.get(metrix_id, 0) + 1
        added = removed = 0
        ok_ids: set[str] = set()
        try:
            for discord_id, metrix_id in links:
                if only_discord_id and discord_id != only_discord_id:
                    continue
                member = await self._member(guild, discord_id, fresh=only_discord_id is not None)
                if member is None:
                    continue
                should_have = metrix_id in members and counts[metrix_id] == 1
                if should_have:
                    ok_ids.add(discord_id)
                has = role in member.roles
                if should_have and not has:
                    await member.add_roles(role, reason=f"Seuran Metrix-jäsen ({metrix_id})")
                    added += 1
                    await self._notify(f"✅ {member.mention} sai roolin {role.name} (Metrix {metrix_id}).")
                elif has and not should_have:
                    await member.remove_roles(role, reason="Ei seuran Metrix-jäsenlistalla")
                    removed += 1
                    why = "sama Metrix-numero usealla käyttäjällä" if counts[metrix_id] > 1 else "ei seuran jäsenlistalla"
                    await self._notify(f"➖ {member.mention}: rooli {role.name} poistettu ({why}, Metrix {metrix_id}).")
            # Rooli pois myös niiltä, joilla ei ole linkitettyä seuran Metrix-jäsenyyttä (esim. käsin annettu).
            linked = {d for d, _ in links}
            for member in everyone:
                if role in member.roles and str(member.id) not in ok_ids and str(member.id) not in linked:
                    await member.remove_roles(role, reason="Ei seuran Metrix-jäsenyyttä")
                    removed += 1
                    await self._notify(f"➖ {member.mention}: rooli {role.name} poistettu (ei löytynyt seuran Metrix-jäsenlistalta).")
        except discord.Forbidden:
            log.warning("Ei oikeutta muuttaa roolia %s: anna botille 'Hallitse rooleja' ja nosta sen rooli ylemmäs",
                        role.name)
        return added, removed

    async def _link_by_name(self, everyone: list[discord.Member]) -> int:
        """Linkittää Metrix-numeron itse niille, joiden Discord-nimi täsmää seuran Metrix-jäseneen."""
        links = await self.db.metrix_links()
        linked = {d for d, _ in links}
        members = set(await self.member_ids())
        metrix_members = [(i, n) for i, n in await self.db.club_members() if i in members]
        candidates = [(str(m.id), [m.nick or "", m.global_name or "", m.name]) for m in everyone if str(m.id) not in linked]
        found = match_by_name(candidates, metrix_members, {m for _, m in links})
        names = dict(metrix_members)
        for discord_id, metrix_id in found.items():
            await self.db.set_player(discord_id, metrix=metrix_id)
            await self._notify(f"🔗 <@{discord_id}> tunnistettiin nimestä: {names[metrix_id]} (Metrix {metrix_id}).")
        if found:
            log.info("CLUB: %d jäsentä tunnistettiin nimen perusteella", len(found))
        return len(found)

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
