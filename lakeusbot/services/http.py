"""Yhteinen HTTP-asiakas kaikille verkkohauille.

Kaikki haut kulkevat tämän luokan kautta, jotta:
- samaan palveluun tehdään korkeintaan muutama pyyntö kerrallaan (kohteliaisuus),
- epäonnistunut haku yritetään uudelleen pari kertaa,
- botti ei jäädy hakujen ajaksi (asynkroninen aiohttp).
"""
from __future__ import annotations

import asyncio
import logging
import ssl

import aiohttp

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; LakeusBotti/2.0; +https://github.com/JKeskinen/DiscordBot)"


def ssl_context() -> ssl.SSLContext:
    """TLS-varmenteiden tarkistus käyttöjärjestelmän omalla varmennevarastolla (truststore).

    Pythonin oma tarkistus ei Windowsissa hae puuttuvia välivarmenteita, joten osa palvelimista
    (esim. Ilmatieteen laitoksen opendata.fmi.fi) antoi "Cannot connect to host", vaikka selain ja
    curl toimivat. truststore käyttää samaa tarkistusta kuin selain. Ilman sitä käytetään oletusta.
    """
    try:
        import truststore
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def new_session(**kwargs) -> aiohttp.ClientSession:
    """aiohttp-istunto, joka tarkistaa varmenteet käyttöjärjestelmän varmennevarastolla."""
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl_context()), **kwargs)


class FetchError(Exception):
    """Haku epäonnistui kaikista yrityksistä huolimatta.

    `responded` = palvelin vastasi (esim. 404 tai 500). False = yhteys ei toiminut lainkaan.
    """

    def __init__(self, message: str, responded: bool = False):
        super().__init__(message)
        self.responded = responded


class HttpClient:
    def __init__(self, session: aiohttp.ClientSession, concurrency: int = 3, retries: int = 3):
        self._session = session
        self._sem = asyncio.Semaphore(concurrency)
        self._retries = retries

    async def get_text(self, url: str, *, headers: dict[str, str] | None = None, timeout: float = 30,
                       retries: int | None = None) -> str:
        """Hakee sivun tekstinä. Heittää `FetchError`-poikkeuksen, jos haku ei onnistu.

        `retries` korvaa yritysten määrän (esim. PDGA: 1, koska sinne saa hakea vain kerran päivässä).
        """
        return await self._request("GET", url, headers=headers, timeout=timeout, retries=retries)

    async def post_form(self, url: str, data: dict[str, str], *, timeout: float = 30) -> str:
        """Lähettää lomakkeen (esim. kirjautuminen) ja palauttaa vastaussivun tekstinä.

        Palvelimen asettamat evästeet tallentuvat istuntoon, joten seuraavat
        haut samaan palveluun ovat kirjautuneita.
        """
        return await self._request("POST", url, data=data, timeout=timeout)

    async def _request(
        self, method: str, url: str, *, headers: dict[str, str] | None = None, data: dict[str, str] | None = None, timeout: float = 30,
        retries: int | None = None,
    ) -> str:
        tries = retries if retries is not None and retries > 0 else self._retries
        all_headers = {"User-Agent": USER_AGENT, **(headers or {})}
        last_error: Exception | None = None
        async with self._sem:
            for attempt in range(1, tries + 1):
                try:
                    async with self._session.request(
                        method, url, headers=all_headers, data=data, timeout=aiohttp.ClientTimeout(total=timeout)
                    ) as resp:
                        if resp.status == 404:
                            raise FetchError(f"404: {url}", responded=True)
                        resp.raise_for_status()
                        return await resp.text(errors="replace")
                except FetchError:
                    raise
                except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    last_error = exc
                    if attempt < tries:
                        log.warning("Haku epäonnistui (%s/%s): %s – %s", attempt, tries, url, exc)
                        await asyncio.sleep(2 * attempt)
        raise FetchError(f"{url}: {last_error}", responded=isinstance(last_error, aiohttp.ClientResponseError))
