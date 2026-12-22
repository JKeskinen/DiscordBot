//! Kelitervehdys (`"kind": "keli"`): seuran kuva taustalla, päivän sää ja radan tilanne.
//! 1080 × 1920, 15 s. Botti valmistelee kuvat kansioon (`media`, oletus `kuvat`) JSONin viereen.
//!
//! Aikajana (s), sama kuin botin aiemmassa Python-versiossa:
//! - 0–1,6    kuva kirkkaana, hidas zoomaus kohti kuvan aurinkoa
//! - 1,6–3,0  kuva tummuu tekstien alle
//! - 2,2      seuran logo ja lähteet; 5,6 logo vaihtuu radan logoon (vanha pois ennen uutta)
//! - 2,7      iso sääkuvake ja lämpötila (luku laskee paikalleen)
//! - 3,1      tuuli ja päivän kulku
//! - 4,0      tuntiennuste isona, sarakkeet 0,16 s välein; 7,2 se pienenee ylös
//! - 4,6–8,2  tausta sumenee, sääefekti (valo, pilvet, sade, lumi) tulee esiin
//! - 7,8      kelin otsikko sana kerrallaan, 8,1 vinkki, 8,4 aurinko, 8,9 tilastorivi
//! - 11,4     otsikko ja vinkki pois, 11,9 lähiradat tai seuraava kisa
use crate::data::Symbol;
use crate::{HEIGHT, WIDTH, icons, text_width};
use fframes::{
    FFramesContext, FontQuery, Frame, Svgr, TextOverflow,
    animation::{AnimationRuntime, Easing},
};
use serde::Deserialize;
use std::f32::consts::{PI, TAU};
use std::sync::OnceLock;

// ---------------------------------------------------------------------------------------
// Syöte

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Greeting {
    /// Kuvakansio JSONin vieressä (oletus "kuvat"). JSON ei saa olla tässä kansiossa.
    pub media: String,
    /// Seuran kuva rajattuna 1080 × 1920, sääsävytetty versio ja taivaan maski (valkoinen = taivas).
    pub photo: String,
    pub graded: String,
    pub sky_mask: String,
    /// Kuvan aurinko kuvapisteinä (rajatussa kuvassa), valonsäteille ja zoomaukselle.
    pub sun: Option<[f32; 2]>,
    /// Taustan sääefekti: aurinko, puolipilvi, pilvi, sade, lumi, sumu.
    pub sky: String,
    /// Ison sääkuvakkeen tyyppi (kuten sääennusteen symbolit). Tyhjä = ei kuvaketta.
    pub icon: String,
    pub accent: String,
    pub temperature: String,
    pub weather: String,
    pub day: String,
    pub hours: Vec<Hour>,
    pub title: String,
    pub sub: String,
    pub list_title: String,
    /// Lähiradat tai seuraava kisa. "(SULJETTU)"-loppuinen nimi saa oman rivinsä.
    pub items: Vec<String>,
    /// [nousu, lasku, aloita viimeistään], "HH.MM".
    pub sun_times: Vec<String>,
    pub daylight: String,
    pub note: String,
    pub logo: Option<LogoFile>,
    pub course_logo: Option<LogoFile>,
    pub club_name: String,
    pub sources: Vec<Source>,
    pub footer: String,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Hour {
    pub label: String,
    pub symbol: String,
    pub temp: String,
    pub extra: String,
}

/// Logo kuvakansiossa. `bbox` = näkyvä alue [x0, y0, x1, y1] kuvan pikseleinä; kuva piirretään
/// silti kokonaisena, vain skaalattuna.
#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct LogoFile {
    pub file: String,
    pub bbox: Option<[f32; 4]>,
}

#[derive(Debug, Default, Deserialize)]
#[serde(default)]
pub struct Source {
    pub text: String,
    pub logo: Option<LogoFile>,
}

const CLOSED_MARK: &str = "(SULJETTU)";

impl Greeting {
    /// Kuvat pois (kuvakansio puuttuu): tumma tausta ja seuran nimi tekstinä.
    pub fn without_images(&mut self) {
        for f in [&mut self.photo, &mut self.graded, &mut self.sky_mask] {
            f.clear();
        }
        self.logo = None;
        self.course_logo = None;
        for s in &mut self.sources {
            s.logo = None;
        }
    }

    pub fn parse(json: &str) -> Result<Greeting, String> {
        let mut g: Greeting = serde_json::from_str(json).map_err(|e| format!("keli.json ei kelpaa: {e}"))?;
        if g.title.trim().is_empty() {
            return Err("keli.json: title puuttuu".into());
        }
        g.hours.truncate(6);
        g.items.truncate(8);
        let ok = g.accent.len() == 7 && g.accent.starts_with('#') && g.accent[1..].chars().all(|c| c.is_ascii_hexdigit());
        if !ok {
            g.accent = "#FFCD00".into();
        }
        if g.media.trim().is_empty() {
            g.media = "kuvat".into();
        }
        Ok(g)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Sky {
    Aurinko,
    Puolipilvi,
    Pilvi,
    Sade,
    Lumi,
    Sumu,
}

impl Sky {
    fn parse(s: &str) -> Sky {
        match s.trim().to_lowercase().as_str() {
            "aurinko" => Sky::Aurinko,
            "pilvi" => Sky::Pilvi,
            "sade" | "rantaa" | "räntä" | "ukkonen" => Sky::Sade,
            "lumi" => Sky::Lumi,
            "sumu" => Sky::Sumu,
            _ => Sky::Puolipilvi,
        }
    }
}

// ---------------------------------------------------------------------------------------
// Ulkoasu

const JOSEFIN: &str = "Josefin Sans";
const LEXEND: &str = "Lexend";
const CARD: &str = "#0C1A32";
const TEXT_SOFT: &str = "#D5DFEE";

const SAFE_TOP: f32 = 230.0;
const SAFE_BOTTOM: f32 = HEIGHT as f32 - 260.0;
const TEXT_W: f32 = WIDTH as f32 - 180.0;
const CX: f32 = WIDTH as f32 / 2.0;
const LOGO_TOP: f32 = SAFE_TOP + 4.0;
const LOGO_MAX_H: f32 = 146.0;
const LOGO_MAX_W: f32 = 500.0;
const BIG_ICON: f32 = 190.0;
const SOURCE_H: f32 = 38.0;
const SOURCE_Y: f32 = SAFE_BOTTOM - 46.0; // lähderivin yläreuna
const CONTENT_BOTTOM: f32 = SOURCE_Y - 28.0;
const SUN_ROW_H: f32 = 252.0;

// Aikajana (s)
const DARK_AT: (f32, f32) = (1.6, 1.4);
const LOGO_AT: f32 = 2.2;
const ICON_AT: f32 = 2.7;
const WEATHER_AT: f32 = 3.1;
const DAY_AT: f32 = 3.4;
const PANEL_AT: f32 = 4.0;
const CELL_AT: f32 = 4.3;
const CELL_GAP: f32 = 0.16;
const FX_AT: (f32, f32) = (4.6, 1.4);
const BLUR_AT: (f32, f32) = (4.6, 3.6);
const BLUR_MAX: f32 = 16.0;
const LOGO_SWAP_AT: f32 = 5.6;
const LOGO_OUT_FOR: f32 = 0.5;
const LOGO_IN_FOR: f32 = 0.8;
const SHRINK_AT: (f32, f32) = (7.2, 0.9);
const TITLE_AT: f32 = 7.8;
const SUB_AT: f32 = 8.1;
const SUN_AT: f32 = 8.4;
const NOTE_AT: f32 = 8.9;
const SWAP_AT: f32 = 11.4;
const SWAP_OUT: f32 = 0.5;
const LIST_AT: f32 = SWAP_AT + SWAP_OUT;
const ZOOM: f32 = 0.07;
const SECONDS: f32 = crate::SECONDS;

/// Tuntiennusteen kaksi kokoa: iso (q = 1) ja pieni (q = 0). Pystypaikat ovat keskikohtia.
#[derive(Clone, Copy)]
struct PanelGeom {
    w: f32,
    h: f32,
    title: (f32, f32),
    label: (f32, f32),
    icon: (f32, f32), // yläreuna, koko
    temp: (f32, f32),
    extra: (f32, f32),
}

const PANEL_SMALL: PanelGeom = PanelGeom {
    w: WIDTH as f32 - 180.0,
    h: 250.0,
    title: (33.0, 26.0),
    label: (73.0, 26.0),
    icon: (86.0, 80.0),
    temp: (186.0, 40.0),
    extra: (226.0, 22.0),
};

const PANEL_BIG: PanelGeom = PanelGeom {
    w: WIDTH as f32 - 60.0,
    h: 440.0,
    title: (44.0, 34.0),
    label: (102.0, 38.0),
    icon: (130.0, 156.0),
    temp: (332.0, 66.0),
    extra: (396.0, 32.0),
};

fn lerp(a: f32, b: f32, k: f32) -> f32 {
    a + (b - a) * k
}

impl PanelGeom {
    fn at(q: f32) -> PanelGeom {
        let (s, b) = (PANEL_SMALL, PANEL_BIG);
        let p = |x: (f32, f32), y: (f32, f32)| (lerp(x.0, y.0, q), lerp(x.1, y.1, q));
        PanelGeom {
            w: lerp(s.w, b.w, q),
            h: lerp(s.h, b.h, q),
            title: p(s.title, b.title),
            label: p(s.label, b.label),
            icon: p(s.icon, b.icon),
            temp: p(s.temp, b.temp),
            extra: p(s.extra, b.extra),
        }
    }
}

/// Teksti keskikohdan y:n mukaan: perusviiva on noin 0,36 × koko keskikohdan alapuolella.
fn mid(y: f32, size: f32) -> f32 {
    y + size * 0.36
}

// ---------------------------------------------------------------------------------------
// Sääefektit (SVG: toimii myös CPU-taustajärjestelmällä)

/// Toistettava satunnaisluku (xorshift).
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> f32 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 >> 40) as f32 / (1u64 << 24) as f32
    }
    fn range(&mut self, a: f32, b: f32) -> f32 {
        a + (b - a) * self.next()
    }
}

