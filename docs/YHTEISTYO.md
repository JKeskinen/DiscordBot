# Yhteistyökumppanit eli väyläisännät

Botti tekee väyläisännistä mainostarinoita (1080×1920, 15 s video) seuran omien
väyläisäntäkuvien tyyliin: mustavalkoinen, tummennettu kuva radalta, otsikko **VÄYLÄ**ISÄNTÄ, isännän logo,
**#6** VÄYLÄ ja alareunassa seuran ja radan logot.

| Komento | Mitä tekee | Milloin |
|---|---|---|
| `/julkaisu formaatti:Yhteistyö` | Yhden isännän esittely. `isanta:` = väylän numero tai nimi; ilman sitä esittelyvuorossa seuraava (väylä kerrallaan, kiertäen) | Viikkarikaudella, esim. kerran viikossa |
| `/julkaisu formaatti:Yhteistyö vuosikooste` | Kaikki isännät yhdessä tarinassa: KIITOS VÄYLÄISÄNNÄT ja isännät väylän mukaisessa järjestyksessä ilman väylänumeroita: `SPONSOR_ANNUAL=nimet` (tiiviisti • välissä), `lista` (allekkain), `paneeli` (lista tummalla paneelilla), `logot` (logot vaalealla paneelilla) tai vaaleana somekuvana 1080×1350, logot omissa väreissään: `vaalea` (koko kuva vaalennettu), `gradientti` (vaalenee alaspäin) tai `laatikko` (sumennettu kuva ja vaalea laatikko) | Offseason, esim. joulun alla tai ennen kauden alkua |
| `/julkaisu formaatti:Yhteistyö video` | Reels-videot (värikuva, VÄYLÄ 3 / VÄYLÄISÄNTÄNÄ, logo lautapinnalla, lopuksi radan ja seuran logot mustalla), ilman ääntä. Tallennetaan kansioon `data/vaylaisanta-videot` käsin ladattaviksi omalla musiikilla; `isanta:` = yksi, oletus kaikki | Instagram-julkaisut, ajastus Instagramissa |
| `/julkaisu formaatti:Yhteistyö nettisivu` | Kortit (1080×1350 PNG) nettisivun Ratakumppanit-sivulle; `isanta:` = yksi isäntä, oletus kaikki | Kun sivua päivitetään (sivu on Google Sites, joten kortit ladataan käsin) |
| `/julkaisu formaatti:Yhteistyö viikkari` | "TÄMÄN VIIKKOKISAN ISÄNTÄNÄ", logo ja väylä. `kisa:` kuten viikkarissa (oletus viimeisin) | Tekee saman, minkä botti tekee automaattisesti viikkariraportin perään |
| `/julkaisu formaatti:Yhteistyö haku` | Yleinen huomiomainos uusille kumppaneille: TUO BRÄNDISI RADALLE, OTA YHTEYTTÄ!, yhteystieto (`SPONSOR_CONTACT`) ja lisätietosivu (`SPONSOR_INFO`). Video osissa: osa 1 info radan logon alla, osa 2 samalla kuvalla vain teksti vaihtuu (VÄYLÄISÄNNYYS, Brändisi esillä jokaisella kierroksella!), osa 3-1 musta + Lakeuden logo + aallot, osa 3-2 Ahonkylän logo + aallot. Edellinen häipyy aina ennen seuraavaa | Kun väyliä on vapaana, esim. ennen kautta |
| `/julkaisu formaatti:Viikkarin ennakko` | Tuleva viikkari: nimi ja aika, ilmoittautuneet / maksimi (esim. 41 / 72), vapaat paikat, ISÄNTÄNÄ + logo + väylä, TERVETULOA. Ilmoittautumislinkki on saatetekstissä (Instagramin rajapinta ei lisää linkkitarraa, sen voi lisätä tarinaan käsin). `kisa:` = kisan numero, linkki tai päivä; oletus seuraava kotiradan viikkari 14 päivän sisällä | Kisapäivän aamuna tai edellisenä iltana |

