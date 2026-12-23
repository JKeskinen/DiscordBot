"""Botin käynnistys kaikkine komentomoduuleineen, kuten `python -m lakeusbot` sen tekee (ilman Discord-yhteyttä)."""
import subprocess
import sys

import pytest

from lakeusbot import bot, maintenance


def run_check():
    return subprocess.run([sys.executable, "-c", maintenance.CHECK_CODE], cwd=maintenance.REPO_DIR, capture_output=True,
                          text=True, timeout=100)


def test_bot_starts_with_every_extension():
    res = run_check()
    assert res.returncode == 0, res.stderr[-2000:]
    assert "Traceback" not in res.stderr


def test_extension_without_setup_is_found(monkeypatch):
    monkeypatch.setattr(bot, "EXTENSIONS", [*bot.EXTENSIONS, "lakeusbot.news_facts"])       # moduuli ilman setup-funktiota
    with pytest.raises(Exception, match="has no 'setup' function"):
        bot.check_start()


def test_commands_are_registered(monkeypatch):
    seen = []
    close = bot.LakeusBot.close

    async def closing(self):
        seen.append((set(self.extensions), {c.name for c in self.tree.get_commands()}, self.get_cog("NewsDrafts")))
        await close(self)
    monkeypatch.setattr(bot.LakeusBot, "close", closing)
    assert bot.check_start() > 0
    loaded, commands, drafts = seen[0]
    assert loaded == set(bot.EXTENSIONS) and {"uutinen", "botti"} <= commands and drafts is not None
