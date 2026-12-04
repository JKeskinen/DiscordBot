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

from .http import FetchError, HttpClient
from .players import METRIX_PLAYER_URL, MetrixPlayer, parse_metrix_player

log = logging.getLogger(__name__)

LOGIN_URL = "https://discgolfmetrix.com/?u=login"


class MetrixAccount:
    def __init__(self, http: HttpClient, *, email: str = "", password: str = "", cookie: str = ""):
        self._http = http
        self._email = email
        self._password = password
        self._cookie = cookie
        self._logged_in = False
        self._lock = asyncio.Lock()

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
        """Hakee pelaajasivun. Palauttaa `available=False`, jos kirjautuminen puuttuu tai epäonnistuu."""
        url = METRIX_PLAYER_URL.format(id=metrix_id)
        if not self.configured:
            return MetrixPlayer(metrix_id=metrix_id, url=url, available=False)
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
                    log.warning("Metrix-kirjautuminen ei onnistunut. Tarkista METRIX_EMAIL ja METRIX_PASSWORD.")
            return player
        except FetchError as exc:
            log.warning("Metrix-pelaajasivun haku epäonnistui (%s): %s", metrix_id, exc)
            return MetrixPlayer(metrix_id=metrix_id, url=url, available=False)
