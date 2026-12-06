"""Juhlapäivät ja juhlatervehdys."""
from __future__ import annotations

from datetime import date

from PIL import Image

from lakeusbot import holidays, stories
from lakeusbot.cogs.competition_day import EMOJI_RE


def test_easter_and_moving_holidays():
    assert holidays.easter(2026) == date(2026, 4, 5)
    assert holidays.easter(2027) == date(2027, 3, 28)
    d = holidays.holiday_dates(2026)
    assert d[date(2026, 4, 3)] == "pitkaperjantai"
    assert d[date(2026, 5, 14)] == "helatorstai"
    assert d[date(2026, 6, 19)] == "juhannus"          # juhannusaatto pe 19.6.2026
    assert d[date(2026, 10, 31)] == "pyhainpaiva"      # la 31.10.2026
    assert holidays.holiday_dates(2027)[date(2027, 6, 25)] == "juhannus"
    assert holidays.holiday_dates(2027)[date(2027, 11, 6)] == "pyhainpaiva"


def test_independence_day_age_and_christmas():
    h = holidays.holiday_for(date(2026, 12, 6))
    assert h.title == "Hyvää itsenäisyyspäivää." and h.subtitle(date(2026, 12, 6)) == "Suomi 109v"
    assert holidays.holiday_for(date(2026, 12, 24)).key == "jouluaatto"
    assert holidays.holiday_for(date(2026, 12, 25)) is None       # joulun pyhille yksi tervehdys aattona
    assert holidays.holiday_for(date(2026, 12, 7)) is None
    when, h = holidays.next_holiday(date(2026, 12, 26))
    assert (when, h.key) == (date(2026, 12, 31), "uusivuosi") and h.party


def test_texts_have_no_emojis():
    for h in holidays.HOLIDAYS.values():
        assert not EMOJI_RE.search(holidays.caption(h, date(2026, 12, 6)))
    text = holidays.caption(holidays.HOLIDAYS["itsenaisyyspaiva"], date(2026, 12, 6), "#lakeus")
    assert text.startswith("Hyvää itsenäisyyspäivää.\nSuomi 109v\n\n")


def test_holiday_photos(tmp_path):
    Image.new("RGB", (60, 100)).save(tmp_path / "itsenaisyyspaiva.jpg")
    (tmp_path / "juhannus").mkdir()
    Image.new("RGB", (60, 100)).save(tmp_path / "juhannus" / "a.png")
    assert holidays.holiday_photos(str(tmp_path), "itsenaisyyspaiva") == (str(tmp_path / "itsenaisyyspaiva.jpg"),)
    assert holidays.holiday_photos(str(tmp_path), "juhannus") == (str(tmp_path / "juhannus" / "a.png"),)
    assert holidays.holiday_photos(str(tmp_path), "vappu") == ()


def test_holiday_story_image():
    h = holidays.HOLIDAYS["itsenaisyyspaiva"]
    story = stories.holiday_story(stories.Brand("Lakeus Disc Golf"), h.title, "Suomi 109v", h.lines, h.key, "x",
                                  animate=False)
    assert story.filename == "juhla-itsenaisyyspaiva.png" and story.data[:4] == b"\x89PNG"


def test_photo_credit_in_story_and_caption(tmp_path):
    Image.new("RGB", (600, 1000), (30, 60, 90)).save(tmp_path / "itsenaisyyspaiva.jpg")
    (tmp_path / "kuvaajat.txt").write_text("# kommentti\njuhannus.jpg = Kuva: X\n"
                                           "itsenaisyyspaiva.jpg = Kuva: Joakim Honkasalo / Unsplash\n", encoding="utf-8")
    assert stories.photo_credit(str(tmp_path / "itsenaisyyspaiva.jpg")) == "Kuva: Joakim Honkasalo / Unsplash"
    h = holidays.HOLIDAYS["itsenaisyyspaiva"]
    text = holidays.caption(h, date(2026, 12, 6), "#lakeus")
    photos = holidays.holiday_photos(str(tmp_path), h.key)
    story = stories.holiday_story(stories.Brand("Lakeus"), h.title, "Suomi 109v", h.lines, h.key, text, photos,
                                  animate=False)
    assert story.caption.endswith("Kuva: Joakim Honkasalo / Unsplash\n\n#lakeus")
    img = Image.open(__import__("io").BytesIO(story.data)).convert("L")
    row = [img.getpixel((x, stories.FOOTER_Y + 12)) for x in range(300, 780)]
    assert max(row) > 200                                   # teksti näkyy alareunassa


def test_credits_template_in_docs():
    """Mallitiedosto docs/juhlat-kuvaajat.txt kelpaa sellaisenaan."""
    from pathlib import Path
    assert "Joakim Honkasalo" in Path("docs/juhlat-kuvaajat.txt").read_text(encoding="utf-8")
