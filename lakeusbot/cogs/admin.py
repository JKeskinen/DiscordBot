"""Ylläpito ja ohje: /ohje, /tila, /paivita, /asetukset, /botti.

/ohje ja /tila näkyvät kaikille. /paivita, /asetukset ja /botti näkyvät oletuksena vain
käyttäjille, joilla on "Hallitse palvelinta" -oikeus (Discordin
Palvelinasetukset → Integraatiot → botti -näkymästä oikeuksia voi muuttaa).

/botti (koodin päivitys git pullilla ja uudelleenkäynnistys) tarkistaa lisäksi,
että käyttäjällä on Järjestelmänvalvoja-oikeus tai hän omistaa botin Discordin
Developer Portalissa, koska komento ajaa ohjelmia botin koneella.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import formatting as fmt
from .. import maintenance
from .. import schedule as sched
from ..bot import CHANNEL_KEYS
from ..config import WEEKDAY_NAMES
from ..jobs import MANUAL_DETAILS, MANUAL_ENDS, MANUAL_PAUSE_S
from ..models import Kind
from .site import kick as kick_site

if TYPE_CHECKING:
    from ..bot import LakeusBot
    from ..jobs import Jobs

log = logging.getLogger(__name__)

def schedule_text(cogs, now) -> str:
    """Ajastukset riveinä: aika (suhteellinen) – mitä tehdään. Pois käytöstä olevat lopussa."""
    lines = []
    for label, at in sched.collect(cogs, now):
        when = f"{discord.utils.format_dt(at, 'f')} ({discord.utils.format_dt(at, 'R')})" if at else "ei käytössä"
        lines.append(f"{when} – {label}")
    return "\n".join(lines)[:4000] or "Ei ajastuksia."


# /ohje-komennon sisältö: (otsikko, [(komento, selitys), ...])
HELP_SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    ("🏆 Kisat", [
        ("/kisat", "tulevat kisat; valitse aika (tänään, tämä viikko…), tyyppi (PDGA, viikkarit), maakunta tai luokka (MA3 / rating 896)"),
        ("/haku", "hae kisaa nimellä, radalla tai paikkakunnalla"),
        ("/ilmot", "auki olevat ja pian avautuvat ilmoittautumiset sekä kisat, joissa paikat vähissä"),
        ("/tulokset", "viikkareiden palkintosijat tai yhden kisan tulokset"),
        ("/kalenteri", "seuran kisakalenteri (tilaa omaan kalenteriin)"),
    ]),
    ("🏠 Seura ja kotirata", [
        ("/seura pisteet", "seuran sisäinen pistekisa (viikko, kuukausi tai kausi)"),
        ("/seura tilasto", "seuran pelaajien palkintosijat"),
        ("/seura jasenet", "seuratut seuran pelaajat"),
        ("/edut", "seuran jäsenedut (seuran jäsenille)"),
        ("/rata", "onko kotirata auki ja kävijälaskurin tilanne"),
        ("/rataennatys nayta", "kotiradan rataennätys: kuka, milloin, missä kisassa ja tulos"),
        ("/bagtag", "seuran bagtagit: oma tagisi kuvana ja kauden lista"),
    ]),
    ("👤 Pelaajat", [
        ("/pelaaja profiili", "PDGA- ja Metrix-profiili (oma, toisen tai numerolla)"),
        ("/pelaaja linkita", "tallenna oma PDGA- ja/tai Metrix-numerosi; /pelaaja poista poistaa"),
    ]),
    ("🥏 Kiekot", [
        ("/kiekko", "PDGA-hyväksytyn kiekon tiedot ja kuva"),
        ("/löysin", "ilmoita löytämäsi kiekko (kuva ja kuvaus)"),
        ("/löytökiekot", "löydetyt kiekot, joita ei ole vielä palautettu"),
        ("/kadonnut ilmoita", "oma kadonnut kiekko talteen, saat viestin jos se löytyy; /kadonnut löytyi poistaa"),
    ]),
    ("🔧 Ylläpito", [
        ("/ohje · /tila", "tämä komentolista ja botin tila"),
        ("/paivita", "hae tiedot, päivitä kalenterit ja CLUB-roolit heti (ylläpitäjä)"),
        ("/asetukset", "valitse ilmoituskanavat (ylläpitäjä)"),
        ("/botti", "päivitä botin koodi GitHubista (git pull) ja/tai käynnistä botti uudelleen (ylläpitäjä)"),
        ("/julkaisu", "tarinat ja yhteystesti: esikatselu, Discord ja/tai Instagram (ylläpitäjä)"),
        ("/taustavideo", "lisää kuva, josta tehdään tarinoiden taustavideo valmiiksi (ylläpitäjä)"),
        ("/rata aseta", "merkitse kotirata auki tai kiinni (ylläpitäjä)"),
        ("/seura lisaa · /seura poista", "hallitse seuran pelaajia (ylläpitäjä)"),
        ("/rataennatys aseta · /rataennatys poista", "syötä vanha rataennätys käsin tai poista käsin syötetyt (ylläpitäjä)"),
        ("/lentonumerot", "tallenna kiekon lentonumerot (ylläpitäjä)"),
        ("/arvonta", "uusi arvonta jäsenille tai kaikille: lomake, esikatselu ja julkaisu (ylläpitäjä)"),
        ("/tiedote", "lähetä tiedote md-tiedostosta (ylläpitäjä)"),
        ("/infopaketti", "lähetä kanavalle infopaketti toiminnoista ja säännöistä (ylläpitäjä)"),
    ]),
]

CHANNEL_CHOICES = [app_commands.Choice(name=label, value=key) for key, label in CHANNEL_KEYS.items()]
REFRESH_CHOICES = [
    app_commands.Choice(name="Kisalistat", value="competitions"),
    app_commands.Choice(name="Ilmoittautumiset ja paikat", value="details"),
    app_commands.Choice(name="Kisailmoitukset (lähetä nyt)", value="announce"),
    app_commands.Choice(name="Tulokset", value="results"),
    app_commands.Choice(name="Kiekot", value="discs"),
    app_commands.Choice(name="Nettisivun kisakalenterit", value="calendar"),
    app_commands.Choice(name="Nettisivun tiedot (uusi sivusto)", value="site"),
    app_commands.Choice(name="Seuran jäsenet ja CLUB-roolit (Metrix)", value="club"),
    app_commands.Choice(name="Seuran jäsenten ratinghistoria (kaikki jäsenet, n. 4 min)", value="ratings"),
]

BOT_ACTIONS = [
    app_commands.Choice(name="Päivitä koodi ja käynnistä uudelleen", value="update_restart"),
    app_commands.Choice(name="Päivitä koodi (git pull), ei uudelleenkäynnistystä", value="update"),
    app_commands.Choice(name="Käynnistä uudelleen", value="restart"),
]


class Admin(commands.Cog):
    def __init__(self, bot: "LakeusBot"):
        self.bot = bot
        self.db = bot.db

    @property
    def jobs(self) -> "Jobs":
        return self.bot.get_cog("Jobs")  # type: ignore[return-value]

    # -------------------------------------------------------------- #
    @app_commands.command(name="ohje", description="Botin komennot")
    async def ohje(self, interaction: discord.Interaction) -> None:
        e = discord.Embed(title="LakeusBotti – komennot", color=fmt.NEUTRAL)
        for title, commands_ in HELP_SECTIONS:
            e.add_field(name=title, value="\n".join(f"`{c}` – {d}" for c, d in commands_), inline=False)
        e.set_footer(text="Kirjoita / ja komennon nimi, niin Discord näyttää valinnat.")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="tila", description="Botin ja tietokannan tila")
    async def tila(self, interaction: discord.Interaction) -> None:
        stats = await self.db.stats()
        e = discord.Embed(title="LakeusBotti – tila", color=fmt.NEUTRAL)
        counts = "\n".join(f"{Kind(k).plural}: {v}" for k, v in sorted(stats.items())) or "Ei vielä kisoja."
        e.add_field(name="Kisoja tietokannassa", value=counts)
        e.add_field(name="Kiekkoja", value=str(await self.db.count_discs()))
        e.add_field(name="Viive", value=f"{self.bot.latency * 1000:.0f} ms")
        e.add_field(name="Versio", value=self.bot.version)

        channels = []
        for key, label in CHANNEL_KEYS.items():
            cid = await self.bot.channel_id(key)
            channels.append(f"{label}: {f'<#{cid}>' if cid else 'ei asetettu'}")
        e.add_field(name="Ilmoituskanavat", value="\n".join(channels), inline=False)

        e.description = "**Ajastetut tehtävät** (seuraava ajo)\n" + schedule_text(self.bot.cogs.values(), self.bot.now())
        await interaction.response.send_message(embed=e, ephemeral=True)

    # -------------------------------------------------------------- #
    @app_commands.command(name="paivita", description="Hae tiedot heti (ylläpitäjä)")
    @app_commands.describe(mita="Mitkä tiedot haetaan")
    @app_commands.choices(mita=REFRESH_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    async def paivita(self, interaction: discord.Interaction, mita: app_commands.Choice[str]) -> None:
        jobs = self.jobs
        cfg = self.bot.config
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if mita.value in ("competitions", "details", "club", "ratings") and jobs.metrix_lock.locked():
                text = "Metrix-haku on jo käynnissä. Yritä hetken päästä uudelleen."
            elif mita.value == "competitions":
                async with jobs.metrix_lock:
                    total, new = await jobs.update_competitions(MANUAL_PAUSE_S, MANUAL_ENDS)
                kick_site(self.bot, "kisat", "pdga")
                days = " ja ".join(WEEKDAY_NAMES[d] for d in cfg.announce_days)
                text = (f"Kisalistat päivitetty: {total} kisaa, {new} uutta. Uudet kisat ilmoitetaan {days} "
                        f"klo {cfg.announce_hour}.{cfg.announce_minute:02d} tai heti valinnalla Kisailmoitukset.")
            elif mita.value == "details":
                async with jobs.metrix_lock:
                    count = await jobs.update_details(MANUAL_DETAILS, MANUAL_PAUSE_S)
                await jobs.announce_low_spots()
                kick_site(self.bot, "kisat", "pdga")
                text = f"Kisasivuja päivitetty: {count}."
            elif mita.value == "announce":
                new = await jobs.announce_new_competitions()
                soon = await jobs.announce_registrations_soon()
                opened = await jobs.announce_registrations_open()
                text = f"Ilmoitettu: {new} uutta kisaa, {soon} pian aukeavaa ja {opened} auennutta ilmoittautumista."
            elif mita.value == "results":
                text = f"Uusia tuloksia: {await jobs.update_results()}."
            elif mita.value == "club":
                async with jobs.metrix_lock:
                    new = await jobs.update_club_members()
                total = len([i for i in (await self.db.get_setting("club.metrix_members") or "").split(",") if i])
                text = (f"Seuran Metrix-jäsenlista haettu: {total} jäsentä ({new} uutta), CLUB-roolit tarkistettu. "
                        "Muutokset näkyvät ylläpidon kanavalla.")
            elif mita.value == "ratings":
                # Kertahaku: kaikkien nykyisten jäsenten ratinghistoria (muuten haetaan ma klo 3 ja pelanneille 21:30).
                ids = [i for i in (await self.db.get_setting("club.metrix_members") or "").split(",")
                       if i and i not in cfg.club_exclude_members]
                if self.bot.metrix is None:
                    text = "Metrix-kirjautuminen ei ole käytössä, joten ratingeja ei haettu."
                else:
                    async with jobs.metrix_lock:
                        done = await jobs.update_ratings(ids)
                    text = f"Ratinghistoria haettu {done} / {len(ids)} jäseneltä."
            elif mita.value == "calendar":
                calendar = self.bot.get_cog("Calendar")
                text = await calendar.refresh_text() if calendar else "Kalenteriosa ei ole käytössä."
            elif mita.value == "site":
                site = self.bot.get_cog("Site")
                text = await site.refresh_text() if site else "Nettisivuosa ei ole käytössä."
            else:
                done = await jobs.update_discs()
                text = ("PDGA-haku on jo tehty tänään. PDGA sallii haut vain kerran päivässä." if done is None
                        else f"PDGA-haku tehty: {done[0]} kiekkoa, {done[1]} uutta.")
        except Exception as exc:  # näytetään virhe ylläpitäjälle, loki saa koko jäljen
            log.exception("Käsin käynnistetty päivitys epäonnistui")
            text = f"Päivitys epäonnistui: {exc}"
        await interaction.followup.send(text, ephemeral=True)

    @app_commands.command(name="asetukset", description="Valitse kanava, jolle tietyt ilmoitukset postataan (ylläpitäjä)")
    @app_commands.describe(tyyppi="Ilmoitusten tyyppi", kanava="Kanava tai ketju (jätä tyhjäksi poistaaksesi)")
    @app_commands.choices(tyyppi=CHANNEL_CHOICES)
    @app_commands.default_permissions(manage_guild=True)
    async def asetukset(
        self, interaction: discord.Interaction, tyyppi: app_commands.Choice[str], kanava: discord.TextChannel | discord.Thread | None = None
    ) -> None:
        await self.db.set_setting(f"channel.{tyyppi.value}", str(kanava.id) if kanava else "")
        text = f"{tyyppi.name}: {kanava.mention}" if kanava else f"{tyyppi.name}: kanava poistettu (käytetään .env-asetusta, jos on)"
        await interaction.response.send_message(text, ephemeral=True)

    @app_commands.command(name="botti", description="Päivitä botin koodi (git pull) ja/tai käynnistä uudelleen (ylläpitäjä)")
    @app_commands.describe(toiminto="Mitä tehdään")
    @app_commands.choices(toiminto=BOT_ACTIONS)
    @app_commands.default_permissions(administrator=True)
    async def botti(self, interaction: discord.Interaction, toiminto: app_commands.Choice[str]) -> None:
        if not await self._may_control_bot(interaction):
            await interaction.response.send_message("Tämä komento on vain botin ylläpitäjälle.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        log.info("/botti %s: %s", toiminto.value, interaction.user)
        lines: list[str] = []
        restart = toiminto.value == "restart"
        if toiminto.value in ("update", "update_restart"):
            result = await maintenance.update_code()
            lines.append(result.text)
            if not result.ok:
                await interaction.followup.send(_clip("\n".join(lines)), ephemeral=True)
                return
            if toiminto.value == "update_restart":
                restart = result.changed
                if not result.changed:
                    lines.append("Uudelleenkäynnistystä ei tarvita. Valitse Käynnistä uudelleen, jos haluat silti.")
            elif result.changed:
                lines.append("Muutokset tulevat voimaan, kun botti käynnistetään uudelleen.")
        if toiminto.value == "restart":
            # Pelkkä uudelleenkäynnistys: asennetaan puuttuvat riippuvuudet ensin.
            deps_ok, deps_text = await maintenance.ensure_requirements()
            if deps_text:
                lines.append(deps_text)
            if not deps_ok:
                lines.append("Bottia ei käynnistetä uudelleen, joten nykyinen versio jää päälle.")
                await interaction.followup.send(_clip("\n".join(lines)), ephemeral=True)
                return
        if restart:
            lines.append("Käynnistetään uudelleen… Botti on poissa muutaman sekunnin. "
                         "Kun se palaa, ylläpidon kanavalle tulee ilmoitus.")
            await self.db.set_setting("restart.pending", "1")
        await interaction.followup.send(_clip("\n".join(lines)), ephemeral=True)
        if restart:
            self.bot.restart_requested = True
            await self.bot.close()   # __main__ käynnistää uuden botin, kun tämä on sammunut

    async def _may_control_bot(self, interaction: discord.Interaction) -> bool:
        """Järjestelmänvalvoja tai botin omistaja (Developer Portal)."""
        perms = getattr(interaction.user, "guild_permissions", None)
        if perms and perms.administrator:
            return True
        return await self.bot.is_owner(interaction.user)


def _clip(text: str, limit: int = 1900) -> str:
    """Discordin viestissä saa olla enintään 2000 merkkiä."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


async def setup(bot: "LakeusBot") -> None:
    await bot.add_cog(Admin(bot))
