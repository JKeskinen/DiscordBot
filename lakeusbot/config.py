"""Botin asetukset.

Kaikki asetukset luetaan ympäristömuuttujista. Ne ladataan kolmesta tiedostosta:

    .secrets/salaisuudet.env   tunnukset, salasanat ja alennuskoodit (SECRET_KEYS). Vain botin
                               koneella, ei koskaan gittiin. Malli: .secrets.example/salaisuudet.env
    asetukset.env              kaikki muut asetukset (kanavat, kellonajat, kuvat …). Gitissä,
                               joten niitä voi muuttaa pull requestilla ilman koneelle kirjautumista.
    .env                       vanha yhdistetty tiedosto ja paikalliset poikkeukset (valinnainen).
                               Siirto: python scripts/jaa_env.py

Jos sama asetus on monessa paikassa, voimassa on ensimmäinen: ympäristömuuttuja, .env,
.secrets/salaisuudet.env, asetukset.env. Salaisuuksia ei saa kirjoittaa asetukset.env-tiedostoon:
botti ei käynnisty, jos siellä on jokin SECRET_KEYS-arvo.

Jos haluat lisätä uuden asetuksen:
1. lisää kenttä `Config`-luokkaan,
2. lue se `Config.load()`-metodissa,
3. lisää rivi `.env.example`-tiedostoon selityksen kanssa (salaisuus myös SECRET_KEYS-listaan).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import dotenv_values, load_dotenv

from .services.weather import WeatherLimits

# Maakuntavalinnat /kisat- ja /tulokset-komennoissa.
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


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip().replace(",", ".")
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _latlon(name: str, default: tuple[float, float]) -> tuple[float, float]:
    """"62.79,22.84" -> (62.79, 22.84). Virheellinen tai puuttuva -> oletus."""
    try:
        lat, lng = (float(v) for v in os.environ.get(name, "").split(","))
        return lat, lng
    except ValueError:
        return default


def _list(name: str, default: tuple[str, ...] = ()) -> tuple[str, ...]:
    """Pilkuilla eroteltu lista. Tyhjä tai puuttuva -> oletus."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return tuple(p.strip() for p in raw.split(",") if p.strip())


DEFAULT_LAYOUTS = ("46755=Ahonkylä NEW 2026",)


