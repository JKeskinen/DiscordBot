"""Google-kalenterin rajapinta (Google Calendar API v3) palvelutilillä.

Botti kirjautuu Googleen palvelutilin avaimella (JSON-tiedosto data/-kansiossa, ei koskaan
repoon). Palvelutilille jaetaan seuran kalenteri oikeudella "Tee muutoksia tapahtumiin".
Ohje: docs/KALENTERI.md.

Kirjautumiseen käytetään Googlen omaa google-auth-kirjastoa; varsinaiset kutsut tehdään
botin aiohttp-istunnolla.
"""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from urllib.parse import quote

import aiohttp

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/calendar/v3/calendars/{cal}/events"
SCOPE = "https://www.googleapis.com/auth/calendar.events"


class CalendarError(Exception):
    """Kalenterin käsittely epäonnistui (avain, oikeudet tai verkko)."""


class GoogleCalendar:
    def __init__(self, session: aiohttp.ClientSession, calendar_id: str, key_file: str):
        self._session = session
        self.calendar_id = calendar_id
        self.key_file = key_file
        self._creds = None

    @property
    def configured(self) -> bool:
        return bool(self.calendar_id and self.key_file and Path(self.key_file).is_file())


    @property
    def public_url(self) -> str:
        """Kalenterin julkinen selainosoite (toimii, kun kalenteri on asetettu julkiseksi)."""
        return f"https://calendar.google.com/calendar/embed?src={quote(self.calendar_id)}&ctz=Europe%2FHelsinki"

    async def _token(self) -> str:
        if self._creds is None:
            try:
                from google.oauth2 import service_account
            except ImportError as exc:
                raise CalendarError("google-auth puuttuu: pip install -r requirements.txt") from exc
            try:
                self._creds = service_account.Credentials.from_service_account_file(self.key_file, scopes=[SCOPE])
            except (OSError, ValueError) as exc:
                raise CalendarError(f"Palvelutilin avainta ei voitu lukea ({self.key_file}): {exc}") from exc
        if not self._creds.valid:
            from google.auth.transport.requests import Request

            try:
                await asyncio.to_thread(self._creds.refresh, Request())
            except Exception as exc:  # noqa: BLE001 - google-auth heittää omia virheitään
                raise CalendarError(f"Googleen kirjautuminen epäonnistui: {exc}") from exc
        return self._creds.token

    async def _call(self, method: str, url: str, *, params: dict | None = None, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {await self._token()}"}
        async with self._session.request(method, url, params=params, json=body, headers=headers,
                                         timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status == 204:
                return {}
            data = await resp.json(content_type=None)
            if resp.status >= 400:
                message = (data or {}).get("error", {}).get("message", "") if isinstance(data, dict) else ""
                err = CalendarError(f"{resp.status}: {message or 'virhe'}")
                err.status = resp.status
                raise err
            return data or {}

    @property
    def _base(self) -> str:
        return API.format(cal=quote(self.calendar_id, safe=""))

    async def bot_events(self) -> dict[str, dict]:
        """Botin tekemät tapahtumat (myös poistetut) {tunnus: tapahtuma}."""
        out: dict[str, dict] = {}
        params = {"privateExtendedProperty": "lakeusbot=1", "showDeleted": "true", "maxResults": "2500",
                  "timeMin": time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - 60 * 86400))}
        while True:
            data = await self._call("GET", self._base, params=params)
            for event in data.get("items", []):
                out[event["id"]] = event
            if not data.get("nextPageToken"):
                return out
            params["pageToken"] = data["nextPageToken"]

    async def upsert(self, event_id: str, body: dict, exists: bool) -> None:
        """Päivittää tapahtuman, tai lisää sen, jos sitä ei vielä ole."""
        if exists:
            await self._call("PUT", f"{self._base}/{event_id}", body=body)
            return
        try:
            await self._call("POST", self._base, body={"id": event_id, **body})
        except CalendarError as exc:
            if getattr(exc, "status", 0) != 409:     # 409 = tunnus on jo käytössä (esim. poistettu tapahtuma)
                raise
            await self._call("PUT", f"{self._base}/{event_id}", body=body)

    async def delete(self, event_id: str) -> None:
        try:
            await self._call("DELETE", f"{self._base}/{event_id}")
        except CalendarError as exc:
            if getattr(exc, "status", 0) not in (404, 410):
                raise
