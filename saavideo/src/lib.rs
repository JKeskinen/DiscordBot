//! Lakeus Disc Golfin sääennustevideo (viikko ja viikonloppu), 1080 × 1920, 15 s.
//!
//! Yksi jatkuva otos:
//! - 0–1,5 s   koko Etelä-Pohjanmaa piirtyy, kuntakeskusten nimet näkyviin
//! - 1,5–3,0 s zoom Ilmajoelle, muut kunnat himmenevät, Ilmajoen raja keltaiseksi
//! - 3,0–4,0 s Ilmajoen kylät yksi kerrallaan
//! - 4,0–4,8 s kotiradan nasta putoaa ja jää sykkimään
//! - 4,8 s –   kamera nostaa kartan ylös, päiväkortit ponnahtavat nastasta ruudukkoon,
//!   sitten paras heittopäivä ja sanonta. Loppu pysyy paikallaan luettavana.
pub mod data;
mod icons;
pub mod keli;

use data::{Forecast, Kind, MapData, Place, VILLAGES, project};
use fframes::{
    AudioMap, Color, Duration, FFramesContext, FontQuery, Frame, Svgr, Video,
    animation::{AnimationRuntime, Easing},
    include_media_dir,
};
use std::f32::consts::TAU;
use std::sync::OnceLock;

include_media_dir!(pub struct SaavideoMedia, "media");

pub const WIDTH: usize = 1080;
pub const HEIGHT: usize = 1920;
pub const SECONDS: f32 = 15.0;

const MAP_JSON: &str = include_str!("../kartta/etela-pohjanmaa.json");

// Brändi
const YELLOW: &str = "#FFCD00";
const MUNI: &str = "#1E3E68";
const MUNI_HI: &str = "#2A5A93";
const MUNI_DIM: &str = "#152B4B";
const BORDER: &str = "#7FB2E8";
const LAKE: &str = "#0D1F3B";
const NEIGHBOUR: &str = "#10233F";
const CARD: &str = "#0C1A32";
const TEXT_SOFT: &str = "#C9D6EA";
const TEXT_MUTED: &str = "#8EA3C2";
const HALO: &str = "#0A162C";
const JOSEFIN: &str = "Josefin Sans"; // JosefinSans-Bold.ttf, paino 700
const LEXEND: &str = "Lexend";

// Pystyalueet: 230 px ylhäällä ja 260 px alhaalla jäävät Instagramin käyttöliittymälle.
const SAFE_TOP: f32 = 230.0;
const SAFE_BOTTOM: f32 = HEIGHT as f32 - 260.0;
const MARGIN: f32 = 60.0;
const LOGO_TOP: f32 = SAFE_TOP + 6.0;
const LOGO_HEIGHT: f32 = 178.0;
/// Logon näkyvä alue kuvatiedostossa (2250 × 2251, läpinäkyvä reunus): y 874–1378.
/// Kuva piirretään kokonaisena, vain skaalattuna; näkyvä osa on LOGO_HEIGHT korkea.
const LOGO_FILE: (f32, f32, f32) = (2250.0, 874.0, 504.0);
const TITLE_BASELINE: f32 = 482.0;
const MAP_TOP: f32 = 508.0;
/// Kartan alareuna lopussa: tämän alapuolella ovat kortit.
const MAP_BOTTOM_FINAL: f32 = 902.0;

// Aikajana (s)
const T_ZOOM: (f32, f32) = (1.5, 3.0);
const T_VILLAGES: f32 = 3.0;
const T_PIN: f32 = 4.0;
const T_LIFT: (f32, f32) = (4.75, 5.45);
const T_CARDS: f32 = 4.8;
const CARD_STAGGER: f32 = 0.2;

#[derive(Clone, Copy, Debug)]
struct Camera {
    /// Kartan piste (karttayksiköissä), joka näkyy kohdassa x = 540, y = `sy`.
    cx: f32,
    cy: f32,
    /// Pikseliä karttayksikköä kohti.
    s: f32,
    sy: f32,
}

impl Camera {
    fn screen(&self, p: (f32, f32)) -> (f32, f32) {
        (WIDTH as f32 / 2.0 + (p.0 - self.cx) * self.s, self.sy + (p.1 - self.cy) * self.s)
    }
    fn transform(&self) -> String {
        format!(
            "translate({:.3} {:.3}) scale({:.5})",
            WIDTH as f32 / 2.0 - self.cx * self.s,
            self.sy - self.cy * self.s,
            self.s
        )
    }
}

#[derive(Clone, Copy, Debug)]
struct Rect {
    x: f32,
    y: f32,
    w: f32,
    h: f32,
}

impl Rect {
    fn overlap(&self, o: &Rect) -> f32 {
        let w = (self.x + self.w).min(o.x + o.w) - self.x.max(o.x);
        let h = (self.y + self.h).min(o.y + o.h) - self.y.max(o.y);
        if w > 0.0 && h > 0.0 { w * h } else { 0.0 }
    }
}

/// Nimen paikka pisteen suhteen.
#[derive(Clone, Copy, Debug)]
struct Label {
    dx: f32,
    dy: f32,
    anchor: &'static str,
}

#[derive(Debug)]
struct CardText {
    day: usize,
    temp: usize,
    wind: usize,
    weather: usize,
}

