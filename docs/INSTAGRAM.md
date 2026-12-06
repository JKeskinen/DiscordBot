# Instagram-tarinoiden ja Facebook-sivun julkaisut

Botti voi julkaista tarinat (kelitervehdys, tulevat kisat, tapahtumat) suoraan seuran
Instagramiin Metan virallisella rajapinnalla. **Instagramin salasanaa ei koskaan laiteta
botille.** Botti käyttää pääsytunnusta (access token), jonka voi milloin tahansa perua.

Kertaluontoinen käyttöönotto vie noin 20–30 minuuttia. Tarvitset:

- seuran Instagram-tilin, jonka voi muuttaa ammattilaistiliksi
- seuran Facebook-sivun, jonka ylläpitäjä olet
- Facebook-tunnuksen, jolla kirjaudut Metan kehittäjäsivuille

> Miksi Facebook-sivu? Rajapinnan Facebook-kirjautumisella toimiva versio on ainoa, joka
> sallii videon lähettämisen suoraan botin koneelta. Ilman sitä video pitäisi ensin laittaa
> julkiseen verkko-osoitteeseen.

## 1. Instagram ammattilaistiliksi

1. Avaa seuran tili Instagram-sovelluksessa.
2. **Asetukset → Tilin tyyppi ja työkalut → Vaihda ammattilaistiliin.**
3. Valitse **Yritys** (tai Sisällöntuottaja) ja sopiva luokka, esim. *Urheiluseura*.

Ammattilaistili on maksuton, ja sen voi palauttaa henkilökohtaiseksi.

## 2. Instagram seuran Facebook-sivuun

1. Avaa seuran Facebook-sivu ylläpitäjänä.
2. **Asetukset → Linkitetyt tilit → Instagram → Yhdistä tili** ja kirjaudu seuran Instagramiin.

## 3. Sovellus Metan kehittäjäsivuille

1. Mene osoitteeseen <https://developers.facebook.com/> ja kirjaudu. Jos olet uusi kehittäjä,
   rekisteröidy (ilmainen).
2. **Omat sovellukset → Luo sovellus.**
3. Käyttötapaukseksi valitse Instagramin sisällön hallinta (nimi on esim.
   *"Manage messaging & content on Instagram"*). Jos kysytään tyyppiä, valitse **Business**.
4. Anna nimeksi esim. *LakeusBotti* ja luo sovellus.
5. Lisää sovellukseen **Instagram** (Instagram Graph API) ja **Facebook Login for Business**,
   jos niitä ei lisätty automaattisesti.

Sovelluksen voi jättää kehitystilaan (Development). Kun sovellus julkaisee vain seuran omalle
tilille ja sinä olet sovelluksen ylläpitäjä, perustaso (Standard Access) riittää eikä Metan
tarkastusta tarvita.

## 4. Pääsytunnus

1. Avaa **Graph API Explorer**: <https://developers.facebook.com/tools/explorer/>
2. Valitse oikealta ylhäältä sovelluksesi.
3. Valitse **User Token** ja lisää oikeudet:
   - `instagram_basic`
   - `instagram_content_publish`
   - `pages_show_list`
   - `pages_read_engagement`
   - `business_management` (tarvitaan, jos sivu on Metan liiketoimintasalkussa)
4. Paina **Generate Access Token** ja hyväksy, että sovellus saa käyttää seuran sivua ja
   Instagram-tiliä.

Tämä tunnus vanhenee tunnissa, joten vaihdetaan se pysyväksi:

5. Avaa **Access Token Debugger**: <https://developers.facebook.com/tools/debug/accesstoken/>,
   liitä tunnus, paina **Debug** ja sitten **Extend Access Token**. Saat 60 päivää voimassa
   olevan käyttäjätunnuksen.
6. Palaa Graph API Exploreriin, liitä pitkäikäinen tunnus *Access Token* -kenttään ja hae:

   ```
   me/accounts
   ```

   Vastauksessa on seuran sivu. Kopioi sen `access_token` (sivun tunnus) ja `id` (sivun id).
   Pitkäikäisestä käyttäjätunnuksesta haettu sivun tunnus ei vanhene.
