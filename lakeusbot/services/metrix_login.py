"""Kirjautuminen Metrixiin pelaajasivuja varten.

Metrixin pelaajasivu (rating, seura, kierrokset) näkyy vain kirjautuneelle.
Botille annetaan kirjautuminen `.env`-tiedostossa jommallakummalla tavalla:

1. `METRIX_EMAIL` ja `METRIX_PASSWORD` (suositus): botti kirjautuu itse ja
   kirjautuu uudelleen, kun istunto vanhenee. Botille kannattaa tehdä oma
   Metrix-tunnus, esimerkiksi seuran nimissä.
2. `METRIX_COOKIE`: selaimesta kopioitu Cookie-otsake. Toimii heti, mutta
   eväste vanhenee ajoittain ja pitää silloin vaihtaa.

Kirjautumislomake (tarkistettu 4.12.2026): POST osoitteeseen `?u=login`,
kentät `email`, `password` ja `Login`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date

from .http import FetchError, HttpClient
from .players import METRIX_PLAYER_URL, METRIX_RATING_URL, MetrixPlayer, parse_metrix_player, parse_rating_history

log = logging.getLogger(__name__)

LOGIN_URL = "https://discgolfmetrix.com/?u=login"
CACHE_SECONDS = 6 * 3600   # sama profiili haetaan Metrixistä enintään kerran 6 tunnissa
LOGIN_RETRY_SECONDS = 3600  # epäonnistuneen kirjautumisen jälkeen odotetaan tunti ennen uutta yritystä


class MetrixAccount:
    def __init__(self, http: HttpClient, *, email: str = "", password: str = "", cookie: str = ""):
        self._http = http
        self._email = email
        self._password = password
        self._cookie = cookie
        self._logged_in = False
        self._lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, MetrixPlayer]] = {}   # metrix_id -> (hakuaika, profiili)
        self._login_failed_at: float | None = None
        self._rating_cache: dict[str, tuple[float, list[tuple[date, float]]]] = {}

    @property
    def configured(self) -> bool:
        """Onko botille annettu jokin tapa kirjautua."""
        return bool(self._cookie or (self._email and self._password))

    async def login(self) -> None:
        """Kirjautuu sähköpostilla ja salasanalla. Istuntoeväste jää HTTP-asiakkaan muistiin."""
        await self._http.get_text(LOGIN_URL)   # hakee istuntoevästeen (PHPSESSID)
        await self._http.post_form(
            LOGIN_URL, {"back": "", "back_url": "", "email": self._email, "password": self._password, "Login": "Login"}
        )
        self._logged_in = True
        log.info("Kirjauduttu Metrixiin")

    async def fetch_player(self, metrix_id: str) -> MetrixPlayer:
        """Hakee pelaajasivun. Palauttaa `available=False`, jos kirjautuminen puuttuu tai epäonnistuu.

        Onnistunut haku pidetään muistissa `CACHE_SECONDS` sekuntia, jotta
        kirjautuneita hakuja tulee Metrixiin mahdollisimman vähän.
        """
        url = METRIX_PLAYER_URL.format(id=metrix_id)
        if not self.configured:
            return MetrixPlayer(metrix_id=metrix_id, url=url, available=False)
        cached = self._cache.get(metrix_id)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        if self._login_failed_at and time.monotonic() - self._login_failed_at < LOGIN_RETRY_SECONDS:
            # Ei toistuvia epäonnistuneita kirjautumisia, ettei Metrix merkitse tiliä epäilyttäväksi.
            return MetrixPlayer(metrix_id=metrix_id, url=url, available=False)
        player = await self._fetch(metrix_id, url)
        if player.available:
            self._cache[metrix_id] = (time.monotonic(), player)
        return player

    async def fetch_rating_history(self, metrix_id: str) -> list[tuple[date, float]]:
        """Pelaajan Metrix-ratingin historia (vanhin ensin). Tyhjä, jos haku ei onnistu.

        Yksi kevyt JSON-haku; tulos pidetään muistissa `CACHE_SECONDS` sekuntia.
        """
        cached = self._rating_cache.get(metrix_id)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        text = await self.fetch_page(METRIX_RATING_URL.format(id=metrix_id))
        history = parse_rating_history(text or "")
        if history:
            self._rating_cache[metrix_id] = (time.monotonic(), history)
        return history

    async def fetch_page(self, url: str) -> str | None:
        """Hakee kirjautumista vaativan sivun (esim. seuran aktiivisuussyöte) tekstinä.

        Palauttaa None, jos kirjautumistietoja ei ole tai kirjautuminen ei onnistu.
        """
        if not self.configured:
            return None
        if self._login_failed_at and time.monotonic() - self._login_failed_at < LOGIN_RETRY_SECONDS:
            return None
        try:
            if self._cookie:
                text = await self._http.get_text(url, headers={"Cookie": self._cookie}, timeout=20)
                return None if _is_login_page(text) else text
            async with self._lock:
                if not self._logged_in:
                    await self.login()
            text = await self._http.get_text(url, timeout=20)
            if _is_login_page(text):
                async with self._lock:
                    await self.login()
                text = await self._http.get_text(url, timeout=20)
                if _is_login_page(text):
                    self._login_failed_at = time.monotonic()
                    self._logged_in = False
                    log.warning("Metrix-kirjautuminen ei onnistunut. Tarkista METRIX_EMAIL ja METRIX_PASSWORD.")
                    return None
            return text
        except FetchError as exc:
            log.warning("Metrix-sivun haku epäonnistui (%s): %s", url, exc)
            return None

    async def _fetch(self, metrix_id: str, url: str) -> MetrixPlayer:
        try:
            if self._cookie:
                return parse_metrix_player(await self._http.get_text(url, headers={"Cookie": self._cookie}, timeout=20), metrix_id)

            async with self._lock:
                if not self._logged_in:
                    await self.login()
            player = parse_metrix_player(await self._http.get_text(url, timeout=20), metrix_id)
            if not player.available:
                # Istunto on voinut vanhentua: kirjaudutaan kerran uudelleen.
                async with self._lock:
                    await self.login()
                player = parse_metrix_player(await self._http.get_text(url, timeout=20), metrix_id)
                if not player.available:
                    self._login_failed_at = time.monotonic()
                    self._logged_in = False
                    log.warning("Metrix-kirjautuminen ei onnistunut. Tarkista METRIX_EMAIL ja METRIX_PASSWORD.")
            return player
        except FetchError as exc:
            log.warning("Metrix-pelaajasivun haku epäonnistui (%s): %s", metrix_id, exc)
            return MetrixPlayer(metrix_id=metrix_id, url=url, available=False)


def _is_login_page(text: str) -> bool:
    """Metrix näyttää kirjautumislomakkeen, jos sivu vaatii kirjautumisen."""
    return 'name="password"' in text or "name='password'" in text
