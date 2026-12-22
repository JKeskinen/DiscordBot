//! Syöte (ennuste.json) ja Etelä-Pohjanmaan kartta.
//!
//! Kartan koordinaatit muunnetaan "karttayksiköiksi": x = (lon - LON0) * cos(62,75°),
//! y = LAT0 - lat. Yksi yksikkö on siis yksi leveysaste kumpaankin suuntaan, eikä kartta
//! veny. Kamera skaalaa yksiköt pikseleiksi.
use serde::Deserialize;
use std::fmt::Write as _;

/// Pituusasteiden kerroin: cos(62,75°).
pub const COS_LAT: f64 = 0.457_853_5;
const LON0: f64 = 21.0;
const LAT0: f64 = 64.0;

pub fn project(lon: f64, lat: f64) -> (f32, f32) {
    (((lon - LON0) * COS_LAT) as f32, (LAT0 - lat) as f32)
}

// ---------------------------------------------------------------------------------------
// Syöte

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    /// 7 päivää, kortit 4 + 3.
    Viikko,
    /// pe–su, 3 isompaa korttia rivissä.
    Viikonloppu,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Symbol {
    Aurinko,
    Puolipilvi,
    Pilvi,
    Sade,
    Rantaa,
    Lumi,
    Ukkonen,
    Sumu,
}

impl Symbol {
    pub(crate) fn parse(s: &str) -> Symbol {
        match s.trim().to_lowercase().as_str() {
            "aurinko" => Symbol::Aurinko,
            "puolipilvi" => Symbol::Puolipilvi,
            "sade" => Symbol::Sade,
            "rantaa" | "räntä" | "rantä" => Symbol::Rantaa,
            "lumi" => Symbol::Lumi,
            "ukkonen" => Symbol::Ukkonen,
            "sumu" => Symbol::Sumu,
            _ => Symbol::Pilvi,
        }
    }
}

#[derive(Debug, Deserialize)]
struct RawForecast {
    #[serde(default)]
    kind: String,
    #[serde(default)]
    title: String,
    home: RawHome,
    #[serde(default)]
    days: Vec<RawDay>,
    #[serde(default)]
    best: Option<String>,
    #[serde(default)]
    saying: Option<String>,
    #[serde(default)]
    sources: Vec<String>,
}

#[derive(Debug, Deserialize)]
struct RawHome {
    #[serde(default)]
    name: String,
    lat: f64,
    lon: f64,
}

#[derive(Debug, Deserialize)]
struct RawDay {
    #[serde(default)]
    label: String,
    #[serde(default)]
    symbol: String,
    #[serde(default)]
    temp: String,
    #[serde(default)]
    wind: String,
    #[serde(default)]
    weather: String,
}

#[derive(Debug)]
pub struct Day {
    pub label: String,
    pub symbol: Symbol,
    pub temp: String,
    pub wind: String,
    pub weather: String,
}

#[derive(Debug)]
pub struct Forecast {
    pub kind: Kind,
    pub title: String,
    pub home_name: String,
    pub home: (f64, f64),
    pub days: Vec<Day>,
    pub best: String,
    pub saying: String,
    pub sources: String,
}

impl Forecast {
    pub fn parse(json: &str) -> Result<Forecast, String> {
        let raw: RawForecast =
            serde_json::from_str(json).map_err(|e| format!("ennuste.json ei kelpaa: {e}"))?;
        let max_days = |k: Kind| if k == Kind::Viikko { 7 } else { 3 };
        let kind = match raw.kind.trim().to_lowercase().as_str() {
            "viikonloppu" => Kind::Viikonloppu,
            "viikko" => Kind::Viikko,
            _ if raw.days.len() <= 3 => Kind::Viikonloppu,
            _ => Kind::Viikko,
        };
        if raw.days.is_empty() {
            return Err("ennuste.json: days on tyhjä".into());
        }
        let days = raw
            .days
            .into_iter()
            .take(max_days(kind))
            .map(|d| Day {
                label: d.label.trim().to_owned(),
                symbol: Symbol::parse(&d.symbol),
                temp: d.temp.trim().to_owned(),
                wind: d.wind.trim().to_owned(),
                weather: d.weather.trim().to_owned(),
            })
            .collect();
        Ok(Forecast {
            kind,
            title: raw.title.trim().to_owned(),
            home_name: raw.home.name,
            home: (raw.home.lon, raw.home.lat),
            days,
            best: raw.best.unwrap_or_default().trim().to_owned(),
            saying: raw.saying.unwrap_or_default().trim().to_owned(),
            sources: raw
                .sources
                .iter()
                .map(|s| s.trim())
                .filter(|s| !s.is_empty())
                .collect::<Vec<_>>()
                .join("  ·  "),
        })
    }
}