7. Hae Instagram-tilin id (vaihda `SIVUN_ID` ja käytä sivun tunnusta):

   ```
   SIVUN_ID?fields=instagram_business_account
   ```

   Kopioi `instagram_business_account` → `id`.

Voit tarkistaa sivun tunnuksen Access Token Debuggerilla: kohdassa *Expires* pitäisi lukea
**Never**.

## 5. Tunnukset botille

Lisää botin `.env`-tiedostoon:

```
INSTAGRAM_USER_ID=<Instagram-tilin id kohdasta 4.7>
INSTAGRAM_ACCESS_TOKEN=<sivun tunnus kohdasta 4.6>
INSTAGRAM_AUTO_PUBLISH=true
```

Tarinoihin ei merkitä muita tilejä: merkintä (user_tags) sai Metan rajapinnan palauttamaan virheen
"An unknown error has occurred" (koodi 1).

Käynnistä botti uudelleen.

**Pidä tunnus salassa.** Älä lähetä sitä chattiin tai Discordiin, äläkä commitoi sitä
(`.env` on jo `.gitignore`-tiedostossa). Jos tunnus vuotaa, peru se Facebookissa:
**Asetukset → Liiketoimintojen integraatiot** (tai poista sovellus) ja tee uusi.

## 6. Kokeilu

Tarkista ensin yhteys (ei julkaise mitään):

```
/julkaisu instagramtesti
```

Komento kertoo, vastaako tili ja onko tunnuksella julkaisuoikeus. Sen jälkeen ylläpitäjänä:

```
/julkaisu tarina formaatti:Kisat kohde:Instagram
```

Botti näyttää tarinan esikatselun vain sinulle ja julkaisee sen Instagramiin. Kuvatarinat
muutetaan lyhyeksi videoksi, koska rajapinta ottaa koneelta suoraan vain videoita.

Ilman `kohde`-valintaa komento tekee pelkän esikatselun. `kohde:Discordin tuloskanava` julkaisee vain Discordiin, `kohde:Discord ja Instagram` molempiin.

## 7. Facebook-sivu: tarinat ja viikkariraportti

Botti voi julkaista kaikki tarinat myös seuran Facebook-sivun tarinoiksi, ja kotiradan
viikkarin raportin sivun syötteeseen. Samaa sivun tunnusta voi käyttää, kunhan siinä on
lisäksi oikeus **`pages_manage_posts`**.

1. Tee tunnus uudelleen kohdan 4 mukaan, mutta lisää oikeuksiin myös:
   - `pages_manage_posts`
   - `pages_read_engagement` ja `pages_show_list` (ovat jo listassa)
2. Hyväksy, että sovellus saa julkaista seuran sivulle. Jatka kohdat 4.5–4.6 (pidennys ja
   `me/accounts`). Uusi sivun tunnus kelpaa sekä Instagramiin että Facebookiin.
3. Päivitä `.env`:

   ```
   INSTAGRAM_ACCESS_TOKEN=<uusi sivun tunnus>
   FACEBOOK_PAGE_ID=<sivun id me/accounts-hausta>
   FACEBOOK_AUTO_PUBLISH=true
   ```

   Jos haluat Facebookille oman tunnuksen, laita se kohtaan `FACEBOOK_ACCESS_TOKEN`. Tyhjänä
   käytetään `INSTAGRAM_ACCESS_TOKEN`ia.
4. Käynnistä botti uudelleen ja aja `/julkaisu instagramtesti`. Se näyttää nyt myös sivun nimen.

Sovellus voi pysyä kehitystilassa: kun julkaiset vain omalle sivullesi ja olet sovelluksen
ylläpitäjä, Metan tarkastusta ei tarvita.

### Facebook-ryhmä

Botti **ei voi julkaista ryhmään**. Meta poisti ryhmien rajapinnan (`publish_to_groups`) kaikista
versioista huhtikuussa 2024, myös sivuilta, jotka ovat ryhmän ylläpitäjiä. Siksi viikkariraportti
julkaistaan seuran sivulle, ja sieltä sen jakaa ryhmään käsin: avaa julkaisu sivulla →
**Jaa** → **Jaa ryhmään** → valitse ryhmä ja jaa sivuna.

