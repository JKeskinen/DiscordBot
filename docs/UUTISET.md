# Uutiset nettisivulle

Komento `/uutinen` toimii puhelimella ja tietokoneella. Sitä voi käyttää vain ylläpitäjä (oikeus *Hallitse palvelinta*). Kirjoitustyyli: [UUTISTEN_TYYLI.md](UUTISTEN_TYYLI.md).

## Uusi uutinen

1. Kirjoita Discordissa `/uutinen`. Kuvan voi liittää kohtaan `kuva`.
2. Täytä lomake: otsikko, teksti ja päivä. Kohta *Etusivun teksti* voi jäädä tyhjäksi: silloin etusivulla näkyy ensimmäinen kappale. Oman somejulkaisun tekstin voi liittää sellaisenaan: botti poistaa emojit ja rivin lopussa olevat hashtagit.
3. Botti näyttää esikatselun vain sinulle. **Muokkaa** avaa lomakkeen uudelleen, **Julkaise** vie uutisen sivulle.

Kohta *Väyläisäntä* on viikkokisoja varten: nimi näkyy sivulla uutisen yläreunassa (*Isäntä: Grillisepät*). Kisasta kirjoitettuun luonnokseen botti täyttää sen Metrixistä.

Esikatselu vanhenee 14 minuutissa, jos siinä ei paineta mitään. Tyhjä rivi aloittaa uuden kappaleen. Linkki kirjoitetaan muodossa `[teksti](https://osoite)`.

## Korjaus, piilotus ja poisto

Kirjoita `/uutinen muokkaa:` ja valitse uutinen ehdotuksista. Napeilla voi muokata tekstiä, poistaa kuvat, piilottaa uutisen, palauttaa sen ja poistaa sen. Uusi kuva korvaa kaikki uutisen vanhat kuvat. Oma etusivun teksti ei muutu, kun muokkaat vain uutisen tekstiä.

**Poista uutinen** poistaa uutisen rivin taulukosta. Botti kysyy vahvistuksen, eikä poistettua uutista voi palauttaa botilla (vain taulukon versiohistoriasta). Jos haluat uutisen ehkä takaisin, käytä nappia **Piilota sivulta**. Uutisen kuva jää kuvarepoon.

Muutos näkyy sivulla noin 10 minuutin sisällä: taulukon tiedot päivittyvät sivulle viiveellä, ja selain muistaa ne vielä 3 minuuttia.

Jos kahdella uutisella on sama päivä ja otsikko, ehdotuksissa lukee myös, mistä uutinen on peräisin, esimerkiksi *kisasta 3777017* tai *kirjoitettu 23.12. klo 15.43*. Kun kirjoitat uutisen, joka on jo sivulla, esikatselu huomauttaa siitä.

Samalla tavalla voi muuttaa viikkariraportin tekstiä. Luokkien tulokset eivät muutu, ja jos raportti julkaistaan uudelleen, teksti korvautuu mutta piilotus ja kuvat säilyvät. Poistettu raportti tulee takaisin, jos se julkaistaan uudelleen.

Vanhat uutiset vuosilta 2022–2026 ovat sivuston koodissa (`data/uutiset-arkisto.json`), joten komento ei muuta niitä.

## Missä uutinen näkyy

Uutinen näkyy sivun suodattimessa *Uutiset*. Viikkareista tai parikisoista kirjoitettu uutinen näkyy myös suodattimessa *Viikkokisat*, kun otsikossa tai ensimmäisessä kappaleessa mainitaan viikkarit, viikkokisat tai parikisa ja tekstissä on linkki kisaan Metrixissä. Seuranmestaruus näkyy vain uutisissa.

## Uutinen kisasta automaattisesti

Kun kisan tulokset ovat valmiit (tuloshaku klo 21.30), Claude kirjoittaa niistä luonnoksen ylläpidon kanavalle. **Julkaise** vie sen sivulle, **Muokkaa** avaa lomakkeen ja **Hylkää** poistaa luonnoksen. Mitään ei julkaista ilman painallusta. Kuvan voi lisätä julkaisun jälkeen: `/uutinen muokkaa: kuva:`.

Luonnos tulee vain näistä Ahonkylässä pelatuista kisoista:

- seuran viikkarit ja parikisat: Metrixin tyyppi on Weekly tai Double, ja nimessä on Ahonkylä sekä viikkari, viikkokisa tai parikisa
- PDGA-kisat: Metrixin tyyppi on PDGA
- seuranmestaruus: nimessä on Lakeus ja seuranmestaruus

