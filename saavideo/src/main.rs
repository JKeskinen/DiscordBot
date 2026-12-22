#[cfg(all(
    not(test),
    feature = "dynamic-linking",
    any(target_os = "macos", target_os = "linux"), not(target_feature = "crt-static"),
))]
use fframes_dylib as _;
use fframes::cli::clap; // the derive below expands to `clap::...`
use fframes::{
    CombinedMediaProvider, EncoderOptions, FFramesRenderBackend, MediaDirectory, MediaProvider,
    Previewer, RenderOptions, StaticMediaProvider, cli,
};
use fframes_skia_renderer::{
    SkiaFFramesRenderer, SkiaPipelineConcurrencyPolicy, SkiaPipelineConfig, vulkan::SkiaVulkanCtx,
};
use saavideo::{AnyVideo, HEIGHT, SaavideoMedia, SaavideoVideo, WIDTH, data::Forecast, keli::{Greeting, KeliVideo}};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

/// Botin käyttö: `saavideo --data ennuste.json --out viikon-keli.mp4 --still viikon-keli.png`.
///
/// Kehityskomennot (frame, strip, inspect, preview, ...) toimivat samalla `--data`-valinnalla:
/// `saavideo --data esimerkit/viikko.json strip -n 12`.
#[derive(Debug, clap::Args)]
struct VideoArgs {
    /// Ennusteen JSON (ks. README).
    #[arg(long, global = true, default_value = "esimerkit/viikko.json")]
    data: PathBuf,
    /// Valmis video (MP4, H.264).
    #[arg(long, global = true)]
    out: Option<PathBuf>,
    /// Viimeinen ruutu PNG-kuvana.
    #[arg(long, global = true)]
    still: Option<PathBuf>,
}

type Media<'m> = dyn MediaProvider<'m> + 'm;

/// Kelitervehdyksen valokuvatausta vie paljon bittejä: crf 26 pitää 15 s videon alle Discordin 10 Mt:n
/// (sama kuin botin Python-versiossa). Ennustevideon tasaiset pinnat pakkautuvat crf 21:llä.
fn render_options<'m>(media: &'m Media<'m>, photo: bool) -> RenderOptions<'m, 'm> {
    let params: &'static [(&str, &str)] = if photo {
        &[("crf", "26"), ("preset", "medium"), ("tune", "film")]
    } else {
        &[("crf", "21"), ("preset", "medium"), ("tune", "animation")]
    };
    RenderOptions {
        media: Some(media),
        video_encoder_options: EncoderOptions {
            preferred_encoder: Some("libx264"),
            codec_params: Some(params),
            ..Default::default()
        },
        ..Default::default()
    }
}

fn skia(gpu: &SkiaVulkanCtx) -> impl FFramesRenderBackend + '_ {
    SkiaFFramesRenderer::new_vulkan(
        gpu,
        SkiaPipelineConfig {
            concurrency_policy: SkiaPipelineConcurrencyPolicy::MaxPerformance,
            ..Default::default()
        },
    )
    .expect("Skia-renderöijä")
}

/// Viimeinen ruutu PNG:ksi samalla taustajärjestelmällä kuin video.
fn render_still<'m>(video: &AnyVideo, media: &'m Media<'m>, backend: &impl FFramesRenderBackend, path: &Path) -> Result<(), String> {
    let options = render_options(media, matches!(video, AnyVideo::Keli(_)));
    let mut previewer = Previewer::new(video, &options).map_err(|e| e.to_string())?;
    let last = previewer.timeline().resolve_frame("end").map_err(|e| e.to_string())?;
    let png = match backend.frame_renderer() {
        Some(mut renderer) => previewer.render_inspected(last, &mut renderer),
        None => previewer.render_inspected(last, &mut fframes::CpuFrameRenderer::default()),
    }
    .map_err(|e| e.to_string())?
    .0;
    png.save_png(path).map_err(|e| e.to_string())
}