struct Cloud {
    /// Ellipsit pilven omassa koordinaatistossa: cx, cy, rx, ry.
    blobs: Vec<(f32, f32, f32, f32)>,
    w: f32,
    h: f32,
    x0: f32,
    y: f32,
    v: f32,
}

fn clouds(sky: Sky) -> Vec<Cloud> {
    let n = match sky {
        Sky::Puolipilvi => 4,
        Sky::Pilvi | Sky::Lumi => 7,
        Sky::Sade => 8,
        Sky::Sumu => 6,
        Sky::Aurinko => 0,
    };
    let mut rnd = Rng(0x9E37_79B9_7F4A_7C15);
    (0..n)
        .map(|_| {
            let w = rnd.range(600.0, 1000.0);
            let h = w * 0.45;
            let blobs = (0..9)
                .map(|_| {
                    let (cw, ch) = (rnd.range(0.3, 0.55) * w, rnd.range(0.45, 0.9) * h);
                    let cx = rnd.range(cw / 2.0, w - cw / 2.0);
                    let cy = rnd.range(h * 0.35, (h - ch / 2.0).max(h * 0.36));
                    (cx, cy, cw / 2.0, ch / 2.0)
                })
                .collect();
            Cloud { blobs, w, h, x0: rnd.range(-w, WIDTH as f32), y: rnd.range(-80.0, 1250.0), v: rnd.range(14.0, 30.0) }
        })
        .collect()
}

struct Particle {
    x0: f32,
    y0: f32,
    size: usize,
    v: f32,
    amp: f32,
    sway: f32,
    phase: f32,
    drift: f32,
}

const RAIN_SIZES: [f32; 3] = [1.0, 1.4, 1.8];
const SNOW_SIZES: [f32; 6] = [1.6, 2.2, 3.0, 3.8, 4.8, 6.0];

fn particles(sky: Sky) -> Vec<Particle> {
    let rain = sky == Sky::Sade;
    let (n, sizes) = match sky {
        Sky::Sade => (260, RAIN_SIZES.len()),
        Sky::Lumi => (220, SNOW_SIZES.len()),
        _ => (0, 1),
    };
    let mut rnd = Rng(0xD1B5_4A32_D192_ED03);
    (0..n)
        .map(|_| {
            let x0 = rnd.range(0.0, WIDTH as f32);
            let y0 = rnd.range(0.0, HEIGHT as f32);
            let size = ((rnd.next().powf(1.6) * sizes as f32) as usize).min(sizes - 1);
            let depth = (size + 1) as f32 / sizes as f32; // isompi = lähempänä = nopeampi
            let v = if rain { 900.0 + 700.0 * depth } else { 45.0 + 120.0 * depth } + rnd.range(-10.0, 10.0);
            let amp = if rain { 0.0 } else { rnd.range(10.0, 26.0) * depth };
            Particle {
                x0,
                y0,
                size,
                v,
                amp,
                sway: rnd.range(0.35, 0.9),
                phase: rnd.range(0.0, TAU),
                drift: if rain { 60.0 } else { 10.0 } * depth,
            }
        })
        .collect()
}

/// Valonsäteet auringosta: kapeita kiiloja, enimmäkseen alaspäin puiden läpi. (d, peittävyys)
fn rays() -> Vec<(String, f32)> {
    let mut rnd = Rng(0x2545_F491_4F6C_DD1D);
    (0..22)
        .map(|_| {
            let a = rnd.range(-10.0, 190.0).to_radians();
            let w = rnd.range(0.6, 2.2).to_radians();
            let r = 1300.0;
            let d = format!(
                "M0,0 L{:.1},{:.1} L{:.1},{:.1} Z",
                (a - w).cos() * r,
                (a - w).sin() * r,
                (a + w).cos() * r,
                (a + w).sin() * r
            );
            (d, rnd.range(40.0, 110.0) / 255.0)
        })
        .collect()
}

// ---------------------------------------------------------------------------------------
// Asettelu (lasketaan kerran ensimmäisessä ruudussa)

#[derive(Debug, Clone, Copy)]
struct Placed {
    x: f32,
    y: f32,
    w: f32,
    h: f32,
}

#[derive(Debug)]
struct Line {
    /// Sanat ja niiden vasen reuna.
    words: Vec<(String, f32)>,
    text: String,
    baseline: f32,
}

#[derive(Debug)]
enum SourcePart {
    Logo(String, Placed),
    Text(String, f32),
}

#[derive(Debug)]
struct ListLayout {
    title: Vec<Line>,
    title_size: f32,
    closed: Option<(String, f32)>,
    /// (nimi, x, perusviiva, sarake: -1 vasen, 0 keski, 1 oikea)
    items: Vec<(String, f32, f32, i32)>,
    item_size: f32,
    height: f32,
}

#[derive(Debug)]
struct Layout {
    club: Option<Placed>,
    course: Option<Placed>,
    club_text_size: f32,
    logo_h: f32,
    icon: Option<(f32, f32)>, // ison kuvakkeen keskipiste
    temp_x: f32,
    temp_size: f32,
    weather: Option<(f32, f32)>, // perusviiva, koko
    day: Vec<Line>,
    day_size: f32,
    fc_y: f32,
    big_y: f32,
    title: Vec<Line>,
    title_size: f32,
    sub: Vec<Line>,
    sub_size: f32,
    list: Option<ListLayout>,
    sun_y: f32,
    sun_text_size: f32,
    daylight_size: f32,
    note: Vec<Line>,
    note_size: f32,
    sources: Vec<SourcePart>,
    footer_size: f32,
}

