# LakeusBotti – tietosuojaseloste

Päivitetty 4.12.2026

Tässä kerrotaan, mitä tietoja LakeusBotti tallentaa, miksi ja miten ne saa poistettua.

## Rekisterinpitäjä

LakeusBotin ylläpitäjä (GitHub: [JKeskinen](https://github.com/JKeskinen)).
Yhteydenotot: [GitHub-issue](https://github.com/JKeskinen/DiscordBot/issues) tai Discord-palvelimen ylläpitäjä.

## Mitä tietoja tallennetaan

| Tieto | Mistä | Miksi |
|---|---|---|
| Discord-käyttäjätunnus (ID) ja siihen linkitetty PDGA- ja/tai Metrix-numero | Käyttäjä itse komennoilla `/pdga linkita` ja `/metrix linkita` | Jotta `/pdga` ja `/metrix` toimivat ilman numeroa |
| Seuran pelaajan nimi ja Metrix-numero | Palvelimen ylläpitäjä (`/seura lisaa`) tai julkinen Metrix-profiili | Seuran pelaajien palkintosijatilasto (`/seura`) |
| Seuran pelaajien palkintosijat (nimi, kisa, luokka, sija) | Julkiset Metrix-tulokset | Seuran pelaajien palkintosijatilasto |
| Seuran jäsenten kisatulokset (nimi, kisa, luokka, sija, tulos) | Julkiset Metrix-tulokset | Seuran sisäinen pistekisa (`/seura pisteet`) ja onnittelut |
| Jäsenen Instagram-tunnus | Käyttäjä itse (`/seura instagram`) | Tunnus mainitaan seuran somejulkaisujen saatetekstissä |
| Lupa nimen näyttämiseen somejulkaisuissa (oletus: sallittu) | Käyttäjä itse (`/seura julkisuus`) | Kiellon antaneen nimeä ei näytetä Instagram-tarinoissa |
| Kisojen tulokset (pelaajien nimet, luokat, tulokset) | Julkiset Metrix-tulokset | `/tulokset`-komento ja tulosilmoitukset |
| Kisojen ja kiekkojen tiedot | Metrix ja PDGA | Kisa- ja kiekkokomennot |
| Lokitiedot (virheet, ajastettujen hakujen tila) | Botti itse | Vianetsintä |

Botti **ei lue** Discordin viestejä, eikä se tallenna viestien sisältöä, sähköpostiosoitteita
tai muita Discord-profiilin tietoja. Pelaajaprofiilien tiedot (rating, kierrokset) haetaan
Metrixistä ja PDGA:sta komennon yhteydessä, eikä niitä tallenneta.

## Somejulkaisut

Botti tekee seuran Instagram-tiliä varten kuvia ja videoita (`/tarina`). Ne lähetetään
ensin Discordiin, ja seuran ylläpitäjä päättää, julkaistaanko ne. Kuvissa voi näkyä
seuran jäsenten nimiä, palkintosijoja ja pistekisan pisteitä. Jäsen voi kieltää nimensä
näyttämisen komennolla `/seura julkisuus sallittu:False`. Kielto koskee kuvia ja
saatetekstejä; Discordin onnittelut ja pistetaulukko näkyvät edelleen palvelimella.

## Säilytys ja luovutus

Tiedot säilytetään botin palvelimella olevassa tietokannassa. Niitä ei myydä eikä
luovuteta kolmansille osapuolille. Lokit kierrätetään automaattisesti (enintään noin 8 Mt).

## Tietojen poistaminen

- Oman linkityksen voi poistaa itse komennoilla `/pdga poista` ja `/metrix poista`.
- Instagram-tunnuksen voi poistaa komennolla `/seura instagram` ilman tunnusta.
- Seuran pelaajalistasta poistaminen: palvelimen ylläpitäjä (`/seura poista`).
- Muut poistopyynnöt: ota yhteyttä ylläpitäjään yllä mainituilla tavoilla.
