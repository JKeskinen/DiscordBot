"""Seuran virtuaalinen bagtag-kilpailu.

Säännöt (Juho 8.12.2026):

- Mukana ovat kaikki seuran nykyiset Metrix-jäsenet automaattisesti, ilman ilmoittautumista.
- Tagit ovat pelissä aina, kun vähintään kaksi jäsentä pelaa samassa kisassa (ei parikisoissa).
- Kisaan osallistuneiden tagit kerätään samaan koriin ja jaetaan takaisin raakatuloksen
  mukaan koko fieldin kesken luokasta riippumatta: paras tulos saa pienimmän numeron.
- Pelaaja, jolla ei vielä ole tagia, tuo koriin seuraavan vapaan numeron. Kauden
  ensimmäinen kisa siis jakaa tagit tulosten mukaan.
- Tasatuloksessa parempi Metrix-rating saa pienemmän numeron. Jos ratingit ovat samat
  tai puuttuvat, tagit pysyvät paikoillaan (pienempi tagi säilyy pienempänä).
- Kesken jäänyt kierros (vajaat väylät) sijoittuu kaikkien täyden kierroksen jälkeen.
- Monikierroksisessa kisassa ratkaisee kaikkien kierrosten yhteistulos.

Tässä tiedostossa on vain laskenta; tietokanta on db.py:ssä ja komento cogs/bagtag.py:ssä.
"""
from __future__ import annotations

from dataclasses import dataclass

MEMBERS_KEY = "club.metrix_members"   # seuran nykyiset Metrix-jäsenet (jobs.update_club_members)
MIN_PLAYERS = 2   # tagit vaihtuvat vain, jos kisassa on vähintään näin monta seuran jäsentä


@dataclass
class Entry:
    """Yksi seuran jäsen kisassa."""

    metrix_id: str
    name: str
    result: int | None          # heitot (tai ± par); None = ei tulosta
    complete: bool = True       # pelasiko täyden kierroksen (kaikki väylät)
    tag: int | None = None      # tagi ennen kisaa
    rating: float | None = None


@dataclass
class Change:
    metrix_id: str
    name: str
    old: int | None
    new: int


def _order_key(e: Entry):
    # 1) täydet kierrokset ensin, 2) pienempi tulos, 3) parempi rating, 4) pienempi vanha tagi
    no_result = e.result is None
    return (
        not e.complete or no_result,
        e.result if not no_result else 0,
        -(e.rating if e.rating is not None else -1e9),
        e.tag if e.tag is not None else 10**9,
        e.name,
    )


def redistribute(entries: list[Entry], next_free: int) -> list[Change]:
    """Jakaa kisaan osallistuneiden tagit uudelleen. Palauttaa kaikkien uudet tagit järjestyksessä.

    `next_free` = pienin numero, jota kukaan ei vielä omista (uudet pelaajat saavat
    numerot siitä eteenpäin ennen jakoa).
    """
    if len(entries) < MIN_PLAYERS:
        return []
    pot = sorted(e.tag for e in entries if e.tag is not None)
    newcomers = sum(1 for e in entries if e.tag is None)
    pot += list(range(next_free, next_free + newcomers))
    ordered = sorted(entries, key=_order_key)
    return [Change(e.metrix_id, e.name, e.tag, tag) for e, tag in zip(ordered, sorted(pot))]


def entries_from_rows(rows, holes: int, members: set[str], tags: dict[str, int],
                      ratings: dict[str, float]) -> list[Entry]:
    """Kisan tulosriveistä seuran jäsenten osallistumiset (ResultRow-lista)."""
    out: dict[str, Entry] = {}
    for r in rows:
        if not r.metrix_id or r.metrix_id not in members or r.metrix_id in out:
            continue
        try:
            total = int(str(r.total).strip())
        except ValueError:
            total = None
        complete = total is not None and (not holes or r.holes >= holes)
        out[r.metrix_id] = Entry(r.metrix_id, r.name, total, complete, tags.get(r.metrix_id), ratings.get(r.metrix_id))
    return list(out.values())


def entries_from_totals(totals, members: set[str], tags: dict[str, int],
                        ratings: dict[str, float]) -> list[Entry]:
    """Monikierroksisen kisan yhteistuloksista (db.round_totals) jäsenten osallistumiset."""
    return [Entry(i, name, total, full, tags.get(i), ratings.get(i))
            for i, name, total, full in totals if i in members]


async def process(db, competition_id: str, name: str, played_on: str, entries_for,
                  historical: bool = False) -> str:
    """Käsittelee yhden kisan: jakaa tagit ja tallentaa ne. Palauttaa viestin tai "".

    `entries_for(members, tags, ratings)` palauttaa kisan Entry-listan nykyisillä tageilla ja
    ratingeilla. Sama kisa käsitellään vain kerran. Kausi = pelipäivän vuosi.
    Monikierroksisen kisan kierrokset annetaan pilkuilla: "id1,id2".
    `historical` = tasatulokset ratkaistaan pelipäivän ratingilla (jälkikäteen jaettaessa).
    """
    if any([await db.bagtag_processed(c) for c in competition_id.split(",")]):   # mikä tahansa kierros käsitelty
        return ""
    season = int(played_on[:4])
    current = await db.bagtags(season)
    tags = {metrix_id: tag for tag, metrix_id, _, _ in current}
    members = set(filter(None, (await db.get_setting(MEMBERS_KEY) or "").split(",")))
    ratings = await (db.ratings_on(members, played_on) if historical else db.latest_ratings(members))
    entries = entries_for(members, tags, ratings)
    next_free = max(tags.values(), default=0) + 1
    changes = redistribute(entries, next_free)
    if not changes:
        return ""
    await db.save_bagtag_changes(season, competition_id, name, played_on, changes)
    return changes_text(name, changes)


def season_groups(comps: list[tuple[str, str, str, str]]) -> list[tuple[list[str], str, str]]:
    """Arkistoidut kisat (db.archived_season) bagtag-kisoiksi: ([idt], nimi, päivä), pelijärjestyksessä.

    Saman kisan kierrokset ("Ahonkylä Open 2026 → Kierros 1/2") yhdistetään yhdeksi kisaksi
    (yhteistulos), ja jos myös pääkisa on arkistoitu, se ohitetaan. Parikisat jätetään pois.
    """
    from .records import competition_title
    rounds: dict[str, dict] = {}
    mains: list[tuple[str, str, str]] = []
    for cid, name, played_on, kind in comps:
        if kind == "PARIKISA":
            continue
        title = competition_title(name)
        if ", kierros " in title:
            key = title.split(", kierros ")[0]
            g = rounds.setdefault(key, {"ids": [], "date": played_on})
            g["ids"].append(cid)
            g["date"] = max(g["date"], played_on)
        else:
            mains.append((cid, title, played_on))
    out = [(g["ids"], key, g["date"]) for key, g in rounds.items()]
    out += [([cid], title, day) for cid, title, day in mains if title not in rounds]
    return sorted(out, key=lambda x: (x[2], x[0][0]))


def changes_text(competition: str, changes: list[Change]) -> str:
    """Lyhyt viesti tuloskanavalle. Tyhjä, jos kenenkään tagi ei muuttunut."""
    moved = [c for c in changes if c.old != c.new]
    if not moved:
        return ""
    lines = [f"**Bagtagit vaihtoivat omistajaa** ({competition}):"]
    for c in sorted(moved, key=lambda c: c.new):
        before = f"#{c.old} → " if c.old is not None else "uusi tagi "
        lines.append(f"{c.name}: {before}#{c.new}")
    return "\n".join(lines)
