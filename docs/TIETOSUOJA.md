# LakeusBotti – tietosuojaseloste

Päivitetty 24.12.2026

Tässä kerrotaan, mitä tietoja LakeusBotti tallentaa, miksi, missä ne näkyvät ja miten ne saa poistettua.

## Rekisterinpitäjä

LakeusBotin ylläpitäjä (GitHub: [JKeskinen](https://github.com/JKeskinen)).
Yhteydenotot: [GitHub-issue](https://github.com/JKeskinen/DiscordBot/issues) tai Discord-palvelimen ylläpitäjä.

## Mitä tietoja tallennetaan

| Tieto | Mistä | Miksi |
|---|---|---|
| Discord-käyttäjätunnus (ID) ja siihen linkitetty PDGA- ja/tai Metrix-numero | Käyttäjä itse komennolla `/pelaaja linkita` | Jotta `/pelaaja profiili` toimii ilman numeroa |
| Seuran pelaajan nimi ja Metrix-numero | Palvelimen ylläpitäjä (`/seura lisaa`) tai julkinen Metrix-profiili | Seuran pelaajien palkintosijatilasto (`/seura`) |
| Seuran pelaajien palkintosijat (nimi, kisa, luokka, sija) | Julkiset Metrix-tulokset | Seuran pelaajien palkintosijatilasto |
| Seuran jäsenten kisatulokset (nimi, kisa, luokka, sija, tulos) | Julkiset Metrix-tulokset | Seuran sisäinen pistekisa (`/seura pisteet`) ja viestit voitoista ja holareista |
| Kisojen tulokset (pelaajien nimet, luokat, tulokset) | Julkiset Metrix-tulokset | `/tulokset`-komento ja tulosilmoitukset |
| Kotiradan tulosarkisto, rataennätys ja seuran pelaajien Metrix-rating | Julkiset Metrix-tulokset ja -profiilit, vanhat ennätykset ylläpitäjältä | Rataennätys, kausikooste ja ratingin kehitys |
| Bagtagit (nimi, tagin numero, vaihdot) | Julkiset Metrix-tulokset | Seuran bagtag-kilpailu |
| Seuran Metrix-jäsenlistan numerot | Metrix | Seuran rooli Discordissa niille, jotka ovat linkittäneet Metrix-numeronsa |
| Löytökiekot: ilmoittajan kirjoittama kuvaus (siinä voi olla kiekkoon kirjoitettu nimi tai puhelinnumero), ilmoittajan ja kiekon omakseen ilmoittaneen Discord-ID | Käyttäjä itse komennolla `/löysin` tai ilmoituskanavalla | Kiekon palautus omistajalle |
| Kadonneet kiekot: kuvaus ja ilmoittajan Discord-ID | Käyttäjä itse komennolla `/kadonnut` tai Kadonneet kiekot -ketjussa | Yksityisviesti, kun vastaava kiekko löytyy |
| Arvonnat: kuvaus, osallistujien määrä sekä arvonnan tekijän ja voittajan Discord-ID | Ylläpitäjä komennolla `/arvonta`, osallistujat reagoimalla arvontaviestiin | Voittajan arpominen ja ilmoittaminen |
| Kotiradan kävijämäärät | Radan kävijälaskuri | Kävijätilastot. Laskuri ei tunnista ketään |
| Kisojen ja kiekkojen tiedot | Metrix ja PDGA | Kisa- ja kiekkokomennot |
| Lokitiedot (virheet, ajastettujen hakujen tila) | Botti itse | Vianetsintä |

Botti ei tallenna Discordin keskusteluja. Poikkeuksena ovat löytökiekkojen ilmoituskanava ja
Kadonneet kiekot -ketju: jos ylläpitäjä on ottanut ne käyttöön, botti lukee sinne kirjoitetut viestit ja
tallentaa niistä kiekkoilmoitukset. Muiden kanavien viestejä botti ei käsittele. Discord-profiilista
tallennetaan vain käyttäjätunnus (ID).

## Nettisivut

Botti vie seuran nettisivuille (lakeusdiscgolf.com) seuraavat tiedot. Ne ovat kaikkien nähtävissä:

- kotiradan viikkariraportit ja niissä jokaisen luokan **kolmen parhaan nimet ja tulokset** (tasatuloksissa
  useampi) sekä rataennätyksen tekijän nimi ja tulos. Samat tiedot ovat julkisia Disc Golf Metrixissä
- löytökiekoista **vain** malli, väri, väylä ja löytöpäivä. Kuvausta, kuvaa, kiekkoon kirjoitettua nimeä,
  puhelinnumeroa tai ilmoittajaa ei viedä nettisivuille
- kisojen tiedot ja ilmoittautuneiden määrä, radan tila, sää, väyläisännät ja kävijämäärät. Näissä ei ole
  pelaajien tietoja.

Tiedot kulkevat nettisivuille seuran Google-taulukon kautta. Vain julkaistavat tiedot viedään taulukkoon.

## Somejulkaisut

Botti tekee seuran Instagram-tiliä varten kuvia ja videoita tulevista kisoista,
seuran tapahtumista, säästä, kävijämääristä ja väyläisännistä (`/julkaisu`). Osa niistä julkaistaan myös
seuran Facebook-sivulla. Pelaajien nimiä ja tuloksia näkyy kotiradan viikkarin tuloksissa, kausikoosteessa,
seuran jäsenten viikon tuloksissa (myös voitot) ja kisapäivän julkaisuissa. Tiedot ovat samat kuin julkisissa
Metrix-tuloksissa.

## Säilytys ja luovutus

Tiedot säilytetään botin palvelimella olevassa tietokannassa. Niitä ei myydä. Muualle viedään vain
yllä kerrotut julkaisut: Discord, seuran nettisivut (Google-taulukko) sekä Instagram ja Facebook. Lokit kierrätetään automaattisesti (enintään noin 8 Mt).

## Tietojen poistaminen

- Oman linkityksen voi poistaa itse komennolla `/pelaaja poista`.
- Seuran pelaajalistasta poistaminen: palvelimen ylläpitäjä (`/seura poista`).
- Nimen poistaminen nettisivun raportista: pyydä ylläpitäjältä. Ylläpitäjä muokkaa raporttia tai piilottaa sen.
- Oman kadonneen kiekon ilmoitus: `/kadonnut löytyi`. Ilmoitus suljetaan, ja sen saa pyynnöstä poistettua kokonaan.
- Muut poistopyynnöt (esim. löytökiekkoilmoitus tai tulosarkisto): ota yhteyttä ylläpitäjään yllä mainituilla tavoilla.