Kohde valitaan kuten muissakin julkaisuissa (oletus esikatselu vain sinulle). Esittelyvuoro
etenee vain, kun esittely oikeasti julkaistaan (ei esikatselusta, eikä kun isäntä valitaan itse).

Viikkarin tulostarinassa (`formaatti:Viikkari` ja automaattinen raportti) on lopussa "Kiitos väyläisännälle!", isännän logo kansiosta ja väylä, sekä "Menossa mukana:" ja kauden muut isännät. Kaikissa videoissa otsikko (esim. VÄYLÄISÄNTÄ) näkyy heti alusta, joten tarinan voi ohittaa heti.

## Tyylit

- **tumma** (oletus): mustavalkoinen, tummennettu kuva radalta. Nettisivun kortit ovat aina tummia.
- **eloisa**: värikuva radalta (kesäkuva), kevyempi tummennus ja nopeampi zoomaus.
- Valitaan asetuksella `SPONSOR_STYLE=tumma` tai `SPONSOR_STYLE=eloisa` (esittely, vuosikooste, viikkarin isäntä).
- Kaikkien videoiden lopussa radan logo ja seuran logo mustalla taustalla.

## Automaattiset julkaisut

- **Uusi isäntä → muistutus nettisivusta**: kun kansioon tulee uusi logo, botti lähettää ylläpidon
  kanavalle (`/asetukset` → Ylläpidon ilmoitukset) muistutuksen ladata isännän kortti
  Ratakumppanit-sivulle, kortti liitteenä. Tarkistus kuuden tunnin välein. Ensimmäisellä kerralla
  nykyiset isännät vain kirjataan; niiden kortit saa komennolla `/julkaisu formaatti:Yhteistyö nettisivu`.

- **Viikkariraportin yhteydessä**: kun kotiradan viikkarin tulokset löytyvät, botti julkaisee
  raportin ja heti perään "Tämän viikkokisan isäntänä: …" -tarinan logon kanssa (Discordin
  tuloskanava ja tarinana Instagramiin/Facebook-sivulle). Isäntä luetaan Metrixin kisasta
  kuten ennenkin (`ISÄNTÄ: VÄYLÄ 3 - POP PANKKI LAKEUS` tai kisan nimestä `… ISÄNTÄNÄ: …`), ja logo
  haetaan kansiosta nimen (osa nimestä riittää) tai väylän numeron perusteella. Jos logoa ei
  ole, tarina jätetään tekemättä eikä raportti kärsi.
- **Esittely viikkarikaudella** (valinnainen): `SPONSOR_HOUR=12` ja `SPONSOR_DAYS=ke` julkaisevat
  joka keskiviikko klo 12 jälkeen seuraavan isännän esittelyn, mutta vain viikkoina, joina
  kotiradalla on viikkari seuraavan 7 päivän aikana. Talvella esittelyjä ei siis tule.
  Oletus `SPONSOR_HOUR=-1` = pois päältä.

## Logokansio

Samalla väylällä voi olla useampi isäntä (esim. `vayla_12_PalonKatsastus.png` ja `vayla_12_LannenAutokatsastus.png`): molemmat ovat mukana koosteissa ja esittelyvuorossa.


Botti lukee logot paikallisesta kansiosta **`data/vaylaisannat/`** (asetus `SPONSOR_LOGOS`).
Kansio on botin `data/`-kansiossa, joten se toimii samoin Windowsilla ja Linux-palvelimella.
Jos kansiota ei ole, mikään ei kaadu: `/julkaisu` kertoo, että kansio puuttuu.

Tiedostot nimetään:

```
vayla_<väylän numero>_<isännän nimi>.png     (tai .jpg / .jpeg / .webp)
```

Esimerkit:

```
vayla_1_Ilmajoki.png
vayla_3_POP Pankki Lakeus.png
vayla_6_STARK.jpg
vayla_8_Palon_Katsastus_Oy.png      -> "Palon Katsastus Oy" (alaviiva = välilyönti)
vayla_10_grillisepät.png            -> "Grillisepät" (pelkät pienet kirjaimet -> isot alkukirjaimet)
vayla_3_PopPankkiLakeus.png         -> "Pop Pankki Lakeus" (iso kirjain aloittaa uuden sanan)
vayla_10_JuhaYlinen_pysty.png       -> saman logon pystyversio (_pysty / _vaaka)
```

- Kirjoita nimi niin kuin se halutaan näkyvän saatetekstissä ("STARK" pysyy STARKina).
- Saman logon versioista käytetään tiedostoa ilman versiota, sitten `_vaaka`, sitten `_pysty`.
- Logot näytetään ilman taustaa: valkoinen tausta poistetaan, musta/tummanharmaa teksti muuttuu
  valkoiseksi ja kokonaan tumma logo (esim. tumma violetti) näytetään valkoisena. Värit säilyvät.
  Paras logo: PNG läpinäkyvällä taustalla, vähintään 800 px leveä.
- SVG, PDF ja AI eivät käy botille, mutta ne saavat olla kansiossa, kun samalla väylällä on myös
  PNG tai JPG. Jos väylällä on vain PDF, `/julkaisu` kertoo siitä.

## Logot Google Drivesta (suositus)

Botti voi kopioida logot seuran Drive-kansiosta `data/vaylaisannat/`-kansioon. Silloin logoja
ylläpidetään vain Drivessa.

1. Kirjautuminen tehdään samalla palvelutilillä kuin kisakalenteri (`data/google-palvelutili.json`,
   ohje [KALENTERI.md](KALENTERI.md)). Ota Google Cloud -projektissa lisäksi käyttöön
   **Google Drive API** (APIs & Services → Library → Google Drive API → Enable).
2. Luo Driveen kansio, esim. *LAKEUS DiscGolf / Väyläisännät / Logot botille*, ja lisää logot
   yllä olevalla nimeämisellä.
3. Jaa kansio palvelutilin osoitteelle (`client_email` avaintiedostosta) oikeudella **Katsoja**.
4. Kopioi kansion tunnus osoitteesta `https://drive.google.com/drive/folders/<tunnus>` ja aseta
   `asetukset.env`:
   ```
   SPONSOR_DRIVE_FOLDER=<tunnus>
   ```
5. Käynnistä botti uudelleen (`/botti`). Kansio kopioidaan aina ennen yhteistyötarinaa
   (enintään 10 minuutin välein): uudet ja muuttuneet tiedostot ladataan, Drivesta poistetut
   poistetaan. Käsin `data/vaylaisannat/`-kansioon lisättyihin tiedostoihin ei kosketa.
   Jos Drive ei vastaa, käytetään edellistä kopiota. Botti käy läpi myös alikansiot ja kopioi
   vain `vayla_N_nimi`-alkuiset tiedostot, joten tunnukseksi käy myös yläkansio, jossa on
   esim. sopimuksia.

Ilman Drivea kansion voi täyttää käsin.

## Asetukset

| Asetus | Oletus | Selitys |
|---|---|---|
| `SPONSOR_LOGOS` | `data/vaylaisannat` | Logokansio |
| `SPONSOR_DRIVE_FOLDER` | tyhjä | Drive-kansion tunnus, josta logot kopioidaan |
| `SPONSOR_STYLE` | `tumma` | Tarinoiden tyyli: tumma tai eloisa |
| `SPONSOR_ANNUAL` | `nimet` | Vuosikooste: `nimet`, `lista`, `paneeli`, `logot`, `vaalea`, `gradientti` tai `laatikko` |
| `SPONSOR_CONTACT` | tyhjä | Kumppanihaun yhteystieto tarinaan, esim. `info@lakeusdiscgolf.com` |
| `SPONSOR_FONT` | `data/fontit/JosefinSans-Bold.ttf` | Kumppanihakuvideon osan 2 fontti (LOGOMATERIAALIT/Ahonkyla DG/fontit) |
| `SPONSOR_WAVES` | `data/logot/ahonkyla-DG-elementti-02.png` | Kultaiset aallot kumppanihaun mustiin logo-osiin (LOGOMATERIAALIT/Ahonkyla DG) |
| `SPONSOR_INFO` | tyhjä | Kumppanihaun lisätietosivu, esim. `www.lakeusdiscgolf.com` |
| `SPONSOR_VIDEOS` | `data/vaylaisanta-videot` | Reels-videoiden kansio |
| `SPONSOR_PERIOD` | tyhjä | Sopimuskausi tarinaan, esim. `2025-2027` |
| `SPONSOR_HOUR` | `-1` | Esittelyn kellonaika viikkarikaudella, -1 = ei automaattista |
| `SPONSOR_DAYS` | `ke` | Esittelyn viikonpäivät |

