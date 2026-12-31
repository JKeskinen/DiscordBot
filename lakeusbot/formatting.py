"""Discord-viestien muotoilu.

Kaikki upotukset (embed) rakennetaan täällä, jotta komennot ja automaattiset
ilmoitukset näyttävät samalta. Tämä moduuli ei ota yhteyttä Discordiin, joten
sen voi testata suoraan.
"""
from __future__ import annotations

from datetime import datetime

import discord

from .dates import discord_relative, fmt_date, fmt_short
from .complist import kind_label
from .db import CompRow
from .models import CompetitionResults, Kind
from .names import comp_name
from .scoring import Standing
from .services.pdga_discs import Disc
from .tulos import score_text

COLORS = {
    Kind.PDGA: 0xFF9900,
    Kind.VIIKKOKISA: 0x57F287,
    Kind.PARIKISA: 0x5865F2,
    Kind.MUU: 0x99AAB5,
}
NEUTRAL = 0x2B2D31
WARNING = 0xED4245
RESULTS = 0xFEE75C
LINES_PER_PAGE = 15
DESC_LIMIT = 4000   # Discordin raja on 4096 merkkiä


def escape(text: str) -> str:
    """Estää nimiä rikkomasta markdown-linkkejä tai lihavointeja."""
    return text.replace("[", "(").replace("]", ")").replace("*", "\\*").replace("_", "\\_")


def comp_line(row: CompRow, *, show_kind: bool = False, show_spots: bool = False) -> str:
    """Yksi kisa listassa: linkitetty nimi ja toisella rivillä aika, paikka ja tarvittaessa paikkatilanne."""
    meta = [fmt_date(row.start_at) if row.start_at else row.date_raw or "?"]
    if row.place_text:
        meta.append(escape(row.place_text))
    if show_kind:
        meta.append(kind_label(row))
    if show_spots and row.signups is not None:
        meta.append(f"{row.signups}/{row.max_players}" if row.max_players else f"{row.signups} ilm.")
    return f"• **[{escape(comp_name(row.name))}]({row.url})**\n  {' · '.join(meta)}"


def paginate(
    title: str, lines: list[str], color: int = NEUTRAL, empty: str = "Ei kisoja.", per_page: int = LINES_PER_PAGE
) -> list[discord.Embed]:
    """Jakaa rivit sivuiksi (upotuksiksi). Sivuja selataan nuolinapeilla."""
    if not lines:
        return [discord.Embed(title=title, description=empty, color=color)]
    pages = []
    for i in range(0, len(lines), per_page):
        desc = "\n".join(lines[i : i + per_page])
        if len(desc) > DESC_LIMIT:
            desc = desc[: DESC_LIMIT - 1] + "…"
        pages.append(discord.Embed(title=title, description=desc, color=color))
    for n, page in enumerate(pages, 1):
        page.set_footer(text=f"Sivu {n}/{len(pages)} · {len(lines)} kpl")
    return pages


def comp_pages(title: str, rows: list[CompRow], color: int = NEUTRAL, **line_opts) -> list[discord.Embed]:
    return paginate(title, [comp_line(r, **line_opts) for r in rows], color)


# --------------------------------------------------------------------------- #
# Kisat
# --------------------------------------------------------------------------- #
def registration_text(row: CompRow) -> str:
    parts = []
    if row.reg_opens_at:
        parts.append(f"Alkaa {fmt_date(row.reg_opens_at)} ({discord_relative(row.reg_opens_at)})")
    if row.reg_closes_at:
        parts.append(f"Päättyy {fmt_date(row.reg_closes_at)}")
    if not parts and row.registration_status:
        parts.append(row.registration_status)
    if row.tjing_url:
        parts.append(f"[Ilmoittautuminen Tjingissä]({row.tjing_url})")
    return "\n".join(parts)