#[derive(Debug)]
struct Layout {
    title_size: usize,
    towns: Vec<Label>,
    villages: Vec<Label>,
    cards: Vec<CardText>,
    best_size: usize,
    saying: Vec<String>,
    saying_size: usize,
    sources_size: usize,
}

#[derive(Clone, Copy, Debug)]
struct CardGeom {
    w: f32,
    h: f32,
    rows_y: [f32; 2],
    gap: f32,
    per_row: usize,
    day: (f32, f32),     // baseline, koko
    icon: (f32, f32),    // keskipiste, koko
    temp: (f32, f32),
    wind: (f32, f32),
    weather: (f32, f32),
    radius: f32,
}

const WEEK: CardGeom = CardGeom {
    w: 228.0,
    h: 252.0,
    rows_y: [924.0, 1190.0],
    gap: 16.0,
    per_row: 4,
    day: (46.0, 34.0),
    icon: (106.0, 104.0),
    temp: (181.0, 30.0),
    wind: (211.0, 23.0),
    weather: (237.0, 23.0),
    radius: 22.0,
};

const WEEKEND: CardGeom = CardGeom {
    w: 306.0,
    h: 400.0,
    rows_y: [930.0, 930.0],
    gap: 21.0,
    per_row: 3,
    day: (66.0, 46.0),
    icon: (174.0, 170.0),
    temp: (290.0, 42.0),
    wind: (336.0, 29.0),
    weather: (374.0, 29.0),
    radius: 26.0,
};

pub struct SaavideoVideo {
    forecast: Forecast,
    map: MapData,
    /// Kunnat piirtymisjärjestyksessä (Ilmajoelta ulospäin): indeksi, järjestysnumero.
    muni_rank: Vec<usize>,
    ilmajoki: Option<usize>,
    villages: Vec<Place>,
    /// Kylien ilmestymisjärjestys: kaukaisin kotiradasta ensin, lähin viimeisenä.
    village_order: Vec<usize>,
    home: (f32, f32),
    cam_a: Camera,
    cam_b: Camera,
    cam_c: Camera,
    isobars: String,
    layout: OnceLock<Layout>,
    ease_out: AnimationRuntime,
    ease_in: AnimationRuntime,
    ease_in_out: AnimationRuntime,
    spring_soft: AnimationRuntime,
    spring_pop: AnimationRuntime,
    spring_bounce: AnimationRuntime,
}

impl std::fmt::Debug for SaavideoVideo {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("SaavideoVideo").field("title", &self.forecast.title).finish()
    }
}

fn isobar_paths() -> String {
    // Matalapaineen keskus vasemmalla alhaalla ruudun ulkopuolella: isobaarit ovat loivia kaaria.
    let (cx, cy) = (-260.0f32, 1580.0f32);
    let mut out = String::new();
    for k in 0..12 {
        let r0 = 360.0 + k as f32 * 185.0;
        let ph = k as f32 * 0.7;
        for i in 0..=180 {
            let a = i as f32 / 180.0 * TAU;
            let r = r0 * (1.0 + 0.045 * (3.0 * a + ph).sin() + 0.03 * (5.0 * a - ph * 1.3).sin());
            let (x, y) = (cx + r * a.cos(), cy + r * a.sin());
            out.push_str(&format!("{}{:.1},{:.1}", if i == 0 { "M" } else { "L" }, x, y));
        }
        out.push('Z');
    }
    out
}

impl SaavideoVideo {
    pub fn new(forecast: Forecast) -> Self {
        let map = MapData::parse(MAP_JSON);
        let ilmajoki = map.municipalities.iter().position(|m| m.name == "Ilmajoki");
        let home = project(forecast.home.0, forecast.home.1);

        let origin = ilmajoki.map(|i| map.municipalities[i].center).unwrap_or(home);
        let mut order: Vec<usize> = (0..map.municipalities.len()).collect();
        let dist = |p: (f32, f32), q: (f32, f32)| ((p.0 - q.0).powi(2) + (p.1 - q.1).powi(2)).sqrt();
        order.sort_by(|&a, &b| {
            dist(map.municipalities[a].center, origin)
                .total_cmp(&dist(map.municipalities[b].center, origin))
        });
        let mut muni_rank = vec![0; order.len()];
        for (rank, &i) in order.iter().enumerate() {
            muni_rank[i] = rank;
        }

        let villages: Vec<Place> = VILLAGES
            .iter()
            .map(|&(name, lon, lat)| Place { name: name.to_owned(), pos: project(lon, lat) })
            .collect();
        let mut village_order: Vec<usize> = (0..villages.len()).collect();
        village_order.sort_by(|&a, &b| dist(villages[b].pos, home).total_cmp(&dist(villages[a].pos, home)));

        // A: koko maakunta karttaikkunaan (y 520–1650).
        let (x0, y0, x1, y1) = map.bounds;
        let s_a = (980.0 / (x1 - x0)).min(1080.0 / (y1 - y0));
        let cam_a = Camera { cx: (x0 + x1) / 2.0, cy: (y0 + y1) / 2.0, s: s_a, sy: 1086.0 };

        // B: koko Ilmajoki ja kotirata isoon ikkunaan.
        let (bx0, by0, bx1, by1) = {
            let mut b = (home.0, home.1, home.0, home.1);
            for v in &villages {
                b = (b.0.min(v.pos.0), b.1.min(v.pos.1), b.2.max(v.pos.0), b.3.max(v.pos.1));
            }
            b
        };
        let cam_b = match ilmajoki {
            Some(_) => {
                // Ilmajoen ääriviivan rajat
                let (lon0, lat0, lon1, lat1) = (22.1515, 62.5983, 22.871, 62.8748);
                let (ax, ay) = project(lon0, lat1);
                let (bx, by) = project(lon1, lat0);
                let s = (900.0 / (bx - ax)).min(980.0 / (by - ay));
                Camera { cx: (ax + bx) / 2.0, cy: (ay + by) / 2.0, s, sy: 1070.0 }
            }
            None => Camera { cx: (bx0 + bx1) / 2.0, cy: (by0 + by1) / 2.0, s: 2700.0, sy: 1070.0 },
        };
        // C: kylät ja nasta kortteja varten jätetylle kaistalle (y 560–880).
        let s_c = (880.0 / (bx1 - bx0).max(1e-3)).min(250.0 / (by1 - by0).max(1e-3)).min(cam_b.s);
        let cam_c = Camera { cx: (bx0 + bx1) / 2.0, cy: (by0 + by1) / 2.0, s: s_c, sy: 724.0 };

        let rt = |e: Easing| AnimationRuntime::new(1.0, &e);
        let spring = |m, k, d| AnimationRuntime::new(10.0, &Easing::Spring { mass: m, stiffness: k, damping: d });
        SaavideoVideo {
            forecast,
            map,
            muni_rank,
            ilmajoki,
            villages,
            village_order,
            home,
            cam_a,
            cam_b,
            cam_c,
            isobars: isobar_paths(),
            layout: OnceLock::new(),
            ease_out: rt(Easing::EaseOut),
            ease_in: rt(Easing::EaseIn),
            ease_in_out: rt(Easing::EaseInOut),
            spring_soft: spring(1.0, 150.0, 18.0),
            spring_pop: spring(1.0, 170.0, 16.0),
            spring_bounce: spring(1.0, 240.0, 11.0),
        }
    }

