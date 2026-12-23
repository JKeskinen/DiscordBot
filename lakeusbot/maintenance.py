"""Botin ylläpito Discordista: koodin päivitys (git pull) ja uudelleenkäynnistys.

Käyttö: komento `/botti` (vain palvelimen ylläpitäjille, ks. cogs/admin.py).

Päivitys:
1. `git pull --ff-only` botin kansiossa. Jos koneella on omia muutoksia gitin
   seuraamiin tiedostoihin, pull keskeytyy eikä mitään muuteta.
2. Riippuvuudet: jos `requirements.txt` muuttui tai jokin siinä mainittu paketti
   puuttuu koneelta (tai on liian vanha), ajetaan `pip install -r requirements.txt`
   samalla Pythonilla, jolla botti pyörii. Sama tarkistus tehdään myös pelkässä
   uudelleenkäynnistyksessä ja botin käynnistyessä (ks. __main__.py).
3. Uusi koodi tarkistetaan erillisessä Python-prosessissa (kaikki moduulit
   importataan). Jos tarkistus epäonnistuu, bottia EI käynnistetä uudelleen,
   jolloin vanha versio jää pyörimään.

Uudelleenkäynnistys:
- systemd-palvelussa (Linux) botti vain sammuu virhekoodilla 1, ja systemd
  käynnistää sen uudelleen (`Restart=on-failure`).
- Windowsin käynnistysskriptin alla (windows/run_lakeusbot.ps1) botti sammuu
  koodilla 75, ja skripti käynnistää sen heti uudelleen.
- Muuten (esim. Windows, botti käynnistetty komentoikkunasta, ssh:lla tai
  ajastetulla tehtävällä) botti käynnistää itsestään uuden kopion ja sammuu.
  Uusi kopio odottaa, että vanha vapauttaa lukon (instance_lock), joten
  kahta bottia ei ole koskaan yhtä aikaa käynnissä. Windowsissa uusi botti
  aukeaa omaan komentoikkunaansa; lokit ovat aina myös data/logs/lakeusbot.log.
"""
from __future__ import annotations

import asyncio
import importlib
import importlib.metadata
import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

# Botin kansio (se, jossa .git, requirements.txt ja asetukset.env ovat).
REPO_DIR = Path(__file__).resolve().parent.parent

# Komentoriviltä annettava valinta, jolla uusi kopio odottaa vanhan sammumista.
WAIT_FLAG = "--odota-lukkoa"

# Uusi koodi tarkistetaan ajamalla botin käynnistys ilman Discord-yhteyttä (bot.check_start).
CHECK_CODE = "import lakeusbot.__main__, lakeusbot.bot as b; b.check_start()"


@dataclass
class CmdResult:
    ok: bool
    output: str


