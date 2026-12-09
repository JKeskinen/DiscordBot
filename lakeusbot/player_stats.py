"""Pelaajan rating-infoteksti ja seuran ratingit.

`/pelaaja profiili` näyttää Metrix-profiilin yläpuolella lyhyen tekstin, esimerkiksi:

    Metrix-ratingisi on 870 (+4). Tänä vuonna nousua on +25 (845 → 870).
    Viimeisten 5 kierroksen keskiarvo on 885, joten rating on todennäköisesti nousussa.
    Seurassa on 83 jäsentä. Ratingillisista (54) olet 12., ja heidän keskiarvonsa on 842.

Paras kierros ja viimeisimmät kierrokset näkyvät profiilin kentissä (cogs/players.py).

Ratinghistoria tulee Metrixin profiilin kaaviosta (services/players.parse_rating_history)
ja tallennetaan tauluun `metrix_ratings`. Seuran keskiarvo lasketaan nykyisten
Metrix-jäsenten viimeisimmistä tallennetuista ratingeista.

Tässä tiedostossa ei haeta mitään: funktiot saavat tiedot parametreina, joten
tekstiä on helppo muokata ja testata.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from .services.players import MetrixPlayer

RECENT_ROUNDS = 5        # ennuste: näin monen viimeisimmän kierroksen keskiarvo
TREND_THRESHOLD = 3      # keskiarvon ja ratingin ero, jota pienempi = "pysyy ennallaan"
MIN_CLUB_RATINGS = 3     # seuran keskiarvo näytetään vasta, kun ratingeja on vähintään näin monta


def _r(value: float) -> str:
    """Rating ilman turhia desimaaleja: 870.0 -> "870"."""
    return f"{value:.0f}" if abs(value - round(value)) < 0.05 else f"{value:.1f}"


def _signed(value: float) -> str:
    return f"+{_r(value)}" if value > 0 else ("±0" if abs(value) < 0.05 else f"−{_r(-value)}")


def season_start(history: list[tuple[date, float]], today: date) -> float | None:
    """Rating vuoden alussa: viimeisin arvo ennen tätä vuotta, muuten vuoden ensimmäinen."""
    before = [r for d, r in history if d.year < today.year]
    if before:
        return before[-1]
    this_year = [r for d, r in history if d.year == today.year]
    return this_year[0] if this_year else None


def forecast(player: MetrixPlayer) -> tuple[float, str] | None:
    """(viimeisten kierrosten keskiarvo, suunta) tai None, jos kierroksia tai ratingia ei ole."""
    rounds = player.rounds[:RECENT_ROUNDS]
    if player.rating is None or len(rounds) < 3:
        return None
    avg = sum(r.rating for r in rounds) / len(rounds)
    diff = avg - player.rating
    if diff >= TREND_THRESHOLD:
        return avg, "todennäköisesti nousussa"
    if diff <= -TREND_THRESHOLD:
        return avg, "todennäköisesti laskussa"
    return avg, "pysymässä suunnilleen ennallaan"


@dataclass
class ClubRatings:
    average: float
    count: int                   # jäsenet, joilla on Metrix-rating (keskiarvo ja sija lasketaan näistä)
    rank: int | None = None      # pelaajan sija seurassa (1 = paras), jos hän on jäsen
    members: int = 0             # kaikki seuran Metrix-jäsenet (myös ilman ratingia)


def club_ratings(ratings: dict[str, float], metrix_id: str, own: float | None,
                 members: int = 0) -> ClubRatings | None:
    """Seuran keskiarvo ja pelaajan sija. `ratings` = jäsenten viimeisimmät ratingit."""
    values = dict(ratings)
    if own is not None and metrix_id in values:
        values[metrix_id] = own   # juuri haettu arvo on tuorein
    if len(values) < MIN_CLUB_RATINGS:
        return None
    avg = sum(values.values()) / len(values)
    rank = None
    if metrix_id in values:
        rank = 1 + sum(1 for v in values.values() if v > values[metrix_id])
    return ClubRatings(average=avg, count=len(values), rank=rank, members=max(members, len(values)))


def info_text(player: MetrixPlayer, history: list[tuple[date, float]], club: ClubRatings | None,
              today: date, own: bool = True) -> str:
    """Lyhyt rating-infoteksti. `own` = pelaaja katsoo omaa profiiliaan (sinä-muoto)."""
    if player.rating is None:
        return ""
    change = f" ({_signed(player.rating_change)})" if player.rating_change else ""
    subject = "Metrix-ratingisi" if own else "Metrix-rating"
    parts = [f"{subject} on **{_r(player.rating)}**{change}."]

    start = season_start(history, today)
    if start is not None:
        diff = player.rating - start
        if abs(diff) >= 0.5:
            word = "nousua" if diff > 0 else "laskua"
            parts.append(f"Tänä vuonna {word} on {_signed(diff)} ({_r(start)} → {_r(player.rating)}).")
        else:
            parts.append(f"Rating on samalla tasolla kuin vuoden alussa ({_r(start)}).")

    if history:
        best_day, best = max(history, key=lambda p: (p[1], p[0]))
        if best > player.rating + 0.5:
            word = "Paras ratingisi" if own else "Paras rating"
            parts.append(f"{word} on ollut {_r(best)} ({best_day.day}.{best_day.month}.{best_day.year}).")
        elif best_day.year == today.year:
            parts.append("Olet nyt parhaassa ratingissasi!" if own else "Rating on nyt kaikkien aikojen paras!")

    if fc := forecast(player):
        avg, direction = fc
        n = min(len(player.rounds), RECENT_ROUNDS)
        parts.append(f"Viimeisten {n} kierroksen keskiarvo on {_r(avg)}, joten rating on {direction}.")

    if club:
        # Seuran (CLUB_NAME) keskiarvo ja sija vain seuran jäsenille; muille ei mitään (Juho 9.12.).
        if club.rank:
            # Jäseniä ovat kaikki, myös ilman ratingia; keskiarvo ja sija vain ratingillisista (Juho 9.12.).
            who = "olet" if own else "pelaaja on"
            parts.append(f"Seurassa on {club.members} jäsentä. Ratingillisista ({club.count}) {who} "
                         f"{club.rank}., ja heidän keskiarvonsa on {club.average:.0f}.")
    return " ".join(parts)