def competition_embed(row: CompRow) -> discord.Embed:
    """Kisan kaikki tiedot yhdessä upotuksessa (/haku)."""
    e = discord.Embed(title=comp_name(row.name)[:256], url=row.url, color=COLORS[row.kind])
    e.add_field(name="Tyyppi", value=kind_label(row))
    when = fmt_date(row.start_at) if row.start_at else row.date_raw or "?"
    if row.end_at and row.start_at and row.end_at.date() != row.start_at.date():
        when += f" – {fmt_date(row.end_at, with_time=False)}"
    e.add_field(name="Aika", value=when)
    if row.signups is not None:
        spots = f"{row.signups}/{row.max_players}" if row.max_players else str(row.signups)
        e.add_field(name="Ilmoittautuneet", value=spots)
    if row.course:
        e.add_field(name="Rata", value=escape(row.course)[:1024], inline=False)
    if row.place_text:
        e.add_field(name="Paikka", value=row.place_text, inline=False)
    if reg := registration_text(row):
        e.add_field(name="Ilmoittautuminen", value=reg, inline=False)
    if row.classes:
        lines = []
        for c in row.classes:
            limit = f" (rating < {c.rating_limit})" if c.rating_limit else ""
            count = f" – {c.registered}" if c.registered is not None else ""
            lines.append(f"`{c.code}` {c.name}{limit}{count}")
        e.add_field(name="Luokat", value="\n".join(lines)[:1024], inline=False)
    e.set_footer(text=f"Metrix ID {row.id}")
    return e


# --------------------------------------------------------------------------- #
# Tekstimuotoiset kisailmoitukset (uudet kisat ja ilmoittautumiset)
# --------------------------------------------------------------------------- #
MESSAGE_LIMIT = 2000   # Discordin tavallisen viestin enimmäispituus

NEW_COMPETITIONS_TITLE = "Uudet kisat"
FULL_LIST_LINE = "Koko listan voit kysyä botilta komennolla: {command}"
REG_SOON_TITLE = "Rekisteröinti aukeaa pian näihin kilpailuihin:"
REG_OPEN_TITLE = "Rekisteröityä voit näihin kilpailuihin:"


def comp_text_line(row: CompRow, extra: str = "") -> str:
    """Yksi kisa tekstiviestissä: "- Nimi (linkki), paikkakunta, päivämäärä".

    Linkki on kulmasulkeissa (<...>), jottei Discord lisää viestiin isoa esikatselua.
    Paikkakunnaksi käy kunta, ja jos sitä ei tiedetä, maakunta.
    """
    when = fmt_date(row.start_at, with_time=False) if row.start_at else row.date_raw or "?"
    if row.end_at and row.start_at and row.end_at.date() != row.start_at.date():
        when += f"–{fmt_short(row.end_at)}"
    parts = [f"[{escape(comp_name(row.name))}](<{row.url}>)"]
    if place := row.city or row.region:
        parts.append(escape(place))
    parts.append(when)
    line = "- " + ", ".join(parts)
    return f"{line} ({extra})" if extra else line


def registration_note(row: CompRow, now: datetime) -> str:
    """Lyhyt ilmoittautumistieto uusien kisojen listaan: "ilmoittautuminen alkaa ti 8.12.2026 klo 18:00"."""
    if row.reg_opens_at and row.reg_opens_at > now:
        return f"ilmoittautuminen alkaa {fmt_date(row.reg_opens_at)}"
    if row.reg_opens_at and (row.reg_closes_at is None or row.reg_closes_at > now):
        return "ilmoittautuminen auki"
    return ""


def text_chunks(texts: list[str], limit: int = MESSAGE_LIMIT) -> list[str]:
    """Kokoaa tekstit viesteiksi tyhjällä rivillä erotettuina (Discordin 2000 merkin raja)."""
    out: list[str] = []
    for text in texts:
        text = text[:limit]
        if out and len(out[-1]) + 2 + len(text) <= limit:
            out[-1] += "\n\n" + text
        else:
            out.append(text)
    return out


def text_messages(title: str, lines: list[str], limit: int = MESSAGE_LIMIT, footer: str = "") -> list[str]:
    """Kokoaa otsikon ja rivit viesteiksi. Pitkä lista jaetaan useaan viestiin (otsikko vain ensimmäiseen).

    `footer` lisätään viimeisen viestin loppuun tyhjän rivin jälkeen.
    """
    messages: list[str] = []
    current = f"**{title}**"
    tail = [""] + [footer] if footer else []
    for line in [*lines, *tail]:
        line = line[: limit - 1]
        if len(current) + 1 + len(line) > limit:
            messages.append(current)
            current = line
        else:
            current += "\n" + line
    messages.append(current)
    return messages


