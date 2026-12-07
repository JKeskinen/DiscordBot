"""Asetusten jako: salaisuudet .secrets/-kansiossa, muut asetukset gitissä olevassa asetukset.env:ssä."""
import os

import pytest

from lakeusbot.config import SECRET_KEYS, load_settings


@pytest.fixture
def clean_env(monkeypatch):
    for key in ("DISCORD_TOKEN", "CLUB_NAME", "GREETING_HOUR", "EDUT"):
        monkeypatch.delenv(key, raising=False)
    yield
    for key in ("DISCORD_TOKEN", "CLUB_NAME", "GREETING_HOUR", "EDUT"):
        os.environ.pop(key, None)


def test_load_order(tmp_path, clean_env):
    (tmp_path / ".secrets").mkdir()
    (tmp_path / ".secrets" / "salaisuudet.env").write_text("DISCORD_TOKEN=salainen\n", encoding="utf-8")
    (tmp_path / "asetukset.env").write_text("CLUB_NAME=Lakeus\nGREETING_HOUR=8\n", encoding="utf-8")
    (tmp_path / ".env").write_text("GREETING_HOUR=9\n", encoding="utf-8")          # paikallinen poikkeus voittaa
    load_settings(base=tmp_path)
    assert os.environ["DISCORD_TOKEN"] == "salainen" and os.environ["CLUB_NAME"] == "Lakeus"
    assert os.environ["GREETING_HOUR"] == "9"


def test_secret_in_settings_file_is_refused(tmp_path, clean_env):
    (tmp_path / "asetukset.env").write_text("EDUT=[udisc:KOODI]\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="EDUT"):
        load_settings(base=tmp_path)


def test_repo_settings_file_has_no_secrets():
    """Gitissä oleva asetukset.env (jos on) ei saa sisältää salaisuuksia."""
    from pathlib import Path

    from dotenv import dotenv_values

    path = Path(__file__).resolve().parent.parent / "asetukset.env"
    if path.is_file():
        assert not [k for k, v in dotenv_values(path).items() if k in SECRET_KEYS and (v or "").strip()]


def test_split_script(tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import jaa_env

    (tmp_path / ".env").write_text("# kommentti\nDISCORD_TOKEN=abc\nCLUB_NAME=Lakeus\n#METRIX_PASSWORD=vanha\n"
                                   "INSTAGRAM_ACCESS_TOKEN=xyz\nEDUT=[a:b]\n", encoding="utf-8")
    assert jaa_env.main(tmp_path) == 0
    secrets = (tmp_path / ".secrets" / "salaisuudet.env").read_text(encoding="utf-8")
    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "DISCORD_TOKEN=abc" in secrets and "INSTAGRAM_ACCESS_TOKEN=xyz" in secrets and "EDUT=[a:b]" in secrets
    assert "#METRIX_PASSWORD=vanha" in secrets                 # kommentoitukin salasana pois .env:stä
    assert "abc" not in env and "xyz" not in env and "vanha" not in env and "CLUB_NAME=Lakeus" in env
    assert (tmp_path / ".secrets" / "env-varmuuskopio.env").is_file()
    assert jaa_env.main(tmp_path) == 1                    # toista kertaa ei ylikirjoiteta