    /// 0 → 1 välillä start..start + dur annetulla käyrällä.
    fn ease(&self, rt: &AnimationRuntime, t: f32, start: f32, dur: f32) -> f32 {
        let x = ((t - start) / dur).clamp(0.0, 1.0);
        rt.solve(&x).clamp(0.0, 1.0)
    }

    /// Jousi: 0 ennen alkua, sitten kohti 1:tä (voi ylittää hieman).
    fn spring(&self, rt: &AnimationRuntime, t: f32, start: f32) -> f32 {
        if t <= start { 0.0 } else if t - start > 3.0 { 1.0 } else { rt.solve(&(t - start)) }
    }

    fn camera(&self, t: f32) -> Camera {
        let (a, b, c) = (self.cam_a, self.cam_b, self.cam_c);
        if t < T_LIFT.0 {
            let k = self.ease(&self.ease_in_out, t, T_ZOOM.0, T_ZOOM.1 - T_ZOOM.0);
            // Zoomaus logaritmisesti; keskipiste kulkee niin, että liike näyttää suoralta.
            let s = a.s * (b.s / a.s).powf(k);
            let u = if (1.0 / b.s - 1.0 / a.s).abs() > 1e-9 {
                (1.0 / s - 1.0 / a.s) / (1.0 / b.s - 1.0 / a.s)
            } else {
                k
            };
            Camera {
                cx: a.cx + (b.cx - a.cx) * u,
                cy: a.cy + (b.cy - a.cy) * u,
                s,
                sy: a.sy + (b.sy - a.sy) * k,
            }
        } else {
            let k = self.ease(&self.ease_in_out, t, T_LIFT.0, T_LIFT.1 - T_LIFT.0);
            Camera {
                cx: b.cx + (c.cx - b.cx) * k,
                cy: b.cy + (c.cy - b.cy) * k,
                s: b.s * (c.s / b.s).powf(k),
                sy: b.sy + (c.sy - b.sy) * k,
            }
        }
    }

    fn geom(&self) -> CardGeom {
        if self.forecast.kind == Kind::Viikko { WEEK } else { WEEKEND }
    }

    /// Korttien vasemmat yläkulmat. Vajaa viimeinen rivi keskitetään.
    fn card_slots(&self) -> Vec<(f32, f32)> {
        let g = self.geom();
        let n = self.forecast.days.len();
        let mut out = Vec::with_capacity(n);
        for i in 0..n {
            let row = i / g.per_row;
            let in_row = (n - row * g.per_row).min(g.per_row);
            let col = i % g.per_row;
            let row_w = in_row as f32 * g.w + (in_row as f32 - 1.0) * g.gap;
            let x0 = (WIDTH as f32 - row_w) / 2.0;
            let mut y = g.rows_y[row.min(1)];
            if self.forecast.kind == Kind::Viikko && n <= 4 {
                // Yksi rivi: keskitetään kahden rivin alueelle.
                y = (g.rows_y[0] + g.rows_y[1]) / 2.0;
            }
            out.push((x0 + col as f32 * (g.w + g.gap), y));
        }
        out
    }

    /// Paras heittopäivä, sanonta ja niiden yläreuna korttien alla.
    fn text_top(&self) -> f32 {
        let g = self.geom();
        let n = self.forecast.days.len();
        let rows = n.div_ceil(g.per_row);
        if self.forecast.kind == Kind::Viikko && n <= 4 {
            (g.rows_y[0] + g.rows_y[1]) / 2.0 + g.h
        } else {
            g.rows_y[rows.clamp(1, 2) - 1] + g.h
        }
    }

