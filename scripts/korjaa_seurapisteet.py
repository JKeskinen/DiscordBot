"""Kertakorjaus: monikierroksisen kisan seurapisteet ja palkintosijat uudelleen yhteistuloksesta.

Ennen korjausta botti kirjasi yhden päivän monikierroskisan (esim. KINKKUKISA 2026,
kaksi kierrosta samana päivänä) seurapisteet ja palkintosijat 1. kierroksen tuloksesta,
koska Metrix ei anna pääkisalle yhteistulosta. Tämä skripti poistaa kisan (ja sen
kierrosten) kirjatut seuratulokset ja kirjaa ne uudelleen kierroksista lasketusta
yhteistuloksesta. Mitään ei julkaista.

Käyttö (botin kansiossa, botti saa olla käynnissä):

    python scripts/korjaa_seurapisteet.py 3842644
    python scripts/korjaa_seurapisteet.py https://discgolfmetrix.com/3842644 --kuiva   # vain näytä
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
from lakeusbot.db import CompRow, Database  # noqa: E402
from lakeusbot.scoring import ClubResult  # noqa: E402
from lakeusbot.services.http import HttpClient, new_session  # noqa: E402
from lakeusbot.services.metrix_results import (  # noqa: E402
    API_URL, parse_results_json, sub_competition_ids, total_from_rounds,
)


def competition_id(text: str) -> str | None:
    m = re.search(r"(\d{5,})", text)
    return m.group(1) if m else None


async def run(cid: str, dry: bool) -> None:
    config = Config.load(require_token=False)
    db = Database(config.db_path, config.timezone)
    await db.open()
    try:
        async with new_session() as session:
            http = HttpClient(session, concurrency=1)
            text = await http.get_text(API_URL.format(id=cid))
            results = parse_results_json(text) or await total_from_rounds(http, text, cid, delay=2.0)
            rounds = sub_competition_ids(text)
        if results is None:
            print(f"{cid}: ei yhteistulosta (kisa kesken tai ei kierroksia)")
            return
        row = await db.get_competition(cid)
        if row is None:
            kind = records.kind_from_metrix_type(results.metrix_type, results.name)
            row = CompRow(cid, results.name, f"https://discgolfmetrix.com/{cid}", "", kind, "", None, None,
                          results.date, "", "", "", None, "", None, None, None, None, "")
        members = await db.club_member_ids()
        played_at = int(row.start_at.timestamp()) if row.start_at else None
        fresh = [ClubResult(r.metrix_id, r.name, row.id, row.name, row.kind, r.class_name or "Kaikki", r.place,
                            r.to_par, played_at) for r in results.rows if r.metrix_id in members]
        print(f"{results.name} ({cid}), {results.rounds} kierrosta, seuran pelaajia {len(fresh)}:")
        for r in fresh:
            print(f"  {r.place or '-'}. {r.name} ({r.class_name}) {r.to_par}")
        if dry:
            print("Kuiva ajo: mitään ei muutettu.")
            return
        removed = await db.delete_club_results([cid, *rounds])
        for r in fresh:
            await db.add_club_result(r)
            if r.is_podium:
                await db.add_podium(r.metrix_id, r.name, row, r.class_name, r.place or 0)
        print(f"Poistettu {removed} vanhaa tulosta, kirjattu {len(fresh)} uutta.")
    finally:
        await db.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kisa", help="pääkisan numero tai Metrix-linkki")
    p.add_argument("--kuiva", action="store_true", help="näytä vain, mitä kirjattaisiin")
    a = p.parse_args()
    cid = competition_id(a.kisa)
    if not cid:
        p.error("anna kisan numero tai Metrix-linkki")
    asyncio.run(run(cid, a.kuiva))


if __name__ == "__main__":
    main()
