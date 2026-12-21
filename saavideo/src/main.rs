#[cfg(all(
    not(test),
    feature = "dynamic-linking",
    any(target_os = "macos", target_os = "linux"), not(target_feature = "crt-static"),
))]
use fframes_dylib as _;
use fframes::cli::clap; // the derive below expands to `clap::...`
use fframes::{EncoderOptions, FFramesRenderBackend, Previewer, RenderOptions, StaticMediaProvider, cli};
use fframes_skia_renderer::{
    SkiaFFramesRenderer, SkiaPipelineConcurrencyPolicy, SkiaPipelineConfig, vulkan::SkiaVulkanCtx,
};
use saavideo::{HEIGHT, SaavideoMedia, SaavideoVideo, WIDTH, data::Forecast};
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

fn render_options<'a, 'm>(media: &'a SaavideoMedia) -> RenderOptions<'a, 'm>
where
    'a: 'm,
{
    RenderOptions {
        media: Some(media),
        video_encoder_options: EncoderOptions {
            preferred_encoder: Some("libx264"),
            codec_params: Some(&[("crf", "21"), ("preset", "medium"), ("tune", "animation")]),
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
fn render_still(video: &SaavideoVideo, media: &SaavideoMedia, backend: &impl FFramesRenderBackend, path: &Path) -> Result<(), String> {
    let options = render_options(media);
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

fn run<B: FFramesRenderBackend>(
    video: &SaavideoVideo,
    media: &SaavideoMedia,
    args: cli::Cli<VideoArgs>,
    backend: B,
    still_backend: B,
) -> ExitCode {
    let is_render = matches!(args.command, None | Some(cli::Command::Render(_)));
    let out = args.app.out.clone().unwrap_or_else(|| PathBuf::from("saavideo.mp4"));
    let still = args.app.still.clone();

    let code = cli::new(video, render_options(media))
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
    let forecast = match Forecast::parse(&json) {
        Ok(f) => f,
        Err(e) => {
            eprintln!("error: {e}");
            return ExitCode::FAILURE;
        }
    };
    let media = SaavideoMedia::prepare().expect("media");
    let video = SaavideoVideo::new(forecast);

    // GPU (Vulkan) jos sellainen on; muuten, esim. näytönohjaimettomalla palvelimella, CPU.
    match SkiaVulkanCtx::new(WIDTH, HEIGHT) {
        Ok(gpu) => run(&video, &media, args, skia(&gpu), skia(&gpu)),
        Err(e) => {
            eprintln!("warning: ei Vulkan-GPU:ta ({e}), renderöidään CPU:lla");
            run(
                &video,
                &media,
                args,
                fframes::cpu::CpuRenderingBackend::default(),
                fframes::cpu::CpuRenderingBackend::default(),
            )
        }
    }
}
