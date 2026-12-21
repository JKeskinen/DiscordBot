//! Animoidut sääkuvakkeet. Jokainen piirretään 100 × 100 -laatikkoon, jonka keskipiste on
//! origossa; kortti siirtää ja skaalaa sen paikalleen. `t` on aika sekunteina.
use crate::data::Symbol;
use fframes::Svgr;
use std::f32::consts::TAU;

const SUN: &str = "#FFCD00";
const CLOUD: &str = "#E3EBF5";
const CLOUD_BACK: &str = "#8EA4C2";
const CLOUD_DARK: &str = "#7B8AA3";
const RAIN: &str = "#6EC6FF";
const SNOW: &str = "#FFFFFF";

/// Pilvi: kolme ympyrää ja suorakaide, pohja tasainen kohdassa y = 18.
fn cloud<'a>(dx: f32, dy: f32, scale: f32, fill: &'static str) -> Svgr<'a> {
    fframes::svgr!(
        <g transform={format!("translate({dx:.2} {dy:.2}) scale({scale:.3})")} fill={fill}>
            <circle cx="-17" cy="5" r="13" />
            <circle cx="1" cy="-6" r="19" />
            <circle cx="19" cy="4" r="14" />
            <rect x="-17" y="4" width="36" height="14" />
        </g>
    )
}

fn sun<'a>(dx: f32, dy: f32, scale: f32, t: f32) -> Svgr<'a> {
    // Säteet kiertävät hitaasti, hehku sykkii kevyesti.
    let pulse = 0.5 + 0.5 * (t * TAU / 2.4).sin();
    let glow_r = 34.0 + 5.0 * pulse;
    let rot = t * 18.0;
    let rays: Vec<Svgr> = (0..8)
        .map(|i| {
            let a = (i as f32) * TAU / 8.0;
            let (s, c) = a.sin_cos();
            fframes::svgr!(
                <line x1={c * 27.0} y1={s * 27.0} x2={c * 37.0} y2={s * 37.0}
                    stroke={SUN} stroke-width="5" stroke-linecap="round" />
            )
        })
        .collect();
    fframes::svgr!(
        <g transform={format!("translate({dx:.2} {dy:.2}) scale({scale:.3})")}>
            <circle r={glow_r} fill="url(#sunglow)" opacity={0.55 + 0.25 * pulse} />
            <g transform={format!("rotate({rot:.2})")}>{rays}</g>
            <circle r="19" fill={SUN} />
        </g>
    )
}

/// Putoavat pisarat. `n` kappaletta, `x0..` sijainnit, faasierot.
fn drops<'a>(t: f32, xs: &[f32], speed: f32, color: &'static str) -> Vec<Svgr<'a>> {
    xs.iter()
        .enumerate()
        .map(|(i, &x)| {
            let p = (t * speed + i as f32 * 0.37).fract();
            let y = 8.0 + p * 36.0;
            let o = (1.0 - p).min(p * 5.0).min(1.0);
            fframes::svgr!(
                <line x1={x + 0.25 * (y - 8.0)} y1={y} x2={x + 0.25 * (y - 8.0) - 2.5} y2={y + 9.0}
                    stroke={color} stroke-width="4" stroke-linecap="round" opacity={o} />
            )
        })
        .collect()
}

fn flake<'a>(x: f32, y: f32, r: f32, rot: f32, opacity: f32) -> Svgr<'a> {
    let arms: Vec<Svgr> = (0..3)
        .map(|i| {
            let a = rot + i as f32 * TAU / 6.0;
            let (s, c) = a.sin_cos();
            fframes::svgr!(
                <line x1={x - c * r} y1={y - s * r} x2={x + c * r} y2={y + s * r}
                    stroke={SNOW} stroke-width="2.6" stroke-linecap="round" />
            )
        })
        .collect();
    fframes::svgr!(<g opacity={opacity}>{arms}</g>)
}

fn flakes<'a>(t: f32, xs: &[f32], speed: f32) -> Vec<Svgr<'a>> {
    xs.iter()
        .enumerate()
        .map(|(i, &x)| {
            let p = (t * speed + i as f32 * 0.41).fract();
            let y = 12.0 + p * 34.0;
            let o = (1.0 - p).min(p * 5.0).min(1.0) * 0.95;
            let sway = 3.0 * (t * 2.2 + i as f32).sin();
            flake(x + sway, y, 5.0, t * 1.4 + i as f32, o)
        })
        .collect()
}

pub fn icon<'a>(symbol: Symbol, t: f32) -> Svgr<'a> {
    let drift = (t * TAU / 4.0).sin();
    match symbol {
        Symbol::Aurinko => sun(0.0, 0.0, 1.05, t),
        Symbol::Puolipilvi => fframes::svgr!(
            <g>
                {sun(-13.0, -12.0, 0.78, t)}
                {cloud(8.0 + 3.0 * drift, 10.0, 0.95, CLOUD)}
            </g>
        ),
        Symbol::Pilvi => fframes::svgr!(
            <g>
                {cloud(13.0 - 3.0 * drift, -12.0, 0.75, CLOUD_BACK)}
                {cloud(-4.0 + 3.0 * drift, 6.0, 1.0, CLOUD)}
            </g>
        ),
        Symbol::Sade => fframes::svgr!(
            <g>
                {drops(t, &[-18.0, -4.0, 10.0, 24.0], 1.5, RAIN)}
                {cloud(2.0 * drift, -12.0, 1.0, CLOUD)}
            </g>
        ),
        Symbol::Rantaa => fframes::svgr!(
            <g>
                {drops(t, &[-16.0, 12.0], 1.4, RAIN)}
                {flakes(t + 0.3, &[-2.0, 24.0], 0.9)}
                {cloud(2.0 * drift, -12.0, 1.0, CLOUD)}
            </g>
        ),
        Symbol::Lumi => fframes::svgr!(
            <g>
                {flakes(t, &[-20.0, -5.0, 10.0, 24.0], 0.8)}
                {cloud(2.0 * drift, -12.0, 1.0, CLOUD)}
            </g>
        ),
        Symbol::Ukkonen => {
            // Salama välähtää kahdesti 2,2 sekunnin välein.
            let p = (t / 2.2).fract() * 2.2;
            let flash: f32 = if p < 0.1 || (0.18..0.26).contains(&p) { 1.0 } else { 0.0 };
            fframes::svgr!(
                <g>
                    {drops(t, &[-20.0, 22.0], 1.6, RAIN)}
                    <circle cx="2" cy="26" r="26" fill="url(#sunglow)" opacity={flash} />
                    <path d="M4,6 L-8,28 L1,28 L-5,46 L13,20 L4,20 L10,6 Z" fill={SUN} opacity={0.85 + 0.15 * flash} />
                    {cloud(2.0 * drift, -12.0, 1.0, CLOUD_DARK)}
                </g>
            )
        }
        Symbol::Sumu => {
            let lines: Vec<Svgr> = [(-24.0, 64.0, 0.0), (-8.0, 80.0, 1.3), (8.0, 70.0, 2.4), (24.0, 54.0, 3.6)]
                .iter()
                .map(|&(y, w, ph)| {
                    let x = -w / 2.0 + 7.0 * (t * TAU / 5.0 + ph).sin();
                    fframes::svgr!(
                        <line x1={x} y1={y} x2={x + w} y2={y} stroke={CLOUD}
                            stroke-width="7" stroke-linecap="round" opacity="0.85" />
                    )
                })
                .collect();
            fframes::svgr!(<g>{lines}</g>)
        }
    }
}