pub struct KeliVideo {
    g: Greeting,
    sky: Option<Sky>,
    icon: Option<Symbol>,
    hour_symbols: Vec<Symbol>,
    items: Vec<String>,
    closed: Option<String>,
    club_name: String,
    /// Lämpötila laskee paikalleen: välivaiheiden tekstit, viimeinen on syötteen oma.
    temp_steps: Vec<String>,
    start_text: String,
    sun_frac: f32,
    clouds: Vec<Cloud>,
    particles: Vec<Particle>,
    rays: Vec<(String, f32)>,
    focus: (f32, f32),
    layout: OnceLock<Layout>,
    ease_out: AnimationRuntime,
    ease_in: AnimationRuntime,
    ease_in_out: AnimationRuntime,
    spring_soft: AnimationRuntime,
    spring_pop: AnimationRuntime,
}

impl std::fmt::Debug for KeliVideo {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("KeliVideo").field("title", &self.g.title).finish()
    }
}

/// "−3°" -> välivaiheet 0, −1, −2 ja lopuksi alkuperäinen teksti.
fn temp_steps(text: &str) -> Vec<String> {
    let t = text.trim();
    let digits: String = t.chars().filter(|c| c.is_ascii_digit()).collect();
    let negative = t.starts_with('−') || t.starts_with('-');
    let Ok(n) = digits.parse::<i32>() else {
        return vec![t.to_owned()];
    };
    if n > 60 || !t.ends_with('°') {
        return vec![t.to_owned()];
    }
    let mut out: Vec<String> = (0..n)
        .map(|v| match (v, negative) {
            (0, _) => "+0°".to_owned(),
            (v, true) => format!("−{v}°"),
            (v, false) => format!("+{v}°"),
        })
        .collect();
    out.push(t.to_owned());
    out
}

/// "HH.MM" -> minuutit.
fn minutes(s: &str) -> Option<f32> {
    let (h, m) = s.trim().split_once(['.', ':'])?;
    Some(h.parse::<f32>().ok()? * 60.0 + m.parse::<f32>().ok()?)
}

impl KeliVideo {
    pub fn new(g: Greeting) -> Self {
        let sky = (!g.photo.is_empty()).then(|| Sky::parse(if g.sky.is_empty() { "puolipilvi" } else { &g.sky }));
        let icon = (!g.icon.trim().is_empty()).then(|| Symbol::parse(&g.icon));
        let hour_symbols = g.hours.iter().map(|h| Symbol::parse(&h.symbol)).collect();
        let closed = g.items.iter().find(|n| n.trim_end().ends_with(CLOSED_MARK)).cloned();
        let items = g.items.iter().filter(|n| !n.trim_end().ends_with(CLOSED_MARK)).cloned().collect();
        let sun_frac = match g.sun_times.as_slice() {
            [rise, set, start, ..] => match (minutes(rise), minutes(set), minutes(start)) {
                (Some(r), Some(s), Some(a)) if s > r => ((a - r) / (s - r)).clamp(0.05, 0.95),
                _ => 0.75,
            },
            _ => 0.75,
        };
        let focus = g.sun.map(|[x, y]| (x, y)).unwrap_or((WIDTH as f32 / 2.0, HEIGHT as f32 * 0.55));
        let rt = |e: Easing| AnimationRuntime::new(1.0, &e);
        let spring = |m, k, d| AnimationRuntime::new(10.0, &Easing::Spring { mass: m, stiffness: k, damping: d });
        KeliVideo {
            club_name: g.club_name.to_uppercase(),
            temp_steps: temp_steps(&g.temperature),
            start_text: format!("Aloita kierros viimeistään klo {}", g.sun_times.get(2).map(String::as_str).unwrap_or("")),
            sky,
            icon,
            hour_symbols,
            items,
            closed,
            sun_frac,
            clouds: sky.map(clouds).unwrap_or_default(),
            particles: sky.map(particles).unwrap_or_default(),
            rays: rays(),
            focus,
            g,
            layout: OnceLock::new(),
            ease_out: rt(Easing::EaseOut),
            ease_in: rt(Easing::EaseIn),
            ease_in_out: rt(Easing::EaseInOut),
            spring_soft: spring(1.0, 150.0, 18.0),
            spring_pop: spring(1.0, 200.0, 13.0),
        }
    }

    fn ease(&self, rt: &AnimationRuntime, t: f32, start: f32, dur: f32) -> f32 {
        let x = ((t - start) / dur).clamp(0.0, 1.0);
        rt.solve(&x).clamp(0.0, 1.0)
    }

    fn spring(&self, rt: &AnimationRuntime, t: f32, start: f32) -> f32 {
        if t <= start { 0.0 } else if t - start > 3.0 { 1.0 } else { rt.solve(&(t - start)) }
    }