    fn layout<'a>(&'a self, frame: &mut Frame, ctx: &FFramesContext<'a, '_>) -> &'a Layout {
        if let Some(l) = self.layout.get() {
            return l;
        }
        let layout = self.compute_layout(frame, ctx);
        self.layout.get_or_init(|| layout)
    }

    fn compute_layout<'a>(&'a self, frame: &mut Frame, ctx: &FFramesContext<'a, '_>) -> Layout {
        let frame = &mut *frame;
        macro_rules! width {
            ($family:expr, $weight:expr, $size:expr, $text:expr) => {
                text_width(frame, ctx, $family, $weight, $size, $text)
            };
        }
        macro_rules! fit {
            ($family:expr, $weight:expr, $text:expr, $max_w:expr, $start:expr, $min:expr) => {{
                let mut size: usize = $start;
                while size > $min && width!($family, $weight, size, $text) > $max_w {
                    size -= 1;
                }
                size
            }};
        }
        let f = &self.forecast;
        let title_size = fit!(JOSEFIN, 700, &f.title, WIDTH as f32 - 2.0 * MARGIN, 60, 30);

        let g = self.geom();
        let inner = g.w - 26.0;
        let cards = f
            .days
            .iter()
            .map(|d| CardText {
                day: fit!(JOSEFIN, 700, &d.label, inner, g.day.1 as usize, 18),
                temp: fit!(LEXEND, 600, &d.temp, inner, g.temp.1 as usize, 16),
                wind: fit!(LEXEND, 400, &d.wind, inner, g.wind.1 as usize, 15),
                weather: fit!(LEXEND, 400, &d.weather, inner, g.weather.1 as usize, 15),
            })
            .collect();

        let text_w = WIDTH as f32 - 2.0 * MARGIN;
        let best_size = fit!(JOSEFIN, 700, &f.best, text_w, if f.kind == Kind::Viikko { 38 } else { 44 }, 24);

        // Sanonta: rivitetään sanoittain ja pienennetään, kunnes se mahtuu alueeseensa.
        let (saying_top, _) = self.saying_area(best_size);
        // Viimeisen rivin perusviiva jää lähderivin yläpuolelle.
        let max_h = SAFE_BOTTOM - 34.0 - saying_top;
        let words: Vec<&'a str> = f.saying.split_whitespace().collect();
        let mut saying_size = if f.kind == Kind::Viikko { 28 } else { 32 };
        let mut saying = Vec::new();
        while !words.is_empty() {
            let space = width!(LEXEND, 400, saying_size, "a a") - width!(LEXEND, 400, saying_size, "aa");
            let mut lines: Vec<String> = Vec::new();
            let mut cur = String::new();
            let mut cur_w = 0.0;
            for w in &words {
                let ww = width!(LEXEND, 400, saying_size, w);
                if !cur.is_empty() && cur_w + space + ww > text_w {
                    lines.push(std::mem::take(&mut cur));
                    cur_w = 0.0;
                }
                if !cur.is_empty() {
                    cur.push(' ');
                    cur_w += space;
                }
                cur.push_str(w);
                cur_w += ww;
            }
            lines.push(cur);
            let h = (lines.len() as f32 - 1.0) * saying_size as f32 * 1.28;
            saying = lines;
            if h <= max_h || saying_size <= 21 {
                break;
            }
            saying_size -= 1;
        }
        let sources_size = fit!(LEXEND, 400, &f.sources, text_w, 20, 12);

        // Nimien paikat: kuntakeskukset kameralla A, kylät kameralla C.
        let town_pts: Vec<(f32, f32)> = self.map.towns.iter().map(|t| self.cam_a.screen(t.pos)).collect();
        let town_w: Vec<f32> = self.map.towns.iter().map(|t| width!(LEXEND, 400, 22, &t.name)).collect();
        let towns = place_labels(&[(&town_pts, Rect { x: 30.0, y: 520.0, w: 1020.0, h: 1120.0 })], &town_w, 22.0, &[]);

        // Kylien nimet näkyvät sekä kameralla B (3,0–4,75 s) että C: paikan on sovittava kumpaankin.
        let vill_pts: Vec<(f32, f32)> = self.villages.iter().map(|v| self.cam_c.screen(v.pos)).collect();
        let vill_pts_b: Vec<(f32, f32)> = self.villages.iter().map(|v| self.cam_b.screen(v.pos)).collect();
        let vill_w: Vec<f32> = self.villages.iter().map(|v| width!(LEXEND, 400, 24, &v.name)).collect();
        let (hx, hy) = self.cam_c.screen(self.home);
        let pin = Rect { x: hx - 22.0, y: hy - 62.0, w: 44.0, h: 66.0 };
        let villages = place_labels(
            &[
                (&vill_pts, Rect { x: 30.0, y: MAP_TOP + 40.0, w: 1020.0, h: MAP_BOTTOM_FINAL - MAP_TOP - 60.0 }),
                (&vill_pts_b, Rect { x: 30.0, y: 560.0, w: 1020.0, h: 1060.0 }),
            ],
            &vill_w,
            24.0,
            &[pin],
        );

        Layout { title_size, towns, villages, cards, best_size, saying, saying_size, sources_size }
    }

    /// Sanonnan ensimmäisen rivin perusviiva ja paras heittopäivä -rivin perusviiva.
    fn saying_area(&self, best_size: usize) -> (f32, f32) {
        let top = self.text_top();
        let best_baseline = top + 22.0 + best_size as f32 * 0.8;
        let saying_size = if self.forecast.kind == Kind::Viikko { 28.0 } else { 32.0 };
        if self.forecast.best.is_empty() {
            (top + 24.0 + saying_size * 0.8, best_baseline)
        } else {
            (best_baseline + 12.0 + saying_size, best_baseline)
        }
    }
}

