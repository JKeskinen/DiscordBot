"""Instagram-julkaisun kulku ilman verkkoa (väärennetty aiohttp-istunto)."""
from __future__ import annotations

import pytest

from lakeusbot.services import instagram
from lakeusbot.services.instagram import InstagramClient, InstagramError


class FakeResp:
    def __init__(self, status: int, data: dict):
        self.status, self._data = status, data

    async def json(self, content_type=None):
        return self._data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return FakeResp(*self.replies.pop(0))


async def test_publish_story_video(monkeypatch):
    monkeypatch.setattr(instagram, "POLL_SECONDS", 0)
    session = FakeSession([
        (200, {"id": "c1"}),                         # säiliö
        (200, {"success": True}),                    # videon lähetys
        (200, {"status_code": "IN_PROGRESS"}),
        (200, {"status_code": "FINISHED"}),
        (200, {"id": "m1"}),                         # julkaisu
    ])
    client = InstagramClient(session, "123", "tunnus")
    assert await client.publish_story_video(b"video") == "m1"
    method, url, kw = session.calls[0]
    assert url.endswith("/123/media") and kw["data"]["media_type"] == "STORIES" and kw["data"]["upload_type"] == "resumable"
    _, url, kw = session.calls[1]
    assert "rupload.facebook.com" in url and url.endswith("/c1") and kw["headers"]["file_size"] == "5"
    assert session.calls[-1][1].endswith("/123/media_publish") and session.calls[-1][2]["data"]["creation_id"] == "c1"


async def test_no_story_tags(monkeypatch):
    """Tarinoihin ei merkitä tilejä (user_tags aiheutti Metan virheen, koodi 1)."""
    monkeypatch.setattr(instagram, "POLL_SECONDS", 0)
    session = FakeSession([(200, {"id": "c1"}), (200, {}), (200, {"status_code": "FINISHED"}), (200, {"id": "m1"})])
    await InstagramClient(session, "123", "t").publish_story_video(b"v")
    assert "user_tags" not in session.calls[0][2]["data"]


async def test_errors():
    with pytest.raises(InstagramError, match="ei ole asetettu"):
        await InstagramClient(FakeSession([]), "", "").publish_story_video(b"x")
    session = FakeSession([(400, {"error": {"message": "Invalid OAuth access token", "code": 190}})])
    with pytest.raises(InstagramError, match=r"säiliön luonti: Invalid OAuth access token \(koodi 190\)"):
        await InstagramClient(session, "1", "t").publish_story_video(b"x")


def test_still_video():
    import io

    from PIL import Image

    from lakeusbot import stories

    buf = io.BytesIO()
    Image.new("RGB", (1080, 1920), (20, 20, 20)).save(buf, "PNG")
    data = stories.still_video(buf.getvalue(), seconds=3)
    assert data[4:8] == b"ftyp" and len(data) > 1000


async def test_feed_video(monkeypatch):
    monkeypatch.setattr(instagram, "POLL_SECONDS", 0)
    session = FakeSession([(200, {"id": "c1"}), (200, {}), (200, {"status_code": "FINISHED"}), (200, {"id": "m1"})])
    assert await InstagramClient(session, "123", "t").publish_feed_video(b"v", "Tulokset") == "m1"
    data = session.calls[0][2]["data"]
    assert data["media_type"] == "REELS" and data["share_to_feed"] == "true" and data["caption"] == "Tulokset"


async def test_container_retry_on_unknown_error(monkeypatch):
    """Metan "An unknown error" (koodi 1) säiliön luonnissa: uusi yritys."""
    monkeypatch.setattr(instagram, "POLL_SECONDS", 0)
    monkeypatch.setattr(instagram, "RETRY_SECONDS", 0)
    unknown = (500, {"error": {"message": "An unknown error has occurred.", "code": 1}})
    session = FakeSession([unknown, unknown, (200, {"id": "c1"}), (200, {}), (200, {"status_code": "FINISHED"}),
                           (200, {"id": "m1"})])
    assert await InstagramClient(session, "123", "t").publish_story_video(b"v") == "m1"
    assert len(session.calls) == 6


async def test_container_no_retry_on_token_error():
    session = FakeSession([(400, {"error": {"message": "Invalid OAuth access token", "code": 190}})])
    with pytest.raises(InstagramError):
        await InstagramClient(session, "1", "t").publish_story_video(b"x")
    assert len(session.calls) == 1


async def test_check_connection():
    session = FakeSession([(200, {"username": "lakeusdiscgolf"}),
                           (200, {"data": [{"quota_usage": 2, "config": {"quota_total": 100}}]})])
    steps = await InstagramClient(session, "123", "t").check()
    assert all(ok for ok, _ in steps) and "@lakeusdiscgolf" in steps[1][1] and "2/100" in steps[2][1]
    assert session.calls[1][1].endswith("/123/content_publishing_limit")

    steps = await InstagramClient(FakeSession([(400, {"error": {"message": "Invalid OAuth access token", "code": 190}})]),
                                  "1", "t").check()
    assert steps[-1][0] is False and "190" in steps[-1][1]
    assert (await InstagramClient(FakeSession([]), "", "").check())[0][0] is False


async def test_publish_carousel_videos(monkeypatch):
    """Kauden kooste: jokainen sivu videona suoraan koneelta, sitten CAROUSEL-säiliö ja julkaisu."""
    monkeypatch.setattr(instagram, "POLL_SECONDS", 0)
    child = [(200, {"id": "c"}), (200, {}), (200, {"status_code": "FINISHED"})]
    session = FakeSession(child * 2 + [(200, {"id": "p"}), (200, {"status_code": "FINISHED"}), (200, {"id": "m1"})])
    client = InstagramClient(session, "123", "t")
    assert await client.publish_carousel_videos([b"v1", b"v2"], "Kausi") == "m1"
    first = session.calls[0][2]["data"]
    assert first["media_type"] == "VIDEO" and first["is_carousel_item"] == "true" and first["upload_type"] == "resumable"
    parent = session.calls[6][2]["data"]
    assert parent["media_type"] == "CAROUSEL" and parent["children"] == "c,c" and parent["caption"] == "Kausi"
    with pytest.raises(InstagramError, match="2–10"):
        await client.publish_carousel_videos([b"v"], "")