    fn layout<'a>(&'a self, frame: &mut Frame, ctx: &FFramesContext<'a, '_>) -> &'a Layout {
        if let Some(l) = self.layout.get() {
            return l;
        }
        let layout = self.compute_layout(frame, ctx);
        self.layout.get_or_init(|| layout)
    }

    fn compute_layout<'a>(&'a self, frame: &mut Frame, ctx: &FFramesContext<'a, '_>) -> Layout {
        let g = &self.g;
        let frame = &mut *frame;
        macro_rules! width {
            ($family:expr, $weight:expr, $size:expr, $text:expr) => {
                text_width(frame, ctx, $family, $weight, $size as usize, $text)
            };
        }
        // Sanoittain rivitys; pienennetään, kunnes rivejä on enintään `max_lines`.
        macro_rules! wrap {
            ($family:expr, $weight:expr, $text:expr, $start:expr, $min:expr, $max_lines:expr, $lh:expr, $top:expr) => {{
                let words: Vec<&'a str> = $text.split_whitespace().collect();
                let mut size: f32 = $start;
                loop {
                    let space = width!($family, $weight, size, "a a") - width!($family, $weight, size, "aa");
                    let mut lines: Vec<Vec<(&'a str, f32)>> = vec![Vec::new()];
                    let mut cur_w = 0.0;
                    for w in &words {
                        let ww = width!($family, $weight, size, w);
                        let last = lines.last_mut().unwrap();
                        if !last.is_empty() && cur_w + space + ww > TEXT_W {
                            lines.push(vec![(w, ww)]);
                            cur_w = ww;
                        } else {
                            if !last.is_empty() {
                                cur_w += space;
                            }
                            last.push((w, ww));
                            cur_w += ww;
                        }
                    }
                    if lines.len() <= $max_lines || size <= $min {
                        let lh = size * $lh;
                        let placed: Vec<Line> = lines
                            .iter()
                            .enumerate()
                            .filter(|(_, l)| !l.is_empty())
                            .map(|(i, l)| {
                                let total = l.iter().map(|(_, w)| w).sum::<f32>() + space * (l.len() as f32 - 1.0);
                                let mut x = CX - total / 2.0;
                                let words = l
                                    .iter()
                                    .map(|(w, ww)| {
                                        let at = x;
                                        x += ww + space;
                                        (w.to_string(), at)
                                    })
                                    .collect();
                                let text = l.iter().map(|(w, _)| *w).collect::<Vec<_>>().join(" ");
                                Line { words, text, baseline: $top + size * 0.8 + i as f32 * lh }
                            })
                            .collect();
                        break (placed, size);
                    }
                    size -= 1.0;
                }
            }};
        }
        macro_rules! fit {
            ($family:expr, $weight:expr, $text:expr, $max_w:expr, $start:expr, $min:expr) => {{
                let mut size: f32 = $start;
                while size > $min && width!($family, $weight, size, $text) > $max_w {
                    size -= 1.0;
                }
                size
            }};
        }

        // --- Logot: näkyvä osa enintään LOGO_MAX_W × LOGO_MAX_H, kuva kokonaisena -------------
        // (kuvan koko skaalattuna, näkyvän osan keskipiste skaalatussa kuvassa, näkyvä korkeus)
        let measure_logo = |logo: &Option<LogoFile>| -> Option<(Placed, f32)> {
            let logo = logo.as_ref()?;
            let img = ctx.get_image(&logo.file)?;
            let (iw, ih) = (img.metadata.width as f32, img.metadata.height as f32);
            let [x0, y0, x1, y1] = logo.bbox.unwrap_or([0.0, 0.0, iw, ih]);
            let (vw, vh) = ((x1 - x0).max(1.0), (y1 - y0).max(1.0));
            let s = (LOGO_MAX_H / vh).min(LOGO_MAX_W / vw);
            Some((Placed { x: (x0 + vw / 2.0) * s, y: (y0 + vh / 2.0) * s, w: iw * s, h: ih * s }, vh * s))
        };
        let club_text_size = fit!(JOSEFIN, 700, self.club_name.as_str(), TEXT_W, 64.0, 30.0);
        let club_raw = measure_logo(&g.logo);
        let course_raw = measure_logo(&g.course_logo);
        let club_vis = match club_raw {
            Some((_, h)) => h,
            None if self.club_name.is_empty() => 0.0,
            None => club_text_size,
        };
        let logo_h = club_vis.max(course_raw.map(|(_, h)| h).unwrap_or(0.0));
        let mid_y = LOGO_TOP + logo_h / 2.0;
        // Kuva siirretään niin, että näkyvän osan keskipiste osuu kohtaan (CX, mid_y).
        let club = club_raw.map(|(p, _)| Placed { x: CX - p.x, y: mid_y - p.y, w: p.w, h: p.h });
        let course = course_raw.map(|(p, _)| Placed { x: CX - p.x, y: mid_y - p.y, w: p.w, h: p.h });

        // --- Iso kuvake ja lämpötila, tuuli ja päivän kulku ---------------------------------
        let mut y = LOGO_TOP + logo_h + 30.0;
        let temp_text = self.temp_steps.last().map(String::as_str).unwrap_or("");
        let temp_size = 120.0;
        let has_icon_row = self.icon.is_some() || !temp_text.is_empty();
        let (icon, temp_x) = if has_icon_row {
            let tw = if temp_text.is_empty() { 0.0 } else { width!(JOSEFIN, 700, temp_size, temp_text) };
            let iw = if self.icon.is_some() { BIG_ICON } else { 0.0 };
            let gap = if iw > 0.0 && tw > 0.0 { 22.0 } else { 0.0 };
            let left = CX - (iw + gap + tw) / 2.0;
            let c = (left + iw / 2.0, y + BIG_ICON / 2.0);
            y += BIG_ICON + 4.0;
            (Some(c), left + iw + gap)
        } else {
            (None, CX)
        };
        let weather = (!g.weather.is_empty()).then(|| {
            let size = fit!(LEXEND, 400, g.weather.as_str(), TEXT_W, 36.0, 24.0);
            let b = y + size * 0.8;
            y += size * 1.3 + if g.day.is_empty() { 12.0 } else { 2.0 };
            (b, size)
        });
        let (day, day_size) = if g.day.is_empty() {
            (Vec::new(), 32.0)
        } else {
            let (lines, size) = wrap!(LEXEND, 400, g.day, 32.0, 24.0, 2, 1.3, y);
            y += lines.len() as f32 * size * 1.3 + 10.0;
            (lines, size)
        };
        let fc_y = y + 12.0;
        let has_panel = !g.hours.is_empty();
        let big_y = fc_y.max((fc_y + CONTENT_BOTTOM) / 2.0 - PANEL_BIG.h / 2.0 - 40.0);
        let area_top0 = if has_panel { fc_y + PANEL_SMALL.h + 34.0 } else { fc_y + 10.0 };

        // --- Kelin teksti / lista, aurinko ja tilastorivi: pienennetään, kunnes mahtuvat ------
        let has_sun = g.sun_times.len() >= 3;
        let mut scale = 1.0f32;
        loop {
            let (title, title_size) = wrap!(JOSEFIN, 700, g.title, (62.0 * scale).round(), 34.0, 2, 1.12, 0.0);
            let title_h = title.len() as f32 * title_size * 1.12;
            let (sub, sub_size) = if g.sub.is_empty() {
                (Vec::new(), 40.0)
            } else {
                wrap!(LEXEND, 600, g.sub, (42.0 * scale).round(), 26.0, 2, 1.25, title_h + 10.0)
            };
            let case_h = title_h + if sub.is_empty() { 0.0 } else { 10.0 + sub.len() as f32 * sub_size * 1.25 };

            let list = (!self.items.is_empty() || self.closed.is_some()).then(|| {
                let (ltitle, lt_size) = if g.list_title.is_empty() {
                    (Vec::new(), 40.0)
                } else {
                    wrap!(JOSEFIN, 700, g.list_title, (42.0 * scale).round(), 28.0, 2, 1.15, 0.0)
                };
                let item_size = (34.0 * scale).round();
                let lh = item_size + 14.0;
                let mut yy = ltitle.len() as f32 * lt_size * 1.15 + 8.0;
                let closed = self.closed.as_ref().map(|c| {
                    let size = fit!(LEXEND, 400, c.as_str(), TEXT_W, item_size, 22.0);
                    let b = yy + size * 0.8;
                    yy += lh;
                    (c.clone(), b)
                });
                let font = FontQuery { family: LEXEND, size: item_size as usize, weight: 400, ..Default::default() };
                let single = self.items.len() <= 2
                    && self.items.iter().all(|n| width!(LEXEND, 400, item_size, n.as_str()) <= TEXT_W);
                let mut items = Vec::new();
                if single {
                    for n in &self.items {
                        items.push((n.clone(), CX, yy + item_size * 0.8, 0));
                        yy += lh;
                    }
                } else {
                    let half = self.items.len().div_ceil(2);
                    for (i, n) in self.items.iter().enumerate() {
                        let (col, row) = if i < half { (-1, i) } else { (1, i - half) };
                        let text = frame
                            .text_fit(ctx, font, n.as_str(), (TEXT_W / 2.0 - 20.0) as usize, TextOverflow::Ellipsis)
                            .map(|c| c.into_owned())
                            .unwrap_or_else(|| n.clone());
                        let x = CX + col as f32 * TEXT_W / 4.0;
                        items.push((text, x, yy + row as f32 * lh + item_size * 0.8, col));
                    }
                    yy += half as f32 * lh;
                }
                ListLayout { title: ltitle, title_size: lt_size, closed, items, item_size, height: yy }
            });
            let area_h = case_h.max(list.as_ref().map(|l| l.height).unwrap_or(0.0));
            let daylight_size = if g.daylight.is_empty() { 34.0 } else { fit!(LEXEND, 400, g.daylight.as_str(), TEXT_W, 34.0, 22.0) };
            let sun_h = if has_sun { SUN_ROW_H } else if !g.daylight.is_empty() { daylight_size * 1.6 } else { 0.0 };
            let (note, note_size) = if g.note.is_empty() {
                (Vec::new(), 30.0)
            } else {
                wrap!(LEXEND, 600, g.note, (30.0 * scale).round(), 22.0, 4, 1.3, 0.0)
            };
            let note_h = note.len() as f32 * note_size * 1.3;
            let used = area_h + if sun_h > 0.0 { 26.0 + sun_h } else { 0.0 } + if note_h > 0.0 { 16.0 + note_h } else { 0.0 };
            if area_top0 + used <= CONTENT_BOTTOM || scale <= 0.7 {
                let shift = ((CONTENT_BOTTOM - area_top0 - used) / 2.0 - 30.0).max(0.0);
                let top = area_top0 + shift;
                let sun_y = top + area_h + 26.0;
                let note_y = if sun_h > 0.0 { sun_y + sun_h + 16.0 } else { top + area_h + 16.0 };
                let shift_lines = |lines: Vec<Line>, dy: f32| -> Vec<Line> {
                    lines.into_iter().map(|l| Line { baseline: l.baseline + dy, ..l }).collect()
                };
                let list = list.map(|l| ListLayout {
                    title: shift_lines(l.title, top),
                    closed: l.closed.map(|(c, b)| (c, b + top)),
                    items: l.items.into_iter().map(|(n, x, b, c)| (n, x, b + top, c)).collect(),
                    ..l
                });
                let sun_text_size = fit!(LEXEND, 600, self.start_text.as_str(), TEXT_W, 34.0, 24.0);

                // --- Lähteet alareunaan: logo sellaisenaan (vain koko), muuten pieni teksti --------
                let mut parts = Vec::new();
                let mut total = 0.0;
                for s in &g.sources {
                    let logo = s.logo.as_ref().and_then(|l| ctx.get_image(&l.file).map(|img| (l, img)));
                    if let Some((l, img)) = logo {
                        let w = img.metadata.width as f32 * SOURCE_H / img.metadata.height.max(1) as f32;
                        parts.push(SourcePart::Logo(l.file.clone(), Placed { x: total, y: SOURCE_Y, w, h: SOURCE_H }));
                        total += w + 36.0;
                    } else if !s.text.is_empty() {
                        let w = width!(LEXEND, 400, 21.0, s.text.as_str());
                        parts.push(SourcePart::Text(s.text.clone(), total));
                        total += w + 36.0;
                    }
                }
                let left = CX - (total - 36.0).max(0.0) / 2.0;
                for p in &mut parts {
                    match p {
                        SourcePart::Logo(_, pl) => pl.x += left,
                        SourcePart::Text(_, x) => *x += left,
                    }
                }
                let footer_size = if g.footer.is_empty() { 21.0 } else { fit!(LEXEND, 400, g.footer.as_str(), TEXT_W, 21.0, 14.0) };

                break Layout {
                    club,
                    course,
                    club_text_size,
                    logo_h,
                    icon,
                    temp_x,
                    temp_size,
                    weather,
                    day,
                    day_size,
                    fc_y,
                    big_y,
                    title: shift_lines(title, top),
                    title_size,
                    sub: shift_lines(sub, top),
                    sub_size,
                    list,
                    sun_y,
                    sun_text_size,
                    daylight_size,
                    note: shift_lines(note, note_y),
                    note_size,
                    sources: parts,
                    footer_size,
                };
            }
            scale -= 0.05;
        }
    }

    // -----------------------------------------------------------------------------------
    // Piirto

    fn background<'a>(&'a self, t: f32, ctx: &FFramesContext<'a, '_>) -> Svgr<'a> {
        let Some(photo) = (!self.g.photo.is_empty()).then(|| ctx.get_image(&self.g.photo)).flatten() else {
            return fframes::svgr!(<rect width={WIDTH} height={HEIGHT} fill="url(#bg)" />);
        };
        let sky = self.sky.unwrap_or(Sky::Puolipilvi);
        let p = t / SECONDS;
        let z = 1.0 + ZOOM * (p * p * (3.0 - 2.0 * p) * 0.35 + p * 0.65); // pehmeä alku ja loppu
        let (fx, fy) = self.focus;
        let zoom = format!("translate({:.3} {:.3}) scale({z:.5})", fx * (1.0 - z), fy * (1.0 - z));
        let kfx = self.ease(&self.ease_out, t, FX_AT.0, FX_AT.1);
        let kblur = self.ease(&self.ease_out, t, BLUR_AT.0, BLUR_AT.1);
        let (w, h) = (WIDTH as f32, HEIGHT as f32);

        let graded = (kfx > 0.0).then(|| ctx.get_image(&self.g.graded)).flatten().map(|img| {
            fframes::svgr!(<image href={img.href()} x="0" y="0" width={WIDTH} height={HEIGHT} opacity={kfx} />)
        });

        // Valo kuvan omasta auringosta: säteet ja hehku, screen-sekoitus.
        let light = match (self.g.sun, sky) {
            (Some([sx, sy]), Sky::Aurinko | Sky::Puolipilvi) if kfx > 0.0 => {
                let strength = if sky == Sky::Aurinko { 1.0 } else { 0.6 } * kfx;
                let pulse = 0.8 + 0.2 * (t * 1.7).sin();
                let glow = 0.85 + 0.15 * (t * 2.3).sin();
                let rot = (t * 0.5).sin() * 2.5;
                let wedges: Vec<Svgr> = self
                    .rays
                    .iter()
                    .map(|(d, o)| fframes::svgr!(<path d={d.as_str()} fill="#FFE19E" opacity={*o} />))
                    .collect();
                Some(fframes::svgr!(
                    <g mix-blend-mode="screen" opacity={strength}>
                        <g transform={format!("translate({sx:.1} {sy:.1}) rotate({rot:.3})")}>
                            <g mask="url(#rayfade)" filter="url(#rayblur)" opacity={pulse}>{wedges}</g>
                        </g>
                        <circle cx={sx} cy={sy} r="350" fill="url(#sunlight)" opacity={glow} />
                    </g>
                ))
            }
            _ => None,
        };

        // Pilvet vain taivaan kohdalla (maski), eli puiden takana.
        let has_mask = !self.g.sky_mask.is_empty() && ctx.get_image(&self.g.sky_mask).is_some();
        let veil = matches!(sky, Sky::Pilvi | Sky::Lumi | Sky::Sade | Sky::Sumu);
        let clouds = (kfx > 0.0 && has_mask && (veil || !self.clouds.is_empty())).then(|| {
            let (shade, alpha) = match sky {
                Sky::Lumi => ("#EEEEEE", 210.0),
                Sky::Sade => ("#C8C8C8", 225.0),
                Sky::Puolipilvi => ("#F5F5F5", 170.0),
                _ => ("#F5F5F5", 215.0),
            };
            let items: Vec<Svgr> = self
                .clouds
                .iter()
                .map(|c| {
                    let span = w + c.w;
                    let x = (c.x0 + c.v * t + c.w).rem_euclid(span) - c.w;
                    let blobs: Vec<Svgr> = c
                        .blobs
                        .iter()
                        .map(|&(cx, cy, rx, ry)| fframes::svgr!(<ellipse cx={cx} cy={cy} rx={rx} ry={ry} />))
                        .collect();
                    fframes::svgr!(
                        <g transform={format!("translate({x:.2} {:.2})", c.y)}>
                            {blobs}
                            <rect x={c.w * 0.1} y={c.h * 0.7} width={c.w * 0.8} height={c.h * 0.3} />
                        </g>
                    )
                })
                .collect();
            fframes::svgr!(
                <g mask="url(#skymask)" opacity={kfx}>
                    <rect width={WIDTH} height={HEIGHT} fill="#D6DCE4" opacity={if veil { 150.0 / 255.0 } else { 0.0 }} />
                    <g fill={shade} opacity={alpha / 255.0} filter="url(#cloudblur)">{items}</g>
                </g>
            )
        });

        let bleed = 1.12; // sumennus ei saa tummentaa reunoja: alle suurennettu kopio
        let blurred = fframes::svgr!(
            <g transform={zoom}>
                <image href={photo.href()} x={w / 2.0 * (1.0 - bleed)} y={h / 2.0 * (1.0 - bleed)}
                    width={w * bleed} height={h * bleed} />
                <image href={photo.href()} x="0" y="0" width={WIDTH} height={HEIGHT} />
                {graded}
                {light}
                {clouds}
            </g>
        );

        // Sade ja lumi näytön koordinaatistossa (eivät zoomaudu).
        let drops = (kfx > 0.0 && !self.particles.is_empty()).then(|| {
            let rain = sky == Sky::Sade;
            let sizes: &[f32] = if rain { &RAIN_SIZES } else { &SNOW_SIZES };
            let mut paths = vec![String::new(); sizes.len()];
            let span = h + 60.0;
            for p in &self.particles {
                let y = (p.y0 + p.v * t).rem_euclid(span) - 30.0;
                let x = (p.x0 + p.drift * t + (t * p.sway + p.phase).sin() * p.amp).rem_euclid(w);
                let r = sizes[p.size];
                let d = &mut paths[p.size];
                if rain {
                    let len = (r * 2.0 + 4.0).ceil() * 6.0 - 4.0;
                    let dx = p.drift / p.v * len;
                    d.push_str(&format!("M{:.1} {:.1}l{:.2} {:.1}", x - dx / 2.0, y - len / 2.0, dx, len));
                } else {
                    d.push_str(&format!("M{:.1} {:.1}a{r} {r} 0 1 0 {} 0a{r} {r} 0 1 0 -{} 0", x - r, y, 2.0 * r, 2.0 * r));
                }
            }
            let layers: Vec<Svgr> = paths
                .into_iter()
                .enumerate()
                .map(|(i, d)| {
                    if rain {
                        fframes::svgr!(<path d={d} fill="none" stroke="#FFFFFF" stroke-opacity="0.55"
                            stroke-width={sizes[i]} stroke-linecap="round" />)
                    } else {
                        fframes::svgr!(<path d={d} fill="#FFFFFF" fill-opacity={0.78 + 0.03 * i as f32} />)
                    }
                })
                .collect();
            fframes::svgr!(<g opacity={kfx}>{layers}</g>)
        });

        let dark = self.ease(&self.ease_out, t, DARK_AT.0, DARK_AT.1);
        fframes::svgr!(
            <g>
                {if kblur > 0.0 {
                    fframes::svgr!(<g filter="url(#bgblur)">{blurred}</g>)
                } else {
                    blurred
                }}
                {drops}
                <rect width={WIDTH} height={HEIGHT} fill="url(#shade)" opacity={dark} />
            </g>
        )
    }

    fn panel<'a>(&'a self, t: f32) -> Option<Svgr<'a>> {
        if self.g.hours.is_empty() || t < PANEL_AT {
            return None;
        }
        let layout = self.layout.get()?;
        let k = self.ease(&self.ease_out, t, PANEL_AT, 0.6);
        let grow = self.spring(&self.spring_soft, t, PANEL_AT);
        let p = self.ease(&self.ease_in_out, t, SHRINK_AT.0, SHRINK_AT.1);
        let q = 1.0 - p;
        let g = PanelGeom::at(q);
        let top = lerp(layout.big_y, layout.fc_y, p) + 30.0 * (1.0 - k);
        let left = CX - g.w / 2.0;
        let bw = g.w * (0.72 + 0.28 * grow);
        let col = g.w / self.g.hours.len() as f32;
        let cells: Vec<Svgr> = self
            .g
            .hours
            .iter()
            .enumerate()
            .filter_map(|(i, h)| {
                let start = CELL_AT + CELL_GAP * i as f32;
                if t < start {
                    return None;
                }
                let ck = self.ease(&self.ease_out, t, start, 0.4);
                let pop = self.spring(&self.spring_pop, t, start);
                let cx = left + col * (i as f32 + 0.5);
                let cy = top + g.h / 2.0;
                let sc = 0.8 + 0.2 * pop;
                let dy = 22.0 * (1.0 - pop);
                let icon_s = g.icon.1 / 100.0;
                Some(fframes::svgr!(
                    <g opacity={ck} transform={format!("translate({cx:.2} {:.2}) scale({sc:.4}) translate({:.2} {:.2})", cy + dy, -cx, -cy)}>
                        <text x={cx} y={mid(top + g.label.0, g.label.1)} text-anchor="middle" font-family={LEXEND}
                            font-weight="400" font-size={g.label.1} fill={TEXT_SOFT}>{h.label.as_str()}</text>
                        <g transform={format!("translate({cx:.2} {:.2}) scale({icon_s:.4})", top + g.icon.0 + g.icon.1 / 2.0)}>
                            {icons::icon(self.hour_symbols[i], t + i as f32 * 0.4)}
                        </g>
                        <text x={cx} y={mid(top + g.temp.0, g.temp.1)} text-anchor="middle" font-family={LEXEND}
                            font-weight="600" font-size={g.temp.1} fill="#FFFFFF">{h.temp.as_str()}</text>
                        <text x={cx} y={mid(top + g.extra.0, g.extra.1)} text-anchor="middle" font-family={LEXEND}
                            font-weight="400" font-size={g.extra.1} fill={TEXT_SOFT}>{h.extra.as_str()}</text>
                    </g>
                ))
            })
            .collect();
        Some(fframes::svgr!(
            <g>
                <rect x={CX - bw / 2.0} y={top} width={bw} height={g.h} rx={22.0 + 8.0 * q} opacity={k}
                    fill={CARD} fill-opacity="0.66" stroke={self.g.accent.as_str()} stroke-opacity="0.55" stroke-width="2" />
                <text x={CX} y={mid(top + g.title.0, g.title.1)} text-anchor="middle" font-family={JOSEFIN} font-weight="700"
                    font-size={g.title.1} fill={self.g.accent.as_str()} opacity={k}>{"ENNUSTE TÄNÄÄN"}</text>
                {cells}
            </g>
        ))
    }

    fn sun_row<'a>(&'a self, t: f32, layout: &'a Layout) -> Option<Svgr<'a>> {
        if t < SUN_AT {
            return None;
        }
        let k = self.ease(&self.ease_out, t, SUN_AT, 0.6);
        let rise = 30.0 * (1.0 - self.spring(&self.spring_soft, t, SUN_AT));
        let top = layout.sun_y;
        let g = &self.g;
        if g.sun_times.len() < 3 {
            if g.daylight.is_empty() {
                return None;
            }
            return Some(fframes::svgr!(
                <text x={CX} y={top + layout.daylight_size + rise} opacity={k} text-anchor="middle" font-family={LEXEND}
                    font-weight="400" font-size={layout.daylight_size} fill="#FFFFFF">{g.daylight.as_str()}</text>
            ));
        }
        // Päivän kaari: nousu vasemmalla, lasku oikealla. Aurinko liukuu kaarta pitkin kohtaan,
        // jolloin kierros on viimeistään aloitettava; siitä laskuun kaari on keltainen.
        let (rx, ry) = (290.0f32, 100.0f32);
        let horizon = top + 112.0;
        let point = |u: f32| {
            let a = PI * (1.0 - u);
            (CX + rx * a.cos(), horizon - ry * a.sin())
        };
        let arc_len = PI * (3.0 * (rx + ry) - ((3.0 * rx + ry) * (rx + 3.0 * ry)).sqrt()) / 2.0;
        let draw = self.ease(&self.ease_in_out, t, SUN_AT + 0.1, 0.9);
        let travel = self.ease(&self.ease_in_out, t, SUN_AT + 0.7, 1.3);
        let u = self.sun_frac * travel;
        let (sx, sy) = point(u);
        let (fx0, fy0) = point(self.sun_frac);
        let hl = self.ease(&self.ease_out, t, SUN_AT + 1.8, 0.6);
        let hl_len = arc_len * (1.0 - self.sun_frac) * 1.02;
        let sun_in = self.spring(&self.spring_pop, t, SUN_AT + 0.4);
        let halo = 0.75 + 0.25 * (t * 2.6).sin();
        let accent = g.accent.as_str();
        let label = |x: f32, time: &'a str, name: &'static str| {
            fframes::svgr!(
                <g>
                    <text x={x} y={top + 162.0} text-anchor="middle" font-family={JOSEFIN} font-weight="700"
                        font-size="44" fill="#FFFFFF">{time}</text>
                    <text x={x} y={top + 194.0} text-anchor="middle" font-family={LEXEND} font-weight="400"
                        font-size="24" fill={TEXT_SOFT}>{name}</text>
                </g>
            )
        };
        Some(fframes::svgr!(
            <g opacity={k} transform={format!("translate(0 {rise:.2})")}>
                <line x1={CX - rx - 70.0} y1={horizon} x2={CX + rx + 70.0} y2={horizon} stroke="#FFFFFF"
                    stroke-opacity="0.4" stroke-width="2" stroke-linecap="round" />
                <path d={format!("M{:.1} {horizon:.1} A{rx} {ry} 0 0 1 {:.1} {horizon:.1}", CX - rx, CX + rx)}
                    fill="none" stroke="#FFFFFF" stroke-opacity="0.55" stroke-width="3" stroke-dasharray="2 12"
                    stroke-linecap="round" opacity={draw} />
                <path d={format!("M{fx0:.1} {fy0:.1} A{rx} {ry} 0 0 1 {:.1} {horizon:.1}", CX + rx)}
                    fill="none" stroke={accent} stroke-width="6" stroke-linecap="round"
                    stroke-dasharray={format!("{hl_len:.1} {hl_len:.1}")} stroke-dashoffset={hl_len * (1.0 - hl)} />
                <g transform={format!("translate({sx:.2} {sy:.2}) scale({:.4})", sun_in.max(0.0))}>
                    <circle r="40" fill="url(#sunglow)" opacity={halo} />
                    <circle r="15" fill={accent} />
                </g>
                {label(CX - rx, g.sun_times[0].as_str(), "Nousu")}
                {label(CX + rx, g.sun_times[1].as_str(), "Lasku")}
                <text x={CX} y={top + 244.0} text-anchor="middle" font-family={LEXEND} font-weight="600"
                    font-size={layout.sun_text_size} fill={accent}>{self.start_text.as_str()}</text>
            </g>
        ))
    }
}