/// Kahden #RRGGBB-värin sekoitus.
pub(crate) fn mix(a: &str, b: &str, k: f32) -> String {
    let c = |s: &str, i: usize| u8::from_str_radix(&s[1 + 2 * i..3 + 2 * i], 16).unwrap_or(0) as f32;
    let k = k.clamp(0.0, 1.0);
    let ch = |i| (c(a, i) + (c(b, i) - c(a, i)) * k).round() as u8;
    format!("#{:02X}{:02X}{:02X}", ch(0), ch(1), ch(2))
}

pub(crate) fn text_width<'a>(frame: &mut Frame, ctx: &FFramesContext<'a, '_>, family: &'static str, weight: u16, size: usize, text: &'a str) -> f32 {
    let font = FontQuery { family, size, weight, ..Default::default() };
    frame
        .text_width(ctx, font, text)
        .map(|w| w as f32)
        .unwrap_or(text.chars().count() as f32 * size as f32 * 0.55)
}

/// Ahne nimien sijoittelu: oikealle, vasemmalle, ylös tai alas, ensimmäinen vapaa paikka.
/// `views`: samat pisteet eri kameroilla (ensimmäinen on lopullinen); esteet koskevat ensimmäistä.
fn place_labels(views: &[(&[(f32, f32)], Rect)], widths: &[f32], size: f32, obstacles: &[Rect]) -> Vec<Label> {
    let h = size * 0.95;
    let mut taken: Vec<Vec<Rect>> = views
        .iter()
        .enumerate()
        .map(|(v, (pts, _))| {
            let mut t: Vec<Rect> = if v == 0 { obstacles.to_vec() } else { Vec::new() };
            t.extend(pts.iter().map(|&(x, y)| Rect { x: x - 7.0, y: y - 7.0, w: 14.0, h: 14.0 }));
            t
        })
        .collect();
    let cands = |x: f32, y: f32, w: f32| {
        [
            (Label { dx: 12.0, dy: size * 0.34, anchor: "start" }, Rect { x: x + 10.0, y: y - h / 2.0, w, h }),
            (Label { dx: -12.0, dy: size * 0.34, anchor: "end" }, Rect { x: x - 10.0 - w, y: y - h / 2.0, w, h }),
            (Label { dx: 0.0, dy: -13.0, anchor: "middle" }, Rect { x: x - w / 2.0, y: y - 12.0 - h, w, h }),
            (Label { dx: 0.0, dy: 12.0 + size * 0.75, anchor: "middle" }, Rect { x: x - w / 2.0, y: y + 10.0, w, h }),
        ]
    };
    let mut out = Vec::with_capacity(widths.len());
    for i in 0..widths.len() {
        let mut best = (f32::MAX, 0usize);
        for c in 0..4 {
            let mut s = c as f32 * 0.01;
            for (v, (pts, bounds)) in views.iter().enumerate() {
                let (x, y) = pts[i];
                let r = cands(x, y, widths[i])[c].1;
                s += taken[v].iter().map(|t| t.overlap(&r)).sum::<f32>();
                if r.x < bounds.x || r.x + r.w > bounds.x + bounds.w || r.y < bounds.y || r.y + r.h > bounds.y + bounds.h {
                    s += 1e6;
                }
            }
            if s < best.0 {
                best = (s, c);
            }
        }
        for (v, (pts, _)) in views.iter().enumerate() {
            let (x, y) = pts[i];
            taken[v].push(cands(x, y, widths[i])[best.1].1);
        }
        let (x, y) = views[0].0[i];
        out.push(cands(x, y, widths[i])[best.1].0);
    }
    out
}

impl Video for SaavideoVideo {
    const FPS: usize = 30;
    const WIDTH: usize = WIDTH;
    const HEIGHT: usize = HEIGHT;
    const BACKGROUND_COLOR: Color = Color::BLACK;

