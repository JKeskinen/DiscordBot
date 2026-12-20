"""PDGA:n hyväksymät kiekot.

PDGA julkaisee listan kaikista hyväksytyistä kiekoista CSV-tiedostona. Botti
lataa sen kerran vuorokaudessa tietokantaan, jolloin /kiekko-haku on välitön
ja uudet kiekot voidaan ilmoittaa Discordiin.

Kiekon kuva haetaan tarvittaessa kiekon omalta PDGA-sivulta (`og:image`).
PDGA ei julkaise lentonumeroita, joten ne ylläpidetään itse komennolla
`/lentonumerot` (tallentuu tietokantaan).
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from .http import FetchError, HttpClient

CSV_URL = "https://www.pdga.com/technical-standards/equipment-certification/discs/export"
DETAIL_BASE = "https://www.pdga.com/technical-standards/equipment-certification/discs"


@dataclass
class Disc:
    cert_number: str          # PDGA:n sertifikaattinumero, yksilöi kiekon
    manufacturer: str
    model: str
    approved: str             # hyväksymispäivä PDGA:n muodossa, esim. "Nov 30, 2026"
    max_weight_g: str = ""
    diameter_cm: str = ""
    height_cm: str = ""
    rim_depth_cm: str = ""
    inside_rim_diameter_cm: str = ""
    rim_thickness_cm: str = ""
    rim_ratio_pct: str = ""
    flexibility_kg: str = ""
    disc_class: str = ""
    last_year: str = ""

    @property
    def detail_url(self) -> str:
        return f"{DETAIL_BASE}/{slugify(self.model)}"


def slugify(model: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")


def parse_discs_csv(text: str) -> list[Disc]:
    """Muuttaa PDGA:n CSV-tiedoston listaksi kiekkoja.

    PDGA:n listassa sama sertifikaattinumero voi esiintyä kahdesti (esim. kiekko
    on nimetty uudelleen). Silloin pidetään viimeinen rivi, koska se on uusin.
    """
    discs: dict[str, Disc] = {}
    for row in csv.DictReader(io.StringIO(text)):
        model = (row.get("Disc Model") or "").strip()
        manu = (row.get("Manufacturer / Distributor") or "").strip()
        cert = (row.get("Certification Number") or "").strip()
        if not model:
            continue
        cert = cert or f"{manu}|{model}"
        discs[cert] = (
            Disc(
                cert_number=cert,
                manufacturer=manu,
                model=model,
                approved=(row.get("Approved Date") or "").strip(),
                max_weight_g=(row.get("Max Weight (gr)") or "").strip(),
                diameter_cm=(row.get("Diameter (cm)") or "").strip(),
                height_cm=(row.get("Height (cm)") or "").strip(),
                rim_depth_cm=(row.get("Rim Depth (cm)") or "").strip(),
                inside_rim_diameter_cm=(row.get("Inside Rim Diameter (cm)") or "").strip(),
                rim_thickness_cm=(row.get("Rim Thickness (cm)") or "").strip(),
                rim_ratio_pct=(row.get("Rim Depth / Diameter Ratio (%)") or "").strip(),
                flexibility_kg=(row.get("Flexibility (kg)") or "").strip(),
                disc_class=(row.get("Class") or "").strip(),
                last_year=(row.get("Last Year Production") or "").strip(),
            )
        )
    return list(discs.values())


async def fetch_discs(http: HttpClient) -> list[Disc]:
    # Yksi yritys: PDGA:han saa hakea vain kerran päivässä (yhteysvirheen jälkeen jobs.py yrittää tunnin päästä).
    return parse_discs_csv(await http.get_text(CSV_URL, timeout=60, retries=1))


def parse_image_url(text: str) -> str | None:
    soup = BeautifulSoup(text, "html.parser")
    og = soup.find("meta", attrs={"property": "og:image"})
    if og and og.get("content"):
        src = og["content"].strip()
        return "https:" + src if src.startswith("//") else src
    return None


async def fetch_image_url(http: HttpClient, disc: Disc) -> str | None:
    try:
        return parse_image_url(await http.get_text(disc.detail_url, timeout=15, retries=1))   # PDGA: ei uusintoja
    except FetchError:
        return None
