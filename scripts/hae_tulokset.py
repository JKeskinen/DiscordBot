"""Kertahaku: kisojen tulokset botin tulosarkistoon (tilastot ja rataennätykset).

Botti arkistoi uudet kisat itse joka ilta tulosajossa (jobs.py). Tällä skriptillä haetaan
kerran ne kisat, jotka pelattiin ennen arkiston käyttöönottoa, esim. kausi 2026.

Käyttö (botin kansiossa, botti saa olla käynnissä):

    python scripts/hae_tulokset.py 3796390 3777017 ...
    python scripts/hae_tulokset.py --sarja 3670761       # sarjan kaikki osakisat (esim. Viikkokisat 2026)

Kisan voi antaa numerona tai Metrix-linkkinä. Monikierroksisen kisan (esim. seuranmestaruus)
kierrokset haetaan automaattisesti. Arkistossa jo olevat kisat ohitetaan (paitsi --uudelleen).
Hakujen välissä odotetaan 2 sekuntia. Mitään ei julkaista.

Huom: Metrix antaa tulokset vain noin vuoden ajalta. Sitä vanhemmat ennätykset syötetään
Discordissa komennolla /rataennatys aseta.

Kauden 2026 kisat Ahonkylän NEW 2026 -layoutilla (haettu 8.12.2026):

    python scripts/hae_tulokset.py --sarja 3670761 3796509 3797077 3694086 3694942 3720972
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakeusbot import records  # noqa: E402
from lakeusbot.config import Config  # noqa: E402
from lakeusbot.db import Database  # noqa: E402
from lakeusbot.services.http import HttpClient, new_session  # noqa: E402
from lakeusbot.services.metrix_results import API_URL, parse_results_json, sub_competition_ids  # noqa: E402

DELAY = 2.0          # sekuntia hakujen välissä
MAX_ROUNDS = 6       # monikierroksisen kisan kierrokset haetaan, jos niitä on enintään näin monta


def competition_id(text: str) -> str | None:
    m = re.search(r"(\d{5,})", text)
    return m.group(1) if m else None


async def run(ids: list[str], series: list[str], again: bool) -> None:
    config = Config.load(require_token=False)
    db = Database(config.db_path, config.timezone)
    await db.open()
    tz = config.timezone
    async with new_session() as session:
        http = HttpClient(session, concurrency=1)

        async def get(cid: str) -> str:
            await asyncio.sleep(DELAY)
            return await http.get_text(API_URL.format(id=cid))

        queue = list(ids)
        for sid in series:
            subs = sub_competition_ids(await get(sid))
            print(f"Sarja {sid}: {len(subs)} osakisaa")
            queue += subs
        done = 0
        seen: set[str] = set()
        while queue:
            cid = queue.pop(0)
            if cid in seen:
                continue
            seen.add(cid)
            if not again and await db.is_archived(cid):
                print(f"{cid}: on jo arkistossa")
                continue
            text = await get(cid)
            if "older than year" in text:
                print(f"{cid}: Metrix ei anna yli vuoden vanhoja tuloksia")
                continue
            results = parse_results_json(text)
            if results is None:
                subs = sub_competition_ids(text)
                if 0 < len(subs) <= MAX_ROUNDS:
                    print(f"{cid}: {len(subs)} kierrosta")
                    queue = subs + queue
                else:
                    print(f"{cid}: ei tuloksia")
                continue
            row = await db.get_competition(cid)
            kind = row.kind if row else records.kind_from_metrix_type(results.metrix_type, results.name)
            news = await records.archive(db, config, results, kind, results.date, _now(tz))
            done += 1
            mark = " (rataennätykseen)" if news else ""
            print(f"{cid}: {results.name} {results.date}, {len(results.rows)} riviä{mark}")
    for layout in config.record_layouts:
        best = records.current_record(await db.record_rounds(layout))
        print(f"Rataennätys, layout {layout}: {best.text if best else 'ei vielä'}")
    print(f"Arkistoitu {done} kisaa.")
    await db.close()


def _now(tz):
    from datetime import datetime
    return datetime.now(tz)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kisat", nargs="*", help="kisojen numerot tai Metrix-linkit")
    p.add_argument("--sarja", action="append", default=[], help="sarjan numero: kaikki osakisat haetaan")
    p.add_argument("--uudelleen", action="store_true", help="hae myös arkistossa jo olevat kisat")
    a = p.parse_args()
    ids = [c for c in (competition_id(x) for x in a.kisat) if c]
    series = [c for c in (competition_id(x) for x in a.sarja) if c]
    if not ids and not series:
        p.error("anna vähintään yksi kisa tai --sarja")
    asyncio.run(run(ids, series, a.uudelleen))


if __name__ == "__main__":
    main()
