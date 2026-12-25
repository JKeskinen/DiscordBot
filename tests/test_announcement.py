"""/tiedote ajetaan oikealla discord.py:llä, vain Discordin palvelin on korvattu (test_raffle.py)."""
import discord
import pytest

from lakeusbot.cogs.announcement import AnnouncementError, AnnouncementPreview, Announcements, split_messages

from .test_raffle import GENERAL, HERE, buttons, env, interact, press  # noqa: F401 - env on fixture

TEXT = "# Viesti 1: jäsenet\n\n**Otsikko**\n- `/edut` @everyone\n\n# Viesti 2: botti\n\n**🤖 Moro!**\n# Oma otsikko\n"
PARTS = ["**Otsikko**\n- `/edut` @everyone", "**🤖 Moro!**\n# Oma otsikko"]


def test_split():
    assert split_messages(TEXT.encode()) == PARTS
    assert split_messages(b"\xef\xbb\xbf" + TEXT.replace("\n", "\r\n").encode()) == PARTS
    assert split_messages("Viesti kaikille\nTeksti".encode()) == ["Viesti kaikille\nTeksti"]
    assert split_messages(("ä" * 2000).encode()) == ["ä" * 2000]


@pytest.mark.parametrize("data, error", [
    (b"", "ei ole tekstiä"), (b"# Viesti 1\n\n", "ei ole tekstiä"), ("ä".encode("latin-1"), "UTF-8"),
    (("# Viesti 1\nok\n# Viesti 2\n" + "a" * 2001).encode(), "Viesti 2: 2001 merkkiä"), (b"# Viesti\nx\n" * 11, "11 viestiä"),
])
def test_unusable_file(data, error):
    with pytest.raises(AnnouncementError, match=error):
        split_messages(data)


async def tiedote(env, data, channel=None, name="tiedote.md"):
    await env.bot.add_cog(Announcements(env.bot))
    env.fake.cdn = data
    file = {"id": "77", "filename": name, "size": len(data), "url": "https://cdn.discordapp.com/a", "proxy_url": "https://cdn.discordapp.com/a"}
    options, resolved = [{"name": "tiedosto", "type": 11, "value": "77"}], {"attachments": {"77": file}}
    if channel:
        options.append({"name": "kanava", "type": 7, "value": str(channel)})
        resolved["channels"] = {str(channel): {"id": str(channel), "type": 0, "name": "x", "permissions": "0"}}
    await interact(env, 2, {"id": "8", "name": "tiedote", "type": 1, "options": options, "resolved": resolved})


def posts(env):
    return [(int(m["channel_id"]), m["content"]) for m in env.fake.messages.values()]


async def test_preview_and_publish(env):
    await tiedote(env, TEXT.encode(), GENERAL)
    first, *preview, last = env.fake.responses
    assert first["type"] == 5 and first["data"]["flags"] == 64
    assert [r["content"] for r in preview] == ["Esikatselu, ei vielä julkaistu:", *PARTS]
    assert all(r["flags"] == 64 for r in [*preview[1:], last])          # vain komennon käyttäjälle
    assert last["content"] == f"Yllä olevat 2 viestiä → <#{GENERAL}>" and set(buttons(last)) == {"Julkaise", "Peruuta"}
    assert not posts(env)
    await press(env, "Julkaise")
    assert posts(env) == [(GENERAL, p) for p in PARTS]
    assert all(m["_sent"]["allowed_mentions"] == {"parse": []} for m in env.fake.messages.values())
    assert f"/{GENERAL}/{min(env.fake.messages)}" in env.fake.shown["content"] and not buttons(env.fake.shown)


async def test_default_channel_and_cancel(env):
    await tiedote(env, b"Moi", None)
    assert env.fake.shown["content"] == f"Yllä oleva viesti → <#{HERE}>"
    await press(env, "Peruuta")
    assert not posts(env) and "Peruttu" in env.fake.shown["content"]


async def test_failed_publish_leaves_no_half(env, monkeypatch):
    await tiedote(env, TEXT.encode(), GENERAL)
    real, sends = env.bot.http.request, []

    async def second_fails(route, **kw):
        if route.method == "POST" and route.path == "/channels/{channel_id}/messages":
            sends.append(1)
            if len(sends) == 2:
                env.fake.error(500)
        return await real(route, **kw)
    monkeypatch.setattr(env.bot.http, "request", second_fails)
    await press(env, "Julkaise")
    assert not posts(env) and "epäonnistui" in env.fake.shown["content"]
    await press(env, "Julkaise")                 # uusi yritys samasta esikatselusta
    assert posts(env) == [(GENERAL, p) for p in PARTS]


async def test_problems_are_told(env):
    await tiedote(env, b"x", name="kuva.png")
    assert "tekstitiedosto" in env.fake.shown["content"] and not buttons(env.fake.shown)


async def test_missing_permission(env):
    channel = env.guild.get_channel(GENERAL)
    channel._overwrites = [discord.abc._Overwrites({"id": str(env.guild.id), "type": 0, "allow": "0", "deny": str(1 << 11)})]
    await tiedote(env, b"x", GENERAL)
    assert "Lähetä viestejä" in env.fake.shown["content"] and not buttons(env.fake.shown)


async def test_channel_the_bot_cannot_see(env):
    await tiedote(env, b"x", 555)
    assert "ei näe valittua kanavaa" in env.fake.shown["content"] and not buttons(env.fake.shown)


async def test_timeout_keeps_the_error(env, monkeypatch):
    """Osa viesteistä jäi kanavalle: vanheneminen ei saa väittää, ettei mitään julkaistu."""
    views = []
    start = AnnouncementPreview.__init__
    monkeypatch.setattr(AnnouncementPreview, "__init__", lambda self, *a: (start(self, *a), views.append(self))[0])
    await tiedote(env, TEXT.encode(), GENERAL)
    real = env.bot.http.request

    async def broken(route, **kw):
        if route.method == "DELETE" or (route.method == "POST" and env.fake.messages):
            env.fake.error(500)
        return await real(route, **kw)
    monkeypatch.setattr(env.bot.http, "request", broken)
    await press(env, "Julkaise")
    error = env.fake.shown["content"]
    assert "Poista nämä viestit" in error and f"/{min(env.fake.messages)}" in error
    await views[0].on_timeout()
    assert env.fake.shown["content"] == error


async def test_untouched_preview_expires(env, monkeypatch):
    views = []
    start = AnnouncementPreview.__init__
    monkeypatch.setattr(AnnouncementPreview, "__init__", lambda self, *a: (start(self, *a), views.append(self))[0])
    await tiedote(env, b"x", GENERAL)
    await views[0].on_timeout()
    assert "vanheni" in env.fake.shown["content"] and not buttons(env.fake.shown) and not posts(env)
