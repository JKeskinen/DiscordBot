"""Kaksi bottia ei voi olla käynnissä saman tietokannan päällä."""
import subprocess
import sys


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