    fn duration(&self) -> Duration<'_> {
        Duration::Seconds(SECONDS)
    }

    fn audio(&self) -> AudioMap<'_> {
        AudioMap::none()
    }

    fn render_frame<'a>(&'a self, mut frame: Frame, ctx: &FFramesContext<'a, '_>) -> Svgr<'a> {
        let t = frame.seconds();
        let layout = self.layout(&mut frame, ctx);
        let cam = self.camera(t);
        let f = &self.forecast;

        // --- Tausta ja painekäyrät ------------------------------------------------------
        let iso_rot = -t * 0.35;
        let background = fframes::svgr!(
            <g>
                <rect width={WIDTH} height={HEIGHT} fill="url(#bg)" />
                <path d={self.isobars.as_str()} transform={format!("rotate({iso_rot:.3} -260 1580)")}
                    fill="none" stroke="#A9D2FF" stroke-opacity="0.15" stroke-width="2.4" />
            </g>
        );

        // --- Kartta ------------------------------------------------------------------
        let px = 1.0 / cam.s; // yksi kuvapiste karttayksiköissä
        let zoom = self.ease(&self.ease_in_out, t, T_ZOOM.0, 1.0);
        let munis: Vec<Svgr> = self
            .map
            .municipalities
            .iter()
            .enumerate()
            .map(|(i, m)| {
                let start = self.muni_rank[i] as f32 * 0.05;
                let k = self.ease(&self.ease_out, t, start, 0.4);
                let sc = 0.9 + 0.1 * k;
                let is_home = Some(i) == self.ilmajoki;
                // Himmennys värillä eikä läpinäkyvyydellä: hehku ei saa kuultaa läpi.
                let fill = if is_home { mix(MUNI, MUNI_HI, zoom) } else { mix(MUNI, MUNI_DIM, zoom) };
                let border_o = if is_home { 0.55 } else { 0.55 - 0.3 * zoom };
                let (cx, cy) = m.center;
                fframes::svgr!(
                    <g opacity={k}
                        transform={format!("translate({:.5} {:.5}) scale({sc:.4})", cx * (1.0 - sc), cy * (1.0 - sc))}>
                        <path d={m.path.as_str()} fill={fill} 
                            stroke={BORDER} stroke-opacity={border_o} stroke-width={1.3 * px} stroke-linejoin="round" />
                    </g>
                )
            })
            .collect();
        let highlight = self.ilmajoki.map(|i| {
            let m = &self.map.municipalities[i];
            let k = self.ease(&self.ease_in_out, t, 1.7, 1.1);
            fframes::svgr!(
                <path d={m.path.as_str()} fill="none" stroke={YELLOW} stroke-width={4.5 * px}
                    stroke-linejoin="round" stroke-linecap="round"
                    stroke-dasharray={format!("{:.5} {:.5}", m.length, m.length)}
                    stroke-dashoffset={m.length * (1.0 - k)} opacity={if k > 0.0 { 1.0 } else { 0.0 }} />
            )
        });
        let glow_o = 0.55 * self.ease(&self.ease_out, t, 0.5, 0.8) * (1.0 - zoom);
        let map_geo = fframes::svgr!(
            <g transform={cam.transform()}>
                <path d={self.map.neighbours.as_str()} fill={NEIGHBOUR} stroke={BORDER} stroke-opacity="0.18"
                    stroke-width={1.0 * px} opacity={self.ease(&self.ease_out, t, 0.0, 0.5)} />
                <path d={self.map.province.as_str()} fill="none" stroke={YELLOW} stroke-width={14.0 * px} stroke-linejoin="round" opacity={glow_o} filter="url(#glow)" />
                {munis}
                <path d={self.map.lakes.as_str()} fill={LAKE} opacity={self.ease(&self.ease_out, t, 0.5, 0.5)} />
                {highlight}
            </g>
        );

        // Kuntakeskukset: esiin kuntien mukana, pois zoomin alussa.
        let town_out = 1.0 - self.ease(&self.ease_in, t, T_ZOOM.0, 0.3);
        let towns: Vec<Svgr> = if town_out <= 0.0 {
            Vec::new()
        } else {
            self.map
                .towns
                .iter()
                .enumerate()
                .map(|(i, town)| {
                    let rank = self
                        .map
                        .municipalities
                        .iter()
                        .position(|m| m.name == town.name)
                        .map(|j| self.muni_rank[j])
                        .unwrap_or(i);
                    let k = self.ease(&self.ease_out, t, 0.3 + rank as f32 * 0.045, 0.3);
                    let (x, y) = cam.screen(town.pos);
                    let l = layout.towns[i];
                    fframes::svgr!(
                        <g opacity={k * town_out}>
                            <circle cx={x} cy={y} r="3.6" fill="#FFFFFF" />
                            <text x={x + l.dx} y={y + l.dy - 6.0 * (1.0 - k)} text-anchor={l.anchor}
                                font-family={LEXEND} font-weight="400" font-size="22" fill="#FFFFFF" fill-opacity="0.9"
                                stroke={HALO} stroke-width="4" stroke-opacity="0.75" paint-order="stroke" stroke-linejoin="round">
                                {town.name.as_str()}
                            </text>
                        </g>
                    )
                })
                .collect()
        };

        // Kylät
        let n_v = self.villages.len().max(1) as f32;
        let v_step = (0.85 / n_v).min(0.11);
        let villages: Vec<Svgr> = self
            .village_order
            .iter()
            .enumerate()
            .filter_map(|(k, &i)| {
                let start = T_VILLAGES + k as f32 * v_step;
                if t < start {
                    return None;
                }
                let v = &self.villages[i];
                let pop = self.spring(&self.spring_pop, t, start);
                let fade = self.ease(&self.ease_out, t, start + 0.04, 0.25);
                let (x, y) = cam.screen(v.pos);
                let l = layout.villages[i];
                let slide = if l.anchor == "start" { -8.0 } else if l.anchor == "end" { 8.0 } else { 0.0 };
                Some(fframes::svgr!(
                    <g>
                        <circle cx={x} cy={y} r={(5.5 * pop).max(0.5)} fill="#FFFFFF" stroke={HALO} stroke-width="2" />
                        <text x={x + l.dx + slide * (1.0 - fade)} y={y + l.dy} text-anchor={l.anchor} opacity={fade}
                            font-family={LEXEND} font-weight="400" font-size="24" fill="#FFFFFF"
                            stroke={HALO} stroke-width="5" stroke-opacity="0.8" paint-order="stroke" stroke-linejoin="round">
                            {v.name.as_str()}
                        </text>
                    </g>
                ))
            })
            .collect();

        // Kartan näkyvä alue: ylhäältä aina otsikon alta, alhaalta nousee korttien tieltä.
        let lift = self.ease(&self.ease_in_out, t, T_LIFT.0, T_LIFT.1 - T_LIFT.0);
        let bottom = 1650.0 + (MAP_BOTTOM_FINAL - 1650.0) * lift;
        let h = HEIGHT as f32;
        let stops = [MAP_TOP / h, (MAP_TOP + 50.0) / h, (bottom - 44.0) / h, bottom / h];

        // --- Nasta -------------------------------------------------------------------
        let pin = (t >= T_PIN).then(|| {
            let (x, y) = cam.screen(self.home);
            let drop = self.spring(&self.spring_bounce, t, T_PIN);
            let lift_px = 260.0 * (1.0 - drop);
            let appear = self.ease(&self.ease_out, t, T_PIN, 0.12);
            let land = self.ease(&self.ease_out, t, T_PIN, 0.3);
            let rings: Vec<Svgr> = (0..2)
                .filter_map(|r| {
                    let t0 = T_PIN + 0.4 + r as f32 * 0.8;
                    if t < t0 {
                        return None;
                    }
                    let p = ((t - t0) / 1.6).fract();
                    Some(fframes::svgr!(
                        <ellipse cx={x} cy={y} rx={6.0 + 44.0 * p} ry={(6.0 + 44.0 * p) * 0.42}
                            fill="none" stroke={YELLOW} stroke-width="3" opacity={0.85 * (1.0 - p)} />
                    ))
                })
                .collect();
            fframes::svgr!(
                <g opacity={appear}>
                    {rings}
                    <ellipse cx={x} cy={y} rx={13.0 * (0.4 + 0.6 * land)} ry="4.5" fill="#000000" opacity={0.4 * land} />
                    <g transform={format!("translate({x:.2} {:.2})", y - lift_px)}>
                        <path d="M0,0 C-5,-12 -19,-22 -19,-38 A19,19 0 1 1 19,-38 C19,-22 5,-12 0,0 Z"
                            fill={YELLOW} stroke={HALO} stroke-width="2" />
                        <circle cx="0" cy="-38" r="7.5" fill={HALO} />
                    </g>
                </g>
            )
        });
        let pin_head = {
            let (x, y) = cam.screen(self.home);
            (x, y - 38.0)
        };

        // --- Kortit --------------------------------------------------------------------
        let g = self.geom();
        let slots = self.card_slots();
        // Myöhemmät kortit piirretään alle, jolloin lennossa oleva kortti liukuu valmiiden alta.
        let cards: Vec<Svgr> = f
            .days
            .iter()
            .enumerate()
            .rev()
            .filter_map(|(i, d)| {
                let start = T_CARDS + i as f32 * CARD_STAGGER;
                if t < start {
                    return None;
                }
                let p = self.spring(&self.spring_soft, t, start);
                let appear = self.ease(&self.ease_out, t, start, 0.14);
                let (sx, sy) = slots[i];
                let (tx, ty) = (sx + g.w / 2.0, sy + g.h / 2.0);
                let x = pin_head.0 + (tx - pin_head.0) * p;
                let y = pin_head.1 + (ty - pin_head.1) * p;
                let sc = (0.1 + 0.9 * p).max(0.05);
                let ct = &layout.cards[i];
                let (w, h) = (g.w, g.h);
                let top = -h / 2.0;
                let icon_scale = g.icon.1 / 100.0;
                let icon_t = t + i as f32 * 0.37;
                Some(fframes::svgr!(
                    <g transform={format!("translate({x:.2} {y:.2}) scale({sc:.4})")} opacity={appear}>
                        <rect x={-w / 2.0} y={top} width={w} height={h} rx={g.radius}
                            fill={CARD} fill-opacity="0.9" stroke={YELLOW} stroke-width="2" stroke-opacity="0.9" />
                        <text x="0" y={top + g.day.0} text-anchor="middle" font-family={JOSEFIN} font-weight="700"
                            font-size={ct.day} fill={YELLOW}>{d.label.as_str()}</text>
                        <g transform={format!("translate(0 {:.2}) scale({icon_scale:.4})", top + g.icon.0)}>
                            {icons::icon(d.symbol, icon_t)}
                        </g>
                        <text x="0" y={top + g.temp.0} text-anchor="middle" font-family={LEXEND} font-weight="600"
                            font-size={ct.temp} fill="#FFFFFF">{d.temp.as_str()}</text>
                        <text x="0" y={top + g.wind.0} text-anchor="middle" font-family={LEXEND} font-weight="400"
                            font-size={ct.wind} fill={TEXT_SOFT}>{d.wind.as_str()}</text>
                        <text x="0" y={top + g.weather.0} text-anchor="middle" font-family={LEXEND} font-weight="400"
                            font-size={ct.weather} fill={TEXT_SOFT}>{d.weather.as_str()}</text>
                    </g>
                ))
            })
            .collect();

        // --- Paras heittopäivä ja sanonta ---------------------------------------------
        let last_card = T_CARDS + (f.days.len().max(1) - 1) as f32 * CARD_STAGGER;
        let t_best = last_card + 0.45;
        let t_saying = if f.best.is_empty() { t_best } else { t_best + 0.3 };
        let (saying_y, best_y) = self.saying_area(layout.best_size);
        let best = (!f.best.is_empty() && t >= t_best).then(|| {
            let k = self.spring(&self.spring_soft, t, t_best);
            let o = self.ease(&self.ease_out, t, t_best, 0.3);
            fframes::svgr!(
                <text x={WIDTH as f32 / 2.0} y={best_y + 26.0 * (1.0 - k)} opacity={o} text-anchor="middle"
                    font-family={JOSEFIN} font-weight="700" font-size={layout.best_size} fill={YELLOW}>
                    {f.best.as_str()}
                </text>
            )
        });
        let saying = (!layout.saying.is_empty() && !f.saying.is_empty() && t >= t_saying).then(|| {
            let k = self.spring(&self.spring_soft, t, t_saying);
            let o = self.ease(&self.ease_out, t, t_saying, 0.35);
            let lh = layout.saying_size as f32 * 1.28;
            let lines: Vec<Svgr> = layout
                .saying
                .iter()
                .enumerate()
                .map(|(i, line)| {
                    fframes::svgr!(
                        <text x={WIDTH as f32 / 2.0} y={saying_y + i as f32 * lh} text-anchor="middle"
                            font-family={LEXEND} font-weight="400" font-size={layout.saying_size} fill="#FFFFFF" fill-opacity="0.88">
                            {line.as_str()}
                        </text>
                    )
                })
                .collect();
            fframes::svgr!(
                <g opacity={o} transform={format!("translate(0 {:.2})", 20.0 * (1.0 - k))}>{lines}</g>
            )
        });

        // --- Ylä- ja alareuna ------------------------------------------------------------
        let logo = ctx.get_image("ahonkyla-logo.png").map(|img| {
            let scale = LOGO_HEIGHT / LOGO_FILE.2;
            let size = LOGO_FILE.0 * scale;
            fframes::svgr!(
                <image href={img.href()} x={(WIDTH as f32 - size) / 2.0} y={LOGO_TOP - LOGO_FILE.1 * scale}
                    width={size} height={size} />
            )
        });
        let sources = (!f.sources.is_empty()).then(|| {
            fframes::svgr!(
                <text x={WIDTH as f32 / 2.0} y={SAFE_BOTTOM - 8.0} text-anchor="middle" font-family={LEXEND}
                    font-weight="400" font-size={layout.sources_size} fill={TEXT_MUTED}>
                    {f.sources.as_str()}
                </text>
            )
        });

        fframes::svgr!(
            <svg xmlns="http://www.w3.org/2000/svg" viewBox={format!("0 0 {WIDTH} {HEIGHT}")} width={WIDTH} height={HEIGHT}>
                <defs>
                    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0" stop-color="#122646" />
                        <stop offset="1" stop-color="#0A162C" />
                    </linearGradient>
                    <radialGradient id="sunglow" cx="0.5" cy="0.5" r="0.5">
                        <stop offset="0" stop-color="#FFCD00" stop-opacity="0.75" />
                        <stop offset="1" stop-color="#FFCD00" stop-opacity="0" />
                    </radialGradient>
                    <filter id="glow" x="-0.2" y="-0.2" width="1.4" height="1.4">
                        <feGaussianBlur stdDeviation={12.0 * px} />
                    </filter>
                    <linearGradient id="mapfade" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2={HEIGHT}>
                        <stop offset={stops[0]} stop-color="#000000" />
                        <stop offset={stops[1]} stop-color="#FFFFFF" />
                        <stop offset={stops[2]} stop-color="#FFFFFF" />
                        <stop offset={stops[3]} stop-color="#000000" />
                    </linearGradient>
                    <mask id="mapmask" maskUnits="userSpaceOnUse" x="0" y="0" width={WIDTH} height={HEIGHT}>
                        <rect width={WIDTH} height={HEIGHT} fill="url(#mapfade)" />
                    </mask>
                </defs>
                {background}
                <g mask="url(#mapmask)">
                    {map_geo}
                    {towns}
                    {villages}
                </g>
                {pin}
                {cards}
                {best}
                {saying}
                {sources}
                {logo}
                <text x={WIDTH as f32 / 2.0} y={TITLE_BASELINE} text-anchor="middle" font-family={JOSEFIN}
                    font-weight="700" font-size={layout.title_size} fill="#FFFFFF">
                    {f.title.as_str()}
                </text>
            </svg>
        )
    }
}

/// Ohjelman videot: sääennuste (viikko/viikonloppu) tai kelitervehdys. Syötteen `kind` valitsee.
#[derive(Debug)]
pub enum AnyVideo {
    Ennuste(Box<SaavideoVideo>),
    Keli(Box<keli::KeliVideo>),
}

impl Video for AnyVideo {
    const FPS: usize = 30;
    const WIDTH: usize = WIDTH;
    const HEIGHT: usize = HEIGHT;
    const BACKGROUND_COLOR: Color = Color::BLACK;

    fn duration(&self) -> Duration<'_> {
        Duration::Seconds(SECONDS)
    }

    fn audio(&self) -> AudioMap<'_> {
        AudioMap::none()
    }

    fn render_frame<'a>(&'a self, frame: Frame, ctx: &FFramesContext<'a, '_>) -> Svgr<'a> {
        match self {
            AnyVideo::Ennuste(v) => v.render_frame(frame, ctx),
            AnyVideo::Keli(v) => v.render(frame, ctx),
        }
    }
}