def _layouts(name: str, default: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """"46755=Ahonkylä NEW 2026,18711" -> (("46755", "Ahonkylä NEW 2026"), ("18711", "")).

    Layoutin nimi on vapaaehtoinen: se näytetään ennätysviesteissä Metrix-numeron sijaan.
    """
    pairs = []
    for part in _list(name, default):
        layout_id, _, label = part.partition("=")
        if layout_id.strip():
            pairs.append((layout_id.strip(), label.strip()))
    return tuple(pairs)


WEEKDAY_NAMES = ("ma", "ti", "ke", "to", "pe", "la", "su")


def _clock(name: str, default: time) -> time:
    """"03:00" -> time(3, 0). Virheellinen tai puuttuva arvo = oletus."""
    try:
        return datetime.strptime(os.environ.get(name, "").strip(), "%H:%M").time()
    except ValueError:
        return default


def _weekdays(name: str, default: tuple[int, ...]) -> tuple[int, ...]:
    """"ti,pe" -> (1, 4). Hyväksyy suomalaiset lyhenteet (ma–su) ja numerot 0–6 (0 = ma).

    Tuntemattomat arvot ohitetaan; jos yhtään kelvollista ei jää, käytetään oletusta.
    """
    days = set()
    for part in _list(name):
        part = part.lower()[:2]
        if part in WEEKDAY_NAMES:
            days.add(WEEKDAY_NAMES.index(part))
        elif part.isdigit() and 0 <= int(part) <= 6:
            days.add(int(part))
    return tuple(sorted(days)) or default


SECRETS_FILE = Path(".secrets/salaisuudet.env")
SETTINGS_FILE = Path("asetukset.env")
# Salaiset arvot: vain .secrets/salaisuudet.env (tai .env), ei koskaan gitissä olevaan asetukset.env:iin.
SECRET_KEYS = (
    "DISCORD_TOKEN", "METRIX_EMAIL", "METRIX_PASSWORD", "METRIX_COOKIE", "PDGA_API_USER", "PDGA_API_PASSWORD",
    "INSTAGRAM_ACCESS_TOKEN", "FACEBOOK_ACCESS_TOKEN", "NEWS_IMAGE_TOKEN", "ANTHROPIC_API_KEY", "EDUT",
)


# Botin kansio (DiscordBot). Asetustiedostot ja suhteellinen DB_PATH luetaan tästä kansiosta,
# vaikka botti käynnistettäisiin muualta (esim. pikakuvakkeesta tai ajastuksesta).
REPO_ROOT = Path(__file__).resolve().parent.parent


def repo_path(value: str | os.PathLike) -> Path:
    """Suhteellinen polku botin kansiosta: "data/x.sqlite3" -> <DiscordBot>/data/x.sqlite3."""
    path = Path(value)
    return path if path.is_absolute() or str(value) == ":memory:" else REPO_ROOT / path


def load_settings(env_file: str | os.PathLike | None = None, base: Path | None = None) -> None:
    """Lataa .env, salaisuudet ja asetukset ympäristömuuttujiksi (ensimmäinen arvo jää voimaan)."""
    root = base or REPO_ROOT
    settings = root / SETTINGS_FILE
    if settings.is_file():
        leaked = [k for k, v in dotenv_values(settings).items() if k in SECRET_KEYS and (v or "").strip()]
        if leaked:
            raise SystemExit(f"{settings} sisältää salaisuuksia ({', '.join(leaked)}). Siirrä ne tiedostoon "
                             f"{SECRETS_FILE}, koska {settings} on gitissä ja julkinen.")
    load_dotenv(env_file or root / ".env")
    load_dotenv(root / SECRETS_FILE)
    load_dotenv(settings)


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "kyllä", "on"}