/// Sanoittain nouseva teksti (otsikko): jokainen sana omalla jousellaan.
fn words<'a>(v: &'a KeliVideo, lines: &'a [Line], size: f32, weight: &'static str, family: &'static str, fill: &'a str,
             t: f32, start: f32, stagger: f32) -> Vec<Svgr<'a>> {
    let mut n = 0;
    let mut out = Vec::new();
    for line in lines {
        for (word, x) in &line.words {
            let s = start + n as f32 * stagger;
            n += 1;
            if t < s {
                continue;
            }
            let k = v.spring(&v.spring_soft, t, s);
            let o = v.ease(&v.ease_out, t, s, 0.3);
            out.push(fframes::svgr!(
                <text x={*x} y={line.baseline + 34.0 * (1.0 - k)} opacity={o} font-family={family} font-weight={weight}
                    font-size={size} fill={fill}>{word.as_str()}</text>
            ));
        }
    }
    out
}

/// Rivit, jotka nousevat paikalleen yksi kerrallaan.
fn lines<'a>(v: &'a KeliVideo, lines: &'a [Line], size: f32, weight: &'static str, fill: &'a str, t: f32, start: f32,
             stagger: f32) -> Vec<Svgr<'a>> {
    lines
        .iter()
        .enumerate()
        .filter_map(|(i, line)| {
            let s = start + i as f32 * stagger;
            if t < s {
                return None;
            }
            let k = v.spring(&v.spring_soft, t, s);
            let o = v.ease(&v.ease_out, t, s, 0.4);
            Some(fframes::svgr!(
                <text x={CX} y={line.baseline + 30.0 * (1.0 - k)} opacity={o} text-anchor="middle" font-family={LEXEND}
                    font-weight={weight} font-size={size} fill={fill}>{line.text.as_str()}</text>
            ))
        })
        .collect()
}

