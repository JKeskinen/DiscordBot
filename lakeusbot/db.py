"""SQLite-tietokanta.

Kaikki tieto, jota Discord-komennot näyttävät, luetaan täältä. Verkkohaut
tehdään taustalla ajastetusti ja tulokset tallennetaan tänne, joten komennot
vastaavat heti.

Taulut lyhyesti:

    competitions         kaikki seuratut kisat (Metrixin listoilta + kisasivuilta)
    competitions_fts     kokotekstihaku kisojen nimiin, ratoihin ja paikkakuntiin
    competition_classes  kisojen luokat ja rating-rajat (/kisat luokka:)
    results              haetut tulokset JSON-muodossa
    players              Discord-käyttäjän PDGA-numero ja Metrix-ID
    club_members         seuran pelaajat (seuraranking)
    club_podiums         seuran pelaajien palkintosijat (/seura tilasto)
    club_results         seuran pelaajien kaikki tulokset (pistekisa, /seura pisteet)
    discs, discs_fts     PDGA:n hyväksymät kiekot
    flight_numbers       itse ylläpidetyt lentonumerot
    raffles              arvonnat (/arvonta)
    settings             palvelimen asetukset (esim. ilmoituskanavat)
    archived_competitions  tulosarkisto: jokainen haettu kisa (rata, layout, par, tyyppi)
    archived_results       tulosarkisto: jokaisen kisan jokainen tulosrivi (tilastot, rataennätykset)
    manual_records       käsin syötetyt vanhat rataennätykset (/rataennatys aseta)

Ajat tallennetaan Unix-aikaleimoina (sekunteja), jolloin vertailut ovat nopeita.
Kaikki tietokantakutsut ovat asynkronisia (aiosqlite).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import aiosqlite

from .records import RecordRound, round_totals
from .scoring import ClubResult
from .models import Competition, CompetitionDetails, CompetitionResults, HandicapRow, Kind, ResultRow
from .services.metrix_competition import ClassInfo
from .services.pdga_discs import Disc

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS competitions (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    url                 TEXT NOT NULL,
    tier                TEXT NOT NULL DEFAULT '',
    kind                TEXT NOT NULL,
    series              TEXT NOT NULL DEFAULT '',
    start_at            INTEGER,
    end_at              INTEGER,
    date_raw            TEXT NOT NULL DEFAULT '',
    course              TEXT NOT NULL DEFAULT '',
    region              TEXT NOT NULL DEFAULT '',
    city                TEXT NOT NULL DEFAULT '',
    players             INTEGER,
    registration_status TEXT NOT NULL DEFAULT '',
    -- kisasivulta haetut tiedot
    reg_opens_at        INTEGER,
    reg_closes_at       INTEGER,
    max_players         INTEGER,
    registered          INTEGER,
    tjing_url           TEXT NOT NULL DEFAULT '',
    details_checked_at  INTEGER,
    -- ilmoitusten tila
    first_seen          INTEGER NOT NULL,
    last_seen           INTEGER NOT NULL,
    announced           INTEGER NOT NULL DEFAULT 0,
    reg_soon_notified   INTEGER NOT NULL DEFAULT 0,
    reg_open_notified   INTEGER NOT NULL DEFAULT 0,
    spots_alert_level   INTEGER,          -- viimeisin ilmoitettu raja (50/25/10/5 %)
    results_checked_at  INTEGER,
    results_posted      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_comp_kind_start ON competitions(kind, start_at);
CREATE INDEX IF NOT EXISTS ix_comp_start ON competitions(start_at);
CREATE INDEX IF NOT EXISTS ix_comp_region_start ON competitions(region, start_at);
CREATE INDEX IF NOT EXISTS ix_comp_reg_opens ON competitions(reg_opens_at);
CREATE INDEX IF NOT EXISTS ix_comp_unannounced ON competitions(announced) WHERE announced = 0;

-- Metrixin rajapinnasta haettu viimeinen päivä. Pätee vain, kun kisan alku on sama kuin haettaessa.
CREATE TABLE IF NOT EXISTS competition_ends (
    competition_id TEXT PRIMARY KEY,
    start_at       INTEGER NOT NULL,
    end_at         INTEGER,          -- NULL = yksipäiväinen
    checked_at     INTEGER NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS competitions_fts USING fts5(
    id UNINDEXED, name, series, course, region, city,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS competition_classes (
    competition_id TEXT NOT NULL,
    code           TEXT NOT NULL,
    name           TEXT NOT NULL,
    rating_limit   INTEGER,
    registered     INTEGER,
    PRIMARY KEY (competition_id, code)
);
CREATE INDEX IF NOT EXISTS ix_classes_code ON competition_classes(code);

CREATE TABLE IF NOT EXISTS results (
    competition_id TEXT PRIMARY KEY,
    data           TEXT NOT NULL,
    fetched_at     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS players (
    discord_id TEXT PRIMARY KEY,
    pdga       TEXT,
    metrix     TEXT
);

CREATE TABLE IF NOT EXISTS club_members (
    metrix_id TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    added_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS club_podiums (
    metrix_id        TEXT NOT NULL,
    name             TEXT NOT NULL,
    competition_id   TEXT NOT NULL,
    competition_name TEXT NOT NULL,
    class_name       TEXT NOT NULL,
    place            INTEGER NOT NULL,
    played_at        INTEGER,
    PRIMARY KEY (metrix_id, competition_id, class_name)
);

CREATE TABLE IF NOT EXISTS club_results (
    metrix_id        TEXT NOT NULL,
    name             TEXT NOT NULL,
    competition_id   TEXT NOT NULL,
    competition_name TEXT NOT NULL,
    kind             TEXT NOT NULL,
    class_name       TEXT NOT NULL,
    place            INTEGER,
    to_par           TEXT NOT NULL DEFAULT '',
    played_at        INTEGER,
    PRIMARY KEY (metrix_id, competition_id, class_name)
);
CREATE INDEX IF NOT EXISTS idx_club_results_played ON club_results(played_at);


CREATE TABLE IF NOT EXISTS discs (
    cert_number   TEXT PRIMARY KEY,
    manufacturer  TEXT NOT NULL,
    model         TEXT NOT NULL,
    data          TEXT NOT NULL,       -- koko Disc-rivi JSONina
    first_seen    INTEGER NOT NULL,
    announced     INTEGER NOT NULL DEFAULT 0
);
CREATE VIRTUAL TABLE IF NOT EXISTS discs_fts USING fts5(
    cert_number UNINDEXED, model, manufacturer,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS flight_numbers (
    model_key TEXT PRIMARY KEY,       -- mallin nimi pienillä kirjaimilla
    speed REAL, glide REAL, turn REAL, fade REAL
);

-- Löytökiekot (cogs/found_discs.py). Kuvat ovat Discord-viestissä (message_id), ei tietokannassa.
CREATE TABLE IF NOT EXISTS found_discs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    text          TEXT NOT NULL,       -- alkuperäinen kuvaus (voi sisältää puhelinnumeron)
    manufacturer  TEXT NOT NULL DEFAULT '',
    model         TEXT NOT NULL DEFAULT '',
    color         TEXT NOT NULL DEFAULT '',
    name          TEXT NOT NULL DEFAULT '',
    hole          INTEGER,
    reporter_id   TEXT,
    channel_id    TEXT,
    message_id    TEXT,
    found_at      INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open',   -- open | returned
    closed_at     INTEGER,
    claimed_by    TEXT,                -- viimeisin "Tämä on minun" -painaja
    reminded      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lost_discs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT NOT NULL,
    text          TEXT NOT NULL,
    manufacturer  TEXT NOT NULL DEFAULT '',
    model         TEXT NOT NULL DEFAULT '',
    color         TEXT NOT NULL DEFAULT '',
    name          TEXT NOT NULL DEFAULT '',
    created_at    INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open',   -- open | closed
    channel_id    TEXT,                -- julkinen ilmoitus Kadonneet kiekot -kanavalla
    message_id    TEXT
);

-- Arvonnat (cogs/raffle.py). Osallistujat ovat Discord-viestin reaktioissa, ei tietokannassa.
CREATE TABLE IF NOT EXISTS raffles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    text          TEXT NOT NULL,
    creator_id    TEXT NOT NULL,
    channel_id    TEXT NOT NULL,
    message_id    TEXT NOT NULL,
    created_at    INTEGER NOT NULL,
    ends_at       INTEGER NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open',   -- open | drawn (arvottu, ei vielä ilmoitettu) | done | cancelled
    winner_id     TEXT,
    participants  INTEGER NOT NULL DEFAULT 0,
    members_only  INTEGER NOT NULL DEFAULT 1      -- 1 = vain seuran jäsenet, 0 = kaikki palvelimella olevat
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- Tulosarkisto (records.py). Metrix antaa tulokset vain noin vuoden ajalta, joten kaikki
-- haetut tulokset tallennetaan tänne pysyvästi.
CREATE TABLE IF NOT EXISTS archived_competitions (
    competition_id  TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    played_on       TEXT NOT NULL,       -- ISO-päivä "2026-09-08"
    course_id       TEXT NOT NULL DEFAULT '',   -- layoutin Metrix-numero
    course          TEXT NOT NULL DEFAULT '',
    kind            TEXT NOT NULL,       -- Kind: VIIKKOKISA | PARIKISA | PDGA | MUU
    par             INTEGER,
    holes           INTEGER NOT NULL DEFAULT 0,
    record_eligible INTEGER NOT NULL DEFAULT 0,   -- kelpaako rataennätykseen (records.record_eligible)
    fetched_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_archived_course ON archived_competitions(course_id, played_on);

CREATE TABLE IF NOT EXISTS archived_results (
    competition_id TEXT NOT NULL,
    metrix_id      TEXT NOT NULL DEFAULT '',     -- tyhjä parikisoissa
    name           TEXT NOT NULL,
    class_name     TEXT NOT NULL DEFAULT '',
    place          INTEGER,
    total          INTEGER,
    to_par         INTEGER,
    holes          INTEGER NOT NULL DEFAULT 0,   -- pelatut väylät
    PRIMARY KEY (competition_id, metrix_id, name, class_name)
);
CREATE INDEX IF NOT EXISTS ix_archived_player ON archived_results(metrix_id);

-- Pelaajien Metrix-rating päivittäin (player_stats.py). Täyttyy /pelaaja profiili -hauista
-- ja tulosten haun jälkeen päivän pelanneista seuran jäsenistä.
CREATE TABLE IF NOT EXISTS metrix_ratings (
    metrix_id TEXT NOT NULL,
    rated_on  TEXT NOT NULL,      -- ISO-päivä
    rating    REAL NOT NULL,
    PRIMARY KEY (metrix_id, rated_on)
);

-- Bagtag-kilpailu (bagtag.py). Kausi = kalenterivuosi; tagit nollautuvat 1.1.
CREATE TABLE IF NOT EXISTS bagtags (
    season    INTEGER NOT NULL,
    metrix_id TEXT NOT NULL,
    name      TEXT NOT NULL,
    tag       INTEGER NOT NULL,
    since     TEXT NOT NULL,          -- ISO-päivä, jolloin tagi saatiin
    PRIMARY KEY (season, metrix_id)
);
CREATE TABLE IF NOT EXISTS bagtag_competitions (
    competition_id TEXT PRIMARY KEY,  -- käsitelty kisa (ei käsitellä kahdesti)
    season         INTEGER NOT NULL,
    name           TEXT NOT NULL,
    played_on      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bagtag_changes (
    competition_id TEXT NOT NULL,
    metrix_id      TEXT NOT NULL,
    old_tag        INTEGER,
    new_tag        INTEGER NOT NULL,
    PRIMARY KEY (competition_id, metrix_id)
);

CREATE TABLE IF NOT EXISTS manual_records (
    course_id   TEXT NOT NULL,
    total       INTEGER NOT NULL,
    to_par      INTEGER NOT NULL,
    name        TEXT NOT NULL,
    competition TEXT NOT NULL DEFAULT '',
    played_on   TEXT NOT NULL,
    PRIMARY KEY (course_id, played_on, name)
);

-- Palkintosijoille päässeet tuntemattomat pelaajat, joiden seura on jo tarkistettu Metrix-profiilista
-- (jobs.py). Tallessa, ettei samaa profiilia haeta uudelleen botin käynnistyttyä.
CREATE TABLE IF NOT EXISTS checked_players (
    metrix_id   TEXT PRIMARY KEY,
    checked_at  INTEGER NOT NULL
);

-- Päivien havaittu sää vuoden ennätyksiin (weather_stats.py): Ilmatieteen laitoksen tuntihavainnoista
-- paikallisen vuorokauden mukaan. NULL = asema ei antanut arvoa sille päivälle.
CREATE TABLE IF NOT EXISTS weather_days (
    day   TEXT PRIMARY KEY,          -- YYYY-MM-DD (Suomen aikaa)
    tmin  REAL,                      -- alin tuntilämpötila °C
    tmax  REAL,                      -- ylin tuntilämpötila °C
    wind  REAL,                      -- suurin tunnin keskituuli m/s
    rain  REAL                       -- sademäärä mm (WEATHER_RAIN_PLACE)
);
"""

