"""Estää kaksi samanaikaista bottia saman tietokannan päällä.

Jos botti käynnistetään vahingossa kahdesti (esim. kaksi ikkunaa tai ajastettu
uudelleenkäynnistys ilman vanhan sammutusta), molemmat tekisivät omat ajastetut
julkaisunsa ja tuloksena olisi tuplapostauksia. Siksi botti lukitsee käynnistyessään
tiedoston `<tietokanta>.lock`. Toinen botti ei saa lukkoa ja sammuu heti.

Lukko vapautuu automaattisesti, kun prosessi päättyy (myös kaatuessa), joten
vanhaa lukkotiedostoa ei tarvitse koskaan poistaa käsin.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import IO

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
