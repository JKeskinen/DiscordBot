"""Siirtää vanhan botin pelaajalinkitykset ja lentonumerot uuteen tietokantaan.

Vanha botti tallensi tiedot tiedostoon `data/discordbot.db` (taulu `json_store`):
- rivi `pelaaja`: Discord-käyttäjien PDGA- ja Metrix-numerot
- rivi `FLIGHT_NUMBERS`: itse lisätyt lentonumerot ("Valmistaja|Malli")
Muuta siirrettävää ei ole: kisat, kiekot ja tulokset haetaan uudelleen automaattisesti.

Käyttö (repositorion juuresta):
    python scripts/migrate_old_db.py polku/vanhaan/discordbot.db

Uusi tietokanta luetaan .env-tiedoston DB_PATH-asetuksesta
(oletus data/lakeusbot.sqlite3).
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakeusbot.config import Config  # noqa: E402
from lakeusbot.db import Database  # noqa: E402


def read_json_store(path: Path, name: str) -> dict:
    with sqlite3.connect(path) as conn:
        row = conn.execute("SELECT content FROM json_store WHERE name = ?", (name,)).fetchone()
    return json.loads(row[0]) if row else {}


async def migrate(old_path: Path) -> None:
    players = read_json_store(old_path, "pelaaja")
    flights = read_json_store(old_path, "FLIGHT_NUMBERS")
    config = Config.load(require_token=False)
    db = Database(config.db_path, config.timezone)
    await db.open()
    try:
        for discord_id, ids in players.items():
            pdga = str(ids["pdga"]) if ids.get("pdga") else None
            metrix = str(ids["metrix"]) if ids.get("metrix") else None
            await db.set_player(discord_id, pdga=pdga, metrix=metrix)
        for key, nums in flights.items():
            model = key.split("|")[-1]   # "Innova|Destroyer" -> "Destroyer"
            await db.set_flight_numbers(model, nums["speed"], nums["glide"], nums["turn"], nums["fade"])
    finally:
        await db.close()
    print(f"Siirretty {len(players)} pelaajaa ja {len(flights)} kiekon lentonumerot tietokantaan {config.db_path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    asyncio.run(migrate(Path(sys.argv[1])))
