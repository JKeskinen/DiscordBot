# LakeusBotti

Discord-botti frisbeegolfaajille. Botti seuraa Metrixin ja PDGA:n tietoja ja
kertoo Discordissa:

- tulevat kisat (PDGA koko Suomesta, viikko- ja parikisat lähimaakunnista)
- ilmoittautumisten avautumiset ja kisat, joissa paikat ovat vähissä
- viikkareiden palkintosijat ja seuran pelaajien menestyksen
- pelaajien PDGA- ja Metrix-tiedot
- PDGA:n hyväksymien kiekkojen tiedot ja uudet kiekot
- seuran sisäisen pistekisan ja pienet viestit jäsenten voitoista ja holareista (vain Discordissa)
  Pisteet kirjataan kisalistojen tuloshausta ja kerran yössä (klo 3 jälkeen) seuran aktiivisuussyötteestä (myös kisat, jotka pelattiin botin ollessa kiinni, 60 päivää taaksepäin).
- Instagram- ja Facebook-sivun tarinat tulevista kisoista, tapahtumista ja kelistä
- Kotiradan viikkarin raportti Facebook-sivulle, Instagramiin ja Discordiin (top 3 luokittain, sää, väyläisäntä)
- Väyläisäntien mainostarinat logoineen: esittely, vuosikooste ja "Tämän viikkokisan isäntänä" viikkariraportin perään (docs/YHTEISTYO.md)

> **PDGA:han haetaan vain kerran päivässä** (PDGA:n vaatimus). Kiekkolista, kiekkojen kuvat ja
> pelaajien PDGA-profiilit haetaan yhdellä kertaa aamuisin (`PDGA_HOUR`), ja komennot näyttävät
> tallennetut tiedot. PDGA-kisat tulevat Metrixistä, eivät PDGA:sta. Jos yhteys PDGA:han ei toimi
> lainkaan (ei vastausta), yritetään tunnin päästä uudelleen, enintään kolme kertaa päivässä.
> `--scrape-only` ei hae PDGA:sta mitään (päivän haku kuuluu botille).

Kaikki tiedot haetaan taustalla SQLite-tietokantaan, joten komennot vastaavat
heti eivätkä odota Metrixiä.

## Komennot

Komennot ovat Discordin slash-komentoja: kirjoita `/`, niin Discord näyttää
komennot ja niiden valinnat.

