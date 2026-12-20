"""Tarinoiden julkaisu Instagramiin Metan virallisella rajapinnalla.

Käytössä on "Instagram API with Facebook Login for Business", koska vain se sallii
videon lähettämisen suoraan botin koneelta (ei tarvita julkista verkko-osoitetta).
Vaatii:
    - seuran Instagram-tilin ammattilaistiliksi (yritys tai sisällöntuottaja)
      ja liitettynä seuran Facebook-sivuun,
    - Metan kehittäjäsovelluksen ja sivun pääsytunnuksen (Page access token),
      jossa on oikeudet instagram_basic, instagram_content_publish ja pages_read_engagement.
Ohje tunnusten hankkimiseen: docs/INSTAGRAM.md. Salasanaa ei koskaan tarvita.

Julkaisu kulkee kolmessa vaiheessa:
    1. POST /<IG_ID>/media  media_type=STORIES, upload_type=resumable  -> säiliön id
    2. POST rupload.facebook.com/ig-api-upload/<versio>/<säiliö>        videon tavut
    3. odotetaan, että säiliön status_code on FINISHED, ja
       POST /<IG_ID>/media_publish creation_id=<säiliö>                -> julkaistun tarinan id

Tavallinen julkaisu (esim. viikkarin tulokset) tehdään Reel-videona (media_type=REELS,
share_to_feed=true), koska kuvan julkaisu syötteeseen vaatisi julkisen verkko-osoitteen.

Kuvatarinat (esim. tulevat kisat) muutetaan ensin lyhyeksi videoksi, koska suora
lähetys koneelta onnistuu rajapinnassa vain videoille.

Rajoja: 100 rajapinnan kautta julkaistua julkaisua vuorokaudessa, tarinavideo 3–60 s,
enintään 100 Mt, H.264, 23–60 fps. Botin tarinat ovat näiden sisällä.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

import aiohttp

from ..names import strip_mentions

log = logging.getLogger(__name__)

API_VERSION = "v25.0"
GRAPH = f"https://graph.facebook.com/{API_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{API_VERSION}"
POLL_SECONDS = 5
RETRY_SECONDS = 20            # Metan tilapäisen virheen (koodi 1 tai 2) jälkeen yritetään uudelleen
RETRY_CODES = (1, 2)          # "An unknown error has occurred" ja "Service temporarily unavailable"
CONTAINER_TRIES = 3
POLL_TIMEOUT = 300            # Instagram käsittelee videon yleensä alle minuutissa


class InstagramError(Exception):
    """Julkaisu epäonnistui. Viestissä on Metan virheilmoitus."""

    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


@dataclass
class InstagramClient:
    session: aiohttp.ClientSession
    user_id: str              # Instagram-ammattilaistilin id (INSTAGRAM_USER_ID)
    token: str                # sivun pääsytunnus (INSTAGRAM_ACCESS_TOKEN)

    @property
    def configured(self) -> bool:
        return bool(self.user_id and self.token)

    # -------------------------------------------------------------- #
    async def _json(self, method: str, url: str, step: str = "", **kwargs) -> dict:
        """Kutsuu rajapintaa. Virheessä kerrotaan vaihe ja Metan virhekoodi vianetsintää varten."""
        async with self.session.request(method, url, timeout=aiohttp.ClientTimeout(total=120), **kwargs) as resp:
            try:
                data = await resp.json(content_type=None)
            except ValueError:
                data = {}
            if resp.status >= 400 or "error" in data:
                err = data.get("error", {}) if isinstance(data, dict) else {}
                msg = err.get("error_user_msg") or err.get("message") or f"HTTP {resp.status}"
                code = "/".join(str(err[k]) for k in ("code", "error_subcode") if err.get(k))
                prefix = f"{step}: " if step else ""
                raise InstagramError(f"{prefix}{msg}" + (f" (koodi {code})" if code else ""), err.get("code"))
            return data

    async def account_name(self) -> str:
        """Tilin käyttäjänimi: kevyt tarkistus, että tunnus ja tilin id toimivat."""
        data = await self._json("GET", f"{GRAPH}/{self.user_id}", params={"fields": "username", "access_token": self.token})
        return data.get("username", "")

    async def check(self) -> list[tuple[bool, str]]:
        """Yhteystesti julkaisematta mitään: [(onnistuiko, selitys)] vaihe kerrallaan.

        1. tunnukset asetettu, 2. tili vastaa (käyttäjänimi), 3. julkaisuoikeus ja päivän kiintiö
        (content_publishing_limit vaatii instagram_content_publish-oikeuden).
        """
        if not self.configured:
            return [(False, "INSTAGRAM_USER_ID tai INSTAGRAM_ACCESS_TOKEN puuttuu .env-tiedostosta")]
        out = [(True, "Tunnukset asetettu")]
        try:
            name = await self.account_name()
            out.append((True, f"Yhteys toimii: tili @{name}" if name else "Yhteys toimii"))
        except (InstagramError, aiohttp.ClientError) as exc:
            out.append((False, f"Tili ei vastaa: {exc}"))
            return out
        try:
            data = await self._json("GET", f"{GRAPH}/{self.user_id}/content_publishing_limit", "julkaisuoikeus",
                                    params={"fields": "quota_usage,config", "access_token": self.token})
            row = (data.get("data") or [{}])[0]
            used, total = row.get("quota_usage"), (row.get("config") or {}).get("quota_total")
            out.append((True, f"Julkaisuoikeus kunnossa: {used}/{total} julkaisua käytetty 24 tunnin aikana"
                        if used is not None and total else "Julkaisuoikeus kunnossa"))
        except (InstagramError, aiohttp.ClientError) as exc:
            out.append((False, f"Julkaisuoikeus puuttuu tai tunnus on vanhentunut: {exc}"))
        return out

    async def stories_since(self, since: datetime) -> int:
        """Montako tarinaa tilillä on julkaistu annetun hetken jälkeen (GET /<IG_ID>/stories).

        Rajapinta palauttaa tilin aktiiviset tarinat (viimeiset 24 h) aikaleimoineen. Tällä
        tarkistetaan ennen uutta yritystä, menikö edellinen julkaisu sittenkin läpi.
        """
        data = await self._json("GET", f"{GRAPH}/{self.user_id}/stories", "tarinoiden tarkistus",
                                params={"fields": "id,timestamp", "access_token": self.token})
        count = 0
        for item in data.get("data") or []:
            try:
                stamp = datetime.strptime(item.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z")
            except ValueError:
                count += 1          # aikaleimaton tarina: varmuuden vuoksi lasketaan mukaan
                continue
            if stamp >= since:
                count += 1
        return count

    async def publish_story_video(self, video: bytes) -> str:
        """Julkaisee MP4-videon tarinana ja palauttaa julkaisun id:n."""
        fields = {"media_type": "STORIES"}
        return await self._publish_video(video, fields)

    async def publish_feed_video(self, video: bytes, caption: str) -> str:
        """Julkaisee MP4-videon tavallisena julkaisuna (Reel, näkyy myös tilin syötteessä).

        Kuvan julkaisu syötteeseen vaatisi julkisen verkko-osoitteen, joten kuva julkaistaan
        lyhyenä videona samoin kuin tarinat.
        """
        return await self._publish_video(video, {"media_type": "REELS", "share_to_feed": "true", "caption": strip_mentions(caption)[:2200]})

    async def publish_carousel_videos(self, videos: list[bytes], caption: str) -> str:
        """Karusellijulkaisu syötteeseen (2–10 videota, esim. kauden kooste). Palauttaa julkaisun id:n.

        Kuvat vaatisivat julkisen verkko-osoitteen, joten jokainen sivu lähetetään videona
        suoraan koneelta (resumable upload), samoin kuin tarinat.
        """
        if not 2 <= len(videos) <= 10:
            raise InstagramError(f"Karusellissa pitää olla 2–10 sivua (nyt {len(videos)})")
        children = [await self._upload_video({"media_type": "VIDEO", "is_carousel_item": "true"}, v) for v in videos]
        parent = await self._json("POST", f"{GRAPH}/{self.user_id}/media", "karusellin luonti", data={
            "media_type": "CAROUSEL", "children": ",".join(children), "caption": strip_mentions(caption)[:2200],
            "access_token": self.token,
        })
        await self._wait_finished(parent["id"])
        return await self._publish(parent["id"], "CAROUSEL")

    async def _upload_video(self, fields: dict[str, str], video: bytes) -> str:
        """Säiliö ja videon tavut suoraan koneelta; palauttaa käsitellyn säiliön id:n."""
        if not self.configured:
            raise InstagramError("Instagram-tunnuksia ei ole asetettu (INSTAGRAM_USER_ID, INSTAGRAM_ACCESS_TOKEN)")
        cid = await self._create_container(fields)
        await self._json("POST", f"{RUPLOAD}/{cid}", "videon lähetys", data=video, headers={
            "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(video)),
        })
        await self._wait_finished(cid)
        return cid

    async def _publish_video(self, video: bytes, fields: dict[str, str]) -> str:
        cid = await self._upload_video(fields, video)
        return await self._publish(cid, fields.get("media_type", ""))

    async def _publish(self, cid: str, media_type: str) -> str:
        """Julkaisee käsitellyn säiliön."""
        published = await self._json("POST", f"{GRAPH}/{self.user_id}/media_publish", "julkaisu", data={
            "creation_id": cid, "access_token": self.token,
        })
        log.info("Julkaistu Instagramiin (%s): %s", media_type, published.get("id"))
        return published.get("id", "")

    async def _create_container(self, fields: dict[str, str]) -> str:
        """Säiliön luonti. Metan tilapäinen virhe (koodi 1/2) yritetään uudelleen."""
        for attempt in range(1, CONTAINER_TRIES + 1):
            data = {**fields, "upload_type": "resumable", "access_token": self.token}
            try:
                container = await self._json("POST", f"{GRAPH}/{self.user_id}/media", "säiliön luonti", data=data)
                return container["id"]
            except InstagramError as exc:
                if exc.code not in RETRY_CODES or attempt == CONTAINER_TRIES:
                    raise
                log.warning("Instagram: %s, yritetään uudelleen %d s päästä", exc, RETRY_SECONDS)
                await asyncio.sleep(RETRY_SECONDS)
        raise InstagramError("säiliön luonti epäonnistui")

    async def _wait_finished(self, container_id: str) -> None:
        waited = 0
        while waited < POLL_TIMEOUT:
            data = await self._json("GET", f"{GRAPH}/{container_id}", "käsittelyn tila", params={
                "fields": "status_code,status", "access_token": self.token,
            })
            status = data.get("status_code")
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Instagram ei hyväksynyt videota: {data.get('status') or status}")
            await asyncio.sleep(POLL_SECONDS)
            waited += POLL_SECONDS
        raise InstagramError("Instagram ei käsitellyt videota viidessä minuutissa")