impl KeliVideo {
    pub fn render<'a>(&'a self, mut frame: Frame, ctx: &FFramesContext<'a, '_>) -> Svgr<'a> {
        let t = frame.seconds();
        let layout = self.layout(&mut frame, ctx);
        let g = &self.g;
        let accent = g.accent.as_str();

        // --- Logot: seuran logo, sitten radan logo (vanha kokonaan pois ennen uutta) ----------
        let k = self.ease(&self.ease_out, t, LOGO_AT, 0.9);
        let lift = 20.0 * (1.0 - self.spring(&self.spring_soft, t, LOGO_AT));
        let has_course = layout.course.is_some();
        let out = if has_course { self.ease(&self.ease_in, t, LOGO_SWAP_AT, LOGO_OUT_FOR) } else { 0.0 };
        let into = if has_course { self.ease(&self.ease_out, t, LOGO_SWAP_AT + LOGO_OUT_FOR, LOGO_IN_FOR) } else { 0.0 };
        let logo_img = |file: &str, p: Placed, o: f32, dy: f32| {
            ctx.get_image(file).map(|img| {
                fframes::svgr!(<image href={img.href()} x={p.x} y={p.y + dy} width={p.w} height={p.h} opacity={o} />)
            })
        };
        let club = if k > 0.0 && out < 1.0 {
            match (layout.club, g.logo.as_ref()) {
                (Some(p), Some(l)) => logo_img(&l.file, p, k * (1.0 - out), lift - 10.0 * out),
                _ => (!self.club_name.is_empty()).then(|| {
                    fframes::svgr!(
                        <text x={CX} y={LOGO_TOP + layout.logo_h / 2.0 + layout.club_text_size * 0.36 + lift}
                            text-anchor="middle" font-family={JOSEFIN} font-weight="700" font-size={layout.club_text_size}
                            fill={accent} opacity={k * (1.0 - out)}>{self.club_name.as_str()}</text>
                    )
                }),
            }
        } else {
            None
        };
        let course = match (layout.course, g.course_logo.as_ref()) {
            (Some(p), Some(l)) if into > 0.0 => {
                let rise = 16.0 * (1.0 - self.spring(&self.spring_soft, t, LOGO_SWAP_AT + LOGO_OUT_FOR));
                logo_img(&l.file, p, into, rise)
            }
            _ => None,
        };

        // --- Lähteet -----------------------------------------------------------------------
        let src_k = self.ease(&self.ease_out, t, LOGO_AT + 0.2, 0.8);
        let sources: Vec<Svgr> = if src_k <= 0.0 {
            Vec::new()
        } else if layout.sources.is_empty() && !g.footer.is_empty() {
            vec![fframes::svgr!(
                <text x={CX} y={SOURCE_Y + 26.0} text-anchor="middle" font-family={LEXEND} font-weight="400"
                    font-size={layout.footer_size} fill={TEXT_SOFT} opacity={src_k}>{g.footer.as_str()}</text>
            )]
        } else {
            layout
                .sources
                .iter()
                .filter_map(|p| match p {
                    SourcePart::Logo(file, pl) => logo_img(file, *pl, src_k, 0.0),
                    SourcePart::Text(text, x) => Some(fframes::svgr!(
                        <text x={*x} y={SOURCE_Y + 26.0} font-family={LEXEND} font-weight="400" font-size="21"
                            fill={TEXT_SOFT} opacity={src_k}>{text.as_str()}</text>
                    )),
                })
                .collect()
        };

        // --- Iso kuvake ja lämpötila ------------------------------------------------------------
        let big = layout.icon.filter(|_| t >= ICON_AT).map(|(cx, cy)| {
            let pop = self.spring(&self.spring_pop, t, ICON_AT);
            let o = self.ease(&self.ease_out, t, ICON_AT, 0.4);
            let icon = self.icon.map(|s| {
                let sc = BIG_ICON / 100.0 * (0.45 + 0.55 * pop);
                fframes::svgr!(
                    <g transform={format!("translate({cx:.2} {cy:.2}) scale({sc:.4})")}>{icons::icon(s, t)}</g>
                )
            });
            let count = self.ease(&self.ease_out, t, ICON_AT + 0.15, 0.9);
            let n = self.temp_steps.len();
            let step = ((count * n as f32) as usize).min(n.saturating_sub(1));
            let temp = self.temp_steps.get(step).map(|s| {
                let slide = 26.0 * (1.0 - self.spring(&self.spring_soft, t, ICON_AT + 0.1));
                fframes::svgr!(
                    <text x={layout.temp_x + slide} y={cy + layout.temp_size * 0.36} font-family={JOSEFIN}
                        font-weight="700" font-size={layout.temp_size} fill="#FFFFFF">{s.as_str()}</text>
                )
            });
            fframes::svgr!(<g opacity={o}>{icon}{temp}</g>)
        });

        let weather = layout.weather.filter(|_| t >= WEATHER_AT).map(|(b, size)| {
            let k = self.spring(&self.spring_soft, t, WEATHER_AT);
            let o = self.ease(&self.ease_out, t, WEATHER_AT, 0.4);
            fframes::svgr!(
                <text x={CX} y={b + 28.0 * (1.0 - k)} opacity={o} text-anchor="middle" font-family={LEXEND}
                    font-weight="400" font-size={size} fill="#FFFFFF">{g.weather.as_str()}</text>
            )
        });
        let day = lines(self, &layout.day, layout.day_size, "400", "#FFFFFF", t, DAY_AT, 0.14);

        // --- Kelin otsikko ja vinkki, sitten lista samaan kohtaan -------------------------------
        let swap = layout.list.is_some();
        let gone = if swap { self.ease(&self.ease_in, t, SWAP_AT, SWAP_OUT) } else { 0.0 };
        let case = (gone < 1.0 && t >= TITLE_AT).then(|| {
            let title = words(self, &layout.title, layout.title_size, "700", JOSEFIN, "#FFFFFF", t, TITLE_AT, 0.06);
            let sub = lines(self, &layout.sub, layout.sub_size, "600", accent, t, SUB_AT, 0.12);
            fframes::svgr!(
                <g opacity={1.0 - gone} transform={format!("translate(0 {:.2})", -26.0 * gone)}>{title}{sub}</g>
            )
        });
        let list = layout.list.as_ref().filter(|_| t >= LIST_AT).map(|l| {
            let ltitle: Vec<Svgr> = l
                .title
                .iter()
                .enumerate()
                .filter_map(|(i, line)| {
                    let s = LIST_AT + i as f32 * 0.1;
                    if t < s {
                        return None;
                    }
                    let k = self.spring(&self.spring_soft, t, s);
                    let o = self.ease(&self.ease_out, t, s, 0.4);
                    Some(fframes::svgr!(
                        <text x={CX} y={line.baseline + 30.0 * (1.0 - k)} opacity={o} text-anchor="middle"
                            font-family={JOSEFIN} font-weight="700" font-size={l.title_size} fill="#FFFFFF">{line.text.as_str()}</text>
                    ))
                })
                .collect();
            let first = LIST_AT + l.title.len() as f32 * 0.1 + 0.1;
            let closed = l.closed.as_ref().filter(|_| t >= first).map(|(c, b)| {
                let o = self.ease(&self.ease_out, t, first, 0.4);
                let k = self.spring(&self.spring_soft, t, first);
                fframes::svgr!(
                    <text x={CX} y={b + 24.0 * (1.0 - k)} opacity={o} text-anchor="middle" font-family={LEXEND}
                        font-weight="400" font-size={l.item_size} fill={TEXT_SOFT}>{c.as_str()}</text>
                )
            });
            let items_at = first + if l.closed.is_some() { 0.12 } else { 0.0 };
            let items: Vec<Svgr> = l
                .items
                .iter()
                .enumerate()
                .filter_map(|(i, (n, x, b, col))| {
                    let s = items_at + i as f32 * 0.08;
                    if t < s {
                        return None;
                    }
                    let k = self.spring(&self.spring_soft, t, s);
                    let o = self.ease(&self.ease_out, t, s, 0.35);
                    let (dx, dy) = match col {
                        -1 => (-36.0 * (1.0 - k), 0.0),
                        1 => (36.0 * (1.0 - k), 0.0),
                        _ => (0.0, 26.0 * (1.0 - k)),
                    };
                    Some(fframes::svgr!(
                        <text x={x + dx} y={b + dy} opacity={o} text-anchor="middle" font-family={LEXEND}
                            font-weight="400" font-size={l.item_size} fill="#FFFFFF">{n.as_str()}</text>
                    ))
                })
                .collect();
            fframes::svgr!(<g>{ltitle}{closed}{items}</g>)
        });

        let sun = self.sun_row(t, layout);
        let note = lines(self, &layout.note, layout.note_size, "600", "#FFFFFF", t, NOTE_AT, 0.12);
        let panel = self.panel(t);

        // --- Suotimet ja liukuvärit -----------------------------------------------------------
        let kblur = self.ease(&self.ease_out, t, BLUR_AT.0, BLUR_AT.1);
        let contrast = 1.0 + 0.30 * kblur;
        let intercept = 0.5 - 0.5 * contrast;
        let saturate = 1.0 + 0.25 * kblur;

        fframes::svgr!(
            <svg xmlns="http://www.w3.org/2000/svg" viewBox={format!("0 0 {WIDTH} {HEIGHT}")} width={WIDTH} height={HEIGHT}>
                <defs>
                    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0" stop-color="#122646" />
                        <stop offset="1" stop-color="#0A162C" />
                    </linearGradient>
                    <linearGradient id="shade" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0" stop-color="#0A0C0E" stop-opacity="0.74" />
                        <stop offset="0.75" stop-color="#0A0C0E" stop-opacity="0.34" />
                        <stop offset="0.8" stop-color="#0A0C0E" stop-opacity="0.36" />
                        <stop offset="1" stop-color="#0A0C0E" stop-opacity="0.8" />
                    </linearGradient>
                    <radialGradient id="sunglow" cx="0.5" cy="0.5" r="0.5">
                        <stop offset="0" stop-color="#FFCD00" stop-opacity="0.75" />
                        <stop offset="1" stop-color="#FFCD00" stop-opacity="0" />
                    </radialGradient>
                    <radialGradient id="sunlight" cx="0.5" cy="0.5" r="0.5">
                        <stop offset="0" stop-color="#FFE19E" stop-opacity="1" />
                        <stop offset="0.2" stop-color="#FFE19E" stop-opacity="0.49" />
                        <stop offset="0.4" stop-color="#FFE19E" stop-opacity="0.19" />
                        <stop offset="0.6" stop-color="#FFE19E" stop-opacity="0.05" />
                        <stop offset="1" stop-color="#FFE19E" stop-opacity="0" />
                    </radialGradient>
                    <radialGradient id="rayfadegrad" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="1300">
                        <stop offset="0" stop-color="#FFFFFF" />
                        <stop offset="1" stop-color="#000000" />
                    </radialGradient>
                    <mask id="rayfade" maskUnits="userSpaceOnUse" x="-1400" y="-1400" width="2800" height="2800">
                        <rect x="-1400" y="-1400" width="2800" height="2800" fill="url(#rayfadegrad)" />
                    </mask>
                    <filter id="rayblur" filterUnits="userSpaceOnUse" x="-1400" y="-1400" width="2800" height="2800">
                        <feGaussianBlur stdDeviation="14" />
                    </filter>
                    <filter id="cloudblur" filterUnits="userSpaceOnUse" x="-200" y="-400" width="1480" height="2400">
                        <feGaussianBlur stdDeviation="26" />
                    </filter>
                    <mask id="skymask" maskUnits="userSpaceOnUse" x="0" y="0" width={WIDTH} height={HEIGHT}>
                        {(!g.sky_mask.is_empty()).then(|| ctx.get_image(&g.sky_mask)).flatten().map(|img| fframes::svgr!(
                            <image href={img.href()} x="0" y="0" width={WIDTH} height={HEIGHT} />
                        ))}
                    </mask>
                    <filter id="bgblur" filterUnits="userSpaceOnUse" x="0" y="0" width={WIDTH} height={HEIGHT}
                        color-interpolation-filters="sRGB">
                        <feGaussianBlur stdDeviation={BLUR_MAX * kblur} />
                        <feComponentTransfer>
                            <feFuncR type="linear" slope={contrast} intercept={intercept} />
                            <feFuncG type="linear" slope={contrast} intercept={intercept} />
                            <feFuncB type="linear" slope={contrast} intercept={intercept} />
                        </feComponentTransfer>
                        <feColorMatrix type="saturate" values={saturate} />
                    </filter>
                    <filter id="ts" filterUnits="userSpaceOnUse" x="0" y="0" width={WIDTH} height={HEIGHT}>
                        <feDropShadow dx="0" dy="3" stdDeviation="4" flood-color="#000000" flood-opacity="0.6" />
                    </filter>
                </defs>
                {self.background(t, ctx)}
                {club}
                {course}
                {sources}
                <g filter="url(#ts)">
                    {big}
                    {weather}
                    {day}
                    {panel}
                    {case}
                    {list}
                    {sun}
                    {note}
                </g>
            </svg>
        )
    }
}
