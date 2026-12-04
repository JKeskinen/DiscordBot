# Arkkitehtuuri

Botti on jaettu kerroksiin. Jokainen kerros käyttää vain alempia kerroksia,
joten yhtä osaa voi muuttaa koskematta muihin.

```
Discord  ──►  cogs/        slash-komennot (lukevat vain tietokantaa)
                 │
              formatting.py   viestien ja upotusten muotoilu
                 │
              db.py         SQLite-tietokanta: kaikki tallennus ja haut
                 ▲
              jobs.py       ajastetut taustahaut ja automaattiset ilmoitukset
                 │
              services/     Metrixin ja PDGA:n sivujen haku ja jäsennys
                 │
              Internet (discgolfmetrix.com, pdga.com, api.pdga.com)
```

Tärkein periaate: **komennot eivät hae mitään internetistä** (paitsi pelaajaprofiilit,
kiekon kuva ja yksittäisen kisan tulokset numerolla). Taustahaut täyttävät tietokannan,
ja komennot lukevat sitä. Siksi vastaukset tulevat heti.

## Tiedostot

| Tiedosto | Sisältö |
|---|---|
| `lakeusbot/__main__.py` | Käynnistys (`python -m lakeusbot`), lokitus, `--scrape-only` |
| `lakeusbot/config.py` | Asetukset `.env`-tiedostosta, maakuntalyhenteet (`REGIONS`) |
| `lakeusbot/bot.py` | `LakeusBot`: tietokanta, HTTP-asiakas, komentojen lataus, ilmoituskanavat, virheenkäsittely |
| `lakeusbot/models.py` | Tietorakenteet: `Kind` (kisatyyppi), `Competition`, `CompetitionDetails`, tulokset |
| `lakeusbot/dates.py` | Päivämäärien jäsennys ja suomenkielinen muotoilu |
| `lakeusbot/db.py` | Tietokannan rakenne (`SCHEMA`) ja kaikki SQL-kyselyt |
| `lakeusbot/formatting.py` | Kaikki Discord-upotukset ja listarivit |
| `lakeusbot/jobs.py` | Taustatehtävät (`tasks.loop`) ja automaattiset ilmoitukset |
| `lakeusbot/cogs/competitions.py` | `/kisat`, `/tanaan`, `/viikkarit`, `/haku`, `/luokka`, `/ilmot`, `/paikat` |
| `lakeusbot/cogs/results.py` | `/tulokset`, `/seura` |
| `lakeusbot/cogs/players.py` | `/pdga`, `/metrix` |
| `lakeusbot/cogs/discs.py` | `/kiekko`, `/lentonumerot` |
| `lakeusbot/cogs/admin.py` | `/ohje`, `/tila`, `/paivita`, `/asetukset` |
| `lakeusbot/cogs/ui.py` | Sivutus (◀ ▶ -napit) ja yhteiset valintalistat |
| `lakeusbot/services/http.py` | HTTP-haku: uudelleenyritykset ja rinnakkaisuuden rajoitus |
| `lakeusbot/services/metrix_lists.py` | Metrixin kisalistat (`competitions_server.php`) |
| `lakeusbot/services/metrix_competition.py` | Yksittäinen kisasivu: ilmoittautumisajat, paikat, luokat |
| `lakeusbot/services/metrix_results.py` | Tulokset Metrixin JSON-rajapinnasta |
| `lakeusbot/services/players.py` | PDGA- ja Metrix-pelaajasivujen jäsennys |
| `lakeusbot/services/metrix_login.py` | Kirjautuminen Metrixiin pelaajasivuja varten |
| `lakeusbot/services/pdga_api.py` | PDGA:n virallinen API (pelaajan rating), istunto ja välimuisti |
| `lakeusbot/services/pdga_discs.py` | PDGA:n hyväksyttyjen kiekkojen CSV ja kiekon kuva |
| `scripts/migrate_old_db.py` | Vanhan botin linkitysten ja lentonumeroiden siirto |
| `tests/` | Testit; `tests/samples/` sisältää lyhennetyt esimerkkisivut |

## Mistä tiedot tulevat

**Kisalistat** (`metrix_lists.py`): Metrixin hakusivun palvelin palauttaa kisakortteja
30 kerrallaan. Haut (`build_sources`):

- `sfl` – Suomen Frisbeegolfliiton PDGA-kisat vuodeksi eteenpäin
- `suomi` – kaikki Suomen kisat kahdeksi viikoksi
- `alue:<maakunta>` – lähimaakuntien kaikki kisat kahdeksi kuukaudeksi

Sama kisa voi tulla useasta hausta. `fetch_all` yhdistää ne kisan numeron perusteella.
Kisatyyppi (`Kind`) päätellään Metrixin tyyppitekstistä ("C - PDGA", "Weekly",
"Double") ja nimestä (`classify`).

**Kisasivut** (`metrix_competition.py`): kisan oma sivu kertoo ilmoittautumisen alun ja
lopun, maksimipelaajamäärän, ilmoittautuneet ja luokat rating-rajoineen. Sivuja haetaan
25 kerrallaan, lähimmät kisat ensin, ja jokainen päivitetään 6 tunnin välein.

**Tulokset** (`metrix_results.py`): `api.php?content=result&id=<kisa>` palauttaa JSONin.
Kun kisa on pelattu 2 tuntia – 3 päivää sitten, tulokset haetaan tunnin välein, kunnes ne löytyvät.

**Kiekot** (`pdga_discs.py`): PDGA:n hyväksyttyjen kiekkojen lista CSV-tiedostona
kerran vuorokaudessa. Kiekon kuva haetaan kiekon sivulta vasta `/kiekko`-komennolla.

## Tietokanta

Rakenne on `db.py`:n alussa (`SCHEMA`). Taulut luodaan automaattisesti käynnistyksessä.

| Taulu | Sisältö |
|---|---|
| `competitions` | Kisat ja niiden tila (ilmoitettu, paikkahälytyksen taso, tulokset haettu...) |
| `competitions_fts` | Hakuindeksi `/haku`-komennolle (FTS5, ääkköset ohitetaan) |
| `competition_classes` | Kisan luokat, rating-rajat ja ilmoittautuneet luokittain |
| `results` | Kisan tulokset JSON-muodossa |
| `players` | Discord-käyttäjän PDGA- ja Metrix-numerot |
| `club_members`, `club_podiums` | Seuran pelaajat ja heidän palkintosijansa |
| `discs`, `discs_fts` | PDGA-kiekot ja hakuindeksi |
| `flight_numbers` | Itse tallennetut lentonumerot |
| `settings` | Discordissa muutetut asetukset (esim. `channel.pdga`) |

Ilmoitusten tila on tallennettu kisan riville (`announced`, `reg_soon_notified`,
`reg_open_notified`, `spots_alert_level`, `results_posted`), joten botin uudelleenkäynnistys
ei aiheuta tuplailmoituksia.

Tietokantaa voi tutkia esimerkiksi ohjelmalla *DB Browser for SQLite*.