def new_competitions_text(rows: list[CompRow], now: datetime, command: str = "") -> list[str]:
    """"Uudet kisat": vain uudet kisat ajan mukaan, ilmoittautumistiedon kera.

    `command` = komento koko listaan (esim. "/kisat tyyppi:PDGA alue:Koko Suomi"), viimeiselle riville.
    """
    rows = sorted(rows, key=lambda r: (r.start_at is None, r.start_at or now, r.name))
    footer = FULL_LIST_LINE.format(command=command) if command else ""
    return text_messages(NEW_COMPETITIONS_TITLE, [comp_text_line(r, registration_note(r, now)) for r in rows],
                         footer=footer)


def reg_soon_text(rows: list[CompRow]) -> list[str]:
    """Ilmoitus ilmoittautumisista, jotka aukeavat lähipäivinä (alkamisaika mukana)."""
    rows = sorted(rows, key=lambda r: r.reg_opens_at or r.start_at)
    return text_messages(REG_SOON_TITLE, [comp_text_line(r, f"avautuu {fmt_date(r.reg_opens_at)}") for r in rows])


def reg_open_text(rows: list[CompRow]) -> list[str]:
    """Ilmoitus juuri auenneista ilmoittautumisista."""
    rows = sorted(rows, key=lambda r: (r.start_at, r.name))
    return text_messages(REG_OPEN_TITLE, [comp_text_line(r) for r in rows])


def spots_line(row: CompRow) -> str:
    pct = round(100 * (row.remaining or 0) / row.max_players) if row.max_players else 0
    return (
        f"• **[{escape(comp_name(row.name))}]({row.url})**\n"
        f"  {fmt_short(row.start_at)} · {row.signups}/{row.max_players} · **{row.remaining} paikkaa** ({pct} %)"
    )


# --------------------------------------------------------------------------- #
# Tulokset
# --------------------------------------------------------------------------- #
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def podium_lines(results: CompetitionResults, highlight: set[str] | None = None) -> list[str]:
    """Top 3 luokittain, sama sääntö kuin viikkariraportissa (weekly_report.class_reports):
    jaettu sija T2, tulos ± parista ensin ja heitot suluissa. Seuran pelaajat lihavoidaan."""
    from .weekly_report import class_reports   # vältetään kehäviittaus

    podiums = results.podium_by_class()
    reports = [r for r in class_reports(results) if r.key in podiums]     # luokka ilman sijoja (kierrokset kesken) jää pois
    lines = []
    for report in reports:
        if len(reports) > 1:
            lines.append(f"__{report.name}__")
        for p, r in zip(report.placings, podiums[report.key]):
            name = f"**{escape(p.name)}**" if highlight and r.metrix_id in highlight else escape(p.name)
            tie = f"{p.label} " if p.label.startswith("T") else ""
            lines.append(f"{MEDALS.get(r.place, '•')} {tie}{name} {score_text(p.total, p.to_par)}")
    if results.handicap:
        lines.append("__Tasoitus (HC)__")
        for h in results.handicap[:3]:
            lines.append(f"{MEDALS.get(h.place, '•')} {escape(h.name)} {h.score_rating} ({h.change})")
    return lines


def results_block(row: CompRow, results: CompetitionResults, highlight: set[str] | None = None) -> str:
    """Yhden kisan tulokset listan osana: otsikkolinkki, aika ja paikka sekä palkintosijat."""
    when = fmt_date(row.start_at, with_time=False) if row.start_at else row.date_raw
    head = f"**[{escape(comp_name(row.name))}]({row.url}&view=result)**\n{when} · {escape(row.place_text)}"
    return head + "\n" + "\n".join(podium_lines(results, highlight))


def results_embed(row: CompRow, results: CompetitionResults, highlight: set[str] | None = None) -> discord.Embed:
    e = discord.Embed(title=f"Tulokset: {comp_name(row.name)}"[:256], url=f"{row.url}&view=result", color=COLORS[row.kind])
    e.description = "\n".join(podium_lines(results, highlight))[:DESC_LIMIT] or "Ei tuloksia."
    e.set_footer(text=f"{fmt_date(row.start_at, with_time=False)} · {row.place_text}")
    return e


