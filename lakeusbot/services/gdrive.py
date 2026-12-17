"""Google Drive -kansion kopio botin omaan kansioon (Google Drive API v3, palvelutili).

Väyläisäntien logot pidetään seuran Drivessa. Botti kopioi kansion tiedostot paikalliseen
kansioon (SPONSOR_LOGOS, oletus data/vaylaisannat), josta tarinat tehdään. Näin botti toimii
samoin Windowsilla ja Linux-palvelimella, eikä se tarvitse Drive-sovellusta.

Kirjautuminen samalla palvelutilillä kuin kisakalenteri (GOOGLE_SERVICE_ACCOUNT_FILE,
docs/KALENTERI.md). Drive-kansio jaetaan palvelutilin sähköpostiosoitteelle lukuoikeudella
("Katsoja"), ja kansion tunnus (osoitteen loppu .../folders/<tunnus>) asetetaan
SPONSOR_DRIVE_FOLDER-asetukseen. Ohje: docs/YHTEISTYO.md.

Kopiointi:
    - uusi tai Drivessa muuttunut tiedosto ladataan
    - Drivesta poistettu tiedosto poistetaan myös paikallisesta kansiosta, jos botti oli sen
      sinne ladannut (kirjanpito .drive.json). Käsin kansioon lisättyihin tiedostoihin ei kosketa.
    - alikansiot käydään läpi (enintään 3 tasoa), joten tunnukseksi käy myös yläkansio
    - Googlen omat tiedostot (Docs, Sheets) ohitetaan, ja `accept` rajaa ladattavat nimet
      (väyläisännillä vain vayla_N_nimi-kuvat, ei esim. sopimuksia)
Jos Drive ei vastaa, käytetään paikallisen kansion edellistä kopiota.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import aiohttp

log = logging.getLogger(__name__)

FILES_API = "https://www.googleapis.com/drive/v3/files"
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
MANIFEST = ".drive.json"
MAX_BYTES = 20_000_000          # logo on pieni; isommat tiedostot ohitetaan
FOLDER = "application/vnd.google-apps.folder"
MAX_DEPTH = 3


class DriveError(Exception):
    """Drive-kansion luku epäonnistui (avain, oikeudet tai verkko)."""


@dataclass
class SyncResult:
    downloaded: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.downloaded or self.removed)


def _safe_name(name: str) -> str:
    """Tiedostonimi ilman kansio-osia (Driven nimessä voi olla mitä tahansa)."""
    return name.replace("/", "_").replace("\\", "_").strip(" .") or "tiedosto"


class DriveFolder:
    def __init__(self, session: aiohttp.ClientSession, folder_id: str, key_file: str):
        self._session = session
        self.folder_id = folder_id.strip()
        self.key_file = key_file
        self._creds = None

    @property
    def configured(self) -> bool:
        return bool(self.folder_id and self.key_file and Path(self.key_file).is_file())

    async def _token(self) -> str:
        if self._creds is None:
            try:
                from google.oauth2 import service_account
            except ImportError as exc:
                raise DriveError("google-auth puuttuu: pip install -r requirements.txt") from exc
            try:
                self._creds = service_account.Credentials.from_service_account_file(self.key_file, scopes=[SCOPE])
            except (OSError, ValueError) as exc:
                raise DriveError(f"Palvelutilin avainta ei voitu lukea ({self.key_file}): {exc}") from exc
        if not self._creds.valid:
            from google.auth.transport.requests import Request

            try:
                await asyncio.to_thread(self._creds.refresh, Request())
            except Exception as exc:  # noqa: BLE001 - google-auth heittää omia virheitään
                raise DriveError(f"Googleen kirjautuminen epäonnistui: {exc}") from exc
        return self._creds.token

    async def _get(self, url: str, params: dict | None = None, raw: bool = False):
        headers = {"Authorization": f"Bearer {await self._token()}"}
        async with self._session.get(url, params=params, headers=headers,
                                     timeout=aiohttp.ClientTimeout(total=60)) as resp:
            if resp.status >= 400:
                text = (await resp.text())[:300]
                hint = " (onko kansio jaettu palvelutilille?)" if resp.status in (403, 404) else ""
                raise DriveError(f"Drive vastasi {resp.status}{hint}: {text}")
            return await resp.read() if raw else await resp.json(content_type=None)

    async def list_files(self, folder_id: str | None = None) -> list[dict]:
        """Kansion tiedostot: [{id, name, mimeType, modifiedTime, size}]."""
        out: list[dict] = []
        params = {"q": f"'{folder_id or self.folder_id}' in parents and trashed = false",
                  "fields": "nextPageToken, files(id, name, mimeType, modifiedTime, size)",
                  "pageSize": "1000", "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
        while True:
            data = await self._get(FILES_API, params)
            out += data.get("files", [])
            token = data.get("nextPageToken")
            if not token:
                return out
            params["pageToken"] = token

    async def walk(self) -> list[dict]:
        """Kansion ja sen alikansioiden tiedostot (alikansiot eivät ole listalla)."""
        out: list[dict] = []
        todo, seen = [(self.folder_id, 0)], set()
        while todo:
            fid, depth = todo.pop(0)
            if fid in seen:
                continue
            seen.add(fid)
            for f in await self.list_files(fid):
                if f.get("mimeType") == FOLDER:
                    if depth < MAX_DEPTH and f.get("id"):
                        todo.append((f["id"], depth + 1))
                else:
                    out.append(f)
        return out

    async def download(self, file_id: str) -> bytes:
        return await self._get(f"{FILES_API}/{file_id}", {"alt": "media", "supportsAllDrives": "true"}, raw=True)

    async def sync_to(self, target: str | Path, accept: Callable[[str], bool] | None = None) -> SyncResult:
        """Kopioi kansion (ja alikansioiden) tiedostot paikalliseen kansioon (vain muuttuneet).
        `accept(nimi)` rajaa ladattavat tiedostot; muut ohitetaan hiljaa. Heittää DriveError."""
        target = Path(target)
        target.mkdir(parents=True, exist_ok=True)
        manifest_path = target / MANIFEST
        try:
            manifest: dict[str, dict] = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
        result = SyncResult()
        seen: dict[str, dict] = {}
        for f in await self.walk():
            name = _safe_name(f.get("name", ""))
            mime = f.get("mimeType", "")
            if accept is not None and not accept(name):
                continue
            if mime.startswith("application/vnd.google-apps"):
                result.skipped.append(name)
                continue
            if int(f.get("size") or 0) > MAX_BYTES:
                result.skipped.append(f"{name} (liian iso)")
                continue
            if name in seen:                                # sama nimi kahdesti: ensimmäinen voittaa
                result.skipped.append(f"{name} (nimi kahdesti)")
                continue
            seen[name] = {"id": f["id"], "modified": f.get("modifiedTime", "")}
            old = manifest.get(name)
            if old == seen[name] and (target / name).is_file():
                continue
            data = await self.download(f["id"])
            tmp = target / f".{name}.lataus"
            tmp.write_bytes(data)
            tmp.replace(target / name)
            result.downloaded.append(name)
        for name in manifest:
            if name not in seen and (target / name).is_file():
                (target / name).unlink()
                result.removed.append(name)
        manifest_path.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")
        if result.changed:
            log.info("Drive-kansio %s: ladattu %d, poistettu %d", target, len(result.downloaded), len(result.removed))
        return result
