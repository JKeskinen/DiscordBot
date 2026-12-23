"""Käynnistys: `python -m lakeusbot`.

Valinnat:
    python -m lakeusbot                 käynnistää botin
    python -m lakeusbot --odota-lukkoa  käynnistää botin, kun edellinen on sammunut
                                        (/botti-komennon uudelleenkäynnistys käyttää tätä)
    python -m lakeusbot --scrape-only   hakee kisat, kisasivut, tulokset ja kiekot
                                        tietokantaan ilman Discord-yhteyttä
                                        (hyvä testi asennuksen jälkeen)
"""
from __future__ import annotations

import argparse
import asyncio
import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path
from typing import TYPE_CHECKING

# Vain standardikirjastoa käyttävät moduulit tuodaan heti; muut (discord, aiohttp …)
# vasta main()-funktiossa, jotta puuttuvat riippuvuudet ehditään asentaa ensin.
from . import instance_lock, maintenance

if TYPE_CHECKING:
    from .config import Config


def install_missing_requirements() -> None:
    """Asentaa requirements.txt:n puuttuvat paketit ennen botin käynnistystä.

    Näin botti toimii, vaikka koodi olisi päivitetty käsin (git pull) ilman
    pip installia. Jos asennus epäonnistuu, botti yrittää silti käynnistyä."""
    missing = maintenance.missing_requirements()
    if not missing:
        return
    print(f"Puuttuvia riippuvuuksia: {', '.join(missing)}. Asennetaan (pip install -r requirements.txt)…",
          flush=True)
    res = maintenance.pip_install_sync()
    if res.ok:
        print("Riippuvuudet asennettu.", flush=True)
    else:
        print(f"pip install epäonnistui:\n{res.output[-2000:]}", file=sys.stderr, flush=True)


def setup_logging(log_dir: Path) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    file_handler = RotatingFileHandler(log_dir / "lakeusbot.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    console = logging.StreamHandler()
    for handler in (file_handler, console):
        handler.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console])
    logging.getLogger("discord.http").setLevel(logging.WARNING)


async def scrape_only(config: Config) -> None:
    """Hakee tiedot kerran ja tulostaa yhteenvedon. Ei lähetä mitään Discordiin."""
    from datetime import datetime, timedelta

    from .db import Database
    from .jobs import MANUAL_PAUSE_S
    from .services import metrix_lists
    from .services.http import HttpClient, new_session
    from .services.metrix_competition import parse_competition_page

    db = Database(config.db_path, config.timezone)
    await db.open()
    try:
        async with new_session() as session:
            http = HttpClient(session)
            now = datetime.now(config.timezone)

            sources = metrix_lists.build_sources(
                config.country, config.watched_regions,
                config.pdga_lookahead_days, config.area_lookahead_days, config.finland_lookahead_days, config.home_region,
            )
            report = await metrix_lists.fetch_all(http, sources, now.date(), config.timezone, MANUAL_PAUSE_S)
            new = await db.upsert_competitions(report.competitions, now, mark_announced=True)
            print(f"Kisoja haettu: {len(report.competitions)} (uusia {len(new)})")
            if report.failed_sources:
                print(f"  Epäonnistuneet lähteet: {', '.join(report.failed_sources)}")
            print(f"  Tyypeittäin: {await db.stats()}")

            rows = await db.needs_details(now, now + timedelta(days=120), 0, 5, config.watched_regions)
            for row in rows:
                page = parse_competition_page(await http.get_text(row.url), config.timezone)
                await db.save_details(row.id, page.details, page.classes, now)
                d = page.details
                print(f"  Kisasivu {row.name}: ilm. {d.registered}/{d.max_players}, luokkia {len(page.classes)}")

            # PDGA sallii haut vain kerran päivässä, ja se haku kuuluu botille (uudet kiekot
            # ilmoitetaan sen haun perusteella). Siksi kertahaku ei hae PDGA:sta mitään.
            print("Kiekot: PDGA-haku ohitettu (vain botti hakee PDGA:sta, kerran päivässä)")
    finally:
        await db.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="lakeusbot", description="LakeusBotti – frisbeegolfbotti Discordiin")
    parser.add_argument("--scrape-only", action="store_true", help="hae tiedot tietokantaan ilman Discordia")
    parser.add_argument("--env", default=None, help="polku .env-tiedostoon (oletus: .env)")
    parser.add_argument(maintenance.WAIT_FLAG, dest="wait_lock", action="store_true",
                        help="odota (enintään 2 min), että edellinen botti sammuu")
    args = parser.parse_args()
    maintenance.remember_start_env()   # ennen .env-tiedostojen lukua: uusi kopio lukee asetukset itse

    install_missing_requirements()
    from .bot import LakeusBot
    from .config import Config

    config = Config.load(args.env, require_token=not args.scrape_only)
    setup_logging(config.db_path.parent / "logs")
    from . import render
    render.configure(config.db_path.parent / "logs")   # videoprosessin loki: data/logs/videot.log

    from .dbfiles import LEGACY_NAME, migrate_legacy_name
    wait = 120 if args.wait_lock else 0
    lock = None
    try:
        if not args.scrape_only:
            # Yksi botti kerrallaan: kiinteä lukko data/botti.lock tietokannan nimestä riippumatta.
            lock = instance_lock.InstanceLock([instance_lock.acquire_instance(wait)])
        # data/test2.sqlite3 -> data/lakeusbot.sqlite3 (kerran, vanhan botin sammuttua)
        migrate_legacy_name(config.db_path, wait=args.wait_lock)
        if lock is not None:
            # Myös tietokantojen omat lukot: vanhan version botti lukitsee vain test2.sqlite3.lock:n.
            lock.handles += instance_lock.acquire_databases(
                [config.db_path] + ([config.db_path.with_name(LEGACY_NAME)]
                                    if str(config.db_path) != ":memory:" else []), wait)
    except instance_lock.AlreadyRunning as exc:
        if lock is not None:
            lock.close()
        logging.getLogger("lakeusbot").error("%s", exc)
        raise SystemExit(str(exc)) from None

    if args.scrape_only:
        asyncio.run(scrape_only(config))
        return
    bot = LakeusBot(config)
    bot.instance_lock = lock  # lukko pysyy voimassa niin kauan kuin botti on käynnissä
    bot.run(config.token, log_handler=None)  # lokitus on jo asetettu yllä
    if bot.restart_requested:
        lock.close()   # vapautetaan lukko heti, jotta uusi botti pääsee käyntiin
        code = maintenance.restart_exit_code()
        if code is not None:
            sys.exit(code)   # systemd tai windows/run_lakeusbot.ps1 käynnistää uudelleen
        maintenance.spawn_successor()


if __name__ == "__main__":
    main()
