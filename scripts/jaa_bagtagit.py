"""Kertajako: kauden bagtagit jo pelattujen kisojen perusteella (bagtag.py).

Käy tulosarkiston kisat läpi pelijärjestyksessä ja jakaa tagit samoilla säännöillä kuin
botti jakaa ne jatkossa joka ilta. Monikierroksisen kisan kierrokset lasketaan yhteen.
Tasatulokset ratkaistaan pelipäivän Metrix-ratingilla; ratinghistoriat haetaan ensin
Metrixistä (3 s välein) niille kauden pelaajille, joilta ne puuttuvat.

Aja ensin tulosarkiston kertahaku (scripts/hae_tulokset.py), sitten tämä:

    python scripts/jaa_bagtagit.py --kausi 2026
    python scripts/jaa_bagtagit.py --kausi 2026 --alusta     # jaa koko kausi uudelleen alusta

Mukana ovat vain arkistossa olevat kisat. Muualla pelatun kisan saa mukaan hakemalla sen
ensin arkistoon: python scripts/hae_tulokset.py <kisan numero>. Discordiin ei julkaista mitään.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lakeusbot import bagtag  # noqa: E402
from lakeusbot.config import Config  # noqa: E402
from lakeusbot.db import Database  # noqa: E402
from lakeusbot.services.http import HttpClient, new_session  # noqa: E402
from lakeusbot.services.metrix_login import MetrixAccount  # noqa: E402

DELAY = 3.0   # sekuntia ratinghakujen välissä


async def run(season: int, reset: bool) -> None:
    config = Config.load(require_token=False)
    db = Database(config.db_path, config.timezone)
    await db.open()
    if reset:
        await db.reset_bagtags(season)
        print(f"Kauden {season} tagit nollattu.")
    members = set(filter(None, (await db.get_setting(bagtag.MEMBERS_KEY) or "").split(",")))
    if not members:
        print("Seuran jäsenlistaa ei ole vielä haettu (botti hakee sen klo 3). Lopetetaan.")
        await db.close()
        return
    groups = bagtag.season_groups(await db.archived_season(season))
    print(f"Kauden {season} kisoja arkistossa: {len(groups)}")

    # Tasatuloksia varten pelaajien ratinghistoriat (vain puuttuvat).
    players = set()
    for ids, _, _ in groups:
        players |= {i for i, *_ in await db.round_totals(ids) if i in members}
    missing = [p for p in sorted(players) if not await db.rating_history(p)]
    async with new_session() as session:
        account = MetrixAccount(HttpClient(session, concurrency=1), email=config.metrix_email,
                                password=config.metrix_password, cookie=config.metrix_cookie)
        if missing and account.configured:
            print(f"Haetaan {len(missing)} pelaajan ratinghistoria …")
            for n, metrix_id in enumerate(missing):
                if n:
                    await asyncio.sleep(DELAY)
                await db.save_ratings(metrix_id, await account.fetch_rating_history(metrix_id))
        elif missing:
            print("Metrix-kirjautumista ei ole: tasatulokset ratkaistaan ilman ratingia.")

    for ids, name, played_on in groups:
        totals = await db.round_totals(ids)
        text = await bagtag.process(
            db, ",".join(ids), name, played_on,
            lambda m, t, r, totals=totals: bagtag.entries_from_totals(totals, m, t, r), historical=True)
        print(f"{played_on} {name}: " + (text.split("\n", 1)[1].replace("\n", "; ") if text else "ei muutoksia"))

    print(f"\nBagtagit {season}:")
    for tag, _, name, since in await db.bagtags(season):
        print(f"  #{tag:<3} {name} ({since})")
    await db.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--kausi", type=int, required=True, help="vuosi, esim. 2026")
    p.add_argument("--alusta", action="store_true", help="nollaa kauden tagit ja jaa uudelleen alusta")
    a = p.parse_args()
    asyncio.run(run(a.kausi, a.alusta))


if __name__ == "__main__":
    main()
