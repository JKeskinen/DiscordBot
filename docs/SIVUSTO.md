# Uuden nettisivuston tiedot Google-taulukkoon

Uusi nettisivu lukee tietonsa Google-taulukosta **LakeusSiteData**. Botti päivittää taulukon, Apps Script julkaisee sen JSON-muodossa ja GitHub Pages -sivu näyttää sen:

`LakeusBotti → LakeusSiteData → Apps Script → nettisivu`

Botti ei koske sivuston koodiin. Kaikki, mitä botti kirjoittaa taulukkoon, on julkista. Taulukkoon ei saa laittaa puhelinnumeroita, sähköposteja tai muita yhteystietoja.

## Käyttöönotto (kerran)

1. Avaa https://console.cloud.google.com ja valitse sama projekti kuin kisakalentereilla. Valitse **APIs & Services → Library**, hae **Google Sheets API** ja valitse **Enable**.
2. Avaa taulukko LakeusSiteData ja valitse **Jaa**. Lisää palvelutilin osoite (`client_email` tiedostossa `data/google-palvelutili.json`) ja anna oikeus **Muokkaaja**.
3. Taulukon tunnus on valmiiksi tiedostossa `asetukset.env` (`SITE_SHEET_ID`). Käynnistä botti uudelleen.
4. Aja Discordissa `/paivita mita:Nettisivun tiedot (uusi sivusto)`. Vastaus kertoo jokaisen osan tuloksen.

Jos vastaus on 403, kohta 1 tai 2 puuttuu.

## Mitä botti päivittää

| Välilehti | Sisältö | Milloin |
|---|---|---|
| `Tila_ja_Asetukset` | Radan tila ja syy, päivän sää, rataennätys. Vain rivit, joiden `lahde` on `bot` | 3 h välein sekä heti komennoista `/rata aseta` ja `/rataennatys` |
| `Tila_ja_Asetukset`, rivi `vaylatilastot` | Väylätilastot, par-kierroksen rating ja yhden heiton arvo Metrixin ratasivulta (ensimmäinen `RECORD_LAYOUTS`-layout, kisat ilman parikisoja). Botti lisää rivin itse | Kerran päivässä |
| `Kisat` | Tulevat ja käynnissä olevat kisat samoissa neljässä ryhmässä kuin [kisakalenterit](KALENTERI.md) | 3 h välein ja Metrix-hakujen jälkeen |
| `PdgaKisat` | Koko Suomen PDGA-kisat kuluvan vuoden alusta: päivät, paikkakunta, maakunta, koordinaatit ja ilmoittautumisaika. Sivu fribakalenteri.fi näyttää nämä. Botti luo välilehden itse | 3 h välein ja Metrix-hakujen jälkeen |
| `Loytokiekot` | Palauttamattomat kiekot: malli, väri, väylä ja löytöpäivä | Heti, kun kiekko ilmoitetaan tai palautetaan |
| `Raportit` | Kotiradan viikkariraportti ja luokkien kolme parasta. Uutiset komennolla `/uutinen` ([UUTISET.md](UUTISET.md)) | Heti, kun botti julkaisee raportin tai ylläpitäjä uutisen |
| `Vaylat` | Vain sarakkeet `isanta` ja `logo_tiedosto` väyläisäntien kansiosta | 3 h välein |
| `Kavijat` | Kauden kävijät, ennätykset ja viikot (laskurin luku jaettuna kahdella) | Kerran päivässä 7.11. asti, sen jälkeen talvitauolla (marras–maaliskuu) vain, jos kävijöitä ei ole vielä viety |
| `Uutisoitavat` | Mistä kisoista botti julkaisee. Botti luo välilehden oletusnimillä ja sen jälkeen vain lukee sen | Luetaan 3 h välein |

## Uutisoitavat kisat

Kirjoita sarakkeeseen `nimi` osa kisan nimestä (isoilla ja pienillä kirjaimilla ei ole väliä) ja sarakkeeseen `uutisoidaan` arvo:

- `ei`: kisasta ei julkaista eikä siitä kirjata seurapisteitä.
- `kyllä`: kisasta julkaistaan, vaikka nimessä olisi myös `ei`-sana.

Metrixin harjoituskierrokset (Training) jäävät aina pois ja PDGA-kisat julkaistaan aina. Kisa, joka ei osu mihinkään riviin, julkaistaan.

Muualla kuin kotiradalla pelatun kisan (ei PDGA) tulokset julkaistaan vain, kun seuran jäsen on podiumilla. Uudesta kisasta ja ilmoittautumisesta kerrotaan vain, kun jäsen on ilmoittautunut siihen Metrixissä.

Muutokset saa heti käyttöön komennolla `/paivita mita:Nettisivun tiedot`.

## Mihin botti ei koske

