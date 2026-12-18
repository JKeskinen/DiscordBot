# Caddiebook-sivun upotuskoodi

Google Sites -sivun [Caddiebook](https://www.lakeusdiscgolf.com/caddiebook) väyläosio (väylät 1–18) yhtenä upotettavana HTML-koodina: opastaulu, esittelyvideo ja väyläisäntä jokaiselle väylälle.

- `vaylat.json`: väylänumero → par, pituus metreinä ja YouTube-videon tunnus.
- `opasteet/vayla_N.jpg`: väyläopasteet (lähde: Drive, RATAKARTTA_KORIT_YMS-MATERIAALIT/Väyläopasteet/Ahonkyla-NN.pdf). Opasteita ei muokata; "mainos tähän" -paikkaan liimataan tarra, kun väyläisäntä ostaa paikan.
- Väyläisännät luetaan tiedostosta `../ratakumppanit/vaylaisannat.json`. Väylä, jota ei ole listassa, näyttää "Väyläisäntä haussa" ja Ota yhteyttä -linkin.
- `gen_upotus.py`: tekee `upotuskoodi.html`:n. Kuvat upotetaan koodiin (base64 WebP), joten niille ei tarvita erillistä julkista osoitetta.
- `upotuskoodi.html`: valmis koodi Sitesiin.

## Päivitys

1. Uusi väyläisäntä: lisää rivi `../ratakumppanit/vaylaisannat.json`:iin (sama lista kuin ratakumppaneissa) ja aja molemmat skriptit.
2. Uusi opaste tai video: vaihda `opasteet/vayla_N.jpg` tai YouTube-tunnus `vaylat.json`:iin.
3. Aja `python googleSites/caddiebook/gen_upotus.py`.
4. Google Sitesissa: muokkaa upotusta → korvaa koodi `upotuskoodi.html`:n sisällöllä → julkaise.

## Sitesiin lisääminen ensimmäisellä kerralla

Lisää → Upota → Upota koodi → liitä koodi. Vanhat väylälohkot (kuvat, isäntätekstit ja YouTube-videot) poistetaan; otsikko, teksti ja ratakartta jäävät Sitesin omiin lohkoihin.

Jokainen väylä on omalla rivillään: vasemmalla otsikko ja opaste (suurenee napautuksesta), oikealla väyläisäntä ja video. Kaikki mitat skaalautuvat laatikon leveyden mukaan. Korkeus on aina noin 12,2 × leveys (esim. 600 px leveä → noin 7300 px korkea). Venytä laatikkoa alaspäin, kunnes väylän 18 isäntäteksti näkyy kokonaan. Google Sites säilyttää upotuksen kuvasuhteen mobiilissa, joten sama sopii puhelimelle.

Video latautuu vasta, kun sitä napautetaan, joten sivulle ei ladata 18 YouTube-soitinta kerralla.
