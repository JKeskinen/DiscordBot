"""Metrixin ja PDGA:n sivujen jäsennys (ei verkkoyhteyttä)."""
from lakeusbot.models import Kind
from lakeusbot.services.metrix_competition import parse_competition_page
from lakeusbot.services.metrix_lists import Source, classify, parse_competition_list, split_location
from lakeusbot.services.metrix_results import parse_results_json
from lakeusbot.services.pdga_discs import parse_discs_csv, parse_image_url
from lakeusbot.services.players import parse_metrix_player, parse_pdga_player

from .conftest import TZ, sample


def test_area_list_has_regions_and_players():
    source = Source("alue:test", {}, 30, region="Testimaakunta")
    comps = parse_competition_list(sample("list_area_fi_week.html"), source, TZ)
    assert comps, "kisoja pitäisi löytyä"
    for c in comps:
        assert c.id.isdigit()
        assert c.url.startswith("https://discgolfmetrix.com/")
        assert c.start_at is not None
        assert c.region


def test_sfl_list_keeps_only_pdga():
    source = Source("sfl", {}, 365, pdga_only=True)
    comps = parse_competition_list(sample("list_sfl.html"), source, TZ)
    assert comps
    assert all(c.kind is Kind.PDGA for c in comps)


def test_classify():
    assert classify("C - PDGA", "Joku Open", "") is Kind.PDGA
    assert classify("Weekly", "Tiistaikisa", "") is Kind.VIIKKOKISA
    assert classify("", "Parigolf-viikkari", "") is Kind.PARIKISA
    assert classify("Double", "Kisa", "") is Kind.PARIKISA


def test_competition_page():
    page = parse_competition_page(sample("competition_page.html"), TZ)
    d = page.details
    assert d.max_players == 72
    assert d.registered == 19
    assert d.registration_opens_at is not None and d.registration_opens_at.month == 12
    assert len(page.classes) >= 10
    ma3 = next(c for c in page.classes if c.code == "MA3")
    assert ma3.rating_limit == 900
    assert any(c.registered for c in page.classes)


def test_results_played():
    res = parse_results_json(sample("results_played.json"))
    assert res is not None
    assert res.rows[0].place == 1
    podium = res.podium_by_class()
    assert all(len(rows) <= 3 for rows in podium.values())
    assert "&" not in res.name or "&amp;" not in res.name


def test_results_unplayed_returns_none():
    assert parse_results_json(sample("results_unplayed.json")) is None


def test_discs_csv_and_image():
    discs = parse_discs_csv(sample("discs.csv"))
    destroyer = next(d for d in discs if d.model == "Destroyer")
    assert destroyer.manufacturer.startswith("Innova")
    assert destroyer.max_weight_g == "175.1"
    assert destroyer.detail_url.endswith("/destroyer")
    assert parse_image_url(sample("disc_page.html")).startswith("https://")


def test_player_pages_fallback():
    assert parse_pdga_player("<html><h1>Just a moment...</h1></html>", "1").available is False
    assert parse_metrix_player("<html><body>Kirjaudu</body></html>", "1").available is False


def test_split_location_normalizes_regions():
    assert split_location("Etelä-Pohjanmaa, Seinäjoki") == ("Etelä-Pohjanmaa", "Seinäjoki")
    assert split_location("Keski-suomi, Jyväskylä") == ("Keski-Suomi", "Jyväskylä")
    assert split_location("Kerava") == ("", "Kerava")
    assert split_location("") == ("", "")


def test_duplicate_disc_certificates_are_merged():
    lines = sample("discs.csv").splitlines()
    duplicate = lines[1].replace('"Destroyer"', '"Destroyer X"')
    discs = parse_discs_csv("\n".join(lines + [duplicate]))
    certs = [d.cert_number for d in discs]
    assert len(certs) == len(set(certs))
    assert any(d.model == "Destroyer X" for d in discs)  # viimeinen rivi voittaa


def test_rating_rounds_take_competition_name_from_link_not_row_number():
    # Metrixin taulukon ensimmäinen sarake voi olla pelkkä rivinumero ("1", "2").
    page = """<div class="profile-name"><h1>Testi</h1></div><div>Viimeisimmän Metrix-ratingin analyysi</div><table><tbody>
    <tr><td>1</td><td><a href="/3777017">Viikkarit #12</a></td><td>8.9.2026</td><td>x</td><td>x</td><td>x</td><td>1019</td><td>x</td><td>1000</td></tr>
    <tr><td>2</td><td><a href="/3777018">3777018</a></td><td>9.9.2026</td><td>x</td><td>x</td><td>x</td><td>990</td></tr>
    </tbody></table>"""
    p = parse_metrix_player(page, "31782")
    assert [(r.competition, r.competition_id, r.rating) for r in p.rounds] == [
        ("Viikkarit #12", "3777017", 1019), ("", "3777018", 990)]
