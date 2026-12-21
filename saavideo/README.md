# saavideo: Lakeus Disc Golfin sääennustevideo

Tämä on erillinen komentoriviohjelma. Se tekee viikko- ja viikonloppuennusteesta 15 sekunnin pystyvideon
(1080 × 1920, 30 fps, H.264, ei ääntä) ja tallentaa viimeisen ruudun PNG-kuvana. Botti kirjoittaa
`ennuste.json`-tiedoston ja kutsuu ohjelmaa:

```sh
saavideo --data ennuste.json --out viikon-keli.mp4 --still viikon-keli.png
```

Ohjelma palauttaa koodin 0, kun video ja kuva ovat valmiit. Virheissä paluukoodi on 1, ja syy
tulostuu stderr-virtaan riville `error: ...`. Edistyminen tulostuu myös stderr-virtaan.

Video on tehty [fframes](https://github.com/dmtrKovalenko/fframes)-kirjastolla (Rust). Fontit, logo
ja kartta käännetään ohjelman sisään, joten ohjelma ei tarvitse ajon aikana muita tiedostoja kuin syötteen.

## Syötteen muoto

```json
{
  "kind": "viikko",
  "title": "Viikon keli Ahonkylässä",
  "home": {"name": "Ahonkylä", "lat": 62.7568, "lon": 22.7086},
  "days": [
    {"label": "Ma 21.12.", "symbol": "rantaa", "temp": "0…+2 °C", "wind": "tuulta 3 m/s", "weather": "räntää 11 mm"}
  ],
  "best": "Paras heittopäivä: sunnuntai.",
  "saying": "Perinteinen hattuvakio pätee: joko sataa tai ei sada.",
  "sources": ["Sää: Ilmatieteen laitos", "Kartta: EuroGeographics, MML"]
}
```

| kenttä | merkitys |
| --- | --- |
| `kind` | `"viikko"`: enintään 7 korttia, 4 + 3 ruudukossa. `"viikonloppu"`: enintään 3 isompaa korttia rivissä. Jos kenttä puuttuu, 1–3 päivää tarkoittaa viikonloppua. |
| `title` | Otsikko logon alla. Fonttia pienennetään, jos otsikko ei muuten mahdu. |
| `home` | Kotiradan nastan paikka (`lat`, `lon`). |
| `days` | Päivät järjestyksessä. Päiviä voi olla vähemmän kuin 7 tai 3. Vajaa viimeinen rivi keskitetään. |
| `days[].symbol` | `aurinko`, `puolipilvi`, `pilvi`, `sade`, `rantaa`, `lumi`, `ukkonen` tai `sumu`. Tuntematon arvo näytetään pilvenä. |
| `days[].temp`, `wind`, `weather` | Näytetään sellaisenaan. Ohjelma ei muotoile lukuja. Liian pitkä teksti pienennetään mahtumaan korttiin. |
| `best`, `saying` | Näytetään vain, jos niissä on tekstiä. Sanonta rivitetään ja tarvittaessa pienennetään (testattu 160 merkillä). |
| `sources` | Lähderivi alareunassa, osat erotetaan merkillä ` · `. |

Esimerkit ovat kansiossa `esimerkit/`: `viikko.json`, `viikonloppu.json` ja `pahin.json`. Pahin
tapaus sisältää 5 päivää, lämpötilan −25…−12 °C, tekstin "ukkosta 25 mm" ja 160 merkin sanonnan.

## Aikajana

| aika | mitä tapahtuu |
| --- | --- |
| 0–1,5 s | Logo ja otsikko näkyvät heti. Etelä-Pohjanmaan kunnat piirtyvät Ilmajoelta ulospäin, ja kuntakeskusten nimet tulevat näkyviin. |
| 1,5–3,0 s | Kamera zoomaa Ilmajoelle (ease-in-out). Muut kunnat himmenevät, ja Ilmajoen raja piirtyy keltaisena. Kuntakeskusten nimet häipyvät kokonaan ennen kuin kylien nimet tulevat. |
| 3,0–4,0 s | Ilmajoen kylät tulevat näkyviin yksi kerrallaan, kaukaisin ensin ja Ahonkylä viimeisenä. |
| 4,0–4,8 s | Nasta putoaa, pomppaa ja jää sykkimään. |
| 4,8 s → | Kartta nousee ylös. Päiväkortit ponnahtavat nastasta 0,2 s välein ja asettuvat ruudukkoon. Sen jälkeen tulevat paras heittopäivä ja sanonta. |
| loppu | Kaikki pysyy paikallaan. Painekäyrät kiertyvät hitaasti taustalla, ja sääkuvakkeet liikkuvat. |

Ylhäällä 230 px ja alhaalla 260 px jäävät tyhjiksi Instagramin käyttöliittymää varten.

## Kääntäminen

### Windows (botin nykyinen kone)

1. Asenna Rust osoitteesta <https://rustup.rs> sekä Visual Studio Build Tools, jossa on C++ ja Windows SDK.
2. Hae FFmpeg 9:n jaettu koontiversio `ffmpeg-n9.0.2-…-win64-gpl-shared-9.0` palvelusta BtbN/FFmpeg-Builds ja pura se. Aseta
   `FFMPEG_DIR` puretun kansion juureen ja lisää sen `bin` PATH-muuttujaan.
3. Asenna LLVM komennolla `winget install LLVM.LLVM` ja aseta `LIBCLANG_PATH=C:\Program Files\LLVM\bin`.
4. Käännä ohjelma:

```powershell
cd saavideo
cargo build --release
# ohjelma: target\release\saavideo.exe (tarvitsee FFmpegin DLL:t PATH:ssa tai samassa kansiossa)
```

**Tämän koneen erikoisuus:** Windows SDK 10.0.26100 on asentunut vajaana, eikä siitä löydy
tiedostoa `shell32.lib`. Linkitys onnistuu, kun käännöksen ajaksi käytetään vanhemman SDK:n kirjastoja:

```powershell
$env:LIB = "C:\Program Files (x86)\Windows Kits\10\Lib\10.0.19041.0\um\x64;C:\Program Files (x86)\Windows Kits\10\Lib\10.0.19041.0\ucrt\x64"
cargo build --release
```

Pysyvä korjaus on SDK 26100:n korjausasennus Visual Studio Installerissa.

### Debian

```sh
sudo apt-get install -y yasm nasm ffmpeg libx264-dev libx265-dev libopus-dev libclang-dev clang \
    ninja-build libvpx-dev libasound2-dev libvulkan1 mesa-vulkan-drivers
cd saavideo
cargo build --release --no-default-features   # yksi itsenäinen ohjelma, jonka voi siirtää
```

Jos koneessa ei ole Vulkan-näytönohjainta, ohjelma käyttää automaattisesti CPU-renderöintiä.
Tulos on sama, mutta renderöinti on hitaampaa.

## Renderöintiaika

Mitattu Windowsilla (RTX 4060 Laptop, Vulkan). Ajat koskevat valmista ohjelmaa ja sisältävät
käynnistyksen, MP4:n ja PNG:n:

| syöte | aika | MP4:n koko |
| --- | --- | --- |
| viikko (7 päivää) | 5,3 s | 3,5 Mt |
| viikonloppu (3 päivää) | 4,6 s | 3,3 Mt |
| pahin tapaus (5 päivää) | 4,9 s | 3,6 Mt |
| viikko CPU:lla (`--renderer cpu`) | 12,7 s | 3,6 Mt |

## Kehitys ja tarkistus

Kaikki fframesin työkalut toimivat `--data`-valinnan kanssa:

```sh
saavideo --data esimerkit/viikonloppu.json strip 1s,2s,3s,4s,5s,8s,14s --columns 7   # strip.png
saavideo --data esimerkit/pahin.json frame 14s                                        # frames/14s.png
saavideo --data esimerkit/viikko.json inspect --pops                                  # tarkistukset
saavideo --data esimerkit/viikko.json preview 4.5s                                    # GPU-esikatselu
```

| tiedosto | sisältö |
| --- | --- |
| `src/lib.rs` | video: kamera, kartta, nasta, kortit ja aikajana |
| `src/icons.rs` | animoidut sääkuvakkeet |
| `src/data.rs` | syötteen ja kartan luku sekä Ilmajoen kylien koordinaatit |
| `src/main.rs` | komentorivi (`--data`, `--out`, `--still`) |
| `kartta/etela-pohjanmaa.json` | kuntarajat, kuntakeskukset, naapurimaakunnat ja järvet (repon `lakeusbot/assets/`, haara `saaennuste-tilastot`) |
| `media/` | Josefin Sans Bold, Lexend Regular ja SemiBold sekä Ahonkylä Disc Golfin logo (`data/logot/ahonkyla-logo.png`, muuttamaton) |
| `lisenssit/` | fonttien OFL-lisenssit |

Kartta piirretään oikeista rajoista. Pituusasteet kerrotaan luvulla cos(62,75°), jotta kartta ei
veny. Logotiedostossa on leveä läpinäkyvä reunus. Kuva piirretään kokonaisena ja vain skaalattuna
niin, että logon näkyvä osa on 178 px korkea.