| Komento | Mitä tekee |
|---|---|
| `/kisat` | Tulevat kisat. Valinnat: aika (tänään, tämä viikko, 2 viikkoa, kuukausi, 3 kk), tyyppi (PDGA, viikkokisat, parikisat), maakunta, luokka (`MA3` tai ratingisi, esim. `896`), näytä vain itselle |
| `/haku` | Hae kisaa nimellä, radalla tai paikkakunnalla (ehdottaa kirjoittaessa) |
| `/ilmot` | Auki olevat ja seuraavan viikon aikana avautuvat ilmoittautumiset sekä kisat, joissa paikkoja on vähän jäljellä |
| `/tulokset` | Viikkareiden palkintosijat tältä viikolta tai yhden kisan tulokset |
| `/kalenteri` | Seuran kisakalenterit (kotirata, lähialueen PDGA-kisat, isot kisat): katso tai tilaa |
| `/seura pisteet` | Seuran pistekisa: viikko, kuukausi tai kausi |
| `/seura tilasto` · `/seura jasenet` | Seuran pelaajien palkintosijat ja seuratut pelaajat |
| `/edut` | Seuran jäsenedut ja alennuskoodit (vain CLUB-roolilla). Rooli tulee seuran Metrix-jäsenille, jotka ovat linkittäneet numeronsa (`/pelaaja linkita metrix:`). Jäsenen palvelinnimeksi tulee hänen oikea nimensä Metrixistä (botille oikeus *Hallitse lempinimiä*). Seurasta lähtenyt menettää roolin seuraavassa päivittäisessä tarkistuksessa |
| `/rataennatys nayta [layout]` | Kotiradan rataennätys (± parista, heitot suluissa) ja ennätyksen kehitys. Ennätykseen lasketaan vain viikkarit (yksilö), seuranmestaruuskisat ja SFL-/PDGA-kisat täysiltä kierroksilta (`RECORD_LAYOUTS`, `RECORD_COMPETITIONS`) |
| `/bagtag [nayta] [kayttaja]` | Seuran virtuaaliset bagtagit: oma tagisi kuvana (pyöreä musta-kultainen tagi, seuran logo ja numero; pieni kuva viestissä), kuvan alla nappi "Näytä lista"; `nayta: Lista` antaa suoraan kauden listan. Komentoa voi käyttää vain Metrix-numeronsa linkittänyt (`/pelaaja linkita`), mutta vastaus näkyy kanavalla kaikille. Tagit ovat pelissä aina, kun vähintään kaksi seuran Metrix-jäsentä pelaa samassa kisassa (ei parikisat): tagit kerätään yhteen ja jaetaan raakatuloksen mukaan koko fieldin kesken. Tasatuloksessa parempi Metrix-rating saa pienemmän numeron. Uusi kausi alkaa 1.1. |
| `/rata` | Onko kotirata auki, ja kävijälaskurin tilanne: viimeisin päivä, viikko, kuukausi, kausi ja ennätyspäivä |
| `/pelaaja profiili` | PDGA-profiili ja Metrix-rating: oma, toisen käyttäjän tai numerolla. Metrix-profiilin yläpuolella lyhyt infoteksti: ratingin muutos vuoden alusta, paras rating, suunta viimeisten kierrosten perusteella ja seuran jäsenille sija seurassa sekä seuran keskiarvo. Viimeisimmät kierrokset näyttävät kisan nimen (profiilin kisalinkistä tai botin omasta tietokannasta) |
| `/pelaaja linkita` · `/pelaaja poista` | Tallenna tai poista oma PDGA- ja/tai Metrix-numero |
| `/kiekko` | PDGA-hyväksytyn kiekon tiedot, kuva ja lentonumerot |
| `/löysin kuva kuvaus` | Ilmoita löytämäsi kiekko. Ylläpito voi ilmoittaa nopeammin myös kuvana ja sanelulla ilmoituskanavalle (`FOUND_DISCS_INBOX`, ks. lakeusbot/cogs/found_discs.py) |
| `/löytökiekot [haku]` | Löydetyt kiekot, joita ei ole vielä palautettu |
| `/kadonnut ilmoita` · `/kadonnut löytyi` | Oma kadonnut kiekko talteen ja Kadonneet kiekot -ketjuun; botti lähettää yksityisviestin, kun vastaava kiekko ilmoitetaan löydetyksi. `/kadonnut löytyi` ilman numeroa näyttää omat ilmoitukset |
| `/ohje` · `/tila` | Komentolista ja botin tila. `/tila` listaa kaikki ajastetut tehtävät (kelitervehdys, tulokset, haut, raportit…) ja niiden seuraavan ajoajan |

Ylläpitäjän komennot (näkyvät käyttäjille, joilla on *Hallitse palvelinta* -oikeus):

