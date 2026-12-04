"""Metrix-kirjautumisen logiikka ilman verkkoa (HTTP-asiakas korvataan testiversiolla)."""
from lakeusbot.services.metrix_login import LOGIN_URL, MetrixAccount

PROFILE = '<div class="profile-name"><h1>Testi Pelaaja</h1></div>'
LOGIN_PAGE = "<form><input name='email'></form>"


class FakeHttp:
    """Palauttaa profiilin vain, kun lomake on lähetetty (kuten oikea Metrix)."""

    def __init__(self):
        self.logged_in = False
        self.posts = []
        self.gets = 0

    async def get_text(self, url, headers=None, timeout=30):
        self.gets += 1
        if url == LOGIN_URL:
            return LOGIN_PAGE
        if headers and "Cookie" in headers:
            return PROFILE
        return PROFILE if self.logged_in else LOGIN_PAGE

    async def post_form(self, url, data, timeout=30):
        self.posts.append(data)
        self.logged_in = data["password"] == "oikea"
        return ""


async def test_not_configured_returns_link_only():
    player = await MetrixAccount(FakeHttp()).fetch_player("1")
    assert player.available is False


async def test_login_with_email_and_password():
    http = FakeHttp()
    account = MetrixAccount(http, email="botti@example.com", password="oikea")
    player = await account.fetch_player("1")
    assert player.available and player.name == "Testi Pelaaja"
    await account.fetch_player("2")
    assert len(http.posts) == 1   # kirjautuminen tehdään vain kerran


async def test_profile_is_cached():
    http = FakeHttp()
    account = MetrixAccount(http, email="botti@example.com", password="oikea")
    await account.fetch_player("1")
    gets = http.gets
    await account.fetch_player("1")
    assert http.gets == gets   # toinen haku tuli muistista


async def test_relogin_when_session_expires():
    http = FakeHttp()
    account = MetrixAccount(http, email="botti@example.com", password="oikea")
    await account.fetch_player("1")
    http.logged_in = False         # istunto vanheni
    assert (await account.fetch_player("2")).available
    assert len(http.posts) == 2


async def test_wrong_password_is_not_retried_immediately():
    http = FakeHttp()
    account = MetrixAccount(http, email="botti@example.com", password="väärä")
    assert (await account.fetch_player("1")).available is False
    posts = len(http.posts)
    assert (await account.fetch_player("2")).available is False
    assert len(http.posts) == posts   # ei uutta kirjautumisyritystä heti


async def test_cookie_is_used_without_login():
    http = FakeHttp()
    assert (await MetrixAccount(http, cookie="PHPSESSID=x").fetch_player("1")).available
    assert http.posts == []


def test_profile_clubs():
    from lakeusbot.services.players import parse_metrix_player
    page = PROFILE + (
        '<ul><li><a href="/?u=clubs">Seurat</a></li></ul>'
        '<div class="profile-stats-block"><label>Seurat</label><div>'
        '<div class="profile-stat"><b><a href="/?u=stat_top100&amp;club=1740">49</a></b><label>DG@F</label></div>'
        '<div class="profile-stat"><b><a href="/?u=stat_top100&amp;club=2047">45</a></b><label>Lakeus Disc Golf</label></div>'
        '</div></div>'
    )
    assert parse_metrix_player(page, "1").clubs == ["DG@F", "Lakeus Disc Golf"]