// ---------------------------------------------------------------------------------------
// Kartta

#[derive(Debug, Deserialize)]
struct RawMunicipality {
    name: String,
    rings: Vec<Vec<[f64; 2]>>,
}

#[derive(Debug, Deserialize)]
struct RawMap {
    municipalities: Vec<RawMunicipality>,
    neighbours: Vec<Vec<[f64; 2]>>,
    lakes: Vec<Vec<[f64; 2]>>,
    towns: std::collections::BTreeMap<String, [f64; 2]>,
}

#[derive(Debug)]
pub struct Municipality {
    pub name: String,
    /// SVG-polku karttayksiköissä.
    pub path: String,
    /// Painopiste karttayksiköissä (piirtymisen järjestys ja skaalauksen keskipiste).
    pub center: (f32, f32),
    /// Rajan pituus karttayksiköissä (keltaisen rajan piirtoanimaatio).
    pub length: f32,
}

#[derive(Debug)]
pub struct Place {
    pub name: String,
    pub pos: (f32, f32),
}

#[derive(Debug)]
pub struct MapData {
    pub municipalities: Vec<Municipality>,
    /// Kaikki maakunnan kunnat yhtenä polkuna (hehku).
    pub province: String,
    pub neighbours: String,
    pub lakes: String,
    pub towns: Vec<Place>,
    /// Maakunnan rajat karttayksiköissä: min x, min y, max x, max y.
    pub bounds: (f32, f32, f32, f32),
}

fn ring_path(out: &mut String, ring: &[[f64; 2]]) {
    for (i, p) in ring.iter().enumerate() {
        let (x, y) = project(p[0], p[1]);
        let _ = write!(out, "{}{:.4},{:.4}", if i == 0 { "M" } else { "L" }, x, y);
    }
    out.push('Z');
}

impl MapData {
    pub fn parse(json: &str) -> MapData {
        let raw: RawMap = serde_json::from_str(json).expect("kartta/etela-pohjanmaa.json");
        let mut bounds = (f32::MAX, f32::MAX, f32::MIN, f32::MIN);
        let mut province = String::new();
        let municipalities = raw
            .municipalities
            .iter()
            .map(|m| {
                let mut path = String::new();
                let (mut sx, mut sy, mut n, mut length) = (0.0, 0.0, 0.0, 0.0f32);
                for ring in &m.rings {
                    ring_path(&mut path, ring);
                    for (i, p) in ring.iter().enumerate() {
                        let (x, y) = project(p[0], p[1]);
                        sx += x;
                        sy += y;
                        n += 1.0;
                        bounds = (bounds.0.min(x), bounds.1.min(y), bounds.2.max(x), bounds.3.max(y));
                        let q = ring[(i + 1) % ring.len()];
                        let (x2, y2) = project(q[0], q[1]);
                        length += ((x2 - x).powi(2) + (y2 - y).powi(2)).sqrt();
                    }
                }
                province.push_str(&path);
                Municipality {
                    name: m.name.clone(),
                    path,
                    center: (sx / n, sy / n),
                    length,
                }
            })
            .collect();
        let mut neighbours = String::new();
        for ring in &raw.neighbours {
            ring_path(&mut neighbours, ring);
        }
        let mut lakes = String::new();
        for ring in &raw.lakes {
            ring_path(&mut lakes, ring);
        }
        let towns = raw
            .towns
            .iter()
            .map(|(name, p)| Place { name: name.clone(), pos: project(p[0], p[1]) })
            .collect();
        MapData { municipalities, province, neighbours, lakes, towns, bounds }
    }
}

/// Ilmajoen kylät (lon, lat). Tarkistettu OpenStreetMapin paikannimistä (Nominatim,
/// joulukuu 2026), joiden suomalaiset kylänimet perustuvat Maanmittauslaitoksen
/// nimistöön. Kuhnala (keskustan kupeessa) jätettiin pois, koska sen nimi osuisi
/// Ilmajoen keskustan päälle; Huhtimäkeä ja Niemenkylää ei löytynyt Ilmajoelta.
/// Rengonkylä lisättiin (OSM: village, Ilmajoki).
pub const VILLAGES: &[(&str, f64, f64)] = &[
    ("Ahonkylä", 22.6848, 62.7694),
    ("Huissinkylä", 22.3843, 62.7533),
    ("Ilmajoki", 22.5798, 62.7313),
    ("Koskenkorva", 22.4549, 62.6924),
    ("Nopankylä", 22.2816, 62.7159),
    ("Pojanluoma", 22.7372, 62.6913),
    ("Mantilanmäki", 22.7397, 62.6758),
    ("Tuomikylä", 22.7140, 62.7305),
    ("Rengonkylä", 22.8411, 62.7015),
];
