# Väyläisäntien logot (Google Sites -upotus)

Pelkät Ahonkylän radan väyläisäntien logot valkoisilla laatoilla vaakamuodossa, viisi rinnakkain kahdella rivillä. Ei kortteja, väylänumeroita eikä vapaita väyliä. Logot tulevat esiin siirtymällä, kun sivua vieritetään.

- `logot/vayla_N_Nimi.png`: alkuperäiset logot (PDF:t muunnettu PNG:ksi). Logoja ei muokata.
- `gen_logot.py`: tekee `upotuskoodi.html`:n. Logot upotetaan koodiin (base64 WebP).

## Päivitys

1. Lisää tai vaihda logo `logot/`-kansioon nimellä `vayla_N_Nimi.png`.
2. Aja `python googleSites/vaylaisannat_logot/gen_logot.py`.
3. Google Sitesissa: muokkaa upotusta → korvaa koodi → julkaise.

## Sitesiin lisääminen

Lisää → Upota → Upota koodi → liitä koodi. Kaikki mitat skaalautuvat laatikon leveyden mukaan, ja korkeus on noin 0,25 × leveys (esim. 1000 px leveä → noin 250 px). Säädä laatikon korkeutta, kunnes alempi logorivi näkyy kokonaan. Sites säilyttää kuvasuhteen mobiilissa.

## Banneri

Sama skripti tekee myös `banneri.html`:n: vain seuran ja radan logot (Lakeus Disc Golf ja Ahonkylä Disc Golf, negatiiviversiot LOGOMATERIAALIT-kansiosta) ja otsikko YHTEISTYÖKUMPPANIT metsätaustalla (`kuvat/tausta_metsa.jpg`, sama metsä kuin väyläisäntäkorteissa). Korkeus on noin 0,26 × leveys (esim. 1000 px leveä → noin 260 px).