Harjoituskierroksista ja muiden omista kisoista luonnosta ei tule. Muusta kisasta luonnoksen saa komennolla `/uutinen kisa:<Metrix-linkki>`.

Väyläisäntä luetaan kisan nimestä tai kuvauksesta Metrixissä, esimerkiksi *ISÄNTÄNÄ: Grillisepät* tai *Tämän viikon isäntänä: Grillisepät*. Se mainitaan aina jutun ensimmäisessä tai toisessa kappaleessa. Jos isäntää ei ole Metrixissä, siitä ei kirjoiteta mitään.

Luvut tarkistetaan näin:

1. Botti laskee sijat, erot, birdiet ja holarit Metrixistä. Kirjoittaja saa vain ne.
2. Toinen Claude-kutsu lukee valmiin tekstin näkemättä tuloksia ja kirjaa jokaisen väitteen: kuka, mikä kierros ja mikä luku.
3. Botti vertaa väitteet juuri sen pelaajan, luokan ja kierroksen tuloksiin. Jos jokin luku, sija tai pelaaja jäi lukematta, teksti luetaan toisen kerran. Yhä lukematta jäänyt kohta on virhe.
4. Virheet korjataan automaattisesti enintään kahdesti, ja korjattu teksti tarkistetaan uudelleen.

Kun kaikki täsmää, luonnoksen alareunassa lukee esimerkiksi *24 tietoa tarkistettu Metrixistä*. Jos jokin jäi korjaamatta, se ja oikea tieto näkyvät kohdassa *Huomaa*. Tarkistamatonta luonnosta ei lähetetä. Käsin muokattua tekstiä botti ei tarkista uudelleen.

### Hinta

Käytössä on Claude Opus 5.6: 4 $ miljoonalta luetulta ja 20 $ miljoonalta kirjoitetulta tokenilta (23.12.2026). Luonnoksen alareunassa on sen toteutunut hinta ja vuoden summa ilman veroa. Kun vuosikatto `NEWS_BUDGET_USD` (oletus 5 $) täyttyy, uusia luonnoksia ei kirjoiteta. Jos yhteys katkeaa kesken, botti kirjaa varmuuden vuoksi kutsun enimmäishinnan 0,21 $. Ehdoton raja syntyy Anthropicin puolella: pidä saldo pienenä ja automaattinen lataus (auto-reload) pois päältä.

### Käyttöönotto (kerran)

1. Kirjaudu osoitteessa [platform.claude.com](https://platform.claude.com) ja lisää käyttösaldoa kohdassa **Billing**.
2. Luo avain kohdassa **API keys**.
3. Lisää tiedostoon `.secrets/salaisuudet.env` rivi `ANTHROPIC_API_KEY=<avain>`.
4. Tarkista komennolla `/tila`, että ylläpidon kanava on asetettu. Jos se puuttuu, aseta se: `/asetukset tyyppi: kanava:`. Ilman kohtaa `kanava` komento poistaa asetuksen. Käynnistä botti uudelleen.

Claudelle lähetetään kisan tulokset nimineen, jotka ovat julkisia Metrixissä, sekä sivun kolmen viimeisimmän uutisen alut. Anthropic säilyttää pyyntöjä 30 päivää.

## Kuvien käyttöönotto (kerran)

Kuvat menevät omaan julkiseen GitHub-repoon, jolloin botti ei tarvitse oikeutta sivuston koodiin. Ennen tätä uutiset julkaistaan ilman kuvia.

1. Luo GitHubissa julkinen repo, esim. `lakeusdiscgolf-kuvat`, ja valitse **Add a README file**.
2. Luo tunnus: **Settings → Developer settings → Fine-grained tokens → Generate new token**. Valitse **Only select repositories** ja kuvarepo. Anna oikeus **Contents: Read and write**.
3. Lisää tiedostoon `.secrets/salaisuudet.env` rivi `NEWS_IMAGE_TOKEN=<tunnus>` ja tiedostoon `asetukset.env` rivi `NEWS_IMAGE_REPO=JKeskinen/lakeusdiscgolf-kuvat`.
4. Käynnistä botti uudelleen.

Botti pienentää kuvan (pisin sivu enintään 1600 px) ja poistaa siitä kuvauspaikan, kommentit ja muut tiedot. Tunnus vanhenee GitHubissa valittuna päivänä: silloin botti kertoo sen esikatselussa, ja uutisen voi julkaista ilman kuvaa.

