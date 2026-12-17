# Ratakumppanit-sivun upotuskoodi

Google Sites -sivun [Ratakumppanit](https://www.lakeusdiscgolf.com/valikko/ratakumppanit) väyläisäntäosio (väylät 1–18) yhtenä upotettavana HTML-koodina.

- `vaylaisannat.json`: väylänumero → väyläisännän nimi. Väylä, jota ei ole listassa, näkyy vapaana ("Yrityksesi logo ja mainos tähän?" + sähköpostinappi).
- `kortit/vayla_N.jpg`: väyläisäntäkortti 1080×1350 (sama pohja kuin IG-postaukset). Logoja ei muokata.
- `gen_upotus.py`: tekee `upotuskoodi.html`:n. Kuvat upotetaan koodiin (base64 WebP), joten niille ei tarvita erillistä julkista osoitetta.
- `upotuskoodi.html`: valmis koodi Sitesiin.

## Päivitys

1. Lisää tai muuta rivi `vaylaisannat.json`:iin ja lisää kortti `kortit/`-kansioon.
2. Aja `python googleSites/ratakumppanit/gen_upotus.py`.
3. Google Sitesissa: muokkaa upotusta → korvaa koodi `upotuskoodi.html`:n sisällöllä → julkaise.

## Sitesiin lisääminen ensimmäisellä kerralla

Lisää → Upota → Upota koodi → liitä koodi. Kaksi väylää on vierekkäin, ja kaikki mitat skaalautuvat laatikon leveyden mukaan. Korkeus on aina noin 7,4 × leveys (esim. 600 px leveä → noin 4450 px korkea). Venytä laatikkoa alaspäin, kunnes alin "Kiinnostuitko paikasta?" -laatikko näkyy kokonaan. Google Sites säilyttää upotuksen kuvasuhteen mobiilissa, joten sama sopii puhelimelle. Johdantoteksti on Sitesin omassa tekstilohkossa.
