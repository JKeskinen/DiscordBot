# Uutiset nettisivulle

Komento `/uutinen` toimii puhelimella ja tietokoneella. Sitä voi käyttää vain ylläpitäjä (oikeus *Hallitse palvelinta*). Kirjoitustyyli: [UUTISTEN_TYYLI.md](UUTISTEN_TYYLI.md).

## Uusi uutinen

1. Kirjoita Discordissa `/uutinen`. Kuvan voi liittää kohtaan `kuva`.
2. Täytä lomake: otsikko, teksti ja päivä. Kohta *Etusivun teksti* voi jäädä tyhjäksi: silloin etusivulla näkyy ensimmäinen kappale. Oman somejulkaisun tekstin voi liittää sellaisenaan: botti poistaa emojit ja rivin lopussa olevat hashtagit.
3. Botti näyttää esikatselun vain sinulle. **Muokkaa** avaa lomakkeen uudelleen, **Julkaise** vie uutisen sivulle.

Esikatselu vanhenee 14 minuutissa, jos siinä ei paineta mitään. Tyhjä rivi aloittaa uuden kappaleen. Linkki kirjoitetaan muodossa `[teksti](https://osoite)`.

## Korjaus ja piilotus

Kirjoita `/uutinen muokkaa:` ja valitse uutinen ehdotuksista. Napeilla voi muokata tekstiä, poistaa kuvat, piilottaa uutisen ja palauttaa sen. Uusi kuva korvaa kaikki uutisen vanhat kuvat. Oma etusivun teksti ei muutu, kun muokkaat vain uutisen tekstiä.

Samalla tavalla voi muuttaa viikkariraportin tekstiä. Luokkien tulokset eivät muutu, ja jos raportti julkaistaan uudelleen, teksti korvautuu mutta piilotus ja kuvat säilyvät.

Vanhat uutiset vuosilta 2022–2026 ovat sivuston koodissa (`data/uutiset-arkisto.json`), joten komento ei muuta niitä.

## Kuvien käyttöönotto (kerran)

Kuvat menevät omaan julkiseen GitHub-repoon, jolloin botti ei tarvitse oikeutta sivuston koodiin. Ennen tätä uutiset julkaistaan ilman kuvia.

1. Luo GitHubissa julkinen repo, esim. `lakeusdiscgolf-kuvat`, ja valitse **Add a README file**.
2. Luo tunnus: **Settings → Developer settings → Fine-grained tokens → Generate new token**. Valitse **Only select repositories** ja kuvarepo. Anna oikeus **Contents: Read and write**.
3. Lisää tiedostoon `.secrets/salaisuudet.env` rivi `NEWS_IMAGE_TOKEN=<tunnus>` ja tiedostoon `asetukset.env` rivi `NEWS_IMAGE_REPO=JKeskinen/lakeusdiscgolf-kuvat`.
4. Käynnistä botti uudelleen.

Botti pienentää kuvan (pisin sivu enintään 1600 px) ja poistaa siitä kuvauspaikan, kommentit ja muut tiedot. Tunnus vanhenee GitHubissa valittuna päivänä: silloin botti kertoo sen esikatselussa, ja uutisen voi julkaista ilman kuvaa.

