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
| `lakeusbot/__main__.py` | Käynnistys (`python -m lakeusbot`), lokitus, `--scrape-only`, `--odota-lukkoa` |
| `lakeusbot/maintenance.py` | `/botti`: koodin päivitys (`git pull`), tarkistus ja uudelleenkäynnistys |
| `lakeusbot/config.py` | Asetukset `.env`-tiedostosta, maakuntalyhenteet (`REGIONS`) |
| `lakeusbot/bot.py` | `LakeusBot`: tietokanta, HTTP-asiakas, komentojen lataus, ilmoituskanavat, virheenkäsittely |
| `lakeusbot/models.py` | Tietorakenteet: `Kind` (kisatyyppi), `Competition`, `CompetitionDetails`, tulokset |
| `lakeusbot/dates.py` | Päivämäärien jäsennys ja suomenkielinen muotoilu ("la 5.12.", "5.12.2026", viikonpäivät). Kaikki päivämäärätekstit tehdään tällä |
| `lakeusbot/names.py` | Nimien siistiminen: pelaajat ("olavi koivunen" -> "Olavi Koivunen") ja väyläisännät ("POP PANKKI LAKEUS" -> "POP Pankki Lakeus") |
| `lakeusbot/db.py` | Tietokannan rakenne (`SCHEMA`) ja kaikki SQL-kyselyt |
| `lakeusbot/formatting.py` | Kaikki Discord-upotukset ja listarivit |
| `lakeusbot/jobs.py` | Taustatehtävät (`tasks.loop`) ja automaattiset ilmoitukset |
| `lakeusbot/scoring.py` | Seuran pistekisan säännöt (`points_for`), pistetaulukko ja jaksot (viikko, kuukausi, kausi) |
| `lakeusbot/weather_fx.py` | Haaleat sääefektit videoon: aurinko, pilviharso, sade, lumi, sumu |
| `lakeusbot/weather_stats.py` | Vuoden sääennätykset (tuulisin, kylmin, lämpimin, sateisin) kelitervehdykseen, säähistorian täydennys tauluun `weather_days`, päivänseisaukset, päiväntasaukset ja kellojen siirto |
| `lakeusbot/forecast_map.py` · `assets/etela-pohjanmaa.json` | Etelä-Pohjanmaan sääkartta viikko- ja viikonloppuennusteeseen (kuntarajat EuroGeographics/GISCO, kuntakeskukset MML, järvet Natural Earth) ja kotiradan nasta |
| `lakeusbot/sayings.py` · `assets/saasanonnat.txt` | Viikonloppuennusteen sanonnat ja meteorologikierto sekä kalenteririvien tekstit (muokattava `data/saasanonnat.txt`) |
| `lakeusbot/stories.py` | Instagram-tarinat (1080×1920): tulevat kisat, tapahtumat ja animoitu kelitervehdys (MP4) |
| `lakeusbot/cogs/competitions.py` | `/kisat` (aika, tyyppi, maakunta, luokka), `/haku`, `/ilmot` |
| `lakeusbot/cogs/results.py` | `/tulokset`, `/seura` (myös pistekisa) |
| `lakeusbot/cogs/social.py` | `/julkaisu`, `/rata`, aamun kelitervehdys, viikkoennuste (ma) ja viikonloppuennuste (ke) |
| `lakeusbot/calendar_sync.py` · `services/gcal.py` · `cogs/calendar.py` | Nettisivun kisakalenterit Google-kalenteriin (docs/KALENTERI.md) |
| `lakeusbot/pdga_map.py` · `services/metrix_courses.py` | Koko Suomen PDGA-kisat sijainteineen sivulle fribakalenteri.fi: paikan päättely, maakunta ja rivit |
| `lakeusbot/site_data.py` · `services/site_sync.py` · `cogs/site.py` | Uuden nettisivuston tiedot Google-taulukkoon: rivien sisältö, Sheets API ja ajastus (docs/SIVUSTO.md) |
| `lakeusbot/news.py` · `services/news_images.py` · `cogs/news.py` | `/uutinen`: tekstin siistiminen ja varoitukset, kuvat GitHub-repoon, lomake ja esikatselu (docs/UUTISET.md, tyyliohje docs/UUTISTEN_TYYLI.md) |
| `lakeusbot/news_facts.py` · `services/news_writer.py` · `cogs/news_drafts.py` | Kisauutisten luonnokset: faktat Metrixistä ja tekstin tarkistus, Claude API, jono, hinta ja napit ylläpidon kanavalla (docs/UUTISET.md) |
| `lakeusbot/visitors.py` | Kotiradan kävijälaskuri: Google-taulukon luku (gviz), tilastot ja raporttien tekstit |
| `lakeusbot/cogs/visitors.py` | Kävijälaskurin tila `/rata`-komentoon sekä viikko- ja kuukausiraportin automaattinen julkaisu |
| `lakeusbot/tulos.py` | Tulosten muoto yhdessä paikassa: ± parista ensin ja heitot suluissa ("−3 (58)"), etumerkit ja järjestysarvot. Kaikki raportit ja komennot käyttävät tätä |
| `lakeusbot/records.py` | Tulosarkisto ja rataennätys: mitkä kierrokset lasketaan, nykyinen ennätys, historia ja uutisrivi raportteihin |
| `lakeusbot/cogs/records.py` | `/rataennatys nayta`, `/rataennatys aseta`, `/rataennatys poista` |
| `lakeusbot/player_stats.py` | Pelaajan rating-infoteksti (`/pelaaja profiili`), seuran keskiarvo ja sija; ratinghistoria tauluun `metrix_ratings` |
| `lakeusbot/season_summary.py` | Kotiradan kauden kooste tulosarkistosta (`/julkaisu formaatti:Kausikooste`): kolme tarinaa (kausi luvuin, kauden kärki, seura) ja julkaisussa karuselli (Instagram) / kuvat (Facebook). Ratingin nousijoita varten jäsenten ratinghistoria: `/paivita mita:Seuran jäsenten ratinghistoria` |
| `lakeusbot/sponsors.py` · `sponsor_stories.py` | Väyläisännät: logot kansiosta `data/vaylaisannat` (`vayla_<numero>_<nimi>.png`), esittelyvuoro, saatetekstit ja tarinat (esittely, vuosikooste, viikkarin isäntä). `/julkaisu formaatti:Yhteistyö …`, ohje docs/YHTEISTYO.md |
| `lakeusbot/services/gdrive.py` | Google Drive -kansion kopio paikalliseen kansioon palvelutilillä (väyläisäntien logot, `SPONSOR_DRIVE_FOLDER`) |
| `lakeusbot/bagtag.py` · `bagtag_image.py` · `cogs/bagtag.py` | Bagtag-kilpailu: vaihtosäännöt, tagin kuva (fontit `lakeusbot/assets/fonts/`) ja `/bagtag`. Tagit päivittyvät tulosten haussa (`jobs._bagtag`) |
| `lakeusbot/cogs/raffle.py` | `/arvonta`: arvonnan julkaisu, osallistujat reaktioista (jäsenet tai kaikki) ja voittajan arpominen |
| `lakeusbot/cogs/announcement.py` | `/tiedote`: md-tiedoston lähetys kanavalle yhtenä tai useana viestinä |
| `lakeusbot/cogs/players.py` | `/pelaaja profiili`, `/pelaaja linkita`, `/pelaaja poista` |
| `lakeusbot/cogs/discs.py` | `/kiekko`, `/lentonumerot` |
| `lakeusbot/cogs/admin.py` | `/ohje`, `/tila`, `/paivita`, `/asetukset` |
| `lakeusbot/schedule.py` | Ajastusten seuraavat ajoajat `/tila`-komentoon (jokaisen osan `schedule()`) |
| `lakeusbot/cogs/ui.py` | Sivutus (◀ ▶ -napit) ja yhteiset valintalistat |
| `lakeusbot/services/http.py` | HTTP-haku: uudelleenyritykset ja rinnakkaisuuden rajoitus |
| `lakeusbot/services/metrix_lists.py` | Metrixin kisalistat (`competitions_server.php`) |
| `lakeusbot/services/metrix_competition.py` | Yksittäinen kisasivu: ilmoittautumisajat, paikat, luokat |
| `lakeusbot/services/metrix_results.py` | Tulokset Metrixin JSON-rajapinnasta |
| `lakeusbot/services/players.py` | PDGA- ja Metrix-pelaajasivujen jäsennys |
| `lakeusbot/services/metrix_login.py` | Kirjautuminen Metrixiin pelaajasivuja varten |
| `lakeusbot/services/pdga_api.py` | PDGA:n virallinen API (pelaajan rating), istunto ja välimuisti |
| `lakeusbot/services/pdga_discs.py` | PDGA:n hyväksyttyjen kiekkojen CSV ja kiekon kuva |
| `lakeusbot/services/weather.py` | Sääennuste Ilmatieteen laitoksen avoimesta datasta |
| `lakeusbot/services/fgr.py` | frisbeegolfradat.fi:n rajapinta: radan tila (sulkutiedotteet, talvi) ja lähiradat |
| `scripts/jaa_bagtagit.py` | Kertajako: kauden bagtagit arkistoiduista kisoista |
| `scripts/hae_tulokset.py` | Kertahaku: vanhojen kisojen tulokset arkistoon (Metrix antaa vain vuoden ajalta) |
| `scripts/migrate_old_db.py` | Vanhan botin linkitysten ja lentonumeroiden siirto |
| `tests/` | Testit; `tests/samples/` sisältää lyhennetyt esimerkkisivut |

