"""/botti-komennon apuneuvot: git pull, uuden koodin tarkistus ja uudelleenkäynnistys."""
import os
import subprocess
import sys
import threading
import time

import pytest

from lakeusbot import instance_lock, maintenance


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """Paikallinen 'GitHub' (origin), botin kopio (bot) ja kehittäjän kopio (dev)."""
    origin, bot, dev = tmp_path / "origin.git", tmp_path / "bot", tmp_path / "dev"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(tmp_path, "clone", "-q", str(origin), str(dev))
    for repo_args in (("config", "user.email", "t@t"), ("config", "user.name", "t")):
        git(dev, *repo_args)
    (dev / "requirements.txt").write_text("")
    git(dev, "add", ".")
    git(dev, "commit", "-q", "-m", "alku")
    git(dev, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", str(origin), str(bot))
    monkeypatch.setattr(maintenance, "REPO_DIR", bot)
    monkeypatch.setattr(maintenance, "CHECK_CODE", "pass")
    return dev, bot


def push_change(dev, name="uusi.py", text="x = 1\n", msg="Uusi ominaisuus"):
    (dev / name).write_text(text)
    git(dev, "add", ".")
    git(dev, "commit", "-q", "-m", msg)
    git(dev, "push", "-q", "origin", "HEAD:main")


async def test_no_new_code(repos):
    res = await maintenance.update_code()
    assert res.ok and not res.changed
    assert "Ei uutta koodia" in res.text


async def test_pull_new_code(repos):
    dev, bot = repos
    push_change(dev)
    res = await maintenance.update_code()
    assert res.ok and res.changed and res.old != res.new
    assert "Uusi ominaisuus" in res.text
    assert (bot / "uusi.py").exists()


async def test_local_changes_block_pull(repos):
    dev, bot = repos
    push_change(dev, "asetukset.env", "A=1\n")
    (bot / "asetukset.env").write_text("A=2\n")    # käsin muokattu botin koneella
    res = await maintenance.update_code()
    assert not res.ok and "git pull epäonnistui" in res.text
    assert (bot / "asetukset.env").read_text() == "A=2\n"


async def test_broken_code_is_not_restarted(repos, monkeypatch):
    dev, _ = repos
    push_change(dev)
    monkeypatch.setattr(maintenance, "CHECK_CODE", "raise SystemExit('rikki')")
    res = await maintenance.update_code()
    assert not res.ok and res.changed and "vanha versio jää päälle" in res.text


async def test_check_reads_changed_settings(repos, monkeypatch):
    """Tarkistus lukee päivityksen uudet asetukset, ei vanhan botin ympäristöön jääneitä arvoja."""
    dev, _ = repos
    monkeypatch.setenv("TZ_NAME", "Europe/Helsinki")      # vanha botti on ladannut asetuksen ympäristöönsä
    push_change(dev, "asetukset.env", "TZ_NAME=Rikki/Vyohyke\n")
    monkeypatch.setattr(maintenance, "CHECK_CODE",
                        "import dotenv, os, zoneinfo; dotenv.load_dotenv('asetukset.env'); zoneinfo.ZoneInfo(os.environ['TZ_NAME'])")
    res = await maintenance.update_code()
    assert not res.ok and "vanha versio jää päälle" in res.text


def test_successor_keeps_options():
    cmd = maintenance.successor_command(["--env", "testi.env", maintenance.WAIT_FLAG])
    assert cmd == [sys.executable, "-m", "lakeusbot", "--env", "testi.env", maintenance.WAIT_FLAG]


def test_acquire_wait_gets_lock_after_release(tmp_path):
    db = tmp_path / "botti.sqlite3"
    old = instance_lock.acquire(db)
    threading.Timer(0.5, old.close).start()      # vanha botti sammuu hetken päästä
    start = time.monotonic()
    instance_lock.acquire_wait(db, timeout=5, interval=0.1).close()
    assert time.monotonic() - start >= 0.4


def test_acquire_wait_gives_up(tmp_path):
    db = tmp_path / "botti.sqlite3"
    old = instance_lock.acquire(db)
    try:
        with pytest.raises(instance_lock.AlreadyRunning):
            instance_lock.acquire_wait(db, timeout=0.3, interval=0.1)
    finally:
        old.close()


def test_version_from_subjects():
    subjects = ["Paikallinen korjaus", "Merge pull request #63 from JKeskinen/x", "Merge pull request #62 from y"]
    assert maintenance.version_from_subjects(subjects) == "1.63"
    assert maintenance.version_from_subjects(["Uusi komento (#64)", "Merge pull request #63 from x"]) == "1.64"
    assert maintenance.version_from_subjects(["alku"]) is None


def test_version_sync(repos):
    dev, bot = repos
    assert "(" not in maintenance.version_sync()          # ei PR:iä: pelkkä commit
    push_change(dev, msg="Merge pull request #7 from JKeskinen/haara")
    subprocess.run(["git", "pull", "-q"], cwd=bot, check=True)
    assert maintenance.version_sync().startswith("1.7 (")


def test_missing_requirements(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text(
        "# kommentti\n"
        "pytest>=1.0   # asennettu\n"
        "pytest>=999   # liian vanha\n"
        "ei-tallaista-pakettia-ole[extra]>=1.0\n"
        "pytest; python_version < '3'\n"
        "\n"
    )
    assert maintenance.missing_requirements(req) == ["pytest>=999", "ei-tallaista-pakettia-ole[extra]>=1.0"]
    assert maintenance.missing_requirements(tmp_path / "puuttuu.txt") == []


def fake_pip(monkeypatch, ok=True, installs=True):
    calls = []

    async def pip_install():
        calls.append(1)
        if installs:
            (maintenance.REPO_DIR / "requirements.txt").write_text("")   # "asennettu"
        return maintenance.CmdResult(ok, "" if ok else "ERROR: verkkovirhe")

    monkeypatch.setattr(maintenance, "pip_install", pip_install)
    return calls


async def test_missing_dependency_installed_without_new_code(repos, monkeypatch):
    """Koodi haettu aiemmin käsin, mutta pip install jäi ajamatta: asennetaan nyt."""
    _, bot = repos
    (bot / "requirements.txt").write_text("ei-tallaista-pakettia-ole>=1\n")
    calls = fake_pip(monkeypatch)
    res = await maintenance.update_code()
    assert calls and res.ok and res.changed            # uudelleenkäynnistys tarpeen
    assert "Riippuvuudet päivitetty" in res.text and "ei-tallaista-pakettia-ole" in res.text


async def test_requirements_change_runs_pip(repos, monkeypatch):
    dev, _ = repos
    push_change(dev, "requirements.txt", "pytest\n")
    calls = fake_pip(monkeypatch, installs=False)
    res = await maintenance.update_code()
    assert calls and res.ok and res.changed


async def test_no_pip_when_nothing_missing(repos, monkeypatch):
    dev, _ = repos
    push_change(dev)
    calls = fake_pip(monkeypatch)
    res = await maintenance.update_code()
    assert not calls and res.ok and res.changed


async def test_pip_failure_keeps_old_bot(repos, monkeypatch):
    dev, _ = repos
    push_change(dev, "requirements.txt", "ei-tallaista-pakettia-ole\n")
    fake_pip(monkeypatch, ok=False, installs=False)
    res = await maintenance.update_code()
    assert not res.ok and "pip install epäonnistui" in res.text and "vanha versio jää päälle" in res.text


async def test_ensure_requirements_nothing_to_do(repos, monkeypatch):
    calls = fake_pip(monkeypatch)
    assert await maintenance.ensure_requirements() == (True, None)
    assert not calls


def test_successor_does_not_inherit_settings_read_from_files(monkeypatch, tmp_path):
    """Uusi kopio lukee asetukset itse: vanhan asetustiedoston DB_PATH ei saa jäädä voimaan (20.12.2026).

    Myös silloin, kun tämä botti peri vanhat arvot jo omalta edeltäjältään (vanhan version uudelleenkäynnistys).
    """
    (tmp_path / "asetukset.env").write_text("DB_PATH=data/lakeusbot.sqlite3\nCLUB_WEEK_HOUR=20\n")
    monkeypatch.setattr(maintenance, "REPO_DIR", tmp_path)
    monkeypatch.setenv("DB_PATH", "data/test2.sqlite3")      # peritty edeltäjältä
    monkeypatch.setenv("MUU_MUUTTUJA", "pysyy")
    maintenance.remember_start_env()
    monkeypatch.setenv("CLUB_WEEK_HOUR", "20")               # kuten load_dotenv tässä prosessissa
    env = maintenance.successor_env()
    assert "DB_PATH" not in env and "CLUB_WEEK_HOUR" not in env
    assert env["MUU_MUUTTUJA"] == "pysyy" and env.get("PATH") == os.environ.get("PATH")


def test_restart_exit_code(monkeypatch):
    """systemd ja Windowsin skripti käynnistävät botin itse; muuten botti käynnistää uuden kopion."""
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv(maintenance.SUPERVISOR_ENV, raising=False)
    assert maintenance.restart_exit_code() is None
    monkeypatch.setenv(maintenance.SUPERVISOR_ENV, "1")
    assert maintenance.restart_exit_code() == maintenance.RESTART_EXIT_CODE
    monkeypatch.setenv("INVOCATION_ID", "x")
    assert maintenance.restart_exit_code() == 1


def test_windows_script_matches_bot():
    script = (maintenance.REPO_DIR / "windows" / "run_lakeusbot.ps1").read_bytes().decode("ascii")
    assert f"$env:{maintenance.SUPERVISOR_ENV} = '1'" in script
    assert f"$RestartCode = {maintenance.RESTART_EXIT_CODE}" in script
