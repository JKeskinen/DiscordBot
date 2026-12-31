"""Uuden nettisivuston tiedot Google-taulukkoon LakeusSiteData (Google Sheets API v4, palvelutili).

Botti kirjoittaa taulukkoon, ja nettisivu lukee sen Apps Scriptin kautta. Botti ei siis koske
sivuston koodiin eikä gitiin. Kirjautuminen samalla palvelutilillä kuin kisakalenteri
(GOOGLE_SERVICE_ACCOUNT_FILE). Taulukko jaetaan palvelutilille muokkausoikeudella, ja Google
Cloud -projektissa pitää olla käytössä Google Sheets API. Ohje: docs/SIVUSTO.md.

Säännöt:
    - arvot kirjoitetaan RAW-muodossa: "="-alkuinen teksti ei muutu kaavaksi eikä päivä päivämääräksi
    - sarakkeet haetaan otsikkorivin nimillä, joten sarakkeiden järjestystä saa muuttaa
    - koko välilehden korvaus tehdään yhdellä kirjoituksella: vanhat ylijäävät rivit tyhjenevät samalla,
      joten sivu ei näe tyhjää tai puolikasta välilehteä
    - hallituksen omistamiin riveihin ja kenttiin ei kosketa

Rivien sisältö tehdään tiedostossa site_data.py, ajastus ja kytkennät tiedostossa cogs/site.py.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

import aiohttp

log = logging.getLogger(__name__)

API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPE = "https://www.googleapis.com/auth/spreadsheets"

# Välilehdet ja niiltä vaadittavat sarakkeet (SITE_SPEC v2.0)
STATUS, HOLES, REPORTS, COMPETITIONS, DISCS, VISITORS, PDGA, NAMES = (
    "Tila_ja_Asetukset", "Vaylat", "Raportit", "Kisat", "Loytokiekot", "Kavijat", "PdgaKisat", "Uutisoitavat")
COLUMNS: dict[str, tuple[str, ...]] = {
    STATUS: ("avain", "arvo", "paivitetty", "lahde", "kuvaus"),
    HOLES: ("vayla", "isanta", "logo_tiedosto"),
    REPORTS: ("id", "pvm", "tyyppi", "otsikko", "tiivistelma", "teksti", "kuvat", "tulokset_json", "isanta",
              "metrix_url", "julkaistu"),
    COMPETITIONS: ("metrix_id", "pvm", "loppu_pvm", "kello", "nimi", "kategoria", "rata", "ilmoittautuneet",
                   "maksimi", "paivitetty", "metrix_url"),
    DISCS: ("kiekko_id", "pvm", "valmistaja_malli", "vari", "vayla", "tila"),
    VISITORS: ("jakso", "label", "kavijat", "ennatys", "paivitetty"),
    PDGA: ("metrix_id", "pvm", "loppu_pvm", "kello", "nimi", "taso", "rata", "paikkakunta", "maakunta", "lat", "lon",
           "ilmo_auki", "ilmo_alkaa", "ilmo_paattyy"),
    NAMES: ("nimi", "uutisoidaan"),
}
# Raportin kentät, joita ei muuteta, kun raportti on jo taulukossa: hallitus voi piilottaa raportin tai lisätä kuvia.
REPORT_KEEP = ("kuvat", "julkaistu")
# Merkintä komennon /uutinen muutoksessa: myös REPORT_KEEP-kentät kirjoitetaan, jos ne ovat mukana.
OVERWRITE = "_korvaa"
# Merkintä jonossa: uutinen poistetaan taulukosta (/uutinen muokkaa: → Poista uutinen).
DELETE = "_poista"
GONE = "ei enää taulukossa"


class SiteSyncError(Exception):
    """Taulukon luku tai kirjoitus epäonnistui (avain, oikeudet, rakenne tai verkko)."""


def column_letter(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    out = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


def _cell(value) -> str | int | float:
    """Solun arvo: None tyhjäksi, totuusarvot spekin muotoon TRUE/FALSE, luvut lukuina."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return value if isinstance(value, (int, float)) else str(value)


def _at(row: list, index: int):
    """Rivin solu: Sheets jättää rivin lopun tyhjät solut pois vastauksesta."""
    return row[index] if index < len(row) else ""