# --------------------------------------------------------------------------- #
# Seuran pistekisa
# --------------------------------------------------------------------------- #
def _hole_list(holes: list[int]) -> str:
    """"väylällä 7" tai "väylillä 3 ja 7"."""
    nums = [str(h) for h in holes]
    if len(nums) == 1:
        return f"väylällä {nums[0]}"
    return f"väylillä {', '.join(nums[:-1])} ja {nums[-1]}"


def highlight_text(row: CompRow, name: str, *, won_class: str | None = None, aces: list[int] | None = None,
                   mention: str = "", url: str = "") -> str:
    """Pieni viesti seuran jäsenen voitosta tai holarista (vain Discordiin):

    "Upea voitto! Maija Esimerkki voitti luokan MA3: Kauhajoen kinkkukisa, Kauhajoki su 20.12.2026"
    "Upea holari väylällä 7! Matti Meikäläinen, Kauhajoen kinkkukisa, Kauhajoki su 20.12.2026"
    Toisella rivillä linkki Metrixiin (kulmasulkeissa, ettei Discord tee isoa esikatselua).
    """
    who = f"{name} {mention}".strip()
    comp = comp_name(row.name)
    where = " ".join(p for p in (row.city or row.region, fmt_date(row.start_at, with_time=False) if row.start_at else "") if p)
    info = f"{comp}, {where}" if where else comp
    if aces:
        head = f"Upea holari {_hole_list(aces)}! {who}, {info}"
    elif won_class:
        head = f"Upea voitto! {who} voitti luokan {won_class}: {info}"
    else:
        head = f"Upea voitto! {who} voitti kisan: {info}"
    link = url or row.url
    return f"{head}\n<{link}>" if link else head


def standings_lines(table: list[Standing]) -> list[str]:
    return [
        f"**{i}.** {escape(s.name)} – **{s.points} p** ({s.played} kisaa, 🥇 {s.wins}, podiumit {s.podiums})"
        for i, s in enumerate(table, start=1)
    ]


# --------------------------------------------------------------------------- #
# Kiekot
# --------------------------------------------------------------------------- #
def disc_embed(disc: Disc, image_url: str | None, flight: tuple[float, float, float, float] | None) -> discord.Embed:
    def fmt(n: float) -> str:
        return str(int(n)) if float(n).is_integer() else str(n)

    e = discord.Embed(title=disc.model, url=disc.detail_url, color=NEUTRAL)
    e.add_field(name="Valmistaja", value=disc.manufacturer or "?")
    if flight:
        e.add_field(name="Lentonumerot", value=" | ".join(fmt(n) for n in flight))
    specs = [
        ("Hyväksytty", disc.approved, ""),
        ("Max paino", disc.max_weight_g, " g"),
        ("Halkaisija", disc.diameter_cm, " cm"),
        ("Korkeus", disc.height_cm, " cm"),
        ("Rimmin syvyys", disc.rim_depth_cm, " cm"),
        ("Rimmin leveys", disc.rim_thickness_cm, " cm"),
        ("Rimmin sisähalkaisija", disc.inside_rim_diameter_cm, " cm"),
        ("Syvyys/halkaisija", disc.rim_ratio_pct, " %"),
        ("Joustavuus", disc.flexibility_kg, " kg"),
        ("Luokka", disc.disc_class, ""),
        ("Viimeinen tuotantovuosi", disc.last_year, ""),
    ]
    lines = [f"**{label}:** {value}{unit}" for label, value, unit in specs if value]
    e.description = "\n".join(lines)
    if image_url:
        e.set_thumbnail(url=image_url)
    e.set_footer(text=f"PDGA-sertifikaatti {disc.cert_number}")
    return e


def new_discs_embed(discs: list[Disc]) -> discord.Embed:
    lines = [
        f"• **[{escape(d.model)}]({d.detail_url})** – {escape(d.manufacturer)}"
        + (f" · {d.max_weight_g} g · {d.diameter_cm} cm" if d.max_weight_g else "")
        for d in discs[:25]
    ]
    if len(discs) > 25:
        lines.append(f"…ja {len(discs) - 25} muuta")
    return discord.Embed(title=f"Uusia PDGA-hyväksyttyjä kiekkoja ({len(discs)})", description="\n".join(lines), color=0x57F287)