_COMP_COLUMNS = (
    "id, name, url, tier, kind, series, start_at, end_at, date_raw, course, region, city, players, "
    "registration_status, reg_opens_at, reg_closes_at, max_players, registered, tjing_url"
)


def _int_or_none(text) -> int | None:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return None


def _to_par(text: str, total: int | None, par: int | None) -> int | None:
    """Tulos parin suhteen numerona: "-3" -> -3, "E" -> 0. Jos puuttuu, lasketaan parista."""
    t = (text or "").strip().replace("−", "-")
    if t.upper() == "E":
        return 0
    if (n := _int_or_none(t.lstrip("+"))) is not None:
        return n
    return total - par if total is not None and par is not None else None


def _ts(dt: datetime | None) -> int | None:
    return int(dt.timestamp()) if dt else None


def fts_query(text: str) -> str | None:
    """Muuttaa käyttäjän hakusanat FTS5-hauksi: jokainen sana etuliitteenä ("sein" löytää "Seinäjoki")."""
    tokens = re.findall(r"\w+", text.lower())
    return " ".join(f'"{t}"*' for t in tokens) if tokens else None


@dataclass
class CompRow:
    """Kisa sellaisena kuin se on tietokannassa (lista- ja kisasivun tiedot yhdessä)."""

    id: str
    name: str
    url: str
    tier: str
    kind: Kind
    series: str
    start_at: datetime | None
    end_at: datetime | None
    date_raw: str
    course: str
    region: str
    city: str
    players: int | None
    registration_status: str
    reg_opens_at: datetime | None
    reg_closes_at: datetime | None
    max_players: int | None
    registered: int | None
    tjing_url: str
    classes: list[ClassInfo] = field(default_factory=list)

    @property
    def place_text(self) -> str:
        return ", ".join(p for p in (self.city, self.region) if p)

    @property
    def signups(self) -> int | None:
        """Ilmoittautuneet: kisasivun luku, muuten listasivun pelaajamäärä."""
        return self.registered if self.registered is not None else self.players

    @property
    def remaining(self) -> int | None:
        if self.max_players is None or self.signups is None:
            return None
        return max(self.max_players - self.signups, 0)


