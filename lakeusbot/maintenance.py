"""Botin ylläpito Discordista: koodin päivitys (git pull) ja uudelleenkäynnistys.

Käyttö: komento `/botti` (vain palvelimen ylläpitäjille, ks. cogs/admin.py).

Päivitys:
1. `git pull --ff-only` botin kansiossa. Jos koneella on omia muutoksia gitin
   seuraamiin tiedostoihin, pull keskeytyy eikä mitään muuteta.
2. Jos `requirements.txt` muuttui, ajetaan `pip install -r requirements.txt`.
3. Uusi koodi tarkistetaan erillisessä Python-prosessissa (kaikki moduulit
   importataan). Jos tarkistus epäonnistuu, bottia EI käynnistetä uudelleen,
   jolloin vanha versio jää pyörimään.

Uudelleenkäynnistys:
- systemd-palvelussa (Linux) botti vain sammuu virhekoodilla 1, ja systemd
  käynnistää sen uudelleen (`Restart=on-failure`).
- Muuten (esim. Windows, botti käynnistetty komentoikkunasta, ssh:lla tai
  ajastetulla tehtävällä) botti käynnistää itsestään uuden kopion ja sammuu.
  Uusi kopio odottaa, että vanha vapauttaa lukon (instance_lock), joten
  kahta bottia ei ole koskaan yhtä aikaa käynnissä. Windowsissa uusi botti
  aukeaa omaan komentoikkunaansa; lokit ovat aina myös data/logs/lakeusbot.log.
"""
from __future__ import annotations

import asyncio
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

# Uusi koodi tarkistetaan importtaamalla nämä (bot.py tuo loput komentomoduulit listana).
CHECK_CODE = (
    "import importlib, lakeusbot.__main__, lakeusbot.bot as b\n"
    "for m in b.EXTENSIONS: importlib.import_module(m)\n"
)


@dataclass
class CmdResult:
    ok: bool
    output: str


async def run(args: list[str], timeout: float = 300) -> CmdResult:
    """Ajaa komennon botin kansiossa ja palauttaa onnistumisen ja tulosteen."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=REPO_DIR, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL,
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


@dataclass
class UpdateResult:
    ok: bool            # False: jokin vaihe epäonnistui, älä käynnistä uudelleen
    changed: bool       # True: koodi muuttui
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
    if new == old:
        return UpdateResult(True, False, old, new, f"Ei uutta koodia (versio {new}).")

    lines = [f"Koodi päivitetty {old} → {new}."]
    log_res = await run(["git", "log", "--oneline", "--no-decorate", f"{old}..{new}"], timeout=15)
    if log_res.ok and log_res.output:
        commits = log_res.output.splitlines()
        lines.append("\n".join(f"• {c}" for c in commits[:10]) + (f"\n• … (+{len(commits) - 10})" if len(commits) > 10 else ""))

    diff = await run(["git", "diff", "--name-only", old, new], timeout=15)
    if diff.ok and "requirements.txt" in diff.output.split():
        pip = await run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"], timeout=600)
        if not pip.ok:
            lines.append(f"pip install epäonnistui:\n{pip.output[-800:]}")
            return UpdateResult(False, True, old, new, "\n".join(lines))
        lines.append("Riippuvuudet päivitetty (pip install -r requirements.txt).")

    check = await run([sys.executable, "-c", CHECK_CODE], timeout=120)
    if not check.ok:
        lines.append(f"Uusi koodi ei käynnisty, joten vanha versio jää päälle:\n{check.output[-800:]}")
        return UpdateResult(False, True, old, new, "\n".join(lines))
    return UpdateResult(True, True, old, new, "\n".join(lines))


def under_systemd() -> bool:
    """systemd asettaa palvelulle INVOCATION_ID-muuttujan."""
    return bool(os.environ.get("INVOCATION_ID"))


def successor_command(argv: list[str] | None = None) -> list[str]:
    """Komento, jolla uusi kopio käynnistetään samoilla valinnoilla kuin nykyinen."""
    args = [a for a in (sys.argv[1:] if argv is None else argv) if a != WAIT_FLAG]
    return [sys.executable, "-m", "lakeusbot", *args, WAIT_FLAG]


def spawn_successor() -> None:
    """Käynnistää uuden botin, joka jää eloon, kun tämä prosessi sammuu.

    Työkansio pysyy samana, koska asetustiedostot ja data/ luetaan siitä."""
    cmd = successor_command()
    log.info("Käynnistetään uusi botti: %s", " ".join(cmd))
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NEW_PROCESS_GROUP
        breakaway = 0x01000000   # CREATE_BREAKAWAY_FROM_JOB: ssh-yhteyden sulkeminen ei kaada uutta bottia
        try:
            subprocess.Popen(cmd, cwd=os.getcwd(), creationflags=flags | breakaway, close_fds=True)
        except OSError:   # jos työobjekti ei salli irrottamista
            subprocess.Popen(cmd, cwd=os.getcwd(), creationflags=flags, close_fds=True)
    else:
        subprocess.Popen(cmd, cwd=os.getcwd(), start_new_session=True, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