| Komento | Mitä tekee |
|---|---|
| `/asetukset` | Valitse kanava kullekin ilmoitustyypille |
| `/uutinen [kuva] [muokkaa] [tyyppi] [kisa]` | Uutinen nettisivulle: lomake, esikatselu ja Julkaise. `muokkaa:` korjaa, piilottaa tai palauttaa julkaistun uutisen, `kisa:` kirjoittaa luonnoksen Metrix-kisan tuloksista Claudella (ylläpitäjä, ohje [docs/UUTISET.md](docs/UUTISET.md)) |
| `/paivita` | Hae kisat, kisasivut, tulokset tai kiekot heti tai päivitä nettisivun kalenterit ja tiedot (uusi sivusto, ohje [docs/SIVUSTO.md](docs/SIVUSTO.md)) |
| `/julkaisu formaatti:<…> [kohde]` | Tarina (kuva tai video). Formaatit: aktiivisuus, tulokset, viikko, viikkari, viikkarin ennakko (aika, ilmoittautuneet / vapaat paikat, isäntä ja logo, linkki saatteessa), kisat, keli, juhla, tapahtuma, kävijät, yhteistyö (väyläisännän esittely, vuosikooste ja viikkarin isäntä logoineen, ohje [docs/YHTEISTYO.md](docs/YHTEISTYO.md)), viikkoennuste, viikonloppuennuste, kausikooste (kotiradan kausi tulosarkistosta: kisamäärät, rataennätys, seuranmestarit, paras keskiarvosijoitus, ahkerimmat ja eniten luokkavoittoja; `kisa:` = vuosi). Kohde: esikatselu vain sinulle (oletus), Discordin tuloskanava, Instagram tai molemmat. Formaatti *Yhteystesti* tarkistaa Instagram- ja Facebook-yhteyden julkaisematta mitään |
| `/taustavideo kuva kaytto` | Lisää kuvan tarinoiden taustaksi (kesä, talvi, kisat, tulokset tai aktiivisuus) ja laskee siitä heti valmiin 15 s taustavideon, jotta julkaisut valmistuvat nopeasti. Kuvat tallentuvat kansioon `data/kuvat/lisatyt/`; kuvan saa pois poistamalla tiedoston |
| `/rata aseta:<Auki/Kiinni/Automaattinen> [syy]` | Kotiradan tila käsin (ohittaa frisbeegolfradat.fi:n tiedon); Automaattinen palauttaa sen |
| `/rataennatys aseta` · `/rataennatys poista` | Lisää käsin vanha ennätys (jota Metrix ei enää anna, yli vuoden vanhat tulokset) tai poista käsin lisätyt |
| `/seura lisaa` · `/seura poista` | Lisää tai poista seuran pelaaja |
| `/lentonumerot` | Tallenna kiekon lentonumerot (PDGA ei julkaise niitä) |
| `/arvonta` | Uusi arvonta: lomake (kuvaus, kanava, osallistujat ja kuva), esikatselu, jossa päättymisaika valitaan valikoista, ja Julkaise. Osallistujat: Jäsenet (CLUB-rooli) tai Kaikki. Mukaan pääsee reagoimalla viestiin millä tahansa emojilla, yksi arpa henkilöä kohti. Osallistujamäärä näkyy viestissä. Ajan päätyttyä botti arpoo voittajan ja kertoo hänet samalla kanavalla. Arvonnan voi perua poistamalla viestin |
| `/tiedote tiedosto [kanava]` | Lähettää md-tiedoston tekstin botin viestinä: esikatselu ja Julkaise. Rivi `# Viesti` tiedostossa aloittaa uuden viestin, eikä sitä riviä julkaista. Yhteen viestiin mahtuu 2000 merkkiä. Tiedote ei hälytä ketään, vaikka tekstissä olisi maininta |
| `/infopaketti` | Lähettää kanavalle infopaketin botin toiminnoista ja säännöistä (säännöt tiedostosta `data/saannot.md`) |
| `/botti toiminto:<…>` | Päivitä koodi GitHubista (`git pull`) ja käynnistä botti uudelleen, pelkkä päivitys tai pelkkä uudelleenkäynnistys. Vain *Järjestelmänvalvoja*-oikeudella tai botin omistajalle. Ks. alla |

### Päivitys ja uudelleenkäynnistys Discordista (`/botti`)

- **Päivitä koodi ja käynnistä uudelleen**: `git pull --ff-only` botin kansiossa. Jos
  `requirements.txt` muuttui tai jokin sen paketeista puuttuu koneelta, ajetaan myös
  `pip install -r requirements.txt` samalla Pythonilla, jolla botti pyörii. Jos asennus
  epäonnistuu, vanha botti jää päälle ja vastaus kertoo virheen. Uusi koodi
  tarkistetaan ennen uudelleenkäynnistystä; jos se ei käynnisty, vanha versio jää päälle ja
  vastaus kertoo virheen. Jos uutta koodia ei ole, bottia ei käynnistetä turhaan uudelleen.
