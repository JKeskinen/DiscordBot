"""Seuran jäsenlistan luku Metrixin seurasivulta."""
from lakeusbot.services import metrix_club


def card(i: int) -> str:
    return f'<a href="/player/{i}" class="gridlist"><section><h2>Pelaaja {i}</h2></section></a>'


def page(ids) -> str:
    return '<div id="club_members">' + "".join(card(i) for i in ids) + "</div><a href='/player/999'>Kirjautunut</a>"


def test_parse_members():
    assert metrix_club.parse_club_members(page([5, 6])) == [("5", "Pelaaja 5"), ("6", "Pelaaja 6")]


class FakeHttp:
    def __init__(self, pages):
        self.pages, self.urls = pages, []

    async def get_text(self, url, **kw):
        self.urls.append(url)
        return self.pages[len(self.urls) - 1]


async def test_fetch_all_pages():
    http = FakeHttp([page(range(1, 31)), page(range(31, 61)), page(range(61, 83))])
    members = await metrix_club.fetch_club_members(http, "2047")
    assert len(members) == 82
    assert http.urls[1].endswith("/club/2047&from=31&to=60")