## Mistä tiedot tulevat

**Kisalistat** (`metrix_lists.py`): Metrixin hakusivun palvelin palauttaa kisakortteja
30 kerrallaan. Haut (`build_sources`):

- `sfl` – Suomen Frisbeegolfliiton PDGA-kisat vuodeksi eteenpäin
- `suomi` – kaikki Suomen kisat kahdeksi viikoksi
- `alue:<maakunta>` – lähimaakuntien kaikki kisat kahdeksi kuukaudeksi, oman maakunnan vuodeksi.
  Oman maakunnan viikkarit ilmoitetaan Discordissa silti vasta kahden kuukauden sisällä

Sama kisa voi tulla useasta hausta. `fetch_all` yhdistää ne kisan numeron perusteella.
Kisatyyppi (`Kind`) päätellään Metrixin tyyppitekstistä ("C - PDGA", "Weekly",
"Double") ja nimestä (`classify`).

**Loppupäivät** (`metrix_results.fetch_end_date`): kisalista antaa monipäiväiselle kisalle usein
vain alkupäivän. Kalenterien kisoille ja PDGA-kisoille viimeinen päivä haetaan Metrixin
rajapinnasta (`TourDateEnd`), enintään 50 kisaa yössä ja sama kisa kahden viikon välein.

**Kisasivut** (`metrix_competition.py`): kisan oma sivu kertoo ilmoittautumisen alun ja
lopun, maksimipelaajamäärän, ilmoittautuneet ja luokat rating-rajoineen.

