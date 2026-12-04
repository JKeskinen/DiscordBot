# LakeusBotti – Tietosuojaseloste / Privacy Policy

Päivitetty: 4.12.2026

LakeusBotti on Lakeus Disc Golfin Discord-palvelimen harrastusbotti, joka kertoo frisbeegolfkisoista, tuloksista ja kiekoista. Botti kerää mahdollisimman vähän tietoa.

## Mitä tietoja botti tallentaa

| Tieto | Milloin | Miksi |
|---|---|---|
| Discord-käyttäjätunnisteesi (numero) sekä PDGA- ja/tai Metrix-numerosi | Vain jos linkität ne itse komennolla `/pdga linkita` tai `/metrix linkita` | Jotta profiilikomennot löytävät tietosi ilman, että kirjoitat numeron joka kerta |
| Seuran jäsenten nimi ja Metrix-tunniste | Kun ylläpitäjä lisää jäsenen komennolla `/seura jasenet lisaa` | Seuran tilastoja ja palkintopallisijoja varten |
| Julkiset kisa-, tulos- ja kiekkotiedot | Haetaan automaattisesti Disc Golf Metrixistä ja PDGA:sta | Kisalistoja, tuloksia ja kiekkohakua varten |
| Palvelinasetukset (esim. ilmoituskanavat) | Kun ylläpitäjä muuttaa asetuksia | Botin toimintaa varten |

Botti ei tallenna viestiesi sisältöä, sähköpostiosoitteita, IP-osoitteita eikä muita henkilötietoja. Lokitiedostoihin voi jäädä tekninen merkintä komennon käytöstä, ja ne poistetaan säännöllisesti.

## Missä tiedot ovat

Tiedot ovat SQLite-tietokannassa botin ylläpitäjän omalla palvelimella Suomessa. Tietoja ei myydä eikä luovuteta kolmansille osapuolille. Ainoat ulkoiset palvelut ovat Discord, josta komennot tulevat, sekä julkiset lähteet Disc Golf Metrix ja PDGA, joista tietoja luetaan.

## Tietojen poistaminen

- Voit poistaa linkityksesi itse komennoilla `/pdga poista` ja `/metrix poista`.
- Seuran jäsenlistalta voit pyytää poistoa palvelimen ylläpitäjältä. Ylläpitäjä poistaa sinut komennolla `/seura jasenet poista`.
- Voit myös pyytää kaikkien tietojesi poistamista avaamalla issuen osoitteessa https://github.com/JKeskinen/DiscordBot/issues tai lähettämällä yksityisviestin palvelimen ylläpitäjälle.

## Yhteystiedot

Botin ylläpitäjä: Lakeus Disc Golfin Discord-palvelimen ylläpito. Ota yhteyttä Discordissa tai GitHubissa: https://github.com/JKeskinen/DiscordBot/issues

---

**English summary:** LakeusBotti stores your Discord user ID together with your PDGA/Metrix number only if you link them yourself. It also stores the names and Metrix IDs of club members that an admin adds, plus public competition, result and disc data from Disc Golf Metrix and PDGA. It does not store message content. Data is not sold or shared with anyone. You can remove your links with `/pdga poista` and `/metrix poista`, or request deletion via GitHub issues or the server admins.
