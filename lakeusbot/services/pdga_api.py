"""PDGA:n virallinen API pelaajatietoja (rating) varten.

pdga.com-sivut ovat Cloudflare-suojauksen takana, joten botti ei voi lukea
niitä suoraan. PDGA tarjoaa kuitenkin rajapinnan (https://www.pdga.com/dev/api),
johon tunnukset haetaan PDGA:lta. Kun `.env`-tiedostossa on
`PDGA_API_USER` ja `PDGA_API_PASSWORD`, /pelaaja profiili hakee tiedot API:sta.

Kulku:
    POST /services/json/user/login  {username, password}  -> session_name, sessid
    GET  /services/json/players?pdga_number=N   (eväste session_name=sessid)

Istunto pidetään muistissa ja uusitaan, kun API vastaa 401/403. Tunnuksia ei
koskaan kirjoiteta lokiin. Sama pelaaja haetaan enintään kerran 6 tunnissa
ja epäonnistuneen kirjautumisen jälkeen odotetaan tunti.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import aiohttp

from .http import USER_AGENT, FetchError, new_session

log = logging.getLogger(__name__)

API_BASE = "https://api.pdga.com/services/json"
CACHE_SECONDS = 6 * 3600
LOGIN_RETRY_SECONDS = 3600


class PdgaAuthError(FetchError):
    """Kirjautuminen PDGA:n API:in epäonnistui (väärät tai hyväksymättömät tunnukset)."""


class PdgaApi:
    def __init__(self, username: str = "", password: str = "", timeout: float = 20,
                 session: aiohttp.ClientSession | None = None):
        self._username = username
        self._password = password
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session = session       # testeissä voi antaa valeistunnon
        self._cookie: str | None = None          # "session_name=sessid"
        self._lock = asyncio.Lock()
        self._login_failed_at: float | None = None
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    @property
    def configured(self) -> bool:
        return bool(self._username and self._password)

    async def close(self) -> None:
        if self._session and not getattr(self._session, "closed", True):
            await self._session.close()
        self._session = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or getattr(self._session, "closed", False):
            self._session = new_session(
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=self._timeout
            )
        return self._session

    async def _login(self) -> None:
        if self._login_failed_at and time.monotonic() - self._login_failed_at < LOGIN_RETRY_SECONDS:
            raise PdgaAuthError("PDGA API -kirjautuminen epäonnistui hetki sitten")
        try:
            async with self._get_session().post(
                f"{API_BASE}/user/login", json={"username": self._username, "password": self._password}
            ) as resp:
                if resp.status in (401, 403, 406):
                    self._login_failed_at = time.monotonic()
                    log.warning("PDGA API -kirjautuminen hylättiin (%s). Tarkista PDGA_API_USER ja PDGA_API_PASSWORD.", resp.status)
                    raise PdgaAuthError(f"login {resp.status}")
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise FetchError(f"PDGA API -kirjautuminen: {type(exc).__name__}") from exc
        name, sessid = data.get("session_name"), data.get("sessid")
        if not name or not sessid:
            self._login_failed_at = time.monotonic()
            raise PdgaAuthError("PDGA API ei palauttanut istuntoa")
        self._cookie = f"{name}={sessid}"
        self._login_failed_at = None
        log.info("Kirjauduttu PDGA:n API:in")

    async def _get_json(self, path: str, params: dict[str, str]) -> tuple[int, Any]:
        try:
            async with self._get_session().get(
                f"{API_BASE}/{path}", params=params, headers={"Cookie": self._cookie or ""}
            ) as resp:
                if resp.status in (401, 403, 404):     # 404 = pelaajaa ei löydy (status 1)
                    return resp.status, None
                if resp.status == 429:
                    log.warning("PDGA API: liikaa hakuja (429), Retry-After=%s", resp.headers.get("Retry-After"))
                    raise FetchError("PDGA API: liikaa hakuja")
                resp.raise_for_status()
                return resp.status, await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise FetchError(f"PDGA API {path}: {type(exc).__name__}") from exc

    async def player(self, pdga_number: str) -> dict[str, Any] | None:
        """Palauttaa pelaajan tiedot API:sta (dict) tai None, jos pelaajaa ei löydy.

        Heittää `FetchError`, jos API ei ole käytettävissä.
        """
        if not self.configured:
            raise FetchError("PDGA API -tunnuksia ei ole asetettu")
        cached = self._cache.get(pdga_number)
        if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
            return cached[1]
        async with self._lock:
            if not self._cookie:
                await self._login()
        status, data = await self._get_json("players", {"pdga_number": pdga_number})
        if status == 404:
            return None
        if status in (401, 403):        # istunto vanhentunut
            async with self._lock:
                self._cookie = None
                await self._login()
            status, data = await self._get_json("players", {"pdga_number": pdga_number})
            if status == 404:
                return None
            if status in (401, 403):
                raise FetchError(f"PDGA API hylkäsi haun ({status})")
        players = (data or {}).get("players") or []
        player = next((p for p in players if str(p.get("pdga_number")) == str(pdga_number)), None)
        if player:
            self._cache[pdga_number] = (time.monotonic(), player)
        return player
