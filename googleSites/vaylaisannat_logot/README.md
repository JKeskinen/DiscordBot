# Väyläisäntien logot (Google Sites -upotus)

Pelkät Ahonkylän radan väyläisäntien logot valkoisilla laatoilla, kaksi rinnakkain. Ei kortteja, väylänumeroita eikä vapaita väyliä. Logot tulevat esiin siirtymällä, kun sivua vieritetään.

- `logot/vayla_N_Nimi.png`: alkuperäiset logot (PDF:t muunnettu PNG:ksi). Logoja ei muokata.
- `gen_logot.py`: tekee `upotuskoodi.html`:n. Logot upotetaan koodiin (base64 WebP).

## Päivitys

1. Lisää tai vaihda logo `logot/`-kansioon nimellä `vayla_N_Nimi.png`.
2. Aja `python googleSites/vaylaisannat_logot/gen_logot.py`.
3. Google Sitesissa: muokkaa upotusta → korvaa koodi → julkaise.

## Sitesiin lisääminen

Lisää → Upota → Upota koodi → liitä koodi. Kaikki mitat skaalautuvat laatikon leveyden mukaan, ja korkeus on noin 1,35 × leveys (esim. 800 px leveä → noin 1080 px). Venytä laatikkoa alaspäin, kunnes alimmat logot näkyvät kokonaan. Sites säilyttää kuvasuhteen mobiilissa.
