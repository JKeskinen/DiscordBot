# Muokkausohje

Tämä ohje näyttää tavallisimmat muutokset esimerkein. Aja muutosten jälkeen aina
testit (`python -m pytest`) ja kokeile komentoa omalla palvelimella.

## Uusi komento

Komennot ovat `lakeusbot/cogs/`-kansion tiedostoissa. Lisää uusi komento siihen
tiedostoon, jonka aiheeseen se kuuluu. Esimerkki: `/huomenna` tiedostoon
`cogs/competitions.py`, `Competitions`-luokan sisään:

```python
    @app_commands.command(name="huomenna", description="Huomisen kisat")
    async def huomenna(self, interaction: discord.Interaction) -> None:
        start = day_start(self.bot.now()) + timedelta(days=1)
        rows = await self.db.upcoming(start, start + timedelta(days=1))
        await send_pages(interaction, fmt.comp_pages("Kisat huomenna", rows, show_kind=True))
```

- `name` saa sisältää vain pieniä kirjaimia ilman ääkkösiä (Discordin rajoitus).
- Parametrit ovat funktion argumentteja. Niiden selitykset annetaan `@app_commands.describe`-rivillä.
- Pitkät listat kannattaa lähettää `send_pages`-funktiolla, joka lisää selausnapit.
- Jos komento hakee jotain internetistä, kutsu ensin `await interaction.response.defer()`
  ja vastaa `interaction.followup.send(...)`-kutsulla. Discord odottaa vastausta vain 3 sekuntia.
- Ylläpitäjän komentoon lisätään `@app_commands.default_permissions(manage_guild=True)`.

Uusi komento näkyy Discordissa, kun botti käynnistetään uudelleen
(heti, jos `DISCORD_GUILD_ID` on asetettu).

## Uusi komentotiedosto (cog)

1. Kopioi pohjaksi esim. `cogs/discs.py` ja nimeä luokka uudelleen.
2. Tiedoston lopussa on `setup()`-funktio, joka lisää luokan bottiin. Pidä se mukana.
3. Lisää tiedoston nimi `bot.py`:n `EXTENSIONS`-listaan.
4. Lisää komento `/ohje`-listaan (`cogs/admin.py`, `HELP_SECTIONS`) ja README:hen.

## Uusi tietokantahaku

Kaikki SQL on `db.py`:ssä. Lisää `Database`-luokkaan metodi, esimerkiksi:

```python
    async def competitions_on_course(self, course: str, now: datetime) -> list[CompRow]:
        return await self._comps("course LIKE ? AND start_at >= ?", (f"%{course}%", _ts(now)))
```

`_comps` palauttaa `CompRow`-olioita, joita `formatting.py`:n funktiot osaavat näyttää.
Käytä aina `?`-paikkamerkkejä, älä liitä käyttäjän tekstiä suoraan SQL:ään.

Jos tarvitset uuden sarakkeen tai taulun, lisää se `SCHEMA`-tekstiin. Huom: `CREATE TABLE
IF NOT EXISTS` ei lisää saraketta jo olemassa olevaan tauluun. Silloin joko poista
tietokantatiedosto (tiedot haetaan uudelleen, mutta linkitykset ja seuran jäsenet häviävät)
tai lisää sarake käsin: `ALTER TABLE competitions ADD COLUMN uusi TEXT;`.

## Uusi asetus

1. Lisää kenttä `Config`-luokkaan (`config.py`).
2. Lue arvo `Config.load()`-metodissa, esim. `_int("UUSI_ASETUS", 10)`.
3. Lisää rivi ja selitys `.env.example`-tiedostoon.
4. Käytä koodissa: `self.bot.config.uusi_asetus`.

## Uusi ilmoituskanava

1. Lisää kanava `Channels`-luokkaan (`config.py`) ja lue se `Config.load()`-metodissa.
2. Lisää avain ja nimi `bot.py`:n `CHANNEL_KEYS`-sanakirjaan. Silloin se näkyy myös
   `/asetukset kanava` -valinnoissa ja `/tila`-komennossa.
3. Lähetä viesti: `await self.bot.send_to("avain", embeds=[...])`.

## Ilmoitusten muuttaminen

Automaattiset ilmoitukset ovat `jobs.py`:ssä. Esimerkkejä:

- Paikkahälytysten rajat: `SPOTS_LEVELS = (50, 25, 10, 5)`.
- Mistä maakunnista viikkarit ilmoitetaan: `announce_new_competitions`.
- Ilmoitusten ulkoasu: `formatting.py`, esim. `new_competitions_embeds` tai `results_embed`.
- Hakuvälit: `.env`-tiedoston `*_INTERVAL_MIN`-asetukset.

## Pistekisan sääntöjen muuttaminen

Säännöt ovat tiedoston `lakeusbot/scoring.py` alussa:

```python
PARTICIPATION_POINTS = 1                # osallistuminen
PODIUM_BONUS = {1: 5, 2: 3, 3: 2}       # lisäpisteet sijoista
KIND_MULTIPLIER = {Kind.PDGA: 2}        # PDGA-kisat tuplana
```

Esimerkiksi neljännen sijan lisäpiste: `PODIUM_BONUS = {1: 5, 2: 3, 3: 2, 4: 1}`.
Pisteet lasketaan aina tallennetuista tuloksista, joten muutos näkyy heti myös vanhoissa kisoissa.
Päivitä samalla `/seura pisteet` -komennon alateksti (`cogs/results.py`) ja testi `tests/test_social.py`.

## Instagram-tarinoiden ulkoasu

Ulkoasu on tiedostossa `lakeusbot/stories.py`: värit (`BACKGROUND_TOP`, `TEXT`, ...),
fonttikoot ja rivimäärät (`MAX_UPCOMING`). Seuran pääväri ja logo
tulevat `.env`-tiedostosta (`CLUB_COLOR`, `CLUB_LOGO`). Tervehdysvideon tekstit ovat
funktiossa `greeting_texts` ja animaatio funktiossa `greeting_frames`.

Kokeile muutosta ilman Discordia:

```bash
python -c "from lakeusbot import stories; from lakeusbot.services.weather import Forecast; g = stories.greeting_texts('Ahonkylä', True, Forecast('x', 8, 3, 0, 1), 5, []); open('keli.mp4', 'wb').write(stories.greeting_video(stories.Brand('Lakeus Disc Golf'), g).data)"
```

## Juhlapäivien tervehdykset ja kuvaajat

Juhlapäivän aamuna botti julkaisee kelitervehdyksen sijaan juhlatervehdyksen
(Instagram-tarina ja #keli-ja-rata). Tarkemmat tiedot:

- **Tekstit ja päivät:** `lakeusbot/holidays.py`, lista `HOLIDAYS`. Päivien laskenta on
  funktiossa `holiday_dates`.
- **Kuvat:** kansio `data/juhlat/` (asetus `HOLIDAY_PHOTOS`). Kuva nimetään juhlan avaimella,
  esimerkiksi `itsenaisyyspaiva.jpg`, `jouluaatto.jpg`, `uusivuosi.jpg`, `juhannus.jpg` tai `vappu.jpg`.
  Ilman omaa kuvaa käytetään seuran vuodenajan kuvaa.
- **Kuvaajat (oikeuksien omistajat):** `data/juhlat/kuvaajat.txt`. Tiedostossa on rivi jokaista kuvaa
  kohden, ja teksti näkyy tarinan alareunassa ja saatetekstissä. Mallitiedosto on
  `docs/juhlat-kuvaajat.txt`, ja sen voi kopioida sellaisenaan kansioon `data/juhlat/kuvaajat.txt`.
  Kun lisäät uuden kuvan netistä, lisää aina myös sen kuvaaja tähän tiedostoon.

Esikatselu: `/julkaisu tarina formaatti:juhla` näyttää tämän päivän tai seuraavan juhlan tervehdyksen.

## Kun Metrix muuttaa sivujaan

Jos kisoja tai tietoja ei enää löydy, sivun rakenne on todennäköisesti muuttunut.

1. Aja `python -m lakeusbot --scrape-only` ja katso, mikä vaihe ei löydä mitään.
2. Tallenna uusi esimerkkisivu `tests/samples/`-kansioon (poista muiden pelaajien nimet).
3. Korjaa jäsennys `services/`-kansion vastaavassa tiedostossa ja aja testit.

## Testit

```bash
python -m pytest            # kaikki testit
python -m pytest -k discs   # vain testit, joiden nimessä on "discs"
```

Testit eivät käytä verkkoa eivätkä Discordia. `tests/test_parsers.py` testaa sivujen
jäsennyksen, `tests/test_db.py` tietokantahaut ja `tests/test_formatting.py` muotoilun.