- **Käynnistä uudelleen**: botti käynnistää itsestään uuden kopion ja sammuu. Uusi kopio
  odottaa, että vanha on sammunut (`--odota-lukkoa`), joten tuplabottia ei synny. Windowsissa
  uusi botti aukeaa omaan komentoikkunaansa (lokit myös `data/logs/lakeusbot.log`).
  systemd-palvelussa botti vain sammuu ja systemd käynnistää sen uudelleen.
  Windowsissa saman tekee `windows/run_lakeusbot.ps1`.
- Puuttuvat riippuvuudet asennetaan myös pelkässä uudelleenkäynnistyksessä ja aina botin
  käynnistyessä (`python -m lakeusbot`), joten käsin tehdyn `git pullin` jälkeen ei tarvitse
  muistaa `pip installia`.
- Kun botti palaa, ylläpidon kanavalle tulee viesti "LakeusBotti käynnistyi uudelleen, versio …".
  `/tila` näyttää nykyisen version muodossa 1.<PR-numero> (esim. 1.63), perässä commitin tunniste.
- Jos botin koneella on muokattu gitin seuraamia tiedostoja (esim. `asetukset.env`), `git pull`
  keskeytyy eikä mitään muuteta. Tee muutokset pull requestilla tai palauta tiedosto (`git checkout -- tiedosto`).

### Komentojen yhdistäminen (joulukuu 2026)

Komentoja karsittiin, jotta niitä on helpompi muistaa. Vanhat komennot ja niiden korvaajat:

| Vanha | Uusi |
|---|---|
| `/tanaan` · `/viikkarit` | `/kisat aika:Tänään` · `/kisat aika:Tämä viikko tyyppi:Viikkokisat` |
| `/luokka` | `/kisat luokka:MA3` |
| `/paikat` | `/ilmot` (osio *Paikat vähissä*) |
| `/pdga …` · `/metrix …` | `/pelaaja profiili` · `/pelaaja linkita` · `/pelaaja poista` |
| `/pistetilanne` | `/seura pisteet` |
| `/laskuri` · `/rata tila` | `/rata` |
| `/rata kiinni` · `auki` · `automaattinen` | `/rata aseta:…` |
| `/kalenteri linkki` · `/kalenteri paivita` | `/kalenteri` · `/paivita mita:Nettisivun kisakalenterit` |
| `/kadonnut omat` | `/kadonnut löytyi` (ilman numeroa) |
| `/julkaisu tarina` · `/julkaisu instagramtesti` | `/julkaisu` · `/julkaisu formaatti:Yhteystesti` |
| `/asetukset kanava` | `/asetukset` |

### Pistekisa

Jokaisesta seuran jäsenen kisasta saa pisteitä: osallistuminen 1 p, voitto +5, toinen sija +3
ja kolmas sija +2. PDGA-kisoissa pisteet tuplataan. Säännöt ovat tiedostossa `lakeusbot/scoring.py`.

### Instagram-tarinat

`/julkaisu` tekee 1080×1920-kokoisen tarinan seuran logolla ja väreillä, ja lähettää sen Discordiin
saatetekstin kanssa. Botti voi julkaista tarinat suoraan seuran Instagramiin Metan virallisella rajapinnalla: ohje [docs/INSTAGRAM.md](docs/INSTAGRAM.md).

- **kisat** – tulevat kisat kotiradalla (`HOME_COURSE`)
- **keli** – 15 sekunnin animoitu video: logot, iso sää ja päivän kulku, sitten tuntiennuste isona,
  joka pienenee, ja sen alle kelin teksti. Lopuksi teksti vaihtuu lähiratoihin (rata kiinni) tai
  seuraavaan kisaan. Alla auringonnousu ja -lasku animoiduin kuvakkein sekä "Aloita kierros viimeistään klo …".
  Kelin tekstit (stories.py: OPEN_TEXTS, tasot services/weather.py: Forecast.level):
  täydellinen, "Loistava keli kiekoille!", pakkanen, helle, tuulinen, sumu, lumi,
  "Epävakaista keliä / Varaudu sateen vaaraan", "Keli on asennekysymys / Muista pukeutua oikein"
  (räntä, sadetta suurimman osan päivää, kylmä sade tai tuulta 8–12 m/s) ja myrskyllä
  "Älä lähde radalle / Nyt on paree pysyä kotona" (ei lähiratoja). Rajat `asetukset.env`-tiedostossa (`WEATHER_*`).
  Sää tulee Ilmatieteen laitokselta, radan tila ja lähiradat frisbeegolfradat.fi:stä.
  Videoon ja saatteeseen tulee lisäksi tilastorivi, kun se pitää paikkansa: ennusteen mukaan vuoden
  tuulisin, kylmin, lämpimin tai sateisin päivä (verrattuna kuluvan vuoden aiempiin päiviin, `weather_stats.py`)
  sekä vuoden lyhyin ja pisin päivä, päiväntasaukset ja kellojen siirto (tekstit sanontatiedostossa).
