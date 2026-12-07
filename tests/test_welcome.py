"""Uusien jäsenten tervehdys ja infopaketti."""
from lakeusbot.cogs.welcome import DEFAULT_DM, info_embed, read_rules, welcome_text
from lakeusbot.config import Config


def test_welcome_text_default_and_custom():
    text = welcome_text("", "<@1>", "Lakeus Disc Golf")
    assert text.startswith("Tervetuloa serverille <@1>!")
    assert "/pelaaja linkita metrix:<numero>" in text and "/ohje" in text
    assert welcome_text("Moi {nimi}, {seura}", "<@1>", "LDG") == "Moi <@1>, LDG"
    assert "{nimi}" in DEFAULT_DM


def test_rules_and_info_embed(tmp_path):
    rules = tmp_path / "saannot.md"
    rules.write_text("1. Ole kohtelias.\n2. Ei mainontaa.", encoding="utf-8")
    assert read_rules(str(rules)).startswith("1. Ole kohtelias.")
    assert read_rules(str(tmp_path / "puuttuu.md")) == ""
    e = info_embed("Lakeus Disc Golf", 0xFFCD00, read_rules(str(rules)))
    assert e.title == "Tervetuloa seuran Lakeus Disc Golf Discordiin! 🥏"
    assert e.fields[-1].name == "📜 Säännöt"
    assert info_embed("X", 0, "").fields[-1].name == "❓ Ohje"


def test_welcome_off_by_default(monkeypatch):
    monkeypatch.setenv("DISCORD_TOKEN", "x")
    monkeypatch.delenv("WELCOME_NEW_MEMBERS", raising=False)
    cfg = Config.load(env_file="/nonexistent", require_token=False)
    assert cfg.welcome_new_members is False
    monkeypatch.setenv("WELCOME_NEW_MEMBERS", "true")
    monkeypatch.setenv("WELCOME_DM", "Hei {nimi}!\\nRivi 2")
    cfg = Config.load(env_file="/nonexistent", require_token=False)
    assert cfg.welcome_new_members is True and cfg.welcome_dm == "Hei {nimi}!\nRivi 2"
