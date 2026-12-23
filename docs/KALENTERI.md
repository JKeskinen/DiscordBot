# Kisakalenterit nettisivulle

Botti pitää ajan tasalla neljää julkista Google-kalenteria. Jokainen voi tilata vain ne, joita haluaa seurata:

| Kalenteri | Sisältö |
|---|---|
| **koti** | Kotiradan kisat (esim. Ahonkylän viikkarit). Kisa, jolla ei ole Metrixissä tyyppiä, jää pois, ellei nimessä ole viikkari, viikkokisa, parikisa, mestaruuskisa tai SM |
| **pdga** | Oman maakunnan PDGA-kisat |
| **viikkarit** | Oman maakunnan muiden ratojen viikko- ja parikisat |
| **isot** | Isot kisat koko Suomesta: PDGA A-, M-, XM-, ES- ja NT-kisat, SM-kisat ja `BIG_NAMES`-nimet (esim. European Open, Nokia Open) |

Kalenterit näytetään seuran nettisivulla yhdellä upotuksella, jossa katsoja voi valita näkyvät kalenterit. Botti päivittää kalenterit 6 tunnin välein botin omasta tietokannasta, eikä se tee Metrixiin ylimääräisiä hakuja. Käsin lisättyihin tapahtumiin botti ei koske.

## 1. Palvelutili Googleen (kerran)

Botti kirjautuu Googleen palvelutilillä. Salasanaa ei tarvita.

1. Avaa https://console.cloud.google.com ja luo uusi projekti, esim. **LakeusBotti**.
   - Jos seuran Google-tili (Google for Nonprofits) ei salli avaimen luontia ("Service account key creation is disabled"), tee projekti omalla Gmail-tililläsi. Se toimii yhtä hyvin.
2. Valitse **APIs & Services → Library**, hae **Google Calendar API** ja valitse **Enable**.
3. Valitse **IAM & Admin → Service accounts → Create service account**. Anna nimeksi esim. `lakeusbotti-kalenteri`. Rooleja ei tarvita. Valitse **Done**.
4. Avaa luotu tili ja valitse **Keys → Add key → Create new key → JSON**. Tiedosto latautuu koneellesi.
5. Siirrä tiedosto botin kansioon nimellä `data/google-palvelutili.json`. Älä koskaan lisää sitä GitHubiin, sillä `data/` on jo `.gitignore`-tiedostossa.
6. Avaa tiedosto ja kopioi rivin `client_email` osoite (…@….iam.gserviceaccount.com). Tarvitset sitä seuraavassa vaiheessa.

## 2. Kalenterit (kerran)

1. Valitse https://calendar.google.com-sivulla **Muut kalenterit → + → Luo uusi kalenteri**. Tee neljä kalenteria, esim.:
   - *Lakeus DG – Ahonkylän kisat*
   - *Lakeus DG – PDGA Etelä-Pohjanmaa*
   - *Lakeus DG – Isot kisat*
   - *Lakeus DG – Viikkarit Etelä-Pohjanmaa*
2. Tee kullekin kalenterille kalenterin asetuksissa nämä:
   - Valitse **Käyttöoikeudet → Aseta julkisesti saataville** (näytä kaikki tiedot).
   - Valitse **Jaa tiettyjen henkilöiden kanssa → Lisää henkilöitä**, liitä palvelutilin `client_email` ja anna oikeus **Tee muutoksia tapahtumiin**.
   - Kopioi kohdasta **Integroi kalenteri** **kalenterin tunnus** (…@group.calendar.google.com).
3. Lisää tunnukset botin `.env`-tiedostoon:

```
GOOGLE_CALENDARS=koti=<tunnus>,pdga=<tunnus>,isot=<tunnus>,viikkarit=<tunnus>
GOOGLE_SERVICE_ACCOUNT_FILE=data/google-palvelutili.json
```

4. Aja `pip install -r requirements.txt` ja käynnistä botti uudelleen. Sitten aja Discordissa komento `/paivita mita:Nettisivun kisakalenterit`. Vastaus kertoo, montako kisaa kuhunkin kalenteriin meni.

