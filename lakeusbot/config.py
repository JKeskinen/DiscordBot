"""Botin asetukset.

Kaikki asetukset luetaan ympäristömuuttujista. Paikallisesti ne kirjoitetaan
`.env`-tiedostoon (mallina `.env.example`), joka ladataan automaattisesti.

Jos haluat lisätä uuden asetuksen:
1. lisää kenttä `Config`-luokkaan,
2. lue se `Config.load()`-metodissa,
3. lisää rivi `.env.example`-tiedostoon selityksen kanssa.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# Lyhenteet, joita /viikkarit- ja /tulokset-komennot ymmärtävät.
# Arvo on lista Metrixin maakuntanimiä. Tyhjä lista tarkoittaa koko Suomea.
REGIONS: dict[str, list[str]] = {
    "ep": ["Etelä-Pohjanmaa"],
    "pohj": ["Pohjanmaa"],
    "kp": ["Keski-Pohjanmaa"],
    "ks": ["Keski-Suomi"],
    "pirk": ["Pirkanmaa"],
    "sata": ["Satakunta"],
    "mk": ["Etelä-Pohjanmaa", "Pohjanmaa", "Keski-Pohjanmaa", "Keski-Suomi", "Pirkanmaa", "Satakunta"],
    "suomi": [],
}
REGION_LABELS: dict[str, str] = {
    "ep": "Etelä-Pohjanmaa",
    "pohj": "Pohjanmaa",
    "kp": "Keski-Pohjanmaa",
    "ks": "Keski-Suomi",
    "pirk": "Pirkanmaa",
    "sata": "Satakunta",
    "mk": "Lähimaakunnat",
    "suomi": "Koko Suomi",
}


def _int(name: str, default: int | None = None) -> int | None:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "kyllä", "on"}


@dataclass(frozen=True)
class Channels:
    """Kanavat (tai ketjut), joihin botti postaa automaattiset ilmoitukset.

    Nämä ovat oletusarvoja. Palvelimen ylläpitäjä voi vaihtaa niitä
    Discordissa komennolla `/asetukset kanava`, jolloin tietokannan arvo voittaa.
    """

    pdga: int | None = None        # uudet PDGA-kisat
    weekly: int | None = None      # uudet viikko- ja parikisat
    results: int | None = None     # viikkareiden tulokset ja seuramenestykset
    spots: int | None = None       # "paikat vähissä" -hälytykset
    discs: int | None = None       # uudet PDGA-hyväksytyt kiekot


@dataclass(frozen=True)
class Config:
    token: str
    guild_id: int | None
    channels: Channels
    db_path: Path
    home_region: str                     # oma maakunta, esim. Etelä-Pohjanmaa
    club_name: str                       # seura, jonka menestystä seurataan
    country: str
    timezone: ZoneInfo
    # Aikataulut minuutteina
    scrape_interval_min: int = 180
    digest_hour: int = 7          # päivittäisen koosteen kellonaika (tunnit)
    digest_minute: int = 0
    details_interval_min: int = 30
    results_interval_min: int = 60
    discs_interval_min: int = 24 * 60
    # Hakujen laajuus päivinä
    pdga_lookahead_days: int = 365
    area_lookahead_days: int = 60
    finland_lookahead_days: int = 14
    announce_on_first_run: bool = False
    metrix_cookie: str = field(default="", repr=False)
    metrix_email: str = field(default="", repr=False)
    metrix_password: str = field(default="", repr=False)
    pdga_api_user: str = field(default="", repr=False)
    pdga_api_password: str = field(default="", repr=False)

    @classmethod
    def load(cls, env_file: str | os.PathLike | None = None, require_token: bool = True) -> "Config":
        load_dotenv(env_file)
        token = os.environ.get("DISCORD_TOKEN", "").strip()
        if require_token and not token:
            raise SystemExit("DISCORD_TOKEN puuttuu. Lisää se .env-tiedostoon (katso .env.example).")
        return cls(
            token=token,
            guild_id=_int("DISCORD_GUILD_ID"),
            channels=Channels(
                pdga=_int("CHANNEL_PDGA"),
                weekly=_int("CHANNEL_WEEKLY"),
                results=_int("CHANNEL_RESULTS"),
                spots=_int("CHANNEL_SPOTS"),
                discs=_int("CHANNEL_DISCS"),
            ),
            db_path=Path(os.environ.get("DB_PATH", "data/lakeusbot.sqlite3")),
            home_region=os.environ.get("HOME_REGION", "Etelä-Pohjanmaa").strip(),
            club_name=os.environ.get("CLUB_NAME", "Lakeus Disc Golf").strip(),
            country=os.environ.get("COUNTRY", "FI").strip(),
            timezone=ZoneInfo(os.environ.get("TZ_NAME", "Europe/Helsinki")),
            scrape_interval_min=_int("SCRAPE_INTERVAL_MIN", 180),
            digest_hour=_int("DAILY_DIGEST_HOUR", 7),
            digest_minute=_int("DAILY_DIGEST_MINUTE", 0),
            details_interval_min=_int("DETAILS_INTERVAL_MIN", 30),
            results_interval_min=_int("RESULTS_INTERVAL_MIN", 60),
            discs_interval_min=_int("DISCS_INTERVAL_MIN", 24 * 60),
            pdga_lookahead_days=_int("PDGA_LOOKAHEAD_DAYS", 365),
            area_lookahead_days=_int("AREA_LOOKAHEAD_DAYS", 60),
            finland_lookahead_days=_int("FINLAND_LOOKAHEAD_DAYS", 14),
            announce_on_first_run=_bool("ANNOUNCE_ON_FIRST_RUN", False),
            metrix_cookie=os.environ.get("METRIX_COOKIE", "").strip(),
            metrix_email=os.environ.get("METRIX_EMAIL", "").strip(),
            metrix_password=os.environ.get("METRIX_PASSWORD", ""),
            pdga_api_user=os.environ.get("PDGA_API_USER", "").strip(),
            pdga_api_password=os.environ.get("PDGA_API_PASSWORD", ""),
        )

    @property
    def watched_regions(self) -> list[str]:
        """Maakunnat, joiden kaikki kisat haetaan (lähimaakunnat)."""
        regions = list(REGIONS["mk"])
        if self.home_region not in regions:
            regions.insert(0, self.home_region)
        return regions
