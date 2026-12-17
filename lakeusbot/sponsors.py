"""Yhteistyökumppanit eli väyläisännät: logot kansiosta ja mainosten tekstit.

Logot ovat kansiossa SPONSOR_LOGOS (oletus data/vaylaisannat). Tiedosto nimetään
väylän ja isännän mukaan:

    vayla_<väylän numero>_<isännän nimi>.<png|jpg|jpeg|webp>

Esimerkiksi:

    vayla_1_Ilmajoki.png
    vayla_3_POP Pankki Lakeus.png
    vayla_6_stark.jpg                 -> "Stark" (pelkät pienet kirjaimet: sanat isolla alkukirjaimella)
    vayla_8_Palon_Katsastus_Oy.png    -> "Palon Katsastus Oy" (alaviiva = välilyönti)
    vayla_6_STARK.png                 -> "STARK" (muuten nimi sellaisenaan)
    vayla_3_PopPankkiLakeus.png       -> "Pop Pankki Lakeus" (isot kirjaimet erottavat sanat)
    vayla_10_JuhaYlinen_pysty.png     -> "Juha Ylinen" (_pysty/_vaaka = saman logon versio)

Saman väylän versioista käytetään ensisijaisesti tiedostoa ilman versiota, sitten vaakaversiota.
PDF/SVG-tiedostot saavat olla kansiossa, kunhan samalla väylällä on myös PNG tai JPG.

Nimi kirjoitetaan niin kuin se halutaan näkyvän tekstissä. Myös "väylä_3_…" ja "vayla-3-…"
kelpaavat. Muut tiedostot (esim. desktop.ini, .svg, .pdf) ohitetaan, ja /julkaisu kertoo
ohitetuista kuvista. Jos kansiota ei ole, isäntiä ei ole: mikään ei kaadu.

Kolme käyttöä (cogs/social.py, kuvat sponsor_stories.py):
    vuosikooste    kaikki isännät yhdessä tarinassa (offseason: "Kiitos väyläisännät")
    esittely       yksi isäntä kerrallaan, vuorotellen väylä kerrallaan (viikkarikaudella)
    viikkari       "Tämän viikkokisan isäntänä: <isäntä>" ja logo viikkariraportin yhteydessä
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf"}
# Saman logon useasta tiedostomuodosta käytetään ensimmäinen: PNG, SVG, WEBP, JPG, PDF
_SUFFIX_ORDER = {".png": 0, ".svg": 1, ".webp": 2, ".jpg": 3, ".jpeg": 3, ".pdf": 4}
DEFAULT_DIR = "data/vaylaisannat"
HASHTAGS = "#frisbeegolf #discgolf #väyläisäntä"

_FILE_RE = re.compile(r"^v[äa]yl[äa]\s*[_\- ]?\s*(\d{1,2})\s*[_\- ]+\s*(.+?)\s*$", re.I)
_VARIANT_RE = re.compile(r"[\s_\-]+(pysty|vaaka|v[äa]ri|valkoinen|musta)$", re.I)
_VARIANT_ORDER = {"": 0, "vaaka": 1, "pysty": 2}
_LOWER_FORMS = {"oy": "Oy", "oyj": "Oyj", "ab": "Ab", "ry": "ry", "ky": "Ky", "tmi": "Tmi", "ja": "ja"}
_COMPANY_WORDS = {"oy", "oyj", "ab", "ry", "ky", "tmi"}


@dataclass(frozen=True)
class Sponsor:
    """Väyläisäntä: väylä, nimi ja logotiedosto."""

    hole: int
    name: str
    logo: str

    @property
    def text(self) -> str:
        return f"{self.name} (väylä {self.hole})"

    @property
    def many(self) -> bool:
        """Useampi isäntä samalla väylällä (yhdistetty by_hole():lla, logot rivinvaihdolla erotettuina)."""
        return LOGO_SEP in self.logo


LOGO_SEP = "\n"


def _join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " ja " + names[-1]


def by_hole(sponsors: list[Sponsor]) -> list[Sponsor]:
    """Saman väylän isännät yhdeksi: nimet "A ja B", logot yhdessä (piirretään vierekkäin)."""
    groups: dict[int, list[Sponsor]] = {}
    for s in sponsors:
        groups.setdefault(s.hole, []).append(s)
    return [g[0] if len(g) == 1 else Sponsor(hole, _join_names([x.name for x in g]),
                                              LOGO_SEP.join(x.logo for x in g))
            for hole, g in sorted(groups.items())]


@dataclass
class SponsorFolder:
    """Kansion sisältö: isännät väylän mukaan järjestettynä ja ohitetut tiedostot (syineen)."""

    path: str
    sponsors: list[Sponsor] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    exists: bool = True

    @property
    def holes(self) -> list[Sponsor]:
        """Isännät väylittäin: saman väylän isännät yhdessä (esittely, viikkari, kortit)."""
        return by_hole(self.sponsors)

    def problems(self) -> str:
        """Lyhyt huomautus ohitetuista tiedostoista /julkaisu-vastaukseen. Tyhjä = ei huomautettavaa."""
        if not self.skipped:
            return ""
        shown = ", ".join(self.skipped[:6]) + (" …" if len(self.skipped) > 6 else "")
        return f"Ohitettiin {len(self.skipped)} tiedostoa: {shown}"


def display_name(raw: str) -> str:
    """Tiedostonimen nimiosa tekstiksi: alaviivat välilyönneiksi; pelkät pienet kirjaimet isoalkuisiksi.

    Muuten nimi jää sellaiseksi kuin se on kirjoitettu (STARK pysyy STARKina)."""
    raw = re.sub(r"(?<=[a-zåäö])(?=[A-ZÅÄÖ])", " ", raw)       # PopPankkiLakeus -> Pop Pankki Lakeus
    name = " ".join(raw.replace("_", " ").split())
    if name[:1].islower() and not name.islower():
        name = name[:1].upper() + name[1:]
    if name.islower():
        return " ".join(_LOWER_FORMS.get(w, w[:1].upper() + w[1:]) for w in name.split(" "))
    return name


def _split_variant(stem: str) -> tuple[str, str]:
    m = _VARIANT_RE.search(stem)
    return (stem[:m.start()], m.group(1).lower()) if m else (stem, "")


def is_logo_name(name: str) -> bool:
    """Drive-kopioon kelpaava nimi: vayla_N_nimi (muut, esim. sopimukset, jätetään Driveen)."""
    return parse_filename(name) is not None


def parse_filename(filename: str) -> tuple[int, str] | None:
    """"vayla_3_POP Pankki Lakeus.png" -> (3, "POP Pankki Lakeus"). Väärä muoto -> None."""
    m = _FILE_RE.match(Path(filename).stem)
    if not m or not 1 <= int(m.group(1)) <= 99:
        return None
    name = display_name(_split_variant(m.group(2))[0])
    return (int(m.group(1)), name) if name else None


def _variant(filename: str) -> int:
    return _VARIANT_ORDER.get(_split_variant(Path(filename).stem)[1], 3)


def load_sponsors(folder: str | Path | None) -> SponsorFolder:
    """Lukee isännät kansiosta. Puuttuva kansio = tyhjä lista (exists=False)."""
    path = Path(folder or DEFAULT_DIR)
    out = SponsorFolder(str(path))
    if not path.is_dir():
        out.exists = False
        return out
    by_hole: dict[tuple[int, str], Sponsor] = {}     # samalla väylällä voi olla useampi isäntä
    unusable: dict[int, str] = {}
    files = sorted((f for f in path.iterdir()), key=lambda p: (_variant(p.name), _SUFFIX_ORDER.get(p.suffix.lower(), 9),
                                                    p.name.lower()))
    for f in files:
        if not f.is_file() or f.name.startswith(".") or f.name.lower() == "desktop.ini":
            continue
        parsed = parse_filename(f.name)
        if parsed is None:
            out.skipped.append(f"{f.name} (nimi ei ole muotoa vayla_numero_nimi)")
            continue
        hole, name = parsed
        if f.suffix.lower() not in SUFFIXES:
            unusable.setdefault(hole, f"{f.name} (tallenna PNG-, JPG-, SVG- tai PDF-muodossa)")
            continue
        key = (hole, _norm(name))
        if key in by_hole:                            # saman logon versiot (_pysty) ohitetaan hiljaa
            continue
        by_hole[key] = Sponsor(hole, name, str(f))
    holes = {h for h, _ in by_hole}
    out.skipped += [text for hole, text in sorted(unusable.items()) if hole not in holes]
    out.sponsors = [by_hole[k] for k in sorted(by_hole)]
    return out


def _norm(text: str) -> str:
    words = [w for w in re.findall(r"[0-9a-zåäö]+", text.lower()) if w not in _COMPANY_WORDS]
    return "".join(words)


def find_sponsor(sponsors: list[Sponsor], name: str, hole: int | None = None) -> Sponsor | None:
    """Viikkarin isännän logo: ensin nimen perusteella (osa nimestä riittää), sitten väylän numerolla.

    "Länsi/Palon Katsastus" löytää tiedoston "vayla_8_Palon Katsastus Oy.png".
    """
    key = _norm(name)
    if len(key) >= 3:
        hits = [s for s in sponsors if (k := _norm(s.name)) and len(k) >= 3 and (k in key or key in k)]
        if hits:
            return next((s for s in hits if s.hole == hole), hits[0])
    if hole is not None:
        return next((s for s in sponsors if s.hole == hole), None)
    return None


def pick(sponsors: list[Sponsor], choice: str = "", last: int | str | None = None) -> Sponsor | None:
    """Esiteltävä isäntä: annettu väylä tai nimi, muuten esittelyvuorossa seuraava (kiertäen).

    `last` = viimeksi esitelty: "väylä:nimi" (sama väylä voi olla useammalla isännällä) tai pelkkä väylä."""
    if not sponsors:
        return None
    choice = (choice or "").strip()
    if choice:
        m = re.fullmatch(r"#?\s*(\d{1,2})", choice)
        if m:
            return next((s for s in sponsors if s.hole == int(m.group(1))), None)
        return find_sponsor(sponsors, choice)
    if last is None or last == "":
        return sponsors[0]
    hole_text, _, name = str(last).partition(":")
    if name:
        for i, s in enumerate(sponsors):
            if str(s.hole) == hole_text and _norm(s.name) == _norm(name):
                return sponsors[(i + 1) % len(sponsors)]
    if not hole_text.isdigit():
        return sponsors[0]
    return next((s for s in sponsors if s.hole > int(hole_text)), sponsors[0])


def rotation_key(s: Sponsor) -> str:
    """Esittelyvuoron tallennusmuoto: "12:Palon Katsastus"."""
    return f"{s.hole}:{s.name}"


def period_text(period: str) -> str:
    """"2025-2027" -> "2025–2027" (ajatusviiva)."""
    return re.sub(r"\s*[-–]\s*", "–", (period or "").strip())


# --------------------------------------------------------------------------- #
# Saatetekstit (Instagram, Facebook ja Discord)
# --------------------------------------------------------------------------- #
def _tags(club_tag: str) -> str:
    return f"{HASHTAGS} {club_tag}".strip()


def feature_caption(s: Sponsor, course: str, club: str, period: str = "", club_tag: str = "") -> str:
    """Yhden isännän esittely."""
    word = "Väyläisännät" if s.many else "Väyläisäntä"
    head = f"{word} {period_text(period)}: {s.name}" if period else f"{word}: {s.name}"
    return "\n".join([
        head,
        f"{course}, väylä {s.hole}.",
        "",
        "Kiitos!",
        "",
        _tags(club_tag),
    ])


def annual_caption(sponsors: list[Sponsor], course: str, club: str, period: str = "", club_tag: str = "") -> str:
    """Vuosikooste: kaikki isännät (nimet • välissä, ilman väylänumeroita)."""
    head = f"Kiitos väyläisännät {period_text(period)}!" if period else "Kiitos väyläisännät!"
    lines = [head, ""]
    lines.append(" • ".join(dict.fromkeys(s.name for s in sponsors)))
    lines += ["", _tags(club_tag)]
    return "\n".join(lines)


def recruit_caption(contact: str = "", info: str = "", club_tag: str = "") -> str:
    """Kumppanihaku: lyhyt ja yleinen (ei lukuja eikä kehuja)."""
    lines = ["Tuo brändisi radalle!", "", "Ota yhteyttä" + (f": {contact}" if contact else " viestillä!")]
    if info:
        lines.append(f"Lisätiedot: {info}")
    lines += ["", f"{_tags(club_tag)} #yhteistyö"]
    return "\n".join(lines)


def weekly_caption(s: Sponsor, competition: str = "", club_tag: str = "") -> str:
    """Viikkariraportin yhteyteen: "Tämän viikkokisan isäntänä: …"."""
    lines = [f"Tämän viikkokisan {'isäntinä' if s.many else 'isäntänä'}: {s.name} (väylä {s.hole})."]
    if competition:
        lines.append(competition)
    lines += ["Kiitos tuesta!", "", _tags(club_tag) + " #viikkokisat"]
    return "\n".join(lines)
