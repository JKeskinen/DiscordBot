"""Facebook-sivun tarinat ja julkaisut ilman verkkoa (väärennetty aiohttp-istunto)."""
from __future__ import annotations

import pytest

from lakeusbot.services import facebook
from lakeusbot.services.facebook import FacebookClient, FacebookError
from tests.test_instagram import FakeSession


async def test_video_story(monkeypatch):
    monkeypatch.setattr(facebook, "POLL_SECONDS", 0)
    session = FakeSession([
        (200, {"video_id": "v1", "upload_url": "https://rupload.facebook.com/video-upload/v25.0/v1"}),
        (200, {"success": True}),                                            # videon tavut
        (200, {"status": {"uploading_phase": {"status": "in_progress"}}}),
        (200, {"status": {"uploading_phase": {"status": "complete"}}}),
        (200, {"success": True, "post_id": "p1"}),                           # julkaisu
    ])
    client = FacebookClient(session, "555", "tunnus")
    assert await client.publish_story(b"video", "keli.mp4") == "p1"
    _, url, kw = session.calls[0]
    assert url.endswith("/555/video_stories") and kw["data"]["upload_phase"] == "start"
    _, url, kw = session.calls[1]
    assert "rupload.facebook.com" in url and kw["headers"]["file_size"] == "5" and kw["data"] == b"video"
    _, url, kw = session.calls[-1]
    assert url.endswith("/555/video_stories") and kw["data"] == {"upload_phase": "finish", "video_id": "v1",
                                                                 "access_token": "tunnus"}


async def test_photo_story_and_post():
    session = FakeSession([(200, {"id": "ph1"}), (200, {"success": True, "post_id": "p2"}),
                           (200, {"id": "ph2", "post_id": "555_9"})])
    client = FacebookClient(session, "555", "t")
    assert await client.publish_story(b"\x89PNG", "kisat.png") == "p2"
    assert session.calls[0][1].endswith("/555/photos") and session.calls[1][1].endswith("/555/photo_stories")
    assert session.calls[1][2]["data"]["photo_id"] == "ph1"
    assert await client.publish_photo_post(b"\x89PNG", "Raportti") == "555_9"


async def test_errors():
    with pytest.raises(FacebookError, match="ei ole asetettu"):
        await FacebookClient(FakeSession([]), "", "t").publish_video_story(b"x")
    session = FakeSession([(403, {"error": {"message": "(#200) Requires pages_manage_posts", "code": 200}})])
    with pytest.raises(FacebookError, match=r"videotarinan aloitus: .*pages_manage_posts \(koodi 200\)"):
        await FacebookClient(session, "1", "t").publish_video_story(b"x")
    checks = await FacebookClient(FakeSession([]), "", "t").check()
    assert checks[0][0] is False and "FACEBOOK_PAGE_ID" in checks[0][1]


async def test_social_publishes_to_both_even_if_instagram_fails(monkeypatch):
    """Instagramin virhe ei estä Facebook-julkaisua, ja viikkariraportti menee sivulle kuvan kanssa."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social
    from lakeusbot.services.instagram import InstagramError
    from lakeusbot.stories import Story

    calls = []

    class IG:
        configured = True

        async def publish_story_video(self, video):
            raise InstagramError("rikki")

    class FB:
        configured = True

        async def publish_story(self, data, filename):
            calls.append(("tarina", filename))

        async def publish_photo_post(self, image, message):
            calls.append(("julkaisu", image, message))

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=SimpleNamespace(instagram_auto=True, facebook_auto=True))
    monkeypatch.setattr(social.Social, "instagram", property(lambda self: IG()))
    monkeypatch.setattr(social.Social, "facebook", property(lambda self: FB()))
    story = Story(b"mp4", "viikkarin-tulokset.mp4", "Raportti\n\n#frisbeegolf", still=b"png")
    ok, notes = await cog.publish_story(story, feed=True)
    assert ok and calls == [("tarina", "viikkarin-tulokset.mp4"), ("julkaisu", b"png", "Raportti")]
    assert any("Instagram-julkaisu epäonnistui" in n for n in notes)


async def test_facebook_only(monkeypatch):
    """Kohde "Vain Facebook-sivu": Instagramiin ei julkaista."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social
    from lakeusbot.stories import Story

    calls = []

    class IG:
        configured = True

        async def publish_story_video(self, video):
            calls.append("instagram")

    class FB:
        configured = True

        async def publish_story(self, data, filename):
            calls.append("fb-tarina")

        async def publish_photo_post(self, image, message):
            calls.append("fb-julkaisu")

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=SimpleNamespace(instagram_auto=True, facebook_auto=True))
    monkeypatch.setattr(social.Social, "instagram", property(lambda self: IG()))
    monkeypatch.setattr(social.Social, "facebook", property(lambda self: FB()))
    ok, _ = await cog.publish_story(Story(b"mp4", "v.mp4", "Raportti", still=b"png"), auto=False, feed=True,
                                    instagram=False)
    assert ok and calls == ["fb-tarina", "fb-julkaisu"]


async def test_photos_post():
    """Kauden kooste kuvina: kuvat julkaisemattomina, sitten yksi julkaisu, jossa ne kaikki."""
    import json

    session = FakeSession([(200, {"id": "a"}), (200, {"id": "b"}), (200, {"id": "555_7"})])
    client = FacebookClient(session, "555", "t")
    assert await client.publish_photos_post([b"\x89PNG", b"\x89PNG"], "Kausi") == "555_7"
    _, url, kw = session.calls[-1]
    assert url.endswith("/555/feed") and kw["data"]["message"] == "Kausi"
    assert json.loads(kw["data"]["attached_media[1]"]) == {"media_fbid": "b"}


async def test_social_carousel(monkeypatch):
    """Kauden kooste: Instagramiin karuselli videoista, Facebook-sivulle pysäytyskuvat, yksi saate."""
    from types import SimpleNamespace

    from lakeusbot.cogs import social
    from lakeusbot.stories import Story

    calls = []

    class IG:
        configured = True

        async def publish_carousel_videos(self, videos, caption):
            calls.append(("ig", videos, caption))

    class FB:
        configured = True

        async def publish_photos_post(self, images, message):
            calls.append(("fb", images, message))

    cog = social.Social.__new__(social.Social)
    cog.bot = SimpleNamespace(config=SimpleNamespace())
    monkeypatch.setattr(social.Social, "instagram", property(lambda self: IG()))
    monkeypatch.setattr(social.Social, "facebook", property(lambda self: FB()))
    stories = [Story(b"mp4-1", "kausi-2026.mp4", "Kausi luvuin\n\n#frisbeegolf #lakeus", still=b"png1"),
               Story(b"mp4-2", "kausi-2026-karki.mp4", "Kärki\n\n#frisbeegolf #lakeus", still=b"png2")]
    notes = await cog.publish_carousel(stories)
    assert calls[0] == ("ig", [b"mp4-1", b"mp4-2"], "Kausi luvuin\n\nKärki\n\n#frisbeegolf #lakeus")
    assert calls[1] == ("fb", [b"png1", b"png2"], "Kausi luvuin\n\nKärki")
    assert len(notes) == 2 and "karusellina" in notes[0]