- **viikkoennuste** – seuraavat 7 päivää animoituna sääkarttavideona (15 s): Etelä-Pohjanmaan kartta, kotiradan nasta (`HOME_LATLON`, Ahonkylä) ja päiväkortit (kuvake, alin…ylin lämpötila, tuuli ja sade). Ennuste haetaan kotiradan pisteeseen.
- **viikonloppuennuste** – pe–su, paras heittopäivä ja sanonta (meteorologi vaihtuu). Sanonnat, meteorologit
  ja kalenteririvit ovat muokattavassa tiedostossa `data/saasanonnat.txt` (`WEATHER_SAYINGS`), joka
  luodaan oletussisällöllä ensimmäisellä kerralla. Botti lukee sen joka kerta.
- **tapahtuma** – seuran oma tapahtuma (talkoot, kisailta): otsikko, aika, paikka ja kuvaus

Tarinoissa ei näytetä pelaajien nimiä, tuloksia eikä pistekisaa: ne pysyvät Discordissa.

Seuran logo: kopioi PNG-tiedosto (läpinäkyvä tausta, vaalea teksti) esimerkiksi polkuun
`data/logo.png` ja aseta `.env`-tiedostoon `CLUB_LOGO=data/logo.png`. Taustakuvat radalta
(seuran omat kuvat, mieluiten pystykuvia) kansioon `data/kuvat` ja `CLUB_PHOTOS=data/kuvat`;
kuva vaihtuu päivittäin, ja videossa taustakuva zoomautuu hitaasti.

Oman ulkoasun voi suunnitella itse (esim. Canva tai Figma): tee 1080×1920 PNG-pohja, jossa on
tausta, logo ja koristeet, ja jätä tekstille tilaa 520 px kohdalta alaspäin. Aseta
`STORY_TEMPLATE=data/pohja.png`, jolloin botti kirjoittaa vain tekstit pohjan päälle.

Kelivideossa taustakuva (tai `CLUB_VIDEO`-videopätkä radalta) näkyy ensin kirkkaana, sitten se
tummuu, logo ja tekstit tulevat esiin, ja päällä on päivän ennusteen mukainen haalea sääefekti
(aurinko, pilviharso, sade, lumi tai sumu). Ennuste haetaan kotiradan koordinaateille. Aseta myös somekanava
komennolla `/asetukset` → *Keli ja rata*.

## Automaattiset ilmoitukset