- `Tila_ja_Asetukset`: rivit, joiden `lahde` on jokin muu kuin `bot`. Jos hallitus haluaa kirjoittaa esimerkiksi säätekstin itse, rivin `lahde` vaihdetaan arvoksi `hallitus`.
- `Raportit`: hallituksen omat rivit, paitsi kun ylläpitäjä muuttaa niitä komennolla `/uutinen muokkaa:`. Botin raportista säilyvät sarakkeet `julkaistu` ja `kuvat`, joten raportin voi piilottaa arvolla `FALSE` ja siihen voi lisätä kuvia.
- `Vaylat`: muut sarakkeet.
- `Kisat`: käsin lisätyt kisat, joiden `metrix_id` on tyhjä tai muu kuin pelkkä numero (esim. `suunnitelma-1`). Ne säilyvät, kunnes kisapäivä on mennyt. Kirjoita päivä muodossa `2027-05-04` tai `4.5.2027`: jos botti ei tunnista päivää, rivi pysyy, kunnes poistat sen. Kaavat muuttuvat arvoiksi. Kun kisa on lisätty Metrixiin, poista käsin lisätty rivi, ettei kisa näy kahdesti.

`PdgaKisat`, `Loytokiekot` ja `Kavijat` ovat kokonaan botin välilehtiä, samoin `Kisat`-välilehden Metrix-kisat. Käsin tehdyt muutokset korvautuvat niissä.

Sarakkeiden järjestystä saa vaihtaa ja omia sarakkeita saa lisätä, sillä botti etsii sarakkeet otsikkorivin nimillä. Otsikoita ei saa nimetä uudelleen eikä poistaa, eikä samaa otsikkoa saa olla kahdessa sarakkeessa. Omiin sarakkeisiin kirjoitetut tiedot säilyvät vain välilehdillä `Tila_ja_Asetukset`, `Raportit`, `Vaylat` ja `Uutisoitavat` sekä käsin lisätyillä kisoilla.

## Kun jokin ei vastaa

- **Google ei vastaa:** muu botti toimii normaalisti. Viikkariraportti ja uutinen jäävät jonoon, ja botti yrittää uudelleen 3 tunnin välein.
- **frisbeegolfradat.fi ei vastaa:** radan tilaa ei muuteta, vaan edellinen tieto jää näkyviin.
- **Metrixin haku ei ole tuottanut yhtään kisaa:** `Kisat`-välilehteä ei tyhjennetä. Jos muualla Suomessa on kisoja mutta näissä neljässä ryhmässä ei, välilehdellä ovat vain käsin lisätyt kisat.
- **Metrixin ratalistaa ei saada:** radat ja koordinaatit haetaan kerran 30 päivässä. Epäonnistunut haku yritetään uudelleen aikaisintaan vuorokauden päästä, ja vanha lista jää käyttöön. Jos listaa ei ole vielä haettu, `PdgaKisat` jää ennalleen.
- **Metrixin ratasivu ei vastaa tai sen rakenne muuttuu:** väylätilastot jäävät ennalleen, ja syy näkyy `/paivita`-komennon vastauksessa.
- **Ennustetta ei ole (esim. illalla):** sääkentät tyhjennetään, jotta sivu ei näytä vanhaa säätä.

- **Kisa poistetaan Metrixistä:** kisa jää sivulle ja kalentereihin alkamispäiväänsä asti. Välilehdeltä `PdgaKisat` tuleva kisa poistuu, kun se on puuttunut Metrixin listalta 3 päivää.

## Kenttien muoto

- `tulokset_json`: `[{"luokka": "Gold RPA", "pelaajia": 9, "top3": ["1. Nimi −3 (58)", …], "huomio": ""}]`. Tasatuloksissa listalla voi olla useampi kuin kolme nimeä.
- `vaylatilastot`: `{"paivitetty": "2026-12-23", "kierroksia": 875, "par": 61, "keskitulos": 67.6, "par_rating": 980, "heiton_arvo": 11.52, "vaylat": [{"vayla": 1, "keskitulos": 2.8, "vaikeus": 18, "birdie": 269, "par": 497, "bogi": 94, "tupla": 15}, …]}`. `vaikeus` 1 = vaikein, `birdie` = birdie tai parempi, `tupla` = tuplabogi tai enemmän.
- `rataennatys_tulos`: `−10 (51)`, `rataennatys_pvm`: `2026-09-08`.
- `logo_tiedosto`: jos väylällä on useampi isäntä, tiedostot erotetaan merkillä `|`.
- `ilmo_auki` (`PdgaKisat`): `TRUE`, kun ilmoittautuminen oli auki viime haussa. `ilmo_alkaa` ja `ilmo_paattyy`: `2027-04-01 18:00` tai tyhjä.
- `kategoria` (`Kisat`): kotiradan kisoilla `koti_viikkarit`, `koti_pdga` tai `koti` (muut), muilla radoilla `pdga`, `isot` tai `viikkarit`. Käsin lisätylle kotiradan kisalle riittää `koti`.
- `paivitetty` (`Kisat`): milloin ilmoittautuneiden määrä on haettu Metrixistä. Tyhjä, jos määrää ei tiedetä.

## Asetukset

| Asetus | Selitys |
|---|---|
| `SITE_SHEET_ID` | Taulukon tunnus. Tyhjä = botti ei päivitä nettisivua |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Palvelutilin avain, sama kuin kisakalentereilla |

Koodi: `lakeusbot/site_data.py` ja `lakeusbot/pdga_map.py` (rivien sisältö), `lakeusbot/services/metrix_courses.py` (ratojen koordinaatit), `lakeusbot/services/site_sync.py` (Google Sheets), `lakeusbot/cogs/site.py` (ajastus ja kytkennät) ja `lakeusbot/cogs/news.py` (`/uutinen`).