**Hakuaikataulu** (`jobs.py`): Metrixin kisalistat ja kisasivut haetaan kerran päivässä klo 3
(`FETCH_TIME`), yksi haku 10 sekunnissa ja lähimmät kisat ensin. Kisasivut päivitetään ilmoituspäivien öinä
(enintään 300), muina öinä haetaan vain uusien kisojen sivut. Kisahaku, seuran jäsenlista ja
`/paivita`-haut eivät ole käynnissä yhtä aikaa.
Haku ei lähetä viestejä: uudet kisat ja vähissä olevat paikat ilmoitetaan ti ja pe klo 10
(`ANNOUNCE_DAYS`, `ANNOUNCE_HOUR`). Ilmoittautumisten "aukeaa pian" (viikkoa ennen, `REG_SOON_DAYS`)
ja "voit rekisteröityä" -viestit lasketaan tallennetuista ajoista, joten niitä varten sivustoa ei haeta.
Jos botti oli kiinni klo 3, haku tehdään käynnistyksessä.

**Tulokset** (`metrix_results.py`): `api.php?content=result&id=<kisa>` palauttaa JSONin.
Kun kisa on pelattu 2 tuntia – 5 päivää sitten, tulokset haetaan kerran päivässä klo 21.30, kunnes ne löytyvät.
Jos joku pelaa vielä (väyliä heittämättä), tuloksia ei tallenneta eikä julkaista, vaan yritetään seuraavana iltana.