| Ilmoitus | Kanava (`/asetukset`) | Milloin |
|---|---|---|
| "Uudet kisat" PDGA-kisat koko Suomesta (teksti, vain uudet; lopussa komento koko listaan `/kisat tyyppi:PDGA alue:Koko Suomi`) | PDGA-kisat | ti ja pe klo 10 (`ANNOUNCE_DAYS`, `ANNOUNCE_HOUR`) |
| "Uudet kisat" viikko- ja parikisat omasta maakunnasta (lopussa `/kisat tyyppi:Viikkokisat alue:<maakunta>`) | Viikko- ja parikisat | samoin |
| "Uudet kisat" kotiradan viikkarit (lopussa `/kisat alue:<maakunta>`) | Kotiradan kilpailut | samoin |
| "Rekisteröinti aukeaa pian näihin kilpailuihin:" (teksti) | PDGA-kisat tai Viikko- ja parikisat (kotiradan viikkarit myös Kotiradan kilpailut) | klo 10, viikkoa ennen ilmoittautumisen alkua (`REG_SOON_DAYS`) |
| "Rekisteröityä voit näihin kilpailuihin:" (teksti) | samoin | heti kun ilmoittautuminen aukeaa (tarkistus 15 min välein tietokannasta) |
| Paikkoja jäljellä alle 50 / 25 / 10 / 5 % | Paikat vähissä | ti ja pe klo 10 |
| Oman maakunnan viikkarien palkintosijat (teksti) | Viikko- ja parikisat | kerran päivässä klo 21.30 pelattujen kisojen jälkeen |
| Kotiradan viikkarin raportti ja tulosvideo (myös Instagramiin ja Facebook-sivulle, `INSTAGRAM_AUTO_PUBLISH` / `FACEBOOK_AUTO_PUBLISH`) | Tulokset ja kisat | samoin |
| Viikkarin väyläisäntä: "Tämän viikkokisan isäntänä" ja logo (video, myös tarinaksi) | Tulokset ja kisat | viikkariraportin perään, jos isännän logo on kansiossa `data/vaylaisannat` |
| Väyläisännän esittely viikkarikaudella (video ja julkaisu) | Tulokset ja kisat | valinnainen: `SPONSOR_HOUR`, `SPONSOR_DAYS` (oletus pois) |
| Viikon tulokset seuran jäseniltä (video) | Tulokset ja kisat | sunnuntaina klo 20 (`CLUB_WEEK_HOUR`); jos botti oli kiinni, kerran tunnissa sunnuntain loppuun |
| Kotiradan kävijät: viikkoraportti (kuva, myös Instagram- ja Facebook-tarinaksi) | Keli ja rata | maanantaina klo 10 (`VISITOR_REPORT_HOUR`) edelliseltä viikolta; jos botti oli kiinni, kerran tunnissa päivän loppuun |
| Kotiradan kävijät: kuukausiraportti (kuva, tarinat ja Facebook-sivun julkaisu) | Keli ja rata | kuun 1. päivänä klo 10 edelliseltä kuukaudelta |
| Uudet PDGA-hyväksytyt kiekot | Uudet kiekot | kerran vuorokaudessa |
| "Upea voitto!" ja "Upea holari väylällä N!" seuran jäsenille (pieni viesti, vain Discordiin, linkittäneet mainitaan) | Tulokset ja kisat | kun tulos kirjataan ensimmäisen kerran (klo 21 kisapäivän julkaisu, klo 21.30 tuloshaku tai yöajo) |
| Uuden jäsenen tervehdys yksityisviestinä (Metrix-linkitys ja /ohje) | yksityisviesti | kun käyttäjä liittyy, jos `WELCOME_NEW_MEMBERS=true` (vaatii Server Members Intentin) |
| Kelitervehdys (video ja saateteksti) | Keli ja rata | aamulla klo 8 hyvän kelin päivinä (`GREETING_HOUR`) |
| Tilastorivi pelkkänä viestinä (vuoden ennätys tai kalenteripäivä), kun tervehdystä ei tehdä pakkasen takia tai päivä on juhlapäivä | Keli ja rata | kelitervehdyksen yhteydessä, kerran päivässä |
| Viikkoennuste (sääkarttavideo, myös Instagram- ja Facebook-tarinaksi) | Keli ja rata | maanantaina klo 9 (`WEEK_FORECAST_HOUR`); jos botti oli kiinni, kerran tunnissa 3 h ajan |
| Viikonloppuennuste ja sanonta (sääkarttavideo, myös tarinaksi) | Keli ja rata | keskiviikkona klo 17 (`WEEKEND_FORECAST_HOUR`) |
| "Onnea kisaan!": tänään alkavat kisat, joihin seuran jäseniä on ilmoittautunut, ja sää (Instagramiin, kun `COMP_INSTAGRAM=true`) | Tulokset ja kisat | kisapäivän aamuna klo 9 (`COMP_MORNING_HOUR`) |
| Päivän tulokset (PDGA ja viikkarit): kierros ja tsempit huomiseen, tai lopputulos ja sijoitus (Instagramiin, kun `COMP_INSTAGRAM=true`). Kotiradan viikkari ei ole mukana, koska siitä tulee oma raportti | Tulokset ja kisat | illalla klo 21–23, kun kierros on pelattu (`COMP_EVENING_HOUR`) |