fn run<'m, B: FFramesRenderBackend>(
    video: &AnyVideo,
    media: &'m Media<'m>,
    args: cli::Cli<VideoArgs>,
    backend: B,
    still_backend: B,
) -> ExitCode {
    let is_render = matches!(args.command, None | Some(cli::Command::Render(_)));
    let out = args.app.out.clone().unwrap_or_else(|| PathBuf::from("saavideo.mp4"));
    let still = args.app.still.clone();

    let code = cli::new(video, render_options(media, matches!(video, AnyVideo::Keli(_))))
        .args(args)
        .backend(backend)
        .preview(fframes_native_player::cli_preview)
        .default_output(out)
        .run();

    if is_render && code == ExitCode::SUCCESS
        && let Some(path) = still
    {
        if let Err(e) = render_still(video, media, &still_backend, &path) {
            eprintln!("error: --still {}: {e}", path.display());
            return ExitCode::FAILURE;
        }
        eprintln!("still: {}", path.display());
    }
    code
}

fn main() -> ExitCode {
    let args = cli::parse::<VideoArgs>();
    let json = match std::fs::read_to_string(&args.app.data) {
        Ok(json) => json,
        Err(e) => {
            eprintln!("error: {}: {e}", args.app.data.display());
            return ExitCode::FAILURE;
        }
    };
    let kind = serde_json::from_str::<serde_json::Value>(&json)
        .ok()
        .and_then(|v| v.get("kind").and_then(|k| k.as_str()).map(str::to_lowercase))
        .unwrap_or_default();
    // Kelitervehdyksen kuvat luetaan kansiosta JSONin vierestä (kansio ei saa sisältää JSONia).
    let mut folder: Option<PathBuf> = None;
    let video = if kind == "keli" {
        match Greeting::parse(&json) {
            Ok(mut g) => {
                let base = args.app.data.parent().map(Path::to_path_buf).unwrap_or_default();
                let dir = base.join(&g.media);
                if dir.is_dir() {
                    folder = Some(dir);
                } else {
                    eprintln!("warning: kuvakansiota {} ei ole: tumma tausta, seuran nimi logon tilalla", dir.display());
                    g.without_images();
                }
                AnyVideo::Keli(Box::new(KeliVideo::new(g)))
            }
            Err(e) => {
                eprintln!("error: {e}");
                return ExitCode::FAILURE;
            }
        }
    } else {
        match Forecast::parse(&json) {
            Ok(f) => AnyVideo::Ennuste(Box::new(SaavideoVideo::new(f))),
            Err(e) => {
                eprintln!("error: {e}");
                return ExitCode::FAILURE;
            }
        }
    };
    let dir = match folder.as_ref().map(MediaDirectory::read_folder).transpose() {
        Ok(dir) => dir,
        Err(e) => {
            eprintln!("error: kuvakansio {}: {e}", folder.unwrap_or_default().display());
            return ExitCode::FAILURE;
        }
    };
    let dynamic = match dir.as_ref().map(|d| d.process_media_source()).transpose() {
        Ok(d) => d.unwrap_or_default(),
        Err(e) => {
            eprintln!("error: kuvat: {e}");
            return ExitCode::FAILURE;
        }
    };
    let fixed = SaavideoMedia::prepare().expect("media");
    let combined = CombinedMediaProvider::from([&dynamic as &Media, &fixed as &Media]);
    let media: &Media = &combined;

    // GPU (Vulkan) jos sellainen on; muuten, esim. näytönohjaimettomalla palvelimella, CPU.
    match SkiaVulkanCtx::new(WIDTH, HEIGHT) {
        Ok(gpu) => run(&video, media, args, skia(&gpu), skia(&gpu)),
        Err(e) => {
            eprintln!("warning: ei Vulkan-GPU:ta ({e}), renderöidään CPU:lla");
            run(
                &video,
                media,
                args,
                fframes::cpu::CpuRenderingBackend::default(),
                fframes::cpu::CpuRenderingBackend::default(),
            )
        }
    }
}
