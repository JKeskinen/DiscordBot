from __future__ import annotations

import os

import pytest

from lakeusbot import render


def _pid_and_double(x: int) -> tuple[int, int]:
    return os.getpid(), x * 2


@pytest.mark.asyncio
async def test_runs_in_separate_process_and_falls_back(monkeypatch):
    monkeypatch.setattr(render, "USE_PROCESS", True)
    try:
        pid, value = await render.run(_pid_and_double, 21)
        assert value == 42 and pid != os.getpid()
        # lambda ei siirry prosessiin: tehdään säikeessä
        assert await render.run(lambda x: (os.getpid(), x), 1) == (os.getpid(), 1)
    finally:
        render.shutdown()