## Videoanimaation prompt (ulkoinen työkalu)

Botin oma video riittää someen. Jos halutaan näyttävämpi mainosvideo (esim. vuosikoosteeseen tai
kauden avaukseen), alla on prompt tekoälyvideotyökaluille (Runway, Kling, Google Veo, Sora,
Pika). Tekoäly sotkee usein logot ja tekstit, joten paras tapa on tehdä tekoälyllä vain
**tausta ja liike** ja lisätä logot ja tekstit päälle Canvassa tai CapCutissa (tai käyttää
työkalun "image reference" / "first frame" -toimintoa logokuvan kanssa).

**Prompt (englanniksi, työkalut ymmärtävät sen parhaiten):**

```
Vertical 9:16 cinematic promo video, 15 seconds, for a Finnish disc golf club's fairway sponsors.
Setting: a Nordic pine forest disc golf course at dusk, tall dark pine silhouettes, soft fog
between the trees, a metal disc golf basket on the fairway. Moody desaturated dark grey and deep
blue color grade with warm golden (#FFCD00) accent light.

Shot 1 (0-3 s): slow dolly forward along the fairway towards the basket, light fog drifting,
a golden flying disc glides through the frame from left to right and lands in the basket chains.
Shot 2 (3-11 s): the camera rises slowly above the tree line; the background darkens slightly
and stays calm and steady, leaving clean empty space in the center of the frame for sponsor
logos (no text, no logos, no people in this area).
Shot 3 (11-15 s): golden light rays break through the trees behind the center area, gentle
lens flare, slow push-in, calm ending suitable for a logo end card.

Style: premium sports sponsor reveal, smooth stabilized camera, shallow depth of field, subtle
film grain, no on-screen text, no watermarks, no brand names, no human faces.
```

**Logot ja tekstit päälle (Canva/CapCut), suunnilleen sama ajoitus kuin botin videossa:**

| Aika | Mitä ruudulle |
|---|---|
| 0–2 s | Pelkkä video kirkkaana |
| 2–3 s | Tausta tummuu ~60 %. **VÄYLÄ** (valkoinen) **ISÄNTÄ** (kulta #FFCD00) liukuu ylhäältä, fontti lihava groteski (esim. Montserrat ExtraBold) |
| 3–3,5 s | Sopimuskausi 20**25**–20**27** (vuosien loput kullalla) |
| 3,5–4,5 s | Isännän logo ponnahtaa esiin (82 % → 100 %, pieni yli-ponnahdus), valkoinen kortti jos logo on tumma |
| 4,5–5,5 s | Valon välähdys kulkee logon yli vasemmalta oikealle |
| 5,5–6 s | **#6** (kulta) **VÄYLÄ** (valkoinen) logon alle |
| 6–15 s | Lakeus Disc Golfin ja Ahonkylä Disc Golfin logot alareunaan, sitten paikallaan |

**Vuosikoosteen versio** ("KIITOS VÄYLÄISÄNNÄT"): sama tausta, otsikko 2–3 s, sitten logot
korteissa ruudukkona väylän mukaan, yksi logo 0,2 s välein, lopuksi seuran ja radan logot.
Lisää promptin loppuun: `leave a large calm dark area in the middle two thirds of the frame for a
grid of sponsor logo cards`.