async def run(args: list[str], timeout: float = 300, env: dict[str, str] | None = None) -> CmdResult:
    """Ajaa komennon botin kansiossa ja palauttaa onnistumisen ja tulosteen (env: ympäristö, oletus botin oma)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=REPO_DIR, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL, env=env,
        )
    except OSError as exc:   # esim. git puuttuu PATHista
        return CmdResult(False, f"{args[0]}: {exc}")
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return CmdResult(False, f"{' '.join(args)}: aikakatkaisu ({timeout:.0f} s)")
    return CmdResult(proc.returncode == 0, out.decode("utf-8", "replace").strip())


async def git_head() -> str:
    """Nykyisen version lyhyt tunniste (commit), tai '?' jos git ei toimi."""
    res = await run(["git", "rev-parse", "--short", "HEAD"], timeout=15)
    return res.output if res.ok else "?"


def _git_sync(*args: str) -> str | None:
    try:
        res = subprocess.run(["git", *args], cwd=REPO_DIR, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


# "Merge pull request #63 from …" (tavallinen yhdistäminen) tai "Otsikko (#63)" (squash).
_PR_RE = re.compile(r"^Merge pull request #(\d+)|\(#(\d+)\)$")


def version_from_subjects(subjects: list[str]) -> str | None:
    """Versionumero 1.<PR> viimeisimmästä mainiin yhdistetystä pull requestista.

    `subjects` on commitien otsikot uusin ensin (git log --first-parent)."""
    for subject in subjects:
        if m := _PR_RE.search(subject.strip()):
            return f"1.{m.group(1) or m.group(2)}"
    return None


def version_sync() -> str:
    """Botin versio, esim. "1.63 (a1b2c3d)". Luetaan gitistä käynnistyksessä."""
    commit = _git_sync("rev-parse", "--short", "HEAD") or "?"
    log_out = _git_sync("log", "--first-parent", "--format=%s", "-100") or ""
    number = version_from_subjects(log_out.splitlines())
    return f"{number} ({commit})" if number else commit


REQUIREMENTS = "requirements.txt"
PIP_ARGS = ["-m", "pip", "install", "--disable-pip-version-check", "-r", REQUIREMENTS]
_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def missing_requirements(path: Path | None = None) -> list[str]:
    """requirements.txt:n rivit, joita ei ole asennettu (tai versio ei kelpaa).

    Tarkistus on nopea eikä käytä verkkoa: asennetut paketit luetaan Pythonin
    omasta pakettiluettelosta. Versiovaatimukset tarkistetaan, jos `packaging`
    on asennettu; muuten tarkistetaan vain, että paketti on olemassa."""
    path = path or REPO_DIR / REQUIREMENTS
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    try:
        from packaging.requirements import InvalidRequirement, Requirement
    except ImportError:   # pragma: no cover - packaging on lähes aina asennettu
        Requirement = None
    missing = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        if Requirement is not None:
            try:
                req = Requirement(line)
            except InvalidRequirement:
                continue
            if req.marker is not None and not req.marker.evaluate():
                continue
            name, spec = req.name, req.specifier
        else:
            m = _NAME_RE.match(line)
            if not m:
                continue
            name, spec = m.group(1), None
        try:
            installed = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            missing.append(line)
            continue
        if spec and not spec.contains(installed, prereleases=True):
            missing.append(line)
    return missing


async def pip_install() -> CmdResult:
    """pip install -r requirements.txt samalla Pythonilla, jolla botti pyörii."""
    return await run([sys.executable, *PIP_ARGS], timeout=600)


def pip_install_sync() -> CmdResult:
    """Sama kuin pip_install, käynnistyksessä ennen kuin asyncio on käytössä."""
    try:
        res = subprocess.run([sys.executable, *PIP_ARGS], cwd=REPO_DIR, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        return CmdResult(False, str(exc))
    return CmdResult(res.returncode == 0, (res.stdout + res.stderr).strip())


async def ensure_requirements(force: bool = False) -> tuple[bool, str | None]:
    """Asentaa riippuvuudet, jos jotain puuttuu (tai force). Palauttaa (ok, selostus);
    selostus on None, jos mitään ei tarvinnut tehdä."""
    missing = missing_requirements()
    if not (force or missing):
        return True, None
    pip = await pip_install()
    if not pip.ok:
        return False, f"pip install epäonnistui:\n{pip.output[-800:]}"
    importlib.invalidate_caches()
    still = missing_requirements()
    if still:
        return False, "pip install ajettiin, mutta nämä puuttuvat yhä: " + ", ".join(still)
    what = f" (asennettiin: {', '.join(missing)})" if missing else ""
    return True, f"Riippuvuudet päivitetty (pip install -r requirements.txt){what}."


@dataclass
class UpdateResult:
    ok: bool            # False: jokin vaihe epäonnistui, älä käynnistä uudelleen
    changed: bool       # True: koodi tai riippuvuudet muuttuivat (uudelleenkäynnistys tarpeen)
    old: str
    new: str
    text: str           # selostus ylläpitäjälle


async def update_code() -> UpdateResult:
    """git pull, tarvittaessa pip install ja uuden koodin tarkistus."""
    old = await git_head()
    pull = await run(["git", "pull", "--ff-only"], timeout=120)
    if not pull.ok:
        return UpdateResult(False, False, old, old, f"git pull epäonnistui:\n{pull.output}")
    new = await git_head()
    lines: list[str] = []
    req_changed = False
    if new == old:
        lines.append(f"Ei uutta koodia (versio {new}).")
    else:
        lines.append(f"Koodi päivitetty {old} → {new}.")
        log_res = await run(["git", "log", "--oneline", "--no-decorate", f"{old}..{new}"], timeout=15)
        if log_res.ok and log_res.output:
            commits = log_res.output.splitlines()
            lines.append("\n".join(f"• {c}" for c in commits[:10]) + (f"\n• … (+{len(commits) - 10})" if len(commits) > 10 else ""))
        diff = await run(["git", "diff", "--name-only", old, new], timeout=15)
        req_changed = diff.ok and REQUIREMENTS in diff.output.split()

    # Riippuvuudet asennetaan aina, kun jotain puuttuu: myös silloin, kun koodi
    # on haettu aiemmin käsin (git pull) eikä pip installia ole ajettu.
    deps_ok, deps_text = await ensure_requirements(force=req_changed)
    if deps_text:
        lines.append(deps_text)
    if not deps_ok:
        lines.append("Bottia ei käynnistetä uudelleen, joten vanha versio jää päälle.")
        return UpdateResult(False, new != old, old, new, "\n".join(lines))
    changed = new != old or deps_text is not None
    if not changed:
        return UpdateResult(True, False, old, new, "\n".join(lines))

    # Sama ympäristö kuin uudella kopiolla: päivityksessä muuttunut asetus on mukana tarkistuksessa.
    check = await run([sys.executable, "-c", CHECK_CODE], timeout=120, env=successor_env())
    if not check.ok:
        lines.append(f"Uusi koodi ei käynnisty, joten vanha versio jää päälle:\n{check.output[-800:]}")
        return UpdateResult(False, True, old, new, "\n".join(lines))
    return UpdateResult(True, True, old, new, "\n".join(lines))


def under_systemd() -> bool:
    """systemd asettaa palvelulle INVOCATION_ID-muuttujan."""
    return bool(os.environ.get("INVOCATION_ID"))


SUPERVISOR_ENV = "LAKEUSBOT_SUPERVISOR"   # windows/run_lakeusbot.ps1 asettaa
RESTART_EXIT_CODE = 75                    # sama luku skriptissä: käynnistä heti uudelleen


def restart_exit_code() -> int | None:
    """Koodi, jolla botti sammuu, kun joku muu käynnistää sen uudelleen. None: botti käynnistää uuden itse."""
    if under_systemd():
        return 1
    if os.environ.get(SUPERVISOR_ENV):
        return RESTART_EXIT_CODE
    return None


def successor_command(argv: list[str] | None = None) -> list[str]:
    """Komento, jolla uusi kopio käynnistetään samoilla valinnoilla kuin nykyinen."""
    args = [a for a in (sys.argv[1:] if argv is None else argv) if a != WAIT_FLAG]
    return [sys.executable, "-m", "lakeusbot", *args, WAIT_FLAG]


_START_ENV: dict[str, str] | None = None


def remember_start_env() -> None:
    """Tallettaa ympäristömuuttujat ennen kuin .env-tiedostot luetaan.

    load_dotenv kirjoittaa asetukset prosessin ympäristöön, ja uusi kopio perisi ne. Silloin
    päivityksessä muuttunut asetus (esim. DB_PATH 20.12.2026) ei tulisi voimaan, koska vanha arvo
    on jo ympäristössä ja voittaa tiedoston. Uusi kopio saa siksi käynnistyksen aikaisen ympäristön.
    """
    global _START_ENV
    _START_ENV = dict(os.environ)


SETTINGS_FILES = (".env", ".secrets/salaisuudet.env", "asetukset.env")   # ks. config.load_settings


def successor_env(files: tuple[str, ...] = SETTINGS_FILES) -> dict[str, str]:
    """Uuden kopion ympäristö: käynnistyksen aikainen ympäristö ilman asetustiedostoissa olevia avaimia.

    Avaimet poistetaan, jotta uusi kopio lukee ne tiedostoista uudelleen. Pelkkä käynnistyksen
    aikainen ympäristö ei riitä: jos tämä botti käynnistyi vanhan version uudelleenkäynnistyksestä,
    se peri jo silloin vanhat asetukset ympäristöönsä.
    """
    from dotenv import dotenv_values

    env = dict(_START_ENV if _START_ENV is not None else os.environ)
    for name in files:
        path = REPO_DIR / name
        if path.is_file():
            for key in dotenv_values(path):
                env.pop(key, None)
    return env


def spawn_successor() -> None:
    """Käynnistää uuden botin, joka jää eloon, kun tämä prosessi sammuu.

    Työkansio pysyy samana, koska asetustiedostot ja data/ luetaan siitä."""
    cmd = successor_command()
    log.info("Käynnistetään uusi botti: %s", " ".join(cmd))
    env = successor_env()
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
        breakaway = 0x01000000   # CREATE_BREAKAWAY_FROM_JOB: ssh-yhteyden sulkeminen ei kaada uutta bottia
        try:
            subprocess.Popen(cmd, cwd=os.getcwd(), creationflags=flags | breakaway, close_fds=True, env=env)
        except OSError:   # jos työobjekti ei salli irrottamista
            subprocess.Popen(cmd, cwd=os.getcwd(), creationflags=flags, close_fds=True, env=env)
    else:
        subprocess.Popen(cmd, cwd=os.getcwd(), start_new_session=True, close_fds=True, env=env,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
