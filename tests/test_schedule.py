from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from lakeusbot import schedule as sched
from lakeusbot.cogs.admin import schedule_text

from .conftest import TZ


def test_next_at_today_tomorrow_and_disabled():
    now = datetime(2026, 12, 9, 7, 30, tzinfo=TZ)        # keskiviikko
    assert sched.next_at(now, 8) == datetime(2026, 12, 9, 8, 0, tzinfo=TZ)
    assert sched.next_at(now, 7, 0) == datetime(2026, 12, 10, 7, 0, tzinfo=TZ)
    assert sched.next_at(now, 20, day_ok=sched.weekdays(6)) == datetime(2026, 12, 13, 20, 0, tzinfo=TZ)
    assert sched.next_at(now, -1) is None and sched.next_at(now, None) is None


def test_collect_sorts_and_survives_broken_cog():
    now = datetime(2026, 12, 9, 7, 30, tzinfo=TZ)

    class Broken:
        def schedule(self, now):
            raise RuntimeError("x")

    a = SimpleNamespace(schedule=lambda n: [("myöhemmin", sched.next_at(n, 21)), ("pois", None)])
    b = SimpleNamespace(schedule=lambda n: [("aamulla", sched.next_at(n, 8))])
    out = sched.collect([a, object(), Broken(), b], now)
    assert [label for label, _ in out][:2] == ["aamulla", "myöhemmin"]
    assert out[-1][1] is None and len(out) == 4
    text = schedule_text([a, b], now)
    assert "aamulla" in text.splitlines()[0] and text.splitlines()[-1] == "ei käytössä – pois"
