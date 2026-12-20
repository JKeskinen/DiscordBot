"""Tietokantatiedoston nimi ja varmuuskopiot.

Nimen vaihto (12/2026): tietokanta oli nimellä data/test2.sqlite3 (testinimi, joka jäi käyttöön).
Uusi nimi on data/lakeusbot.sqlite3. Käynnistyksessä vanha tiedosto nimetään uudelleen, jos
uutta ei vielä ole. Mitään ei poisteta, ja vanhan nimen lukko otetaan ensin, ettei vanha botti
ole enää käynnissä samalla tiedostolla.

Varmuuskopio: joka yö SQLiten varmuuskopiorajapinnalla (toimii, vaikka botti käyttää tietokantaa)
kansioon data/varmuuskopiot/, ja tallessa pidetään BACKUP_KEEP uusinta.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from . import instance_lock

if TYPE_CHECKING:
    from .db import Database

log = logging.getLogger(__name__)

LEGACY_NAME = "test2.sqlite3"
CURRENT_NAME = "lakeusbot.sqlite3"
SIDE_FILES = ("", "-wal", "-shm")      # käsitellään käänteisessä järjestyksessä (päätiedosto viimeisenä)      # SQLiten tiedosto ja sen WAL-tiedostot
BACKUP_DIR = "varmuuskopiot"
BACKUP_KEEP = 14


def migrate_legacy_name(db_path: Path, wait: bool = False) -> bool:
    """Nimeää data/test2.sqlite3:n (ja -wal/-shm) uudelle nimelle. True, jos nimi vaihdettiin.

    Tehdään vain, kun asetettu tietokanta on data/lakeusbot.sqlite3, sitä ei vielä ole ja vanha on.
    `wait=True` odottaa (enintään 2 min), että vanha botti vapauttaa vanhan nimen lukon.
    """
    if db_path.name != CURRENT_NAME or db_path.exists():
        return False
    legacy = db_path.with_name(LEGACY_NAME)
    if not legacy.exists():
        return False
    lock = instance_lock.acquire_wait(legacy, timeout=120) if wait else instance_lock.acquire(legacy)
    try:
        if db_path.exists():                 # toinen käynnistys ehti ensin
            return False
        for suffix in reversed(SIDE_FILES):      # WAL-tiedostot ensin, päätiedosto viimeisenä
            src = Path(str(legacy) + suffix)
            dst = Path(str(db_path) + suffix)
            if src.exists() and not dst.exists():
                os.rename(src, dst)
        log.info("Tietokanta nimetty uudelleen: %s -> %s", legacy, db_path)
        return True
    finally:
        lock.close()


def backup_name(db_path: Path, now: datetime) -> Path:
    return db_path.parent / BACKUP_DIR / f"{db_path.stem}-{now:%Y-%m-%d}.sqlite3"


async def backup(db: "Database", now: datetime, keep: int = BACKUP_KEEP) -> Path | None:
    """Päivän varmuuskopio. Vanhimmat poistetaan, kun kopioita on yli `keep`."""
    if str(db.path) == ":memory:":
        return None
    target = backup_name(db.path, now)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    await db.backup_to(tmp)
    os.replace(tmp, target)
    old = sorted(target.parent.glob(f"{db.path.stem}-*.sqlite3"))
    for path in old[:-keep] if keep > 0 else []:
        path.unlink()
    log.info("Tietokannan varmuuskopio: %s (tallessa %d)", target, min(len(old), keep))
    return target
