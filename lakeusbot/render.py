"""Videoiden ja kuvien teko erillisessä prosessissa.

Videon laskenta on raskasta. Jos se tehtäisiin botin omassa prosessissa, Pythonin GIL
hidastaisi muuta toimintaa (Discord-yhteys, muiden käyttäjien komennot). Siksi
tarinat lasketaan omassa taustaprosessissaan, joka ajetaan normaalia matalammalla
prioriteetilla: botti vastaa komentoihin samalla, kun video valmistuu.

Taustaprosessi pysyy käynnissä, joten sen välimuistit (kuvat, fontit, ikonit) säilyvät
videosta toiseen. Jos prosessi kaatuu tai funktiota ei voi siirtää prosessiin,
työ tehdään tavallisessa säikeessä, kuten ennenkin.
"""
from __future__ import annotations

import asyncio
import logging
import os
import pickle
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

log = logging.getLogger(__name__)

WORKERS = 1               # yksi video kerrallaan: kone ei jumitu, ja lokitiedosto on yhden prosessin
USE_PROCESS = True        # testit vaihtavat säikeisiin (monkeypatch toimii vain samassa prosessissa)
_pool: ProcessPoolExecutor | None = None
_log_dir: str = ""        # taustaprosessin loki: <log_dir>/videot.log (botin oma loki on toisen prosessin)


def configure(log_dir) -> None:
    """Kertoo lokikansion taustaprosessille (kutsutaan käynnistyksessä)."""
    global _log_dir
    _log_dir = str(log_dir)


def _init_worker(log_dir: str) -> None:
    if log_dir:
        from logging.handlers import RotatingFileHandler

        handler = RotatingFileHandler(os.path.join(log_dir, "videot.log"), maxBytes=1_000_000, backupCount=2,
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        logging.basicConfig(level=logging.INFO, handlers=[handler])
    _low_priority()


def _low_priority() -> None:
    """Taustaprosessi normaalia matalammalle prioriteetille, jotta botti pysyy nopeana."""
    try:
        if os.name == "nt":
            import ctypes

            BELOW_NORMAL = 0x00004000
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL)
        else:
            os.nice(5)
    except Exception:   # noqa: BLE001 - prioriteetti on vain hyvä lisä
        pass


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(max_workers=WORKERS, initializer=_init_worker, initargs=(_log_dir,))
    return _pool


def shutdown() -> None:
    """Sammuttaa taustaprosessin heti (botin sammuessa tai käynnistyessä uudelleen).

    Kesken oleva video keskeytetään, jotta vanha botti ei jää odottamaan sen valmistumista
    ja uusi botti pääsee käyntiin. Keskeneräinen taustavideo ei jää välimuistiin."""
    global _pool
    if _pool is not None:
        for proc in list((getattr(_pool, "_processes", None) or {}).values()):
            try:
                proc.terminate()
            except Exception:   # noqa: BLE001
                pass
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


async def run(fn, *args):
    """Ajaa fn(*args) taustaprosessissa ja palauttaa tuloksen. Varalla säie."""
    if USE_PROCESS:
        global _pool
        try:
            pickle.dumps((fn, args))        # moduulin tason funktio ja tavalliset tiedot siirtyvät prosessiin
        except Exception:   # noqa: BLE001
            log.debug("%s ei siirry prosessiin, tehdään säikeessä", getattr(fn, "__name__", fn))
        else:
            try:
                return await asyncio.get_running_loop().run_in_executor(_get_pool(), fn, *args)
            except BrokenProcessPool:
                log.warning("Videoprosessi kaatui, tehdään säikeessä ja käynnistetään prosessi uudelleen")
                _pool = None
    return await asyncio.to_thread(fn, *args)
