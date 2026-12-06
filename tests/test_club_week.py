"""Seuran aktiivisuussyötteen luku ja viikon tulokset -tarina."""
from datetime import datetime
from zoneinfo import ZoneInfo

from lakeusbot.models import CompetitionResults, ResultRow
from lakeusbot.services.metrix_activity import build_week, parse_activity, played_between, week_start, winners
from lakeusbot.stories import Brand, club_week_caption, club_week_story

TZ = ZoneInfo("Europe/Helsinki")


def row(pid, name, event, comp, text, when):
    return (
        f'<tr data-name="{name}" data-eventname="{event}"><td>'
        f'<a href="https://discgolfmetrix.com/player/{pid}">{name}</a> {text}</td>'
        f'<td><a href="https://discgolfmetrix.com/{comp}">{event}</a>'
        f'<span class="competition-date">{when}</span></td></tr>'
    )


ROWS = "".join([
    row(1, "Harri Paavola", "FGK viikkarit &rarr; vko 49", 501, "pelasi kierroksen: +8 | Ahonkylä", "2.12.2026 18:00"),
    row(2, "Janne Sinisalmi", "Karvalakki tour &rarr; Kierros 1", 502, "pelasi kierroksen: +10 | Rata", "5.12.2026 12:00"),
    row(3, "Touko Sinisalmi", "Karvalakki tour &rarr; Kierros 1", 502, "pelasi kierroksen: +9 | Rata", "5.12.2026 12:00"),
    row(4, "Vanha Pelaaja", "Viime viikko", 400, "pelasi kierroksen: -2", "28.11.2026 12:00"),
    row(5, "Tuleva Pelaaja", "Tuleva kisa", 600, "pelaa:", "12.12.2026 10:00"),
])
# Sama taulukko kahdesti (mobiili + tietokone), kuten Metrixissä
PAGE = f'<div class="show-for-small-only"><table>{ROWS}</table></div><div class="show-for-medium"><table>{ROWS}</table></div>'


def test_parse_activity():
    acts = parse_activity(PAGE, TZ)
    assert len(acts) == 5
    harri = acts[0]
    assert (harri.metrix_id, harri.competition_id, harri.to_par, harri.played) == ("1", "501", "+8", True)
    assert harri.competition == "FGK viikkarit"
    assert harri.start_at == datetime(2026, 12, 2, 18, 0, tzinfo=TZ)
    assert acts[-1].played is False


def test_week_and_winner():
    now = datetime(2026, 12, 6, 20, 0, tzinfo=TZ)
    week = played_between(parse_activity(PAGE, TZ), week_start(now), now)
    assert {a.name for a in week} == {"Harri Paavola", "Janne Sinisalmi", "Touko Sinisalmi"}
    results = {"502": CompetitionResults("502", "Karvalakki", [
        ResultRow(1, "Touko Sinisalmi", "MA3", to_par="+9", metrix_id="3"),
        ResultRow(4, "Janne Sinisalmi", "MPO", to_par="+10", metrix_id="2"),
        ResultRow(1, "Petja Koivisto", "MPO", to_par="+2", metrix_id="9"),
        ResultRow(2, "Muu Pelaaja", "MPO", to_par="+5", metrix_id="8"),
    ])}
    blocks = build_week(week, results)
    assert [b.name for b in blocks] == ["FGK viikkarit", "Karvalakki tour"]
    assert [p.name for p in blocks[1].players] == ["Touko Sinisalmi", "Janne Sinisalmi"]
    assert winners(blocks) == ["Onnittelut luokkavoitosta (MA3) Touko Sinisalmi!"]
    caption = club_week_caption(Brand("Lakeus Disc Golf"), blocks, winners(blocks))
    assert caption.startswith("Tämän viikon tuloksia seuran jäseniltä.\n\nFGK viikkarit ke 2.12.\nHarri Paavola +8")
    assert "Karvalakki tour la 5.12.\n1. Touko Sinisalmi (MA3)" in caption
    assert "Hienoa suorittamista!\nOnnittelut luokkavoitosta (MA3) Touko Sinisalmi!" in caption
    assert "Onnittelut voitosta" not in caption
    story = club_week_story(Brand("Lakeus Disc Golf"), blocks, winners(blocks), animate=False)
    assert story.data[:8] == b"\x89PNG\r\n\x1a\n"


def test_weekly_results_story():
    from lakeusbot.stories import weekly_results_story

    res = CompetitionResults("700", "Ahonkylän viikkarit 2026 → vko 49", [
        ResultRow(1, "Aino", "MPO", to_par="-4"), ResultRow(2, "Eero", "MPO", to_par="-1"),
        ResultRow(1, "Liisa", "FPO", to_par="+2"), ResultRow(5, "Ville", "MPO", to_par="+6"),
    ])
    story = weekly_results_story(Brand("Lakeus Disc Golf"), res, datetime(2026, 12, 2, 18, tzinfo=TZ), "https://x",
                                 animate=False)
    assert story.data[:4] == b"\x89PNG"
    assert "MPO (3 pelaajaa)\n1. Aino −4\n2. Eero −1" in story.caption and "Ville" not in story.caption
    assert "Täydet tulokset: https://x" in story.caption

def test_class_winner_without_class():
    now = datetime(2026, 12, 6, 20, 0, tzinfo=TZ)
    week = played_between(parse_activity(PAGE, TZ), week_start(now), now)
    results = {"501": CompetitionResults("501", "FGK", [ResultRow(1, "Harri Paavola", "", to_par="+8", metrix_id="1")])}
    assert "Onnittelut voitosta Harri Paavola!" in winners(build_week(week, results))
