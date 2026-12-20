"""Tarinat ja julkaisut seuran Facebook-sivulle Metan virallisella rajapinnalla (Graph API).

Sama sivun pääsytunnus kuin Instagramissa kelpaa, kunhan siinä on lisäksi oikeus
`pages_manage_posts` (ohje: docs/INSTAGRAM.md, kohta Facebook-sivu). Tarvittavat oikeudet:
pages_manage_posts, pages_read_engagement ja pages_show_list. Salasanaa ei koskaan tarvita.

Videotarina (MP4, 9:16, 3–60 s):
    1. POST /<SIVU>/video_stories  upload_phase=start           -> video_id ja upload_url
    2. POST upload_url (rupload.facebook.com)                     videon tavut suoraan koneelta
    3. odotetaan, että lähetys on valmis (GET /<video_id>?fields=status)
    4. POST /<SIVU>/video_stories  upload_phase=finish, video_id -> post_id

Kuvatarina (PNG/JPEG):
    1. POST /<SIVU>/photos  source=<kuva>, published=false  -> kuvan id
    2. POST /<SIVU>/photo_stories  photo_id=<id>             -> post_id

Tavallinen julkaisu sivun syötteeseen (esim. viikkariraportti):
    POST /<SIVU>/photos  source=<kuva>, message=<teksti>     -> post_id

Ryhmiin julkaiseminen ei ole mahdollista: Meta poisti ryhmien rajapinnan kokonaan huhtikuussa
2024. Sivun julkaisun voi jakaa ryhmään käsin (Jaa -> Ryhmä, sivuna).
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

import aiohttp

from ..names import strip_mentions
from .instagram import API_VERSION, GRAPH, InstagramError

log = logging.getLogger(__name__)

POLL_SECONDS = 3
POLL_TIMEOUT = 120
FINISH_TRIES = 4
FINISH_RETRY_SECONDS = 10


class FacebookError(InstagramError):
    """Facebook-julkaisu epäonnistui. Viestissä on Metan virheilmoitus."""


@dataclass
class FacebookClient:
    session: aiohttp.ClientSession
    page_id: str              # seuran Facebook-sivun id (FACEBOOK_PAGE_ID)
    token: str                # sivun pääsytunnus (FACEBOOK_ACCESS_TOKEN tai INSTAGRAM_ACCESS_TOKEN)

    @property
    def configured(self) -> bool:
        return bool(self.page_id and self.token)

    async def _json(self, method: str, url: str, step: str = "", **kwargs) -> dict:
        """Kutsuu rajapintaa. Virheessä kerrotaan vaihe ja Metan virhekoodi vianetsintää varten."""
        async with self.session.request(method, url, timeout=aiohttp.ClientTimeout(total=120), **kwargs) as resp:
            try:
                data = await resp.json(content_type=None)
            except ValueError:
                data = {}
            if resp.status >= 400 or (isinstance(data, dict) and "error" in data):
                err = data.get("error", {}) if isinstance(data, dict) else {}
                msg = err.get("error_user_msg") or err.get("message") or f"HTTP {resp.status}"
                code = "/".join(str(err[k]) for k in ("code", "error_subcode") if err.get(k))
                prefix = f"{step}: " if step else ""
                raise FacebookError(f"{prefix}{msg}" + (f" (koodi {code})" if code else ""), err.get("code"))
            return data if isinstance(data, dict) else {}

    def _need_config(self) -> None:
        if not self.configured:
            raise FacebookError("Facebook-sivua ei ole asetettu (FACEBOOK_PAGE_ID ja sivun pääsytunnus)")

    # -------------------------------------------------------------- #
    async def page_name(self) -> str:
        data = await self._json("GET", f"{GRAPH}/{self.page_id}", "sivu",
                                params={"fields": "name", "access_token": self.token})
        return data.get("name", "")

    async def check(self) -> list[tuple[bool, str]]:
        """Yhteystesti julkaisematta mitään: [(onnistuiko, selitys)]."""
        if not self.configured:
            return [(False, "FACEBOOK_PAGE_ID puuttuu .env-tiedostosta, joten Facebook-sivulle ei julkaista")]
        out = [(True, "Facebook-sivu asetettu")]
        try:
            name = await self.page_name()
            out.append((True, f"Yhteys sivuun toimii: {name}" if name else "Yhteys sivuun toimii"))
        except (FacebookError, aiohttp.ClientError) as exc:
            out.append((False, f"Sivu ei vastaa tai tunnus on väärä: {exc}"))
        return out

    # -------------------------------------------------------------- #
    async def publish_story(self, data: bytes, filename: str) -> str:
        """Julkaisee tarinan: MP4 videotarinana, muut kuvatarinana. Palauttaa julkaisun id:n."""
        if filename.lower().endswith(".mp4"):
            return await self.publish_video_story(data)
        return await self.publish_photo_story(data, filename)

    async def publish_video_story(self, video: bytes) -> str:
        self._need_config()
        url = f"{GRAPH}/{self.page_id}/video_stories"
        start = await self._json("POST", url, "videotarinan aloitus",
                                 data={"upload_phase": "start", "access_token": self.token})
        video_id, upload_url = start.get("video_id"), start.get("upload_url")
        if not video_id or not upload_url:
            raise FacebookError("videotarinan aloitus: vastauksesta puuttuu video_id tai upload_url")
        await self._json("POST", upload_url, "videon lähetys", data=video, headers={
            "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(video)),
        })
        await self._wait_uploaded(video_id)
        for attempt in range(1, FINISH_TRIES + 1):
            try:
                done = await self._json("POST", url, "videotarinan julkaisu", data={
                    "upload_phase": "finish", "video_id": video_id, "access_token": self.token})
                post_id = str(done.get("post_id") or video_id)
                log.info("Julkaistu Facebook-sivun tarinaksi (video): %s", post_id)
                return post_id
            except FacebookError:
                if attempt == FINISH_TRIES:
                    raise
                await asyncio.sleep(FINISH_RETRY_SECONDS)     # video voi olla vielä käsittelyssä
        return ""

    async def _wait_uploaded(self, video_id: str) -> None:
        """Odottaa, että Facebook on vastaanottanut videon (uploading_phase = complete)."""
        waited = 0
        while waited < POLL_TIMEOUT:
            data = await self._json("GET", f"{GRAPH}/{video_id}", "videon tila",
                                    params={"fields": "status", "access_token": self.token})
            status = data.get("status") or {}
            if status.get("video_status") == "error":
                raise FacebookError(f"videon käsittely epäonnistui: {status}")
            if (status.get("uploading_phase") or {}).get("status") == "complete":
                return
            await asyncio.sleep(POLL_SECONDS)
            waited += POLL_SECONDS

    async def _upload_photo(self, image: bytes, filename: str, fields: dict[str, str], step: str) -> dict:
        form = aiohttp.FormData()
        for key, value in {**fields, "access_token": self.token}.items():
            form.add_field(key, value)
        ctype = "image/jpeg" if filename.lower().endswith((".jpg", ".jpeg")) else "image/png"
        form.add_field("source", image, filename=filename, content_type=ctype)
        return await self._json("POST", f"{GRAPH}/{self.page_id}/photos", step, data=form)

    async def publish_photo_story(self, image: bytes, filename: str = "tarina.png") -> str:
        self._need_config()
        photo = await self._upload_photo(image, filename, {"published": "false"}, "kuvan lähetys")
        done = await self._json("POST", f"{GRAPH}/{self.page_id}/photo_stories", "kuvatarinan julkaisu",
                                data={"photo_id": photo.get("id", ""), "access_token": self.token})
        post_id = str(done.get("post_id") or photo.get("id", ""))
        log.info("Julkaistu Facebook-sivun tarinaksi (kuva): %s", post_id)
        return post_id

    async def publish_photo_post(self, image: bytes, message: str, filename: str = "julkaisu.png") -> str:
        """Tavallinen julkaisu sivun syötteeseen: kuva ja teksti. Palauttaa julkaisun id:n."""
        self._need_config()
        done = await self._upload_photo(image, filename, {"message": strip_mentions(message)}, "julkaisu")
        post_id = str(done.get("post_id") or done.get("id", ""))
        log.info("Julkaistu Facebook-sivulle: %s", post_id)
        return post_id


    async def publish_photos_post(self, images: list[bytes], message: str) -> str:
        """Usean kuvan julkaisu sivun syötteeseen (esim. kauden kooste kuvina). Palauttaa julkaisun id:n."""
        self._need_config()
        ids = []
        for i, image in enumerate(images, 1):
            photo = await self._upload_photo(image, f"kuva-{i}.png", {"published": "false"}, f"kuvan {i} lähetys")
            ids.append(photo.get("id", ""))
        data = {"message": strip_mentions(message), "access_token": self.token}
        data.update({f"attached_media[{i}]": json.dumps({"media_fbid": pid}) for i, pid in enumerate(ids)})
        done = await self._json("POST", f"{GRAPH}/{self.page_id}/feed", "kuvajulkaisu", data=data)
        post_id = str(done.get("id", ""))
        log.info("Julkaistu Facebook-sivulle (%d kuvaa): %s", len(ids), post_id)
        return post_id

def post_url(post_id: str) -> str:
    """Julkaisun osoite Facebookissa (sivun_id_julkaisun_id)."""
    return f"https://www.facebook.com/{post_id}" if post_id else ""


__all__ = ["API_VERSION", "FacebookClient", "FacebookError", "post_url"]