class Database:
    def __init__(self, path: Path | str, tz: ZoneInfo):
        self.path = Path(path)
        self.tz = tz
        self._db: aiosqlite.Connection | None = None

    # ------------------------------------------------------------------ #
    # Avaus ja apufunktiot
    # ------------------------------------------------------------------ #
    async def open(self) -> None:
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        await self._db.executescript(SCHEMA)
        async with self._db.execute("PRAGMA table_info(raffles)") as cur:
            if "members_only" not in [r[1] for r in await cur.fetchall()]:     # taulu ajalta ennen Jäsenet/Kaikki-valintaa
                await self._db.execute("ALTER TABLE raffles ADD COLUMN members_only INTEGER NOT NULL DEFAULT 1")
        await self._db.commit()

    async def backup_to(self, target: Path) -> None:
        """Kopio tietokannasta SQLiten varmuuskopiorajapinnalla (dbfiles.backup)."""
        async with aiosqlite.connect(target) as dest:
            await self.db.backup(dest)

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None, "Tietokantaa ei ole avattu (kutsu open())"
        return self._db

    def _dt(self, ts: int | None) -> datetime | None:
        return datetime.fromtimestamp(ts, self.tz) if ts is not None else None

    def _comp(self, r: tuple) -> CompRow:
        return CompRow(
            id=r[0], name=r[1], url=r[2], tier=r[3], kind=Kind(r[4]), series=r[5],
            start_at=self._dt(r[6]), end_at=self._dt(r[7]), date_raw=r[8], course=r[9],
            region=r[10], city=r[11], players=r[12], registration_status=r[13],
            reg_opens_at=self._dt(r[14]), reg_closes_at=self._dt(r[15]), max_players=r[16],
            registered=r[17], tjing_url=r[18],
        )

    async def _comps(self, where: str, params: tuple = (), order: str = "start_at, name", limit: int = 200) -> list[CompRow]:
        sql = f"SELECT {_COMP_COLUMNS} FROM competitions c WHERE {where} ORDER BY {order} LIMIT ?"
        async with self.db.execute(sql, (*params, limit)) as cur:
            return [self._comp(r) for r in await cur.fetchall()]

    async def _scalar(self, sql: str, params: tuple = ()):
        async with self.db.execute(sql, params) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    # ------------------------------------------------------------------ #
    # Asetukset
    # ------------------------------------------------------------------ #
    async def get_setting(self, key: str) -> str | None:
        return await self._scalar("SELECT value FROM settings WHERE key = ?", (key,))

    async def set_setting(self, key: str, value: str) -> None:
        await self.db.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self.db.commit()

    # ------------------------------------------------------------------ #
    # Säähistoria (weather_stats.py)
    # ------------------------------------------------------------------ #
    async def weather_days(self, start: str, end: str) -> list[tuple[str, float | None, float | None,
                                                                     float | None, float | None]]:
        """Tallennetut päivät väliltä start…end (YYYY-MM-DD, molemmat mukana): (päivä, tmin, tmax, tuuli, sade)."""
        async with self.db.execute("SELECT day, tmin, tmax, wind, rain FROM weather_days WHERE day BETWEEN ? AND ? "
                                   "ORDER BY day", (start, end)) as cur:
            return [tuple(r) for r in await cur.fetchall()]

    async def save_weather_days(self, rows: list[tuple[str, float | None, float | None, float | None, float | None]]
                                ) -> None:
        await self.db.executemany("INSERT OR REPLACE INTO weather_days(day, tmin, tmax, wind, rain) VALUES (?,?,?,?,?)",
                                  rows)
        await self.db.commit()

    # ------------------------------------------------------------------ #
    # Kisat: tallennus
    # ------------------------------------------------------------------ #
    async def count_competitions(self) -> int:
        return await self._scalar("SELECT COUNT(*) FROM competitions")

    async def upsert_competitions(self, comps: list[Competition], now: datetime, mark_announced: bool = False) -> list[str]:
        """Tallentaa listasivun kisat. Palauttaa uusien (ennen näkemättömien) kisojen id:t."""
        now_ts = int(now.timestamp())
        existing: set[str] = set()
        ids = [c.id for c in comps]
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            async with self.db.execute(
                f"SELECT id FROM competitions WHERE id IN ({','.join('?' * len(chunk))})", chunk
            ) as cur:
                existing.update(r[0] for r in await cur.fetchall())

        await self.db.executemany(
            """
            INSERT INTO competitions (id, name, url, tier, kind, series, start_at, end_at, date_raw, course,
                                      region, city, players, registration_status, first_seen, last_seen, announced)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name, url = excluded.url, tier = excluded.tier, kind = excluded.kind,
                series = excluded.series, start_at = excluded.start_at, end_at = excluded.end_at,
                date_raw = excluded.date_raw, course = excluded.course,
                region = CASE WHEN excluded.region != '' THEN excluded.region ELSE competitions.region END,
                city = CASE WHEN excluded.city != '' THEN excluded.city ELSE competitions.city END,
                players = COALESCE(excluded.players, competitions.players),
                registration_status = excluded.registration_status, last_seen = excluded.last_seen
            """,
            [
                (c.id, c.name, c.url, c.tier, c.kind.value, c.series, _ts(c.start_at), _ts(c.end_at), c.date_raw,
                 c.course, c.region, c.city, c.players, c.registration_status, now_ts, now_ts, int(mark_announced))
                for c in comps
            ],
        )
        # Kun lista ei anna loppupäivää, aiemmin rajapinnasta haettu jää voimaan.
        await self.db.execute(
            """
            UPDATE competitions SET end_at = (SELECT e.end_at FROM competition_ends e
                                              WHERE e.competition_id = competitions.id AND e.start_at = competitions.start_at)
            WHERE end_at IS NULL AND id IN (SELECT competition_id FROM competition_ends)
            """
        )
        await self.db.executemany("DELETE FROM competitions_fts WHERE id = ?", [(c.id,) for c in comps])
        await self.db.executemany(
            "INSERT INTO competitions_fts(id, name, series, course, region, city) VALUES (?,?,?,?,?,?)",
            [(c.id, c.name, c.series, c.course, c.region, c.city) for c in comps],
        )
        await self.db.commit()
        return [c.id for c in comps if c.id not in existing]

    async def needs_end(self, start: datetime, end: datetime, checked_before: datetime) -> list[CompRow]:
        """Kisat aikaväliltä, joiden loppupäivää kisalista ei antanut ja joita ei ole tarkistettu hetken `checked_before` jälkeen."""
        return await self._comps(
            """
            start_at >= ? AND start_at < ?
            AND (end_at IS NULL OR EXISTS (SELECT 1 FROM competition_ends e
                                           WHERE e.competition_id = c.id AND e.start_at = c.start_at AND e.end_at = c.end_at))
            AND NOT EXISTS (SELECT 1 FROM competition_ends e
                            WHERE e.competition_id = c.id AND e.start_at = c.start_at AND e.checked_at >= ?)
            """,
            (_ts(start), _ts(end), _ts(checked_before)), limit=100_000)

    async def save_end(self, row: CompRow, end: datetime | None, now: datetime) -> None:
        """Tallentaa rajapinnasta haetun viimeisen päivän (None = yksipäiväinen)."""
        await self.db.execute("INSERT OR REPLACE INTO competition_ends(competition_id, start_at, end_at, checked_at) "
                              "VALUES (?,?,?,?)", (row.id, _ts(row.start_at), _ts(end), _ts(now)))
        await self.db.execute("UPDATE competitions SET end_at = ? WHERE id = ?", (_ts(end), row.id))
        await self.db.commit()

    async def save_details(self, comp_id: str, details: CompetitionDetails, classes: list[ClassInfo], now: datetime) -> None:
        """Tallentaa kisasivulta haetut tiedot (ilmoittautuminen, paikat, luokat)."""
        await self.db.execute(
            """
            UPDATE competitions SET reg_opens_at = ?, reg_closes_at = ?, max_players = ?, registered = ?,
                   tjing_url = ?, details_checked_at = ?
            WHERE id = ?
            """,
            (_ts(details.registration_opens_at), _ts(details.registration_closes_at), details.max_players,
             details.registered, details.tjing_url, int(now.timestamp()), comp_id),
        )
        await self.db.execute("DELETE FROM competition_classes WHERE competition_id = ?", (comp_id,))
        await self.db.executemany(
            "INSERT INTO competition_classes(competition_id, code, name, rating_limit, registered) VALUES (?,?,?,?,?)",
            [(comp_id, c.code, c.name, c.rating_limit, c.registered) for c in classes],
        )
        await self.db.commit()

    async def mark(self, comp_ids: list[str], column: str, value: int = 1) -> None:
        """Merkitsee ilmoitustilan, esim. mark(ids, "announced")."""
        allowed = {"announced", "reg_soon_notified", "reg_open_notified", "spots_alert_level", "results_posted", "results_checked_at"}
        if column not in allowed:
            raise ValueError(column)
        await self.db.executemany(f"UPDATE competitions SET {column} = ? WHERE id = ?", [(value, i) for i in comp_ids])
        await self.db.commit()

    # ------------------------------------------------------------------ #
    # Kisat: haut komennoille
    # ------------------------------------------------------------------ #
    async def get_competition(self, comp_id: str) -> CompRow | None:
        rows = await self._comps("id = ?", (comp_id,), limit=1)
        if not rows:
            return None
        row = rows[0]
        async with self.db.execute(
            "SELECT code, name, rating_limit, registered FROM competition_classes WHERE competition_id = ? ORDER BY rowid",
            (comp_id,),
        ) as cur:
            row.classes = [ClassInfo(*r) for r in await cur.fetchall()]
        return row

    async def rounds_named(self, base: str, start: datetime, end: datetime) -> list[CompRow]:
        """Kisat "<base> → …", jotka alkavat aikavälillä (saman kisan kierrokset kisalistalla)."""
        return await self._comps("name LIKE ? AND start_at >= ? AND start_at < ?", (f"{base} →%", _ts(start), _ts(end)))

    async def find_by_name(self, name: str, start: datetime, end: datetime) -> CompRow | None:
        """Kisa nimellä, joka alkaa aikavälillä (monipäiväisen kisan pääkisa kierroksen nimestä)."""
        rows = await self._comps("name = ? AND start_at >= ? AND start_at < ?", (name, _ts(start), _ts(end)), limit=1)
        return rows[0] if rows else None

    async def upcoming(
        self, start: datetime, end: datetime, kinds: list[Kind] | None = None, regions: list[str] | None = None,
        limit: int = 5000, pdga_or_regions: list[str] | None = None,
    ) -> list[CompRow]:
        """Tulevat kisat aikaväliltä. Kaikki rajaukset tehdään SQL:ssä ennen `limit`-rajaa.

        `pdga_or_regions`: PDGA-kisat koko Suomesta ja muut kisat vain näistä maakunnista.
        """
        where = "start_at >= ? AND start_at < ?"
        params: list = [_ts(start), _ts(end)]
        if kinds:
            where += f" AND kind IN ({','.join('?' * len(kinds))})"
            params += [k.value for k in kinds]
        if regions:
            where += f" AND region IN ({','.join('?' * len(regions))})"
            params += regions
        if pdga_or_regions is not None:
            where += f" AND (kind = 'PDGA' OR region IN ({','.join('?' * len(pdga_or_regions)) or "''"}))"
            params += pdga_or_regions
        return await self._comps(where, tuple(params), limit=limit)

    async def search(self, text: str, now: datetime, limit: int = 25) -> list[CompRow]:
        """Kokotekstihaku. Tulevat kisat ensin, sitten menneet."""
        q = fts_query(text)
        if not q:
            return []
        return await self._comps(
            "c.id IN (SELECT id FROM competitions_fts WHERE competitions_fts MATCH ?)",
            (q,),
            order=f"(start_at IS NULL OR start_at < {int(now.timestamp())}), start_at",
            limit=limit,
        )

    async def with_class(self, now: datetime, code: str | None = None, rating: int | None = None, limit: int = 5000) -> list[tuple[CompRow, list[ClassInfo]]]:
        """Tulevat kisat, joissa on annettu luokka (koodi) tai luokka, johon rating riittää."""
        if code:
            cond, params = "UPPER(code) = UPPER(?)", (code,)
        else:
            cond, params = "rating_limit IS NOT NULL AND rating_limit > ?", (rating,)
        async with self.db.execute(
            f"""
            SELECT competition_id, code, name, rating_limit, registered FROM competition_classes
            WHERE {cond} AND competition_id IN (SELECT id FROM competitions WHERE start_at >= ?)
            """,
            (*params, int(now.timestamp())),
        ) as cur:
            by_comp: dict[str, list[ClassInfo]] = {}
            for r in await cur.fetchall():
                by_comp.setdefault(r[0], []).append(ClassInfo(*r[1:]))
        if not by_comp:
            return []
        rows = await self._comps(f"id IN ({','.join('?' * len(by_comp))})", tuple(by_comp), limit=limit)
        return [(row, by_comp[row.id]) for row in rows]

    async def low_spots(self, now: datetime, max_percent: int = 25, limit: int = 50) -> list[CompRow]:
        """Tulevat kisat, joissa paikkoja on jäljellä enintään `max_percent` prosenttia."""
        return await self._comps(
            """
            start_at >= ? AND max_players > 0 AND registered IS NOT NULL AND registered < max_players
            AND (max_players - registered) * 100 <= max_players * ?
            """,
            (int(now.timestamp()), max_percent),
            order="(max_players - registered) * 1.0 / max_players, start_at",
            limit=limit,
        )

    async def registrations_open(self, now: datetime, limit: int = 100) -> list[CompRow]:
        n = int(now.timestamp())
        return await self._comps(
            """
            start_at >= ? AND (
                (reg_opens_at IS NOT NULL AND reg_opens_at <= ? AND (reg_closes_at IS NULL OR reg_closes_at > ?))
             OR (reg_opens_at IS NULL AND lower(registration_status) LIKE 'registration open%')
            )
            """,
            (n, n, n),
            limit=limit,
        )

    async def registrations_opening(self, now: datetime, until: datetime, limit: int = 100) -> list[CompRow]:
        return await self._comps("reg_opens_at > ? AND reg_opens_at <= ?", (_ts(now), _ts(until)), order="reg_opens_at", limit=limit)

    async def stats(self) -> dict[str, int]:
        async with self.db.execute("SELECT kind, COUNT(*) FROM competitions GROUP BY kind") as cur:
            return {k: v for k, v in await cur.fetchall()}

    # ------------------------------------------------------------------ #
    # Kisat: taustatehtävien haut
    # ------------------------------------------------------------------ #
    async def unannounced(self) -> list[CompRow]:
        return await self._comps("announced = 0", order="kind, start_at", limit=1000)

    async def needs_details(
        self, now: datetime, horizon: datetime, recheck_s: int, limit: int, regions: list[str]
    ) -> list[CompRow]:
        """Kisat, joiden kisasivu (ilmoittautuminen, paikat, luokat) on hakematta tai vanha.

        Mukaan otetaan kaikki PDGA-kisat ja annettujen maakuntien muut kisat.
        Lähimmät kisat tarkistetaan ensin, koska niiden paikkatilanne muuttuu nopeimmin.
        """
        n = int(now.timestamp())
        return await self._comps(
            f"""
            start_at >= ? AND start_at <= ? AND (details_checked_at IS NULL OR details_checked_at < ?)
            AND (kind = 'PDGA' OR region IN ({','.join('?' * len(regions)) or "''"}))
            """,
            (n, _ts(horizon), n - recheck_s, *regions),
            order="details_checked_at IS NOT NULL, start_at",
            limit=limit,
        )

    async def registrations_soon_unnotified(self, now: datetime, window_s: int) -> list[CompRow]:
        """Ilmoitetut kisat, joiden ilmoittautuminen aukeaa `window_s` sekunnin sisällä ja joista ei ole muistutettu."""
        n = int(now.timestamp())
        return await self._comps(
            "announced = 1 AND reg_soon_notified = 0 AND reg_opens_at > ? AND reg_opens_at <= ?",
            (n, n + window_s),
            order="reg_opens_at",
        )

    async def registrations_opened_unnotified(self, now: datetime, max_age_s: int = 6 * 3600) -> list[CompRow]:
        """Ilmoitetut kisat, joiden ilmoittautuminen aukesi viimeisen `max_age_s` sekunnin aikana.

        Vanhempia ei enää ilmoiteta (esim. jos botti on ollut pitkään kiinni).
        """
        n = int(now.timestamp())
        return await self._comps(
            "announced = 1 AND reg_open_notified = 0 AND reg_opens_at <= ? AND reg_opens_at > ? AND start_at > ?",
            (n, n - max_age_s, n),
            order="reg_opens_at",
        )

    async def spots_alert_candidates(self, now: datetime) -> list[tuple[CompRow, int | None]]:
        """Tulevat kisat, joilla on paikkaraja. Palauttaa (kisa, viimeksi ilmoitettu taso)."""
        async with self.db.execute(
            f"""
            SELECT {_COMP_COLUMNS}, spots_alert_level FROM competitions
            WHERE start_at >= ? AND max_players > 0 AND registered IS NOT NULL
            """,
            (int(now.timestamp()),),
        ) as cur:
            return [(self._comp(r[:-1]), r[-1]) for r in await cur.fetchall()]

    async def needs_results(self, now: datetime, regions: list[str], limit: int = 100) -> list[CompRow]:
        """Pelatut kisat, joiden tuloksia ei ole vielä haettu.

        - lähimaakuntien viikko- ja parikisat: aikaisintaan 2 h alkamisen jälkeen
        - PDGA-kisat koko Suomesta: aikaisintaan 6 h viimeisen kisapäivän alun jälkeen,
          jotta monipäiväisen kisan välitulokset eivät tallennu lopullisina
        Haku tehdään kerran päivässä (jobs.py, RESULTS_HOUR), kunnes tulokset löytyvät (enintään 5 vrk).
        """
        n = int(now.timestamp())
        return await self._comps(
            f"""
            results_posted = 0 AND start_at > ?
            AND (results_checked_at IS NULL OR results_checked_at < ?)
            AND (
                (kind IN ('VIIKKOKISA', 'PARIKISA') AND start_at < ?
                 AND region IN ({','.join('?' * len(regions)) or "''"}))
                OR (kind = 'PDGA' AND COALESCE(end_at, start_at) < ?)
            )
            """,
            (n - 5 * 86400, n - 3600, n - 2 * 3600, *regions, n - 6 * 3600),
            # Ensin kisat, joita ei ole vielä yritetty: peruttu tai tuloksiton kisa ei tuki jonoa.
            order="results_checked_at IS NOT NULL, start_at",
            limit=limit,
        )

    # ------------------------------------------------------------------ #
    # Tulokset
    # ------------------------------------------------------------------ #
    async def save_results(self, results: CompetitionResults, now: datetime) -> None:
        data = json.dumps(
            {
                "name": results.name,
                "rows": [r.__dict__ for r in results.rows],
                "handicap": [h.__dict__ for h in results.handicap],
            },
            ensure_ascii=False,
        )
        await self.db.execute(
            "INSERT INTO results(competition_id, data, fetched_at) VALUES (?,?,?) "
            "ON CONFLICT(competition_id) DO UPDATE SET data = excluded.data, fetched_at = excluded.fetched_at",
            (results.competition_id, data, int(now.timestamp())),
        )
        await self.db.commit()

    async def get_results(self, comp_id: str) -> CompetitionResults | None:
        raw = await self._scalar("SELECT data FROM results WHERE competition_id = ?", (comp_id,))
        if not raw:
            return None
        d = json.loads(raw)
        return CompetitionResults(
            competition_id=comp_id,
            name=d["name"],
            rows=[ResultRow(**r) for r in d["rows"]],
            handicap=[HandicapRow(**h) for h in d["handicap"]],
        )

    async def results_between(self, start: datetime, end: datetime, regions: list[str] | None) -> list[tuple[CompRow, CompetitionResults]]:
        where = "start_at >= ? AND start_at < ? AND id IN (SELECT competition_id FROM results)"
        params: list = [_ts(start), _ts(end)]
        if regions:
            where += f" AND region IN ({','.join('?' * len(regions))})"
            params += regions
        out = []
        for row in await self._comps(where, tuple(params), limit=5000):   # kesällä 8 viikon tuloksia on satoja
            if res := await self.get_results(row.id):
                out.append((row, res))
        return out

    # ------------------------------------------------------------------ #
    # Tulosarkisto ja rataennätykset (records.py)
    # ------------------------------------------------------------------ #
    async def archive_results(self, results: CompetitionResults, kind: Kind, played_on: str,
                              eligible: bool, now: datetime) -> None:
        """Tallentaa kisan kaikki tulosrivit arkistoon (korvaa saman kisan aiemmat rivit)."""
        await self.db.execute(
            "INSERT INTO archived_competitions VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(competition_id) DO UPDATE SET name=excluded.name, played_on=excluded.played_on, "
            "course_id=excluded.course_id, course=excluded.course, kind=excluded.kind, par=excluded.par, "
            "holes=excluded.holes, record_eligible=excluded.record_eligible, fetched_at=excluded.fetched_at",
            (results.competition_id, results.name, played_on, results.course_id, results.course, kind.value,
             results.par, results.holes, int(eligible), int(now.timestamp())),
        )
        await self.db.execute("DELETE FROM archived_results WHERE competition_id = ?", (results.competition_id,))
        rows = []
        for r in results.rows:
            total = _int_or_none(r.total)
            rows.append((results.competition_id, r.metrix_id, r.name, r.class_name, r.place, total,
                         _to_par(r.to_par, total, results.par), r.holes))
        await self.db.executemany("INSERT OR REPLACE INTO archived_results VALUES (?,?,?,?,?,?,?,?)", rows)
        await self.db.commit()

    async def archived_info(self, comp_id: str) -> tuple[str, bool] | None:
        """(layoutin numero, kelpaako ennätykseen) arkistoidulle kisalle."""
        async with self.db.execute(
            "SELECT course_id, record_eligible FROM archived_competitions WHERE competition_id = ?", (comp_id,)
        ) as cur:
            row = await cur.fetchone()
        return (row[0], bool(row[1])) if row else None

    async def competition_name(self, comp_id: str) -> str | None:
        """Kisan nimi arkistosta tai kisalistasta (Metrix-numerolla)."""
        for sql in ("SELECT name FROM archived_competitions WHERE competition_id = ?",
                    "SELECT name FROM competitions WHERE id = ?"):
            if name := await self._scalar(sql, (comp_id,)):
                return name
        return None

    async def is_archived(self, comp_id: str) -> bool:
        return bool(await self._scalar("SELECT 1 FROM archived_competitions WHERE competition_id = ?", (comp_id,)))

    async def signups_checked(self) -> dict[str, datetime]:
        """Milloin kisan ilmoittautuneiden määrä (CompRow.signups) on haettu: kisasivulta tai kisalistalta."""
        async with self.db.execute("SELECT id, CASE WHEN registered IS NOT NULL THEN details_checked_at ELSE last_seen END"
                                   " FROM competitions") as cur:
            return {r[0]: self._dt(r[1]) for r in await cur.fetchall() if r[1]}

    async def not_seen_since(self, when: datetime) -> set[str]:
        """Kisat, joita ei ole ollut Metrixin kisalistalla tämän hetken jälkeen (esim. poistettu Metrixistä)."""
        async with self.db.execute("SELECT id FROM competitions WHERE last_seen < ?", (int(when.timestamp()),)) as cur:
            return {r[0] for r in await cur.fetchall()}

    async def record_rounds(self, course_id: str) -> list[RecordRound]:
        """Kaikki layoutin ennätykseen kelpaavat täydet kierrokset ja käsin syötetyt ennätykset."""
        out: list[RecordRound] = []
        async with self.db.execute(
            """
            SELECT c.course_id, r.total, r.to_par, r.name, c.name, c.played_on, c.competition_id, r.metrix_id
            FROM archived_results r JOIN archived_competitions c USING (competition_id)
            WHERE c.course_id = ? AND c.record_eligible = 1 AND c.holes > 0 AND r.holes = c.holes
              AND r.total > 0 AND r.to_par IS NOT NULL
            """,
            (course_id,),
        ) as cur:
            out += [RecordRound(*row) for row in await cur.fetchall()]
        async with self.db.execute(
            "SELECT course_id, total, to_par, name, competition, played_on FROM manual_records WHERE course_id = ?",
            (course_id,),
        ) as cur:
            out += [RecordRound(*row) for row in await cur.fetchall()]
        return out

    async def add_manual_record(self, record: RecordRound) -> None:
        await self.db.execute(
            "INSERT OR REPLACE INTO manual_records VALUES (?,?,?,?,?,?)",
            (record.course_id, record.total, record.to_par, record.name, record.competition, record.played_on),
        )
        await self.db.commit()

    async def remove_manual_records(self, course_id: str) -> int:
        cur = await self.db.execute("DELETE FROM manual_records WHERE course_id = ?", (course_id,))
        await self.db.commit()
        return cur.rowcount

    async def course_par(self, course_id: str) -> tuple[int | None, str]:
        """(par, radan nimi) arkistosta, esim. (61, "Ahonkylä Disc Golf → NEW 2026")."""
        async with self.db.execute(
            "SELECT par, course FROM archived_competitions WHERE course_id = ? AND par IS NOT NULL "
            "ORDER BY played_on DESC LIMIT 1", (course_id,),
        ) as cur:
            row = await cur.fetchone()
        return (row[0], row[1]) if row else (None, "")

    # ------------------------------------------------------------------ #
    # Pelaajat (Discord-käyttäjän linkitykset)
    # ------------------------------------------------------------------ #
    async def get_player(self, discord_id: int | str) -> tuple[str | None, str | None]:
        async with self.db.execute("SELECT pdga, metrix FROM players WHERE discord_id = ?", (str(discord_id),)) as cur:
            row = await cur.fetchone()
        return (row[0], row[1]) if row else (None, None)

    async def set_player(self, discord_id: int | str, *, pdga: str | None = ..., metrix: str | None = ...) -> None:
        """Päivittää linkityksen. Arvo `None` poistaa linkin, puuttuva argumentti jättää ennalleen."""
        cur_pdga, cur_metrix = await self.get_player(discord_id)
        new_pdga = cur_pdga if pdga is ... else pdga
        new_metrix = cur_metrix if metrix is ... else metrix
        await self.db.execute(
            "INSERT INTO players(discord_id, pdga, metrix) VALUES (?,?,?) "
            "ON CONFLICT(discord_id) DO UPDATE SET pdga = excluded.pdga, metrix = excluded.metrix",
            (str(discord_id), new_pdga, new_metrix),
        )
        await self.db.commit()

    # ------------------------------------------------------------------ #
    # Seura
    # ------------------------------------------------------------------ #
    # ------------------------------------------------------------------ #
    # Metrix-ratingit (player_stats.py)
    # ------------------------------------------------------------------ #
    async def save_ratings(self, metrix_id: str, points: list[tuple[date, float]]) -> None:
        """Tallentaa ratingpisteet (päivä, rating); saman päivän arvo korvataan."""
        if not points:
            return
        await self.db.executemany(
            "INSERT INTO metrix_ratings VALUES (?,?,?) ON CONFLICT(metrix_id, rated_on) DO UPDATE SET rating = excluded.rating",
            [(metrix_id, d.isoformat(), float(r)) for d, r in points],
        )
        await self.db.commit()

    async def rating_history(self, metrix_id: str) -> list[tuple[date, float]]:
        async with self.db.execute(
            "SELECT rated_on, rating FROM metrix_ratings WHERE metrix_id = ? ORDER BY rated_on", (metrix_id,),
        ) as cur:
            return [(date.fromisoformat(d), r) for d, r in await cur.fetchall()]

    async def latest_ratings(self, metrix_ids: list[str] | set[str]) -> dict[str, float]:
        """Kunkin pelaajan viimeisin tallennettu rating."""
        ids = list(metrix_ids)
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        async with self.db.execute(
            f"SELECT r.metrix_id, r.rating FROM metrix_ratings r JOIN ("
            f"  SELECT metrix_id, MAX(rated_on) AS d FROM metrix_ratings WHERE metrix_id IN ({marks}) GROUP BY metrix_id"
            f") m ON m.metrix_id = r.metrix_id AND m.d = r.rated_on", ids,
        ) as cur:
            return {i: r for i, r in await cur.fetchall()}

    # ------------------------------------------------------------------ #
    # Bagtag (bagtag.py)
    # ------------------------------------------------------------------ #
    async def bagtags(self, season: int) -> list[tuple[int, str, str, str]]:
        """Kauden tagit järjestyksessä: (tagi, metrix_id, nimi, saatu)."""
        async with self.db.execute(
            "SELECT tag, metrix_id, name, since FROM bagtags WHERE season = ? ORDER BY tag", (season,),
        ) as cur:
            return [tuple(r) for r in await cur.fetchall()]

    async def round_totals(self, round_ids: list[str]) -> list[tuple[str, str, int | None, bool]]:
        """Monikierroksisen kisan yhteistulokset arkistosta: (metrix_id, nimi, heitot yhteensä, täysi).

        Täysi = pelaaja pelasi jokaisen kierroksen kaikki väylät.
        """
        if not round_ids:
            return []
        marks = ",".join("?" * len(round_ids))
        async with self.db.execute(
            f"""
            SELECT r.competition_id, r.metrix_id, r.name, r.class_name, r.total, r.to_par, r.holes, c.holes
            FROM archived_results r JOIN archived_competitions c USING (competition_id)
            WHERE r.competition_id IN ({marks}) AND r.metrix_id != ''
            """, round_ids,
        ) as cur:
            rows = await cur.fetchall()
        # Summa ja täyden tuloksen sääntö: records.round_totals (sama kuin kauden koosteessa).
        return [(t.key, t.name, t.total, t.complete) for t in round_totals(rows, round_ids)]

    async def ratings_on(self, metrix_ids: set[str] | list[str], day: str) -> dict[str, float]:
        """Kunkin pelaajan viimeisin tallennettu rating päivänä `day` (ISO) tai sitä ennen."""
        ids = list(metrix_ids)
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        async with self.db.execute(
            f"SELECT r.metrix_id, r.rating FROM metrix_ratings r JOIN ("
            f"  SELECT metrix_id, MAX(rated_on) AS d FROM metrix_ratings"
            f"  WHERE metrix_id IN ({marks}) AND rated_on <= ? GROUP BY metrix_id"
            f") m ON m.metrix_id = r.metrix_id AND m.d = r.rated_on", [*ids, day],
        ) as cur:
            return {i: r for i, r in await cur.fetchall()}

    async def archived_season(self, season: int) -> list[tuple[str, str, str, str]]:
        """Kauden arkistoidut kisat pelijärjestyksessä: (id, nimi, pelipäivä, kind)."""
        async with self.db.execute(
            "SELECT competition_id, name, played_on, kind FROM archived_competitions "
            "WHERE played_on LIKE ? ORDER BY played_on, competition_id", (f"{season}-%",),
        ) as cur:
            return [tuple(r) for r in await cur.fetchall()]

    async def season_rows(self, season: int, course_ids: tuple[str, ...]) -> list[tuple]:
        """Kauden kaikki arkistoidut kierrokset annetuilta layouteilta (season_summary.Row-kentät)."""
        if not course_ids:
            return []
        marks = ",".join("?" * len(course_ids))
        async with self.db.execute(
            f"""
            SELECT c.competition_id, c.name, c.played_on, c.kind, c.holes, r.metrix_id, r.name, r.class_name,
                   r.total, r.to_par, r.holes
            FROM archived_results r JOIN archived_competitions c USING (competition_id)
            WHERE c.played_on LIKE ? AND c.course_id IN ({marks})
            ORDER BY c.played_on, c.competition_id
            """,
            (f"{season}-%", *course_ids),
        ) as cur:
            return [tuple(r) for r in await cur.fetchall()]

    async def reset_bagtags(self, season: int) -> None:
        """Poistaa kauden tagit ja käsittelymerkinnät (uudelleenjako alusta)."""
        await self.db.execute(
            "DELETE FROM bagtag_changes WHERE competition_id IN "
            "(SELECT competition_id FROM bagtag_competitions WHERE season = ?)", (season,))
        await self.db.execute("DELETE FROM bagtag_competitions WHERE season = ?", (season,))
        await self.db.execute("DELETE FROM bagtags WHERE season = ?", (season,))
        await self.db.commit()

    async def bagtag_processed(self, competition_id: str) -> bool:
        async with self.db.execute(
            "SELECT 1 FROM bagtag_competitions WHERE competition_id = ?", (competition_id,),
        ) as cur:
            return await cur.fetchone() is not None

    async def save_bagtag_changes(self, season: int, competition_id: str, name: str, played_on: str,
                                  changes: list) -> None:
        """Tallentaa kisan tagivaihdot (bagtag.Change-lista) ja merkitsee kisan käsitellyksi."""
        for cid in competition_id.split(","):   # monikierroksinen: kaikki kierrokset käsitellyiksi
            await self.db.execute(
                "INSERT OR IGNORE INTO bagtag_competitions VALUES (?,?,?,?)", (cid, season, name, played_on),
            )
        for c in changes:
            await self.db.execute(
                "INSERT INTO bagtags VALUES (?,?,?,?,?) ON CONFLICT(season, metrix_id) DO UPDATE SET "
                "name = excluded.name, since = CASE WHEN bagtags.tag = excluded.tag THEN bagtags.since "
                "ELSE excluded.since END, tag = excluded.tag",
                (season, c.metrix_id, c.name, c.new, played_on),
            )
            await self.db.execute(
                "INSERT OR REPLACE INTO bagtag_changes VALUES (?,?,?,?)",
                (competition_id.split(",")[0], c.metrix_id, c.old, c.new),
            )
        await self.db.commit()

    async def club_member_ids(self) -> set[str]:
        async with self.db.execute("SELECT metrix_id FROM club_members") as cur:
            return {r[0] for r in await cur.fetchall()}

    async def add_club_member(self, metrix_id: str, name: str, now: datetime) -> None:
        await self.db.execute(
            "INSERT INTO club_members(metrix_id, name, added_at) VALUES (?,?,?) "
            "ON CONFLICT(metrix_id) DO UPDATE SET name = excluded.name",
            (metrix_id, name, int(now.timestamp())),
        )
        await self.db.commit()

    async def remove_club_member(self, metrix_id: str) -> bool:
        cur = await self.db.execute("DELETE FROM club_members WHERE metrix_id = ?", (metrix_id,))
        await self.db.commit()
        return cur.rowcount > 0

    async def club_members(self) -> list[tuple[str, str]]:
        async with self.db.execute("SELECT metrix_id, name FROM club_members ORDER BY name") as cur:
            return [(r[0], r[1]) for r in await cur.fetchall()]

    async def add_podium(self, metrix_id: str, name: str, comp: CompRow, class_name: str, place: int) -> bool:
        """Kirjaa palkintosijan. Palauttaa True, jos sija oli uusi."""
        cur = await self.db.execute(
            "INSERT OR IGNORE INTO club_podiums VALUES (?,?,?,?,?,?,?)",
            (metrix_id, name, comp.id, comp.name, class_name, place, _ts(comp.start_at)),
        )
        await self.db.commit()
        return cur.rowcount > 0

    async def club_ranking(
        self, since: datetime | None = None, until: datetime | None = None, limit: int = 10
    ) -> list[tuple[str, int, int, int, int]]:
        """(nimi, podiumit, voitot, 2. sijat, 3. sijat), eniten podiumeja saaneet ensin.

        `since`/`until` rajaavat kisapäivän (esim. yksi kausi).
        """
        conds, params = [], []
        if since:
            conds.append("played_at >= ?")
            params.append(_ts(since))
        if until:
            conds.append("played_at < ?")
            params.append(_ts(until))
        where = ("WHERE " + " AND ".join(conds)) if conds else ""
        async with self.db.execute(
            f"""
            SELECT name, COUNT(*), SUM(place = 1), SUM(place = 2), SUM(place = 3)
            FROM club_podiums {where}
            GROUP BY metrix_id ORDER BY COUNT(*) DESC, SUM(place = 1) DESC, name LIMIT ?
            """,
            (*params, limit),
        ) as cur:
            return [tuple(r) for r in await cur.fetchall()]

    # ------------------------------------------------------------------ #
    # Seuran pistekisa ja somejulkaisut
    # ------------------------------------------------------------------ #
    async def player_checked(self, metrix_id: str) -> bool:
        """Onko pelaajan seura jo tarkistettu profiilista."""
        return await self._scalar("SELECT 1 FROM checked_players WHERE metrix_id = ?", (metrix_id,)) is not None

    async def mark_player_checked(self, metrix_id: str, now: datetime) -> None:
        await self.db.execute("INSERT OR REPLACE INTO checked_players VALUES (?, ?)", (metrix_id, int(now.timestamp())))
        await self.db.commit()

    async def add_club_result(self, r: ClubResult) -> bool:
        """Tallentaa jäsenen tuloksen. Palauttaa True, jos tulos oli uusi."""
        cur = await self.db.execute(
            "INSERT OR IGNORE INTO club_results VALUES (?,?,?,?,?,?,?,?,?)",
            (r.metrix_id, r.name, r.competition_id, r.competition_name, r.kind.value,
             r.class_name, r.place, r.to_par, r.played_at),
        )
        await self.db.commit()
        return cur.rowcount > 0

    async def delete_club_results(self, competition_ids: list[str]) -> int:
        """Poistaa kisojen seurapisteet ja palkintosijat (uudelleenkirjausta varten). Palauttaa poistettujen tulosten määrän."""
        marks = ",".join("?" * len(competition_ids))
        cur = await self.db.execute(f"DELETE FROM club_results WHERE competition_id IN ({marks})", competition_ids)
        await self.db.execute(f"DELETE FROM club_podiums WHERE competition_id IN ({marks})", competition_ids)
        await self.db.commit()
        return cur.rowcount

    async def club_result_ids(self) -> set[str]:
        """Kisat, joista seurapisteet on jo kirjattu."""
        async with self.db.execute("SELECT DISTINCT competition_id FROM club_results") as cur:
            return {r[0] for r in await cur.fetchall()}

    async def count_club_results(self) -> int:
        return await self._scalar("SELECT COUNT(*) FROM club_results")

    async def club_results_between(self, since: datetime | None, until: datetime | None) -> list[ClubResult]:
        conds, params = [], []
        if since:
            conds.append("played_at >= ?")
            params.append(_ts(since))
        if until:
            conds.append("played_at < ?")
            params.append(_ts(until))
        where = ("WHERE " + " AND ".join(conds)) if conds else ""
        async with self.db.execute(f"SELECT * FROM club_results {where} ORDER BY played_at, competition_name", params) as cur:
            return [ClubResult(r[0], r[1], r[2], r[3], Kind(r[4]), r[5], r[6], r[7], r[8]) for r in await cur.fetchall()]

    async def pdga_links(self) -> list[tuple[str, str]]:
        """Kaikki PDGA-linkitykset: [(PDGA-numero, Discord-käyttäjän ID)]."""
        async with self.db.execute("SELECT pdga, discord_id FROM players WHERE pdga IS NOT NULL AND pdga != ''") as cur:
            return [(r[0], r[1]) for r in await cur.fetchall()]

    async def metrix_links(self) -> list[tuple[str, str]]:
        """Kaikki Metrix-linkitykset: [(Discord-käyttäjän ID, Metrix-ID)]."""
        async with self.db.execute("SELECT discord_id, metrix FROM players WHERE metrix IS NOT NULL AND metrix != ''") as cur:
            return [(r[0], r[1]) for r in await cur.fetchall()]

    async def discord_ids_for(self, metrix_ids: list[str]) -> dict[str, str]:
        """Metrix-ID -> Discord-käyttäjän ID niille, jotka ovat linkittäneet tunnuksensa."""
        if not metrix_ids:
            return {}
        q = ",".join("?" * len(metrix_ids))
        async with self.db.execute(f"SELECT metrix, discord_id FROM players WHERE metrix IN ({q})", metrix_ids) as cur:
            return {r[0]: r[1] for r in await cur.fetchall()}

    # ------------------------------------------------------------------ #
    # Kiekot
    # ------------------------------------------------------------------ #
    async def count_discs(self) -> int:
        return await self._scalar("SELECT COUNT(*) FROM discs")

    async def upsert_discs(self, discs: list[Disc], now: datetime, mark_announced: bool) -> list[Disc]:
        """Tallentaa kiekot. Palauttaa uudet kiekot (ei ennestään kannassa)."""
        async with self.db.execute("SELECT cert_number FROM discs") as cur:
            known = {r[0] for r in await cur.fetchall()}
        new = [d for d in {d.cert_number: d for d in discs}.values() if d.cert_number not in known]
        if new:
            await self.db.executemany(
                "INSERT INTO discs(cert_number, manufacturer, model, data, first_seen, announced) VALUES (?,?,?,?,?,?)",
                [(d.cert_number, d.manufacturer, d.model, json.dumps(d.__dict__, ensure_ascii=False),
                  int(now.timestamp()), int(mark_announced)) for d in new],
            )
            await self.db.executemany(
                "INSERT INTO discs_fts(cert_number, model, manufacturer) VALUES (?,?,?)",
                [(d.cert_number, d.model, d.manufacturer) for d in new],
            )
            await self.db.commit()
        return new

    async def unannounced_discs(self) -> list[Disc]:
        async with self.db.execute("SELECT data FROM discs WHERE announced = 0 ORDER BY first_seen") as cur:
            return [Disc(**json.loads(r[0])) for r in await cur.fetchall()]

    async def mark_discs_announced(self, certs: list[str]) -> None:
        await self.db.executemany("UPDATE discs SET announced = 1 WHERE cert_number = ?", [(c,) for c in certs])
        await self.db.commit()

    async def search_discs(self, text: str, limit: int = 25) -> list[Disc]:
        """Haku mallin nimellä. Täsmälleen oikea nimi ensin, sitten alkuosuma, sitten muut."""
        q = fts_query(text)
        if not q:
            return []
        async with self.db.execute(
            """
            SELECT d.data FROM discs_fts f JOIN discs d ON d.cert_number = f.cert_number
            WHERE discs_fts MATCH ?
            ORDER BY lower(d.model) != lower(?), lower(d.model) NOT LIKE lower(?) || '%', length(d.model), d.model
            LIMIT ?
            """,
            (q, text.strip(), text.strip(), limit),
        ) as cur:
            return [Disc(**json.loads(r[0])) for r in await cur.fetchall()]

    async def get_disc(self, cert_number: str) -> Disc | None:
        raw = await self._scalar("SELECT data FROM discs WHERE cert_number = ?", (cert_number,))
        return Disc(**json.loads(raw)) if raw else None

    async def get_flight_numbers(self, model: str) -> tuple[float, float, float, float] | None:
        async with self.db.execute(
            "SELECT speed, glide, turn, fade FROM flight_numbers WHERE model_key = ?", (model.strip().lower(),)
        ) as cur:
            row = await cur.fetchone()
        return tuple(row) if row else None  # type: ignore[return-value]

    async def set_flight_numbers(self, model: str, speed: float, glide: float, turn: float, fade: float) -> None:
        await self.db.execute(
            "INSERT INTO flight_numbers VALUES (?,?,?,?,?) ON CONFLICT(model_key) DO UPDATE SET "
            "speed = excluded.speed, glide = excluded.glide, turn = excluded.turn, fade = excluded.fade",
            (model.strip().lower(), speed, glide, turn, fade),
        )
        await self.db.commit()

    # ------------------------------------------------------------------ #
    # Löytökiekot ja kadonneet kiekot (cogs/found_discs.py)
    # ------------------------------------------------------------------ #
    async def disc_catalog(self) -> list[tuple[str, str]]:
        """Kaikki (valmistaja, malli) -parit PDGA:n kiekkolistasta kuvausten tulkintaan."""
        async with self.db.execute("SELECT DISTINCT manufacturer, model FROM discs") as cur:
            return [(r[0], r[1]) for r in await cur.fetchall()]

    async def add_found_disc(self, info, reporter_id: int | str | None, now: datetime) -> int:
        """Tallentaa löytökiekon (info = found_discs.DiscInfo). Palauttaa numeron."""
        cur = await self.db.execute(
            "INSERT INTO found_discs(text, manufacturer, model, color, name, hole, reporter_id, found_at)"
            " VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
            (info.text, info.manufacturer, info.model, info.color, info.name, info.hole,
             str(reporter_id) if reporter_id else None, _ts(now)),
        )
        await self.db.commit()
        return cur.lastrowid

    async def set_found_message(self, disc_id: int, channel_id: int, message_id: int) -> None:
        await self.db.execute("UPDATE found_discs SET channel_id = ?, message_id = ? WHERE id = ?",
                              (str(channel_id), str(message_id), disc_id))
        await self.db.commit()

    _FOUND_COLS = "id, text, manufacturer, model, color, name, hole, reporter_id, channel_id, message_id, found_at, status, claimed_by"

    def _found(self, r: tuple) -> dict:
        keys = [k.strip() for k in self._FOUND_COLS.split(",")]
        row = dict(zip(keys, r))
        row["found_at"] = self._dt(row["found_at"])
        return row

    async def get_found_disc(self, disc_id: int) -> dict | None:
        async with self.db.execute(f"SELECT {self._FOUND_COLS} FROM found_discs WHERE id = ?", (disc_id,)) as cur:
            r = await cur.fetchone()
        return self._found(r) if r else None

    async def found_discs(self, status: str = "open", limit: int = 500) -> list[dict]:
        """Löytökiekot uusin ensin."""
        async with self.db.execute(
            f"SELECT {self._FOUND_COLS} FROM found_discs WHERE status = ? ORDER BY id DESC LIMIT ?", (status, limit)
        ) as cur:
            return [self._found(r) for r in await cur.fetchall()]

    async def close_found_disc(self, disc_id: int, now: datetime) -> bool:
        cur = await self.db.execute(
            "UPDATE found_discs SET status = 'returned', closed_at = ? WHERE id = ? AND status = 'open'", (_ts(now), disc_id)
        )
        await self.db.commit()
        return cur.rowcount > 0

    async def claim_found_disc(self, disc_id: int, user_id: int | str) -> None:
        await self.db.execute("UPDATE found_discs SET claimed_by = ? WHERE id = ?", (str(user_id), disc_id))
        await self.db.commit()

    async def old_found_discs(self, before: datetime) -> list[dict]:
        """Avoimet löytökiekot, jotka on löydetty ennen `before` ja joista ei ole vielä muistutettu."""
        async with self.db.execute(
            f"SELECT {self._FOUND_COLS} FROM found_discs WHERE status = 'open' AND reminded = 0 AND found_at < ? ORDER BY id",
            (_ts(before),),
        ) as cur:
            return [self._found(r) for r in await cur.fetchall()]

    async def mark_found_reminded(self, ids: list[int]) -> None:
        await self.db.executemany("UPDATE found_discs SET reminded = 1 WHERE id = ?", [(i,) for i in ids])
        await self.db.commit()

    async def add_lost_disc(self, user_id: int | str, info, now: datetime) -> int:
        cur = await self.db.execute(
            "INSERT INTO lost_discs(user_id, text, manufacturer, model, color, name, created_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (str(user_id), info.text, info.manufacturer, info.model, info.color, info.name, _ts(now)),
        )
        await self.db.commit()
        return cur.lastrowid

    async def set_lost_message(self, lost_id: int, channel_id: int, message_id: int) -> None:
        await self.db.execute("UPDATE lost_discs SET channel_id = ?, message_id = ? WHERE id = ?",
                              (str(channel_id), str(message_id), lost_id))
        await self.db.commit()

    async def lost_discs(self, user_id: int | str | None = None) -> list[dict]:
        """Avoimet kadonneiden kiekkojen ilmoitukset (kaikki tai yhden käyttäjän)."""
        sql = ("SELECT id, user_id, text, manufacturer, model, color, name, created_at, channel_id, message_id"
               " FROM lost_discs WHERE status = 'open'")
        params: tuple = ()
        if user_id is not None:
            sql += " AND user_id = ?"
            params = (str(user_id),)
        async with self.db.execute(sql + " ORDER BY id", params) as cur:
            rows = await cur.fetchall()
        keys = ("id", "user_id", "text", "manufacturer", "model", "color", "name", "created_at", "channel_id", "message_id")
        return [dict(zip(keys, r)) for r in rows]

    async def close_lost_disc(self, lost_id: int, user_id: int | str) -> bool:
        cur = await self.db.execute(
            "UPDATE lost_discs SET status = 'closed' WHERE id = ? AND user_id = ? AND status = 'open'", (lost_id, str(user_id))
        )
        await self.db.commit()
        return cur.rowcount > 0

    # ------------------------------------------------------------------ #
    # Arvonnat (cogs/raffle.py)
    # ------------------------------------------------------------------ #
    async def add_raffle(self, text: str, creator_id: int, channel_id: int, message_id: int,
                         ends_at: datetime, now: datetime, members_only: bool = True) -> int:
        cur = await self.db.execute(
            "INSERT INTO raffles(text, creator_id, channel_id, message_id, created_at, ends_at, members_only)"
            " VALUES(?, ?, ?, ?, ?, ?, ?)",
            (text, str(creator_id), str(channel_id), str(message_id), _ts(now), _ts(ends_at), int(members_only)),
        )
        await self.db.commit()
        return cur.lastrowid

    async def is_open_members_raffle(self, message_id: int) -> bool:
        """Onko viesti avoin arvonta, joka on vain seuran jäsenille?"""
        async with self.db.execute(
            "SELECT 1 FROM raffles WHERE message_id = ? AND status = 'open' AND members_only = 1", (str(message_id),)
        ) as cur:
            return await cur.fetchone() is not None

    async def open_raffles(self) -> list[dict]:
        keys = ("id", "channel_id", "message_id", "members_only")
        async with self.db.execute(f"SELECT {', '.join(keys)} FROM raffles WHERE status = 'open' ORDER BY id") as cur:
            return [dict(zip(keys, r)) for r in await cur.fetchall()]

    async def due_raffles(self, now: datetime) -> list[dict]:
        """Päättyneet arvonnat, joiden voittajaa ei ole vielä ilmoitettu."""
        keys = ("id", "channel_id", "message_id", "status", "winner_id", "participants", "members_only")
        async with self.db.execute(
            f"SELECT {', '.join(keys)} FROM raffles WHERE status IN ('open', 'drawn') AND ends_at <= ? ORDER BY ends_at, id",
            (_ts(now),),
        ) as cur:
            return [dict(zip(keys, r)) for r in await cur.fetchall()]

    async def set_raffle_winner(self, raffle_id: int, winner_id: str | None, participants: int) -> None:
        await self.db.execute("UPDATE raffles SET status = 'drawn', winner_id = ?, participants = ? WHERE id = ? AND status = 'open'",
                              (winner_id, participants, raffle_id))
        await self.db.commit()

    async def set_raffle_status(self, raffle_id: int, status: str) -> None:
        await self.db.execute("UPDATE raffles SET status = ? WHERE id = ?", (status, raffle_id))
        await self.db.commit()
