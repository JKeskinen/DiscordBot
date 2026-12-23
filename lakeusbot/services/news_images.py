"""Uutisten kuvat omaan julkiseen GitHub-repoon (GitHub REST API, repos/…/contents).

Discordin liitteen osoite vanhenee, ja palvelutilillä ei ole omaa Drive-tilaa. Siksi kuva viedään
kuvarepoon NEWS_IMAGE_REPO, ja uutisen riville kirjoitetaan sen pysyvä osoite. Tunnuksella NEWS_IMAGE_TOKEN
on oikeus vain tähän repoon, joten botti ei pääse sivuston koodiin. Ohje: docs/UUTISET.md.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import re

import aiohttp
from PIL import Image, ImageOps

API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"
MAX_BYTES = 25_000_000
MAX_SIDE = 1600


class NewsImageError(Exception):
    """Kuvaa ei voitu lukea tai viedä."""


def prepare(data: bytes) -> bytes:
    """JPEG, pisin sivu enintään 1600 px, oikein päin. Kuvan tiedot (esim. kuvauspaikka) jäävät pois."""
    try:
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source)
            colours = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                base = Image.new("RGB", image.size, "white")
                base.paste(image, mask=image.getchannel("A"))
                image = base
            image = image.convert("RGB")
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            image.info = {}             # kuvauspaikka, kommentit ja muut tiedot pois, vain väriprofiili jää
            image.save(out, "JPEG", quality=85, icc_profile=colours)
            return out.getvalue()
    except Exception as exc:  # noqa: BLE001 - rikkinäinen kuva voi antaa Pillow'sta minkä tahansa virheen
        raise NewsImageError("Kuvaa ei voitu avata. Käytä JPG- tai PNG-kuvaa.") from exc


class NewsImages:
    def __init__(self, session: aiohttp.ClientSession, repo: str, token: str, branch: str = "main"):
        self._session = session
        self.repo, self.branch = repo.strip().strip("/"), branch
        self._token = token.strip()

    @property
    def configured(self) -> bool:
        return bool(self.repo and self._token)

    async def upload(self, name: str, jpeg: bytes) -> str:
        """Vie kuvan ja palauttaa julkisen osoitteen. Nimessä on sisällön tunniste, joten uusi kuva saa uuden osoitteen."""
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", name)
        path = f"uutiset/{name}-{hashlib.sha256(jpeg).hexdigest()[:8]}.jpg"
        url = f"{RAW}/{self.repo}/{self.branch}/{path}"
        body = {"message": f"Uutiskuva {name}", "branch": self.branch, "content": base64.b64encode(jpeg).decode()}
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        target = f"{API}/repos/{self.repo}/contents/{path}"
        try:
            async with self._session.put(target, json=body, headers=headers,
                                         timeout=aiohttp.ClientTimeout(total=60)) as resp:
                status = resp.status
            if status == 422:           # tiedosto on jo repossa, jos sama kuva vietiin aiemmin
                async with self._session.get(target, params={"ref": self.branch}, headers=headers,
                                             timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    status = resp.status
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise NewsImageError("Kuvan vienti ei onnistunut: GitHub ei vastannut.") from exc
        if status in (401, 403, 404):
            raise NewsImageError(f"Kuvan vienti ei onnistunut ({status}). Tarkista NEWS_IMAGE_REPO ja NEWS_IMAGE_TOKEN.")
        if status >= 400:
            raise NewsImageError(f"Kuvan vienti ei onnistunut ({status}).")
        return url
