"""Jakaa vanhan .env-tiedoston kahteen osaan.

    python scripts/jaa_env.py

- Salaisuudet (tokenit, salasanat, alennuskoodit; lista lakeusbot/config.py: SECRET_KEYS)
  siirretään tiedostoon .secrets/salaisuudet.env. Kansio on .gitignoressa.
- Muut asetukset jäävät .env-tiedostoon. Niissä ei ole enää mitään salaista, joten ne voi
  lähettää Claudelle, joka siirtää ne gitissä olevaan asetukset.env-tiedostoon.
- Alkuperäinen .env tallennetaan varmuuskopioksi .secrets/env-varmuuskopio.env.

Skripti ei koske tiedostoon, jos .secrets/salaisuudet.env on jo olemassa (ei ylikirjoiteta).
Botti toimii koko ajan: se lukee molemmat tiedostot.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lakeusbot.config import SECRET_KEYS, SECRETS_FILE  # noqa: E402


def split(lines: list[str]) -> tuple[list[str], list[str]]:
    """(.env:iin jäävät rivit, salaisuusrivit). Myös kommentoidut salaisuusrivit (esim. vanha
    salasana #-merkin takana) siirretään. Muut kommentit ja tyhjät rivit jäävät .env:iin."""
    keep, secret = [], []
    for line in lines:
        key = line.split("=", 1)[0].strip().lstrip("#").strip().removeprefix("export ").strip()
        if "=" in line and key in SECRET_KEYS:
            secret.append(line)
        else:
            keep.append(line)
    return keep, secret


def main(root: Path = Path(".")) -> int:
    env, secrets = root / ".env", root / SECRETS_FILE
    if not env.is_file():
        print("Tiedostoa .env ei löydy. Aja skripti botin kansiossa.")
        return 1
    if secrets.exists():
        print(f"{secrets} on jo olemassa, joten mitään ei muutettu.")
        return 1
    keep, secret = split(env.read_text(encoding="utf-8").splitlines())
    secrets.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(env, secrets.parent / "env-varmuuskopio.env")
    secrets.write_text("# Botin salaisuudet (siirretty .env-tiedostosta). Ei gittiin.\n" + "\n".join(secret) + "\n",
                       encoding="utf-8")
    env.write_text("\n".join(keep) + "\n", encoding="utf-8")
    names = [line.split("=", 1)[0].strip() for line in secret]
    print(f"Siirretty {len(secret)} salaisuutta tiedostoon {secrets}: {', '.join(names) or '-'}")
    print("Varmuuskopio: .secrets/env-varmuuskopio.env")
    print(".env sisältää nyt vain tavalliset asetukset. Lähetä sen sisältö Claudelle asetukset.env-tiedostoa varten.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
