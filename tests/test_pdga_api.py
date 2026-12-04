"""PDGA:n API -asiakkaan logiikka ilman verkkoa (aiohttp-istunto korvataan testiversiolla)."""
from lakeusbot.cogs.players import pdga_embed
from lakeusbot.services.pdga_api import PdgaApi
from lakeusbot.services.players import fetch_pdga_player, pdga_player_from_api

PLAYER = {
    "first_name": "Testi", "last_name": "Pelaaja", "pdga_number": "12345",
    "membership_status": "current", "membership_expiration_date": "2026-12-31",
    "classification": "A", "city": "Seinäjoki", "state_prov": "", "country": "FI",
    "rating": "912", "rating_effective_date": "2026-11-11",
}


class FakeResp:
    def __init__(self, status, data=None):
        self.status, self._data, self.headers = status, data, {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise AssertionError(f"unexpected status {self.status}")

    async def json(self, content_type=None):
        return self._data


class FakeSession:
    """Kuten api.pdga.com: oikea salasana antaa istunnon, haku vaatii istuntoevästeen."""

    closed = False

    def __init__(self, expire_after_first=False):
        self.logins = 0
        self.gets = 0
        self.valid_cookie = None
        self.expire_after_first = expire_after_first

    def post(self, url, json=None):
        assert url.endswith("/user/login")
        if json["password"] != "oikea":
            return FakeResp(401)
        self.logins += 1
        self.valid_cookie = f"SESS=abc{self.logins}"
        return FakeResp(200, {"session_name": "SESS", "sessid": f"abc{self.logins}", "token": "t"})

    def get(self, url, params=None, headers=None):
        self.gets += 1
        if headers.get("Cookie") != self.valid_cookie:
            return FakeResp(403)
        if self.expire_after_first:
            self.expire_after_first = False
            self.valid_cookie = "vanhentunut"
            return FakeResp(403)
        if params["pdga_number"] == "99999":
            return FakeResp(404, {"status": 1})
        return FakeResp(200, {"status": 0, "players": [PLAYER]})

    async def close(self):
        self.closed = True


async def test_player_via_api_and_cache():
    s = FakeSession()
    api = PdgaApi("botti", "oikea", session=s)
    p = await fetch_pdga_player(None, "12345", api)
    assert p.available and p.name == "Testi Pelaaja"
    assert p.rating.startswith("912") and p.classification == "Amateur"
    await fetch_pdga_player(None, "12345", api)
    assert s.logins == 1 and s.gets == 1     # toinen haku tuli välimuistista


async def test_relogin_when_session_expires():
    s = FakeSession(expire_after_first=True)
    api = PdgaApi("botti", "oikea", session=s)
    assert (await api.player("12345"))["rating"] == "912"
    assert s.logins == 2


async def test_unknown_player_returns_none():
    api = PdgaApi("botti", "oikea", session=FakeSession())
    assert await api.player("99999") is None
    p = await fetch_pdga_player(None, "99999", api)
    assert "ei löytynyt" in p.name


async def test_wrong_password_backs_off():
    s = FakeSession()
    api = PdgaApi("botti", "vaara", session=s)
    p1 = await fetch_pdga_player(None, "12345", api)
    p2 = await fetch_pdga_player(None, "12345", api)
    assert not p1.available and not p2.available
    assert s.gets == 0       # ei hakuja ilman istuntoa, eikä uutta kirjautumisyritystä heti


def test_embed_has_attribution_and_link():
    e = pdga_embed(pdga_player_from_api(PLAYER, "12345"))
    assert e.url.endswith("/player/12345")
    assert "PDGA" in e.footer.text
    assert any(f.name == "Rating" and f.value.startswith("912") for f in e.fields)


def test_not_configured():
    assert not PdgaApi().configured