## 3. Nettisivulle: oma kalenterisivu hakutoiminnolla

`docs/kalenteri.html` on seuran tyylinen (tumma ja kulta) kalenterisivu GitHub Pagesissa: https://jkeskinen.github.io/DiscordBot/kalenteri.html. Sivulla on:
- hakukenttä, jolla kisan ajankohdan löytää nimellä tai paikalla (haku näyttää myös menneet kisat)
- kalenterien valinta (Ahonkylä, PDGA lähialue, Isot kisat)
- lista- ja kuukausinäkymä
- tilauslinkit omaan Google-kalenteriin

Sivu toimii myös puhelimessa. Ilman asetuksia sivu näyttää esimerkkikisoja.

1. Luo API-avain samassa Google Cloud -projektissa: **APIs & Services → Credentials → Create credentials → API key**.
2. Rajaa avain avaamalla se:
   - Valitse **API restrictions → Restrict key → Google Calendar API**.
   - Valitse **Application restrictions → Websites** ja lisää `https://jkeskinen.github.io/*`.

   Avain näkyy sivun koodissa, mikä on normaalia julkisille kalentereille: rajattuna sillä voi vain lukea julkisia kalentereita tältä sivulta.
3. Lisää tiedoston `docs/kalenteri.html` alussa olevaan ASETUKSET-kohtaan `API_AVAIN` sekä kalenterien `id`:t. Ne ovat samat tunnukset kuin `.env`-tiedoston `GOOGLE_CALENDARS`-asetuksessa.
4. Lisää sivu Sitesiin valitsemalla **Lisää → Upota → Upota koodi**. Sama iframe toimii myös Metrixin kisakuvauksessa:

```
<iframe src="https://jkeskinen.github.io/DiscordBot/kalenteri.html" width="100%" height="1400" frameborder="0"></iframe>
```

Jos haluat mieluummin Googlen oman upotuksen (ei hakua), valitse kalenterin asetuksista **Integroi kalenteri → Mukauta**. Valitse kaikki kalenterit, laita **Kalenteriluettelo** päälle ja kopioi HTML.

## Tilaaminen omaan kalenteriin

Discordin komento `/kalenteri` näyttää kalenterien osoitteet. Avaa osoite ja valitse oikeasta alakulmasta **+ Google-kalenteri**. Toinen tapa on kopioida kalenterin asetuksista **julkinen iCal-osoite** ja lisätä se puhelimen kalenteriin.

## Asetukset

| Asetus | Oletus | Selitys |
|---|---|---|
| `GOOGLE_CALENDARS` | tyhjä | `koti=…,pdga=…,isot=…`. Jonkin voi jättää pois. |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | `data/google-palvelutili.json` | Palvelutilin avain |
| `BIG_NAMES` | `European Open,Nokia Open,Finnish Open` | Isot kisat nimen perusteella (osa nimestä riittää) |
| `CALENDAR_DAYS` | `365` | Kuinka pitkälle eteenpäin kisat viedään |

Kalenteriin tulevat yksittäiset kisat: sarjan pääkisa (10 päivää tai pidempi, esim. Pro Tour 22.5.–11.9.) jää pois, ja sen osakisat näkyvät omina kisoinaan. Kierrokset ja lohkot jäävät pois, kun pääkisa on kalenterissa. Monipäiväinen kisa näkyy kaikkina päivinään.

Kotiradan kisa menee aina koti-kalenteriin, vaikka se olisi iso kisa. Iso kisa ei tule kahdesti, eli sitä ei viedä myös pdga-kalenteriin. Jos kisa perutaan tai poistuu Metrixistä, botti poistaa sen kalenterista, jos se ei ole vielä alkanut. Koodi on tiedostoissa `lakeusbot/calendar_sync.py`, `lakeusbot/services/gcal.py` ja `lakeusbot/cogs/calendar.py`.
