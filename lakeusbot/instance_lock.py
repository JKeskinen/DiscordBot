"""Estää kaksi samanaikaista bottia.

Jos botti käynnistetään vahingossa kahdesti (esim. kaksi ikkunaa tai ajastettu
uudelleenkäynnistys ilman vanhan sammutusta), molemmat tekisivät omat ajastetut
julkaisunsa ja tuloksena olisi tuplapostauksia. Siksi botti lukitsee käynnistyessään
tiedoston `<tietokanta>.lock`. Toinen botti ei saa lukkoa ja sammuu heti.

Lukko vapautuu automaattisesti, kun prosessi päättyy (myös kaatuessa), joten
vanhaa lukkotiedostoa ei tarvitse koskaan poistaa käsin.

Botin lukko (acquire_instance) on kiinteässä paikassa data/botti.lock botin kansiossa,
tietokannan nimestä riippumatta. 20.12.2026 tietokannan nimi vaihtui (test2 -> lakeusbot),
ja nimen mukaan tehty lukko päästi kaksi bottia käyntiin yhtä aikaa. Lisäksi lukitaan
tietokantojen omat .lock-tiedostot, jotta myös vanhan version botti (joka lukitsee vain
test2.sqlite3.lock-tiedoston) ja uusi botti estävät toisensa.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import IO, Iterable

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class AlreadyRunning(RuntimeError):
    """Toinen botti pitää jo lukkoa."""


def acquire(db_path: Path) -> IO[bytes]:
    """Lukitsee tietokannan viereisen .lock-tiedoston. Palauttaa avoimen tiedoston,
    joka pitää pitää tallessa koko botin käynnin ajan (sulkeminen vapauttaa lukon)."""
    lock_path = Path(str(db_path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+b")
    try:
        if os.name == "nt":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise AlreadyRunning(
            f"Botti on jo käynnissä samalla tietokannalla ({db_path}). "
            "Sammuta vanha botti ennen uuden käynnistämistä."
        ) from None
    return handle


def acquire_wait(db_path: Path, timeout: float, interval: float = 1.0) -> IO[bytes]:
    """Kuten acquire, mutta odottaa enintään `timeout` sekuntia, että vanha botti
    sammuu ja vapauttaa lukon (käytetään uudelleenkäynnistyksessä)."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return acquire(db_path)
        except AlreadyRunning:
            if time.monotonic() >= deadline:
                raise
            time.sleep(interval)


INSTANCE_LOCK = Path(__file__).resolve().parent.parent / "data" / "botti.lock"


class InstanceLock:
    """Kaikki botin lukot yhdessä. close() vapauttaa ne (myös prosessin päättyessä)."""

    def __init__(self, handles: list[IO[bytes]]):
        self.handles = handles

    def close(self) -> None:
        for handle in reversed(self.handles):
            handle.close()
        self.handles = []


def _lock_file(path: Path, what: Path) -> IO[bytes]:
    """Kuten acquire, mutta lukitsee annetun tiedoston sellaisenaan."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    try:
        if os.name == "nt":
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise AlreadyRunning(
            f"Botti on jo käynnissä ({what}). Sammuta vanha botti ennen uuden käynnistämistä."
        ) from None
    return handle


def acquire_instance(wait: float = 0, lock_path: Path | None = None, interval: float = 1.0) -> IO[bytes]:
    """Botin oma lukko kiinteässä paikassa (data/botti.lock), tietokannasta riippumatta.
    `wait` > 0: odotetaan enintään näin monta sekuntia, että vanha botti sammuu."""
    path = lock_path or INSTANCE_LOCK
    deadline = time.monotonic() + wait
    while True:
        try:
            return _lock_file(path, path)
        except AlreadyRunning:
            if time.monotonic() >= deadline:
                raise
            time.sleep(interval)


def acquire_databases(db_paths: Iterable[Path], wait: float = 0, interval: float = 1.0) -> list[IO[bytes]]:
    """Tietokantojen omat .lock-tiedostot (vanhan version botit lukitsevat vain nämä).
    Jos jokin on varattu, jo saadut vapautetaan ja AlreadyRunning nostetaan."""
    seen: list[Path] = []
    keys: set[str] = set()
    for p in db_paths:
        p = Path(p)
        key = os.path.normcase(str(p.resolve()))     # Windows: kirjainkoko ei erota tiedostoja
        if str(p) != ":memory:" and key not in keys:
            keys.add(key)
            seen.append(p)
    handles: list[IO[bytes]] = []
    try:
        for p in seen:
            handles.append(acquire_wait(p, wait, interval) if wait else acquire(p))
    except AlreadyRunning:
        for h in handles:
            h.close()
        raise
    return handles