@dataclass(frozen=True)
class Channels:
    """Kanavat (tai ketjut), joihin botti postaa automaattiset ilmoitukset.

    Nämä ovat oletusarvoja. Palvelimen ylläpitäjä voi vaihtaa niitä
    Discordissa komennolla `/asetukset`, jolloin tietokannan arvo voittaa.
    """

    pdga: int | None = None        # uudet PDGA-kisat
    weekly: int | None = None      # uudet viikko- ja parikisat
    results: int | None = None     # tulokset ja kisat: tarinavideot (jäsenten tulokset, Onnea kisaan, viikkarit) ja onnittelut
    spots: int | None = None       # "paikat vähissä" -hälytykset
    discs: int | None = None       # uudet PDGA-hyväksytyt kiekot
    social: int | None = None      # keli ja rata: aamun kelitervehdysvideo (esim. #keli-ja-rata)
    home: int | None = None        # kotiradan kilpailut: uudet viikkarit ja ilmoittautumiset (esim. #ahonkylän-kilpailut)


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
    # Aikataulut
    fetch_time: time = time(3, 0)         # Metrixin kisahaku kerran päivässä tähän aikaan
    announce_days: tuple[int, ...] = (1, 4)  # uudet kisat ja vähät paikat ilmoitetaan näinä päivinä (0 = ma ... 6 = su)
    announce_hour: int = 10
    announce_minute: int = 0
    reg_soon_days: int = 7                # "ilmoittautuminen aukeaa pian" näin monta päivää ennen
    results_hour: int = 21                # pelattujen kisojen tulokset kerran päivässä tähän aikaan
    results_minute: int = 30
    pdga_hour: int = 4                    # PDGA:n päivittäinen haku tämän tunnin jälkeen
    # Hakujen laajuus päivinä
    pdga_lookahead_days: int = 365
    area_lookahead_days: int = 60
    finland_lookahead_days: int = 14
    announce_on_first_run: bool = False
    club_role: str = "CLUB"              # Discord-rooli seuran Metrix-jäsenille (/edut)
    club_welcome: str = "Tervetuloa, {nimi}! Olet seuran {seura} jäsen ja sait CLUB-roolin. 🥏"
    welcome_new_members: bool = False   # uusi jäsen saa yksityisviestin (vaatii Server Members Intentin)
    found_discs_inbox: bool = False     # löytökiekkojen ilmoituskanava (vaatii Message Content Intentin)
    found_discs_keep_days: int = 180    # muistutus ylläpidolle, kun löytökiekko on ollut listalla näin kauan
    welcome_dm: str = ""                 # yksityisviestin teksti, {nimi} ja {seura}; tyhjä = oletusteksti
    metrix_club_id: str = ""             # seuran id Metrixissä (discgolfmetrix.com/club/<id>), jäsenlistaa varten
    club_exclude_members: tuple[str, ...] = ()   # Metrix-numerot, joita ei lasketa jäseniksi (botin oma tunnus)
    metrix_cookie: str = field(default="", repr=False)
    metrix_email: str = field(default="", repr=False)
    metrix_password: str = field(default="", repr=False)
    pdga_api_user: str = field(default="", repr=False)
    pdga_api_password: str = field(default="", repr=False)
    # Tarinat ja kelitervehdys (Instagram ja Discord)
    club_color: str = "#ffcd00"          # seuran pääväri kuviin
    club_logo: str = ""                  # polku seuran logoon (PNG), tyhjä = ei logoa
    club_photos: str = ""                # taustakuvat radalta: kansio tai pilkuilla eroteltu lista (kesä)
    club_photos_winter: str = ""         # talvikuvat (marras–maaliskuu); tyhjä = CLUB_PHOTOS ympäri vuoden
    course_logo: str = ""                # radan logo (PNG): videon puolivälissä seuran logo vaihtuu siihen
    story_photos: str = ""               # tarinatyypin oma kuva: "aktiivisuus=…,kisat=…,tulokset=…"
    holiday_photos: str = "data/juhlat"  # juhlapäivien kuvat: <kansio>/<avain>.jpg (holidays.py)
    photo_sun: str = ""                  # auringon paikka kuvissa valonsäteille: "kuva.jpg=0.76,0.38;..."
    story_template: str = ""             # oma tarinapohja (PNG 1080×1920, logo mukana)
    club_video: str = ""                 # taustavideo kelitervehdykseen (MP4), ohittaa taustakuvat
    source_logos: str = ""               # lähteiden logot (pilkuilla eroteltu lista kuvatiedostoja)
    home_course: str = "Ahonkylä Disc Golf"  # kotirata, kuten Metrixissä (osa nimestä riittää)
    weather_place: str = "Ilmajoki"      # paikkakunta sääennusteelle (Ilmatieteen laitos)
    home_latlon: tuple[float, float] = (62.7568, 22.7086)   # kotirata (Ahonkylä, Metrix): viikkoennuste ja auringonlasku
    saavideo: str = ""                   # sääennustevideon ohjelma (saavideo/); tyhjä = repon käännös, "off" = Python-piirto
    home_course_slug: str = "ahonkyla-discgolf"   # kotirata frisbeegolfradat.fi:ssä (radan tila)
    nearby_cities: tuple[str, ...] = ("ilmajoki", "seinajoki")  # kunnat, joiden radat ovat lähiratoja
    nearby_courses: tuple[str, ...] = () # lähiradat käsin (ohittaa haun frisbeegolfradat.fi:stä)
    weather_limits: "WeatherLimits" = field(default_factory=lambda: WeatherLimits())   # kelitervehdyksen rajat
    instagram_user_id: str = ""          # Instagram-ammattilaistilin id (docs/INSTAGRAM.md)
    instagram_token: str = ""            # sivun pääsytunnus (salaisuus, vain .env-tiedostoon)
    instagram_auto: bool = True          # aamun kelitervehdys julkaistaan Instagramiin automaattisesti
    facebook_page_id: str = ""           # seuran Facebook-sivun id: tarinat myös sivulle (docs/INSTAGRAM.md)
    facebook_token: str = ""             # sivun pääsytunnus (oletus INSTAGRAM_ACCESS_TOKEN), vaatii pages_manage_posts
    facebook_auto: bool = True           # automaattiset tarinat ja viikkariraportti myös Facebook-sivulle
    club_week_hour: int = 20             # viikon tulokset -tarina sunnuntaisin tähän aikaan, -1 = ei automaattista
    greeting_hour: int = 8               # kelitervehdyksen kellonaika, -1 = ei automaattista tervehdystä
    week_forecast_hour: int = 9          # viikkoennuste maanantaisin tähän aikaan, -1 = ei automaattista
    weekend_forecast_hour: int = 17      # viikonloppuennuste keskiviikkoisin tähän aikaan, -1 = ei automaattista
    weather_rain_place: str = "Kauhava"  # sadetta mittaava sääasema sateisimman päivän tilastoon (ei näy teksteissä)
    weather_sayings: str = "data/saasanonnat.txt"   # viikonloppuennusteen sanonnat ja kalenteririvit (muokattava)
    comp_morning_hour: int = 9           # kisapäivän "Onnea kisaan!" -tsemppi tähän aikaan, -1 = ei automaattista
    comp_instagram: bool = False         # kisapäivän automaattiset julkaisut myös Instagramiin (aluksi vain Discord)
    visitor_sheet_id: str = ""           # kävijälaskurin Google-taulukko (visitors.py), tyhjä = ei kävijäraportteja
    visitor_sheet_gid: str = "87451547"  # välilehden gid (COLLECTORHUB-DATA)
    google_calendars: str = ""           # kisakalenterit "koti=<id>,pdga=<id>,isot=<id>" (docs/KALENTERI.md)
    google_service_account_file: str = "data/google-palvelutili.json"   # palvelutilin avain, ei repoon
    big_names: tuple[str, ...] = ("European Open", "Nokia Open", "Finnish Open")   # isot kisat nimen perusteella
    calendar_days: int = 365             # kuinka pitkälle eteenpäin kisat viedään kalenteriin
    site_sheet_id: str = ""              # uuden nettisivuston Google-taulukko LakeusSiteData (docs/SIVUSTO.md), tyhjä = pois
    site_url: str = "https://www.lakeusdiscgolf.com"   # nettisivun osoite uutisen linkkiin (/uutinen)
    news_image_repo: str = ""            # uutisten kuvarepo "omistaja/repo" (docs/UUTISET.md), tyhjä = uutiset ilman kuvia
    news_image_token: str = ""           # kuvarepon tunnus (salaisuus, vain .secrets-kansioon)
    anthropic_api_key: str = ""          # kisauutisten luonnokset (salaisuus, vain .secrets-kansioon), tyhjä = ei luonnoksia
    news_drafts: bool = True             # luonnos automaattisesti kotiradan virallisista kisoista
    news_budget_usd: float = 5.0         # luonnosten hinta enintään vuodessa (dollaria)
    visitor_report_hour: int = 10        # kävijäraportit ma (viikko) ja kuun 1. (kuukausi) tähän aikaan, -1 = ei
    comp_evening_hour: int = 21          # PDGA-kisojen illan tulokset tästä alkaen (klo 23 asti), -1 = ei automaattista
    record_layouts: tuple[str, ...] = ("46755",)   # layoutit, joille pidetään rataennätystä (46755 = Ahonkylä NEW 2026)
    record_layout_names: tuple[tuple[str, str], ...] = (("46755", "Ahonkylä NEW 2026"),)   # layoutin näyttönimi
    record_competitions: tuple[str, ...] = ("viikkari", "seuranmestaruus")   # ennätykseen kelpaavat kisat nimen osalla (+ PDGA)
    # Yhteistyökumppanit eli väyläisännät (sponsors.py, docs/YHTEISTYO.md)
    sponsor_logos: str = "data/vaylaisannat"   # logot: vayla_<numero>_<nimi>.png; puuttuva kansio = ei isäntiä
    sponsor_drive_folder: str = ""       # Google Drive -kansion tunnus, josta logot kopioidaan; tyhjä = ei kopiointia
    sponsor_videos: str = "data/vaylaisanta-videot"   # Reels-videot (ilman ääntä) käsin ladattaviksi
    sponsor_annual: str = "nimet"        # vuosikooste: nimet, lista, paneeli tai logot (sponsor_stories.ANNUAL_LAYOUTS)
    sponsor_style: str = "tumma"         # Instagram-tarinoiden tyyli: tumma (mustavalkoinen kuva) tai eloisa (värikuva)
    sponsor_contact: str = ""            # kumppanihaun yhteystieto tarinaan, esim. sähköpostiosoite
    sponsor_info: str = ""               # kumppanihaun lisätietosivu, esim. www.lakeusdiscgolf.com
    sponsor_font: str = "data/fontit/JosefinSans-Bold.ttf"   # Ahonkylän fontti kumppanihaun VÄYLÄISÄNNYYS-osaan
    sponsor_waves: str = "data/logot/ahonkyla-DG-elementti-02.png"   # kultaiset aallot (Ahonkylän graafinen elementti)
    sponsor_period: str = ""             # sopimuskausi tarinaan, esim. 2025-2027; tyhjä = ei näytetä
    sponsor_hour: int = -1               # väyläisännän esittely viikkarikaudella tähän aikaan, -1 = ei automaattista
    sponsor_days: tuple[int, ...] = (2,)  # ... näinä viikonpäivinä (oletus ke)

    @classmethod
    def load(cls, env_file: str | os.PathLike | None = None, require_token: bool = True) -> "Config":
        load_settings(env_file)
        token = os.environ.get("DISCORD_TOKEN", "").strip()
        if require_token and not token:
            raise SystemExit(f"DISCORD_TOKEN puuttuu. Lisää se tiedostoon {SECRETS_FILE} "
                             "(malli: .secrets.example/salaisuudet.env).")
        return cls(
            token=token,
            guild_id=_int("DISCORD_GUILD_ID"),
            channels=Channels(
                pdga=_int("CHANNEL_PDGA"),
                weekly=_int("CHANNEL_WEEKLY"),
                results=_int("CHANNEL_RESULTS"),
                spots=_int("CHANNEL_SPOTS"),
                discs=_int("CHANNEL_DISCS"),
                social=_int("CHANNEL_SOCIAL"),
                home=_int("CHANNEL_HOME"),
            ),
            db_path=repo_path(os.environ.get("DB_PATH", "data/lakeusbot.sqlite3")),
            home_region=os.environ.get("HOME_REGION", "Etelä-Pohjanmaa").strip(),
            club_name=os.environ.get("CLUB_NAME", "Lakeus Disc Golf").strip(),
            metrix_club_id=os.environ.get("METRIX_CLUB_ID", "").strip(),
            club_exclude_members=tuple(x.strip() for x in os.environ.get("CLUB_EXCLUDE_MEMBERS", "").split(",") if x.strip()),
            club_role=os.environ.get("CLUB_ROLE", "CLUB").strip(),
            welcome_new_members=_bool("WELCOME_NEW_MEMBERS", False),
            found_discs_inbox=_bool("FOUND_DISCS_INBOX", False),
            found_discs_keep_days=_int("FOUND_DISCS_KEEP_DAYS", 180),
            welcome_dm=os.environ.get("WELCOME_DM", "").strip().replace("\\n", "\n"),
            club_welcome=os.environ.get("CLUB_WELCOME", "").strip()
            or "Tervetuloa, {nimi}! Olet seuran {seura} jäsen ja sait CLUB-roolin. 🥏",
            country=os.environ.get("COUNTRY", "FI").strip(),
            timezone=ZoneInfo(os.environ.get("TZ_NAME", "Europe/Helsinki")),
            fetch_time=_clock("FETCH_TIME", time(3, 0)),
            announce_days=_weekdays("ANNOUNCE_DAYS", (1, 4)),
            announce_hour=_int("ANNOUNCE_HOUR", 10),
            announce_minute=_int("ANNOUNCE_MINUTE", 0),
            reg_soon_days=_int("REG_SOON_DAYS", 7),
            results_hour=_int("RESULTS_HOUR", 21),
            results_minute=_int("RESULTS_MINUTE", 30),
            pdga_hour=_int("PDGA_HOUR", 4),
            pdga_lookahead_days=_int("PDGA_LOOKAHEAD_DAYS", 365),
            area_lookahead_days=_int("AREA_LOOKAHEAD_DAYS", 60),
            finland_lookahead_days=_int("FINLAND_LOOKAHEAD_DAYS", 14),
            announce_on_first_run=_bool("ANNOUNCE_ON_FIRST_RUN", False),
            metrix_cookie=os.environ.get("METRIX_COOKIE", "").strip(),
            metrix_email=os.environ.get("METRIX_EMAIL", "").strip(),
            metrix_password=os.environ.get("METRIX_PASSWORD", ""),
            pdga_api_user=os.environ.get("PDGA_API_USER", "").strip(),
            pdga_api_password=os.environ.get("PDGA_API_PASSWORD", ""),
            club_color=os.environ.get("CLUB_COLOR", "#ffcd00").strip(),
            club_logo=os.environ.get("CLUB_LOGO", "").strip(),
            club_photos=os.environ.get("CLUB_PHOTOS", "").strip(),
            club_photos_winter=os.environ.get("CLUB_PHOTOS_WINTER", "").strip(),
            photo_sun=os.environ.get("PHOTO_SUN", "").strip(),
            story_photos=os.environ.get("STORY_PHOTOS", "").strip(),
            holiday_photos=os.environ.get("HOLIDAY_PHOTOS", "").strip() or "data/juhlat",
            course_logo=os.environ.get("COURSE_LOGO", "").strip(),
            story_template=os.environ.get("STORY_TEMPLATE", "").strip(),
            club_video=os.environ.get("CLUB_VIDEO", "").strip(),
            source_logos=os.environ.get("SOURCE_LOGOS", "").strip(),
            home_course=os.environ.get("HOME_COURSE", "Ahonkylä Disc Golf").strip(),
            weather_place=os.environ.get("WEATHER_PLACE", "Ilmajoki").strip(),
            home_latlon=_latlon("HOME_LATLON", (62.7568, 22.7086)),
            saavideo=os.environ.get("SAAVIDEO", "").strip(),
            home_course_slug=os.environ.get("HOME_COURSE_SLUG", "ahonkyla-discgolf").strip(),
            nearby_cities=_list("NEARBY_CITIES", ("ilmajoki", "seinajoki")),
            nearby_courses=_list("NEARBY_COURSES"),
            weather_limits=WeatherLimits(
                min_temp=_float("WEATHER_MIN_TEMP", -15), max_wind=_float("WEATHER_MAX_WIND", 12),
                calm_wind=_float("WEATHER_CALM_WIND", 5), perfect_wind=_float("WEATHER_PERFECT_WIND", 4),
                perfect_temp=_float("WEATHER_PERFECT_TEMP", 20), rough_wind=_float("WEATHER_ROUGH_WIND", 8),
                frost_temp=_float("WEATHER_FROST_TEMP", -5), hot_temp=_float("WEATHER_HOT_TEMP", 30),
                cold_rain_temp=_float("WEATHER_COLD_RAIN_TEMP", 3)),
            instagram_user_id=os.environ.get("INSTAGRAM_USER_ID", "").strip(),
            instagram_token=os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip(),
            instagram_auto=_bool("INSTAGRAM_AUTO_PUBLISH", True),
            facebook_page_id=os.environ.get("FACEBOOK_PAGE_ID", "").strip(),
            facebook_token=(os.environ.get("FACEBOOK_ACCESS_TOKEN", "").strip()
                            or os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()),
            facebook_auto=_bool("FACEBOOK_AUTO_PUBLISH", True),
            greeting_hour=_int("GREETING_HOUR", 8),
            week_forecast_hour=_int("WEEK_FORECAST_HOUR", 9),
            weekend_forecast_hour=_int("WEEKEND_FORECAST_HOUR", 17),
            weather_rain_place=os.environ.get("WEATHER_RAIN_PLACE", "").strip() or "Kauhava",
            weather_sayings=os.environ.get("WEATHER_SAYINGS", "").strip() or "data/saasanonnat.txt",
            club_week_hour=_int("CLUB_WEEK_HOUR", 20),
            comp_morning_hour=_int("COMP_MORNING_HOUR", 9),
            comp_evening_hour=_int("COMP_EVENING_HOUR", 21),
            comp_instagram=_bool("COMP_INSTAGRAM", False),
            visitor_sheet_id=os.environ.get("VISITOR_SHEET_ID", "").strip(),
            visitor_sheet_gid=os.environ.get("VISITOR_SHEET_GID", "").strip() or "87451547",
            visitor_report_hour=_int("VISITOR_REPORT_HOUR", 10),
            google_calendars=os.environ.get("GOOGLE_CALENDARS", "").strip(),
            google_service_account_file=os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
            or "data/google-palvelutili.json",
            site_sheet_id=os.environ.get("SITE_SHEET_ID", "").strip(),
            site_url=os.environ.get("SITE_URL", "").strip().rstrip("/") or "https://www.lakeusdiscgolf.com",
            news_image_repo=os.environ.get("NEWS_IMAGE_REPO", "").strip(),
            news_image_token=os.environ.get("NEWS_IMAGE_TOKEN", "").strip(),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", "").strip(),
            news_drafts=_bool("NEWS_DRAFTS", True),
            news_budget_usd=_float("NEWS_BUDGET_USD", 5.0),
            big_names=_list("BIG_NAMES", ("European Open", "Nokia Open", "Finnish Open")),
            calendar_days=_int("CALENDAR_DAYS", 365),
            record_layouts=tuple(i for i, _ in _layouts("RECORD_LAYOUTS", DEFAULT_LAYOUTS)),
            record_layout_names=_layouts("RECORD_LAYOUTS", DEFAULT_LAYOUTS),
            record_competitions=_list("RECORD_COMPETITIONS", ("viikkari", "seuranmestaruus")),
            sponsor_logos=os.environ.get("SPONSOR_LOGOS", "").strip() or "data/vaylaisannat",
            sponsor_drive_folder=os.environ.get("SPONSOR_DRIVE_FOLDER", "").strip(),
            sponsor_period=os.environ.get("SPONSOR_PERIOD", "").strip(),
            sponsor_contact=os.environ.get("SPONSOR_CONTACT", "").strip(),
            sponsor_info=os.environ.get("SPONSOR_INFO", "").strip(),
            sponsor_font=os.environ.get("SPONSOR_FONT", "").strip() or "data/fontit/JosefinSans-Bold.ttf",
            sponsor_waves=os.environ.get("SPONSOR_WAVES", "").strip() or "data/logot/ahonkyla-DG-elementti-02.png",
            sponsor_style=(os.environ.get("SPONSOR_STYLE", "").strip().lower() or "tumma"),
            sponsor_annual=(os.environ.get("SPONSOR_ANNUAL", "").strip().lower() or "nimet"),
            sponsor_videos=os.environ.get("SPONSOR_VIDEOS", "").strip() or "data/vaylaisanta-videot",
            sponsor_hour=_int("SPONSOR_HOUR", -1),
            sponsor_days=_weekdays("SPONSOR_DAYS", (2,)),
        )

    @property
    def watched_regions(self) -> list[str]:
        """Maakunnat, joiden kaikki kisat haetaan (lähimaakunnat)."""
        regions = list(REGIONS["mk"])
        if self.home_region not in regions:
            regions.insert(0, self.home_region)
        return regions