Ensimmäisellä käynnistyksellä botti tallentaa kaikki löydetyt kisat ja kiekot
hiljaa, ettei kanavalle tule satoja ilmoituksia kerralla.

## Asennus omalle koneelle (kokeilu)

Tarvitaan Python 3.11 tai uudempi.

```bash
git clone https://github.com/JKeskinen/DiscordBot.git
cd DiscordBot
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
mkdir .secrets && cp .secrets.example/salaisuudet.env .secrets/   # Windows: copy .secrets.example\salaisuudet.env .secrets\
```

Asetukset ovat kahdessa tiedostossa:

- `.secrets/salaisuudet.env`: token, salasanat, Metan tunnukset ja alennuskoodit. Vain botin koneella, ei koskaan gittiin.
- `asetukset.env`: kaikki muut asetukset (palvelin, kanavat, kellonajat, kuvat). Tiedosto on gitissä, joten asetuksia voi muuttaa pull requestilla.

Täytä vähintään `DISCORD_TOKEN` salaisuuksiin ja `DISCORD_GUILD_ID` asetuksiin. Selitykset kaikille
asetuksille ovat `.env.example`-tiedostossa. Vanhan, yhdistetyn `.env`-tiedoston saa jaettua komennolla
`python scripts/jaa_env.py`; botti lukee myös `.env`-tiedoston, joten mitään ei mene rikki siirron aikana.

```bash
python -m pytest                       # testit (eivät tarvitse verkkoa)
python -m lakeusbot --scrape-only      # hakee tiedot tietokantaan ilman Discordia
python -m lakeusbot                    # käynnistää botin
```

### Windows-kone

Ajastettu tehtävä LakeusBotti ajaa koneen käynnistyessä skriptin `scripts\run_lakeusbot.ps1`. Se käynnistää
botin ja nostaa sen uudelleen, jos se kaatuu. Skriptin malli on `windows\run_lakeusbot.ps1`. Päivitä ensin
botin koodi, kopioi skripti botin kansiossa ja käynnistä kone uudelleen:

```powershell
Copy-Item windows\run_lakeusbot.ps1 scripts\run_lakeusbot.ps1 -Force
```

### Botin luominen Discordiin

1. Avaa <https://discord.com/developers/applications> ja luo uusi sovellus.
2. Välilehti **Bot** → **Reset Token** → kopioi token `.env`-tiedoston kohtaan `DISCORD_TOKEN`.
   Botti ei tarvitse yhtään "Privileged Gateway Intents" -oikeutta.
3. Välilehti **OAuth2 → URL Generator**: valitse scopet `bot` ja `applications.commands`
   ja oikeudet *Send Messages*, *Embed Links* ja *View Channels*. Arvonnat (`/arvonta`) tarvitsevat
   lisäksi oikeudet *Add Reactions*, *Read Message History*, *Attach Files* ja *Manage Messages*. Avaa saatu linkki ja
   lisää botti palvelimelle.
4. Aja botti ja aseta ilmoituskanavat Discordissa komennolla `/asetukset`.

### Vanhan botin tietojen siirto

Vanhan botin `data/discordbot.db`-tiedostosta voi siirtää pelaajien
PDGA/Metrix-linkitykset ja lentonumerot:

```bash
python scripts/migrate_old_db.py polku/vanhaan/discordbot.db
```

## Asennus palvelimelle (Debian / Proxmox LXC)

```bash
apt install -y python3 python3-venv git
useradd --system --create-home --home-dir /opt/lakeusbot lakeusbot
sudo -u lakeusbot git clone https://github.com/JKeskinen/DiscordBot.git /opt/lakeusbot/app
cd /opt/lakeusbot/app
sudo -u lakeusbot python3 -m venv .venv
sudo -u lakeusbot .venv/bin/pip install -r requirements.txt
sudo -u lakeusbot cp .env.example .env && sudo -u lakeusbot nano .env
```

Ota palvelu käyttöön (palvelutiedosto olettaa yllä käytetyn kansion `/opt/lakeusbot/app`):