## Miten botti julkaisee

- **Aamun kelitervehdys** (klo 8 hyvän kelin päivinä) julkaistaan automaattisesti, kun
  `INSTAGRAM_AUTO_PUBLISH=true`. Arvolla `false` tervehdys tehdään vain käsin:
  `/julkaisu tarina formaatti:Keli kohde:Instagram`.
- **Viikon tulokset seuran jäseniltä** (sunnuntaisin klo 20, `CLUB_WEEK_HOUR`) julkaistaan samoin
  automaattisesti, jos viikolla on tuloksia. Tiedot tulevat Metrixin seuran aktiivisuussyötteestä
  (`METRIX_CLUB_ID`, botin Metrix-tili). Käsin: `/julkaisu tarina formaatti:Viikko kohde:Instagram`.
- **Kotiradan viikkarin raportti** julkaistaan automaattisesti heti, kun tulokset löytyvät:
  Instagramiin tarinana ja tavallisena julkaisuna (lyhyt Reel-video, koska kuvan julkaisu syötteeseen
  vaatisi julkisen verkko-osoitteen), Facebook-sivulle tarinana ja kuvajulkaisuna, ja Discordiin.
  Kaikissa on sama teksti: luokittain top 3 (jaetut sijat T1, T2, T3), osallistujamäärät, sää
  kisan ajalta (Ilmatieteen laitoksen havainnot), tiukat kamppailut, kiitos väyläisännälle
  (kisan kuvauksen rivi `ISÄNTÄ: VÄYLÄ 3 - …`, ilman isäntää ei kiitosriviä) ja seuraava viikkari.
  Käsin: `/julkaisu tarina formaatti:Viikkari kohde:Instagram ja Facebook-sivu`.
  Tietyn viikkarin saa valinnalla `kisa:`: Metrixin kisan numero tai linkki (esim.
  `kisa:https://discgolfmetrix.com/3796390`) tai pelipäivä (esim. `kisa:20.9.2026`). `kohde:Vain Facebook-sivu` julkaisee vain sivulle (tarina ja julkaisu), ei Instagramiin. Ilman `kohde`-valintaa
  tulee esikatselu vain sinulle.
- **Kaikki tarinat** menevät Instagramin lisäksi Facebook-sivun tarinoiksi, kun `FACEBOOK_PAGE_ID`
  on asetettu ja `FACEBOOK_AUTO_PUBLISH=true` (käsin julkaistut aina, kun sivu on asetettu).
  Jos toinen palvelu ei vastaa, toiseen julkaistaan silti.
- **Muut tarinat** julkaistaan käsin `/julkaisu tarina` -komennolla.
- Jos Discordiin on asetettu kelikanava (`/asetukset kanava` → Keli ja rata), sinne lähetetään
  lisäksi kopio. Ilman kanavaa Discordiin ei lähetetä mitään.
- Instagram sallii 100 rajapinnalla julkaistua julkaisua vuorokaudessa. Botti tekee
  muutaman.

## Vianetsintä

| Ilmoitus | Syy ja korjaus |
|---|---|
| `Invalid OAuth access token` | Tunnus on väärä tai peruttu. Tee uusi kohdan 4 mukaan. |
| `(#10) Application does not have permission` | Oikeus puuttuu. Lisää kohdan 4.3 oikeudet ja tee tunnus uudelleen. |
| `Instagram ei hyväksynyt videota` | Video ei kelpaa tarinaksi (pituus 3–60 s, H.264, enintään 100 Mt). Botin videot täyttävät nämä; kerro virheestä. |
| `Requires pages_manage_posts` (Facebook) | Tunnuksesta puuttuu Facebook-oikeus. Tee tunnus uudelleen kohdan 7 mukaan. |
| `Instagram-tunnuksia ei ole asetettu` | `.env`-tiedostosta puuttuu `INSTAGRAM_USER_ID` tai `INSTAGRAM_ACCESS_TOKEN`. |

Metan ohjeet: <https://developers.facebook.com/docs/instagram-platform/content-publishing/> ja
<https://developers.facebook.com/docs/page-stories-api> (Facebook-sivun tarinat)