class SiteSheet:
    def __init__(self, session: aiohttp.ClientSession, sheet_id: str, key_file: str):
        self._session = session
        self.sheet_id = sheet_id.strip()
        self.key_file = key_file
        self._creds = None

    @property
    def configured(self) -> bool:
        return bool(self.sheet_id and self.key_file and Path(self.key_file).is_file())

    # ------------------------------------------------------------------ #
    # Rajapinta
    # ------------------------------------------------------------------ #
    async def _token(self) -> str:
        if self._creds is None:
            try:
                from google.oauth2 import service_account
            except ImportError as exc:
                raise SiteSyncError("google-auth puuttuu: pip install -r requirements.txt") from exc
            try:
                self._creds = service_account.Credentials.from_service_account_file(self.key_file, scopes=[SCOPE])
            except (OSError, ValueError) as exc:
                raise SiteSyncError(f"Palvelutilin avainta ei voitu lukea ({self.key_file}): {exc}") from exc
        if not self._creds.valid:
            from google.auth.transport.requests import Request

            try:
                await asyncio.to_thread(self._creds.refresh, Request())
            except Exception as exc:  # noqa: BLE001 - google-auth heittää omia virheitään
                raise SiteSyncError(f"Googleen kirjautuminen epäonnistui: {exc}") from exc
        return self._creds.token

    async def _call(self, method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> dict:
        headers = {"Authorization": f"Bearer {await self._token()}"}
        try:
            async with self._session.request(method, f"{API}/{self.sheet_id}{path}", params=params, json=body,
                                             headers=headers, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                data = await resp.json(content_type=None)
                status = resp.status
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise SiteSyncError(f"Google Sheets ei vastannut: {exc or type(exc).__name__}") from exc
        if status >= 400:
            message = (data.get("error") or {}).get("message", "") if isinstance(data, dict) else ""
            hint = (" (onko taulukko jaettu palvelutilille muokkausoikeudella ja Google Sheets API käytössä?)"
                    if status in (403, 404) else "")
            raise SiteSyncError(f"Google Sheets vastasi {status}{hint}: {message or 'virhe'}")
        return data or {}

    async def read(self, tab: str) -> list[list]:
        """Välilehden kaikki rivit (otsikkorivi ensimmäisenä)."""
        data = await self._call("GET", f"/values/{quote(tab)}", params={"valueRenderOption": "UNFORMATTED_VALUE"})
        return data.get("values", [])

    async def write(self, ranges: list[tuple[str, list[list]]]) -> None:
        """Kirjoittaa alueet [("Kisat!A2", rivit), …] yhdellä kutsulla."""
        if ranges:
            await self._call("POST", "/values:batchUpdate", body={
                "valueInputOption": "RAW",
                "data": [{"range": r, "majorDimension": "ROWS", "values": rows} for r, rows in ranges]})

    async def append(self, tab: str, rows: list[list]) -> None:
        """Lisää rivit välilehden loppuun (taulukko kasvaa tarvittaessa)."""
        if rows:
            await self._call("POST", f"/values/{quote(tab + '!A1')}:append",
                             params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                             body={"majorDimension": "ROWS", "values": rows})

    async def _grid(self, tab: str) -> tuple[int, int]:
        """(välilehden numero, rivien määrä tyhjät mukaan lukien)."""
        data = await self._call("GET", "", params={"fields": "sheets.properties(sheetId,title,gridProperties.rowCount)"})
        for sheet in data.get("sheets", []):
            p = sheet.get("properties", {})
            if p.get("title") == tab:
                return p.get("sheetId", 0), p.get("gridProperties", {}).get("rowCount", 0)
        raise SiteSyncError(f"Välilehteä {tab} ei löytynyt taulukosta")

    async def _ensure_rows(self, tab: str, needed: int) -> None:
        """Lisää välilehdelle rivejä, jos ne eivät riitä (uudessa taulukossa on yleensä 1000)."""
        sheet, have = await self._grid(tab)
        if have < needed:
            await self._call("POST", ":batchUpdate", body={"requests": [{"appendDimension": {
                "sheetId": sheet, "dimension": "ROWS", "length": needed - have}}]})

    async def ensure_tab(self, tab: str, repair: bool = True) -> None:
        """Luo välilehden otsikkoriveineen, jos sitä ei ole. Puuttuva otsikkorivi kirjoitetaan uudelleen.

        `repair=False`: jos välilehdellä on jo tietoja, siihen ei kosketa (käsin täytettävä välilehti).
        """
        data = await self._call("GET", "", params={"fields": "sheets.properties(title)"})
        if tab not in (s.get("properties", {}).get("title") for s in data.get("sheets", [])):
            await self._call("POST", ":batchUpdate", body={"requests": [{"addSheet": {"properties": {
                "title": tab, "gridProperties": {"rowCount": 1000, "columnCount": len(COLUMNS[tab]), "frozenRowCount": 1}}}}]})
        values = await self.read(tab)
        header = values[0] if values else []
        if values and not repair:
            return
        if not set(COLUMNS[tab]) <= {str(h).strip() for h in header}:
            extra = [""] * (len(header) - len(COLUMNS[tab]))
            await self.write([(f"{tab}!A1", [[*COLUMNS[tab], *extra]])])

    async def table(self, tab: str) -> tuple[list[str], list[list]]:
        """(sarakkeet, datarivit). Heittää SiteSyncErrorin, jos vaadittu sarake puuttuu tai otsikko on kahdesti."""
        values = await self.read(tab)
        # Otsikoton sarake saa nimen numerostaan, jotta sen tiedot pysyvät oikealla rivillä.
        width = max(map(len, values), default=0)
        header = [str(_at(values[0], i)).strip() or f"#{i}" for i in range(width)]
        if double := sorted({h for h in header if header.count(h) > 1}):
            raise SiteSyncError(f"Välilehdellä {tab} on sama otsikko kahdesti: {', '.join(double)}")
        missing = [c for c in COLUMNS[tab] if c not in header]
        if missing:
            raise SiteSyncError(f"Välilehdeltä {tab} puuttuu sarakkeita: {', '.join(missing)}")
        return header, values[1:]

    # ------------------------------------------------------------------ #
    # Välilehdet
    # ------------------------------------------------------------------ #
    async def replace(self, tab: str, rows: list[dict], merge: Callable[[list[dict]], list[dict]] | None = None) -> bool:
        """Korvaa välilehden rivit 2…N. Palauttaa False, jos sisältö oli jo sama (ei kirjoitusta).

        `merge` saa välilehden nykyiset rivit ja palauttaa kaikki kirjoitettavat rivit (hallituksen rivit mukana).
        """
        header, old = await self.table(tab)
        if merge is not None:
            rows = merge([{name: _at(r, i) for i, name in enumerate(header)} for r in old])
        new = [[_cell(row.get(name)) for name in header] for row in rows]
        blank = [""] * len(header)
        new += [blank] * (len(old) - len(new))          # vanhat ylijäävät rivit tyhjiksi samalla kirjoituksella
        if new == [[_at(r, i) for i in range(len(header))] for r in old]:
            return False
        if len(new) > len(old):
            await self._ensure_rows(tab, len(new) + 1)
        await self.write([(f"{tab}!A2", new)])
        return True

    async def sync_status(self, values: dict[str, str], stamp: str) -> int:
        """Tila_ja_Asetukset: päivittää vain botin rivit. Puuttuva avain lisätään. Palauttaa kirjoitettujen määrän."""
        header, rows = await self.table(STATUS)
        col = {name: header.index(name) for name in COLUMNS[STATUS]}
        where = {str(_at(r, col["avain"])).strip(): (i, r) for i, r in enumerate(rows, start=2)}
        ranges, new = [], []
        for key, value in values.items():
            if key not in where:
                row = {"avain": key, "arvo": value, "paivitetty": stamp, "lahde": "bot", "kuvaus": STATUS_HELP.get(key, "")}
                new.append([_cell(row.get(name)) for name in header])
                continue
            number, row = where[key]
            if str(_at(row, col["lahde"])).strip().lower() != "bot":
                continue                                # hallituksen rivi
            for name, cell in (("arvo", value), ("paivitetty", stamp)):
                ranges.append((f"{STATUS}!{column_letter(col[name])}{number}", [[_cell(cell)]]))
        await self.write(ranges)
        await self.append(STATUS, new)
        return len(ranges) // 2 + len(new)

    async def upsert_report(self, report: dict) -> str:
        """Raportit: lisää raportin tai päivittää saman id:n rivin. Palauttaa "lisätty" tai "päivitetty".

        Kenttä, jota raportissa ei ole, jää taulukossa ennalleen."""
        keep = () if report.get(OVERWRITE) else REPORT_KEEP
        header, rows = await self.table(REPORTS)
        id_col = header.index("id")
        for number, row in enumerate(rows, start=2):
            if str(_at(row, id_col)).strip() != report["id"]:
                continue
            merged = [_at(row, i) if name in keep or name not in report else _cell(report[name])
                      for i, name in enumerate(header)]
            await self.write([(f"{REPORTS}!A{number}", [merged])])
            return "päivitetty"
        if report.get(OVERWRITE) and not {"otsikko", "tyyppi"} <= report.keys():
            return GONE                 # vain muutos, ja rivi on poistettu taulukosta: vajaata riviä ei lisätä
        report = {"julkaistu": "TRUE", **report}
        await self.append(REPORTS, [[_cell(report.get(name)) for name in header]])
        return "lisätty"

    async def delete_report(self, report_id: str) -> str:
        """Raportit: poistaa rivit, joilla on tämä id. Palauttaa "poistettu" tai GONE, jos riviä ei ole."""
        sheet, have = await self._grid(REPORTS)          # ensin, jotta rivinumerot ovat tuoreita poistohetkellä
        header, rows = await self.table(REPORTS)
        id_col = header.index("id")
        numbers = [n for n, row in enumerate(rows, start=2) if str(_at(row, id_col)).strip() == report_id]
        if not report_id or not numbers:
            return GONE
        # Alimmasta ylöspäin, jotta ylempien rivien numerot eivät muutu kesken poiston
        requests = [{"deleteDimension": {"range": {"sheetId": sheet, "dimension": "ROWS", "startIndex": n - 1, "endIndex": n}}}
                    for n in reversed(numbers)]
        if have - len(numbers) < 2:                      # Google ei salli kaikkien rivien poistoa otsikon alta
            requests.insert(0, {"appendDimension": {"sheetId": sheet, "dimension": "ROWS", "length": 1}})
        await self._call("POST", ":batchUpdate", body={"requests": requests})
        return "poistettu"

    async def sync_sponsors(self, by_hole: dict[int, dict]) -> int:
        """Vaylat: isäntä ja logotiedosto. Muihin sarakkeisiin ei kosketa. Palauttaa muuttuneiden väylien määrän."""
        header, rows = await self.table(HOLES)
        hole_col = header.index("vayla")
        ranges, changed, found = [], 0, set()
        for number, row in enumerate(rows, start=2):
            try:
                hole = int(float(str(_at(row, hole_col)).strip()))
            except ValueError:
                continue
            found.add(hole)
            sponsor = by_hole.get(hole, {})
            cells = [(name, _cell(sponsor.get(name))) for name in ("isanta", "logo_tiedosto")]
            if all(str(_at(row, header.index(name))) == value for name, value in cells):
                continue
            changed += 1
            ranges += [(f"{HOLES}!{column_letter(header.index(name))}{number}", [[value]]) for name, value in cells]
        if lost := sorted(set(by_hole) - found):
            log.warning("Nettisivun taulukosta puuttuu väyliä, joilla on isäntä: %s", ", ".join(map(str, lost)))
        await self.write(ranges)
        return changed


STATUS_HELP = {
    "rata_tila": "Kotirata auki tai kiinni (botti)",
    "rata_tila_syy": "Syy, jos rata on kiinni (botti)",
    "saa_teksti": "Päivän sääennuste, tyhjä kun ennustetta ei ole (botti)",
    "saa_lampotila": "Päivän ylin lämpötila klo 9–18 (botti)",
    "saa_paivitetty": "Milloin sääennuste on haettu (botti)",
    "rataennatys_tulos": "Rataennätys (botti)",
    "rataennatys_pelaaja": "Rataennätyksen tekijä (botti)",
    "rataennatys_pvm": "Rataennätyksen päivä (botti)",
    "vaylatilastot": "Väylätilastot ja heiton arvo Metrixistä JSON-muodossa, ei muokata käsin (botti)",
}