```bash
cp lakeusbot.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now lakeusbot
journalctl -u lakeusbot -f          # lokit
```

Päivitys uuteen versioon:

```bash
cd /opt/lakeusbot/app && sudo -u lakeusbot git pull
sudo -u lakeusbot .venv/bin/pip install -r requirements.txt
systemctl restart lakeusbot
```

Tietokanta on tiedostossa `data/lakeusbot.sqlite3` (aiemmin `data/test2.sqlite3`: botti nimeää
vanhan tiedoston käynnistyksessä uudelle nimelle, mitään ei poisteta). Botti ottaa siitä joka yö
klo 4 varmuuskopion kansioon `data/varmuuskopiot/` (14 uusinta tallessa). Kopioi tarvittaessa
lisäksi koneen ulkopuolelle, jos haluat säilyttää linkitykset, seuran jäsenlistan, tulokset ja
lentonumerot myös koneen hajotessa. Suhteellinen `DB_PATH` lasketaan botin kansiosta.
Lokit ovat kansiossa `data/logs/`.

## Rajoitukset

- **PDGA:n pelaajasivut** ovat Cloudflare-suojauksen takana, joten rating haetaan PDGA:n
  virallisesta API:sta. Tunnukset haetaan PDGA:lta (https://www.pdga.com/dev/api) ja
  kirjoitetaan `.env`-tiedostoon (`PDGA_API_USER`, `PDGA_API_PASSWORD`). Ilman niitä
  `/pelaaja profiili` näyttää vain linkin profiiliin. Rating näkyy vain jäsenille, joiden
  jäsenyys on voimassa.
- **Metrixin pelaajasivut** vaativat kirjautumisen. Ilman `METRIX_EMAIL`- ja
  `METRIX_PASSWORD`-asetuksia (tai `METRIX_COOKIE`) `/pelaaja profiili` näyttää vain linkin,
  eikä seuran pelaajia tunnisteta automaattisesti (jäsenet voi lisätä käsin komennolla `/seura lisaa`).
- **Tjing-kisojen** paikkatilannetta ei haeta. Kisan tiedoissa näytetään linkki Tjingiin.
- **Tasoitustulokset (HC)** näytetään, kun Metrix julkaisee ne tulosrajapinnassa.
- **Videot** tehdään ffmpegillä, joka asentuu Python-paketin `imageio-ffmpeg` mukana.
  Jos se puuttuu, tervehdys tehdään GIF-animaationa.
- **UDisc** ei salli sivujensa automaattista lukemista, joten radan tila tulee frisbeegolfradat.fi:stä
  tai ylläpitäjän komennosta `/rata aseta:Kiinni`.
- **Lentonumerot** eivät tule PDGA:lta, vaan ne tallennetaan itse (`/lentonumerot`).

## Lisää tietoa

- [docs/ARKKITEHTUURI.md](docs/ARKKITEHTUURI.md) – miten botti on rakennettu
- [docs/MUOKKAUSOHJE.md](docs/MUOKKAUSOHJE.md) – näin lisäät komennon, asetuksen tai ilmoituksen
- [docs/KAYTTOEHDOT.md](docs/KAYTTOEHDOT.md) ja [docs/TIETOSUOJA.md](docs/TIETOSUOJA.md) – käyttöehdot ja
  tietosuojaseloste (linkit Discord Developer Portaliin: *General Information → Terms of Service URL /
  Privacy Policy URL*)

### Tulosarkiston kertahaku (`scripts/hae_tulokset.py`)

Metrix antaa tulokset rajapinnasta vain noin vuoden ajalta, joten botti arkistoi jokaisen
kisan tulokset omaan tietokantaansa (taulut `archived_competitions` ja `archived_results`)
heti tulosten haun yhteydessä. Kuluvan kauden vanhat kisat haetaan arkistoon kerran käsin
(2 s tauko hakujen välillä):

```
python scripts/hae_tulokset.py --sarja 3670761 3796509 3797077 3694086 3694942 3720972
```

`--sarja` hakee sarjan kaikki osakilpailut, `--uudelleen` hakee jo arkistoidutkin uudestaan.

