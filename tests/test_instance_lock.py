"""Kaksi bottia ei voi olla käynnissä saman tietokannan päällä."""
import subprocess
import sys

import pytest


from lakeusbot import instance_lock

def test_second_lock_fails_in_other_process(tmp_path):
    db = tmp_path / "botti.sqlite3"
    handle = instance_lock.acquire(db)
    try:
        code = (
            "import sys; from pathlib import Path; from lakeusbot import instance_lock\n"
            "try:\n    instance_lock.acquire(Path(sys.argv[1]))\nexcept instance_lock.AlreadyRunning:\n    sys.exit(3)\n"
        )
        result = subprocess.run([sys.executable, "-c", code, str(db)])
        assert result.returncode == 3
    finally:
        handle.close()

def test_lock_released_after_close(tmp_path):
    db = tmp_path / "botti.sqlite3"
    instance_lock.acquire(db).close()
    instance_lock.acquire(db).close()   # vapautunut lukko saadaan uudelleen

def test_different_databases_do_not_block(tmp_path):
    a = instance_lock.acquire(tmp_path / "a.sqlite3")
    b = instance_lock.acquire(tmp_path / "b.sqlite3")
    a.close(); b.close()


HOLD = (
    "import sys, time; from pathlib import Path; from lakeusbot import instance_lock\n"
    "try:\n    h = instance_lock.acquire_instance(lock_path=Path(sys.argv[1]))\n"
    "except instance_lock.AlreadyRunning:\n    sys.exit(3)\n"
    "print('ok', flush=True); time.sleep(float(sys.argv[2]))\n"
)


def test_instance_lock_ignores_database_name(tmp_path):
    """20.12.2026: tietokannan nimi vaihtui ja kaksi bottia pääsi käyntiin. Kiinteä lukko estää sen."""
    lock = tmp_path / "botti.lock"
    first = instance_lock.acquire_instance(lock_path=lock)
    try:
        result = subprocess.run([sys.executable, "-c", HOLD, str(lock), "0"])
        assert result.returncode == 3
    finally:
        first.close()
    assert subprocess.run([sys.executable, "-c", HOLD, str(lock), "0"]).returncode == 0


def test_instance_lock_waits_for_old_bot(tmp_path):
    lock = tmp_path / "botti.lock"
    old = subprocess.Popen([sys.executable, "-c", HOLD, str(lock), "1.0"], stdout=subprocess.PIPE, text=True)
    assert old.stdout.readline().strip() == "ok"
    try:
        with pytest.raises(instance_lock.AlreadyRunning):
            instance_lock.acquire_instance(lock_path=lock)
        instance_lock.acquire_instance(wait=10, lock_path=lock, interval=0.1).close()
    finally:
        old.wait()


def test_database_locks_block_old_version_bot(tmp_path):
    """Vanhan version botti lukitsee vain <tietokanta>.lock-tiedoston: sekin estää uuden ja päinvastoin."""
    new_db, legacy = tmp_path / "lakeusbot.sqlite3", tmp_path / "test2.sqlite3"
    old = instance_lock.acquire(legacy)
    try:
        with pytest.raises(instance_lock.AlreadyRunning):
            instance_lock.acquire_databases([new_db, legacy])
        new_handle = instance_lock.acquire(new_db)      # epäonnistunut yritys vapautti jo saadun lukon
        new_handle.close()
    finally:
        old.close()
    held = instance_lock.InstanceLock(instance_lock.acquire_databases([new_db, legacy, new_db]))
    try:
        with pytest.raises(instance_lock.AlreadyRunning):
            instance_lock.acquire(legacy)
    finally:
        held.close()
    instance_lock.acquire(legacy).close()


def test_memory_database_takes_no_database_locks(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    instance_lock.InstanceLock(instance_lock.acquire_databases([":memory:"])).close()
    assert not list(tmp_path.iterdir())