**Seuran tulokset** (`jobs._record_club_results`): kun kisan tulokset haetaan, jokaisen
seuran jäsenen tulos tallennetaan `club_results`-tauluun. Siitä lasketaan pistekisa
(`scoring.py`). Uusista voitoista ja holareista lähtee pieni viesti tuloskanavalle (vain
Discordiin) siitä ajosta, joka kirjaa tuloksen ensimmäisenä. PDGA-kisojen
tulokset haetaan koko Suomesta, viikkarit lähimaakunnista.

**Sää** (`weather.py`): Ilmatieteen laitoksen WFS-rajapinta, ei tunnuksia. Päivän ennuste
klo 9–18: ylin lämpötila, suurin tuuli ja huonoin sääsymboli.

**Radan tila ja lähiradat** (`fgr.py`): frisbeegolfradat.fi:n avoin rajapinta (api/v1).
Rata on kiinni, jos sillä on voimassa oleva sulkutiedote, tai jos on talvi eikä rata ole
talvella pelattavissa. Ylläpitäjän `/rata aseta:Kiinni tai Auki` ohittaa tämän. Lähde mainitaan
tarinoissa ("lähde: frisbeegolfradat.fi"), kuten käyttöehdot vaativat.

**Kiekot** (`pdga_discs.py`): PDGA:n hyväksyttyjen kiekkojen lista CSV-tiedostona
kerran vuorokaudessa. Kiekon kuva haetaan kiekon sivulta vasta `/kiekko`-komennolla.

## Tietokanta

Rakenne on `db.py`:n alussa (`SCHEMA`). Taulut luodaan automaattisesti käynnistyksessä.

| Taulu | Sisältö |
|---|---|
| `competitions` | Kisat ja niiden tila (ilmoitettu, paikkahälytyksen taso, tulokset haettu...) |
| `competitions_fts` | Hakuindeksi `/haku`-komennolle (FTS5, ääkköset ohitetaan) |
| `competition_ends` | Rajapinnasta haetut kisojen viimeiset päivät |
| `competition_classes` | Kisan luokat, rating-rajat ja ilmoittautuneet luokittain |
| `results` | Kisan tulokset JSON-muodossa |
| `players` | Discord-käyttäjän PDGA- ja Metrix-numerot |
| `club_members`, `club_podiums` | Seuran pelaajat ja heidän palkintosijansa |
| `club_results` | Seuran jäsenten kaikki kisatulokset (pistekisa) |
| `discs`, `discs_fts` | PDGA-kiekot ja hakuindeksi |
| `flight_numbers` | Itse tallennetut lentonumerot |
| `raffles` | Arvonnat: kuvaus, päättymisaika, tila ja voittaja (`/arvonta`) |
| `settings` | Discordissa muutetut asetukset (esim. `channel.pdga`) |

Ilmoitusten tila on tallennettu kisan riville (`announced`, `reg_soon_notified`,
`reg_open_notified`, `spots_alert_level`, `results_posted`), joten botin uudelleenkäynnistys
ei aiheuta tuplailmoituksia.

Tietokantaa voi tutkia esimerkiksi ohjelmalla *DB Browser for SQLite*.
