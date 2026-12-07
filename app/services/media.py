import asyncio
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from ..config import settings

TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}


def validate_tiktok_url(url: str) -> bool:
    try:
        p = urlparse(url.strip())
        host = (p.hostname or "").lower().rstrip(".")
        return p.scheme in {"http", "https"} and (host in TIKTOK_HOSTS or host.endswith(".tiktok.com"))
    except Exception:
        return False


def _run(cmd, timeout=None):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)


def _download(
    url: str,
    out: str,
    progress: Callable[[float, str], None] | None = None,
    label: str = "Video",
):
    """Download one TikTok video and verify that the result has a video stream.

    Important: TikTok can return a different format list when the URL is
    extracted a second time.  Therefore each attempt performs extraction and
    download in ONE yt-dlp call.  We never preflight with ``download=False``
    and then call ``download(url)`` again.
    """
    import random
    import yt_dlp

    Path(out).parent.mkdir(parents=True, exist_ok=True)

    def _hook(info):
        if not progress:
            return
        status = info.get("status")
        if status == "downloading":
            downloaded = info.get("downloaded_bytes") or 0
            total = info.get("total_bytes") or info.get("total_bytes_estimate") or 0
            percent = (downloaded / total * 100.0) if total else 0.0
            speed = info.get("speed") or 0
            eta = info.get("eta")
            speed_mb = speed / (1024 * 1024) if speed else 0.0
            eta_text = f" • ETA {int(eta)}s" if eta is not None else ""
            progress(min(percent, 100.0), f"⬇️ Download {label}: {percent:5.1f}% • {speed_mb:.1f} MB/s{eta_text}")
        elif status == "finished":
            progress(100.0, f"✅ Download {label} selesai")

    # Prefer a pre-merged MP4 containing BOTH video and audio.  If TikTok does
    # not expose such a format, fall back to a video+audio merge.  Unlike `b*`
    # or a generic `b` fallback, every branch below requires video.
    base_opts = {
        "format": "best[ext=mp4]/bv*+ba/bv*",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 2,
        "fragment_retries": 2,
        "socket_timeout": settings.download_timeout,
        "max_filesize": settings.max_video_mb * 1024 * 1024,
        "concurrent_fragment_downloads": 4,
        "progress_hooks": [_hook],
    }

    iid = str(random.randint(7250000000000000000, 7325099899999994577))
    attempts = [
        {},
        {"extractor_args": {"tiktok": {
            "api_hostname": "api22-normal-c-useast2a.tiktokv.com",
            "app_info": iid,
        }}},
        {"extractor_args": {"tiktok": {
            "api_hostname": "api16-normal-c-useast1a.tiktokv.com",
            "app_info": iid,
        }}},
    ]

    errors = []
    for attempt_no, extra in enumerate(attempts, 1):
        try:
            if os.path.exists(out):
                os.remove(out)

            opts = dict(base_opts)
            opts.update(extra)
            opts["outtmpl"] = out

            # CRITICAL: extract + download exactly once per attempt. Calling
            # ydl.extract_info(..., download=False) followed by
            # ydl.download([url]) performs a second extraction and TikTok may
            # expose a different format list on that second request.
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)

            # Validate what yt-dlp actually selected/downloaded.  This is
            # stronger than trusting the requested format selector alone.
            selected = info.get("requested_formats") or [info]
            has_video = any(
                f.get("vcodec") not in (None, "none")
                for f in selected
                if isinstance(f, dict)
            )
            if not has_video:
                raise RuntimeError("yt-dlp selesai tetapi format terpilih tidak memiliki video stream")

            if not os.path.exists(out) or os.path.getsize(out) == 0:
                raise RuntimeError("download menghasilkan file kosong")
            if os.path.getsize(out) > settings.max_video_mb * 1024 * 1024:
                raise RuntimeError("video melebihi batas ukuran server")

            # Final authoritative check: the actual output container must
            # contain a video stream.
            ffprobe = _ffprobe()
            probe = subprocess.run(
                [ffprobe, "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=codec_type,width,height",
                 "-of", "csv=p=0", out],
                capture_output=True, text=True,
            )
            if not probe.stdout.strip():
                raise RuntimeError("hasil download tidak memiliki video stream")

            return
        except Exception as exc:
            errors.append(f"attempt {attempt_no}: {exc}")
            try:
                os.remove(out)
            except OSError:
                pass

    detail = " | ".join(errors[-3:])
    # yt-dlp can legitimately expose only an audio format while the normal
    # TikTok browser player receives a real MP4. Use Chromium as the final
    # fallback instead of failing the whole job.
    try:
        if progress:
            progress(0.0, f"↪️ yt-dlp tidak mendapat video {label}; beralih ke browser...")
        _download_with_playwright(url, out, progress, label)
        return
    except Exception as browser_exc:
        raise RuntimeError(
            f"TikTok gagal menyediakan video untuk {label}. "
            f"yt-dlp: {detail} | Browser: {browser_exc}"
        ) from browser_exc


def _download_with_playwright(
    url: str,
    out: str,
    progress: Callable[[float, str], None] | None = None,
    label: str = "Video",
):
    """Fallback TikTok downloader using Chromium when yt-dlp exposes audio-only.

    TikTok may expose the playable MP4 only to the browser page.  The signed
    media URL can return 403 when copied into a separate HTTP client, so the
    download is performed through the same Playwright BrowserContext.
    """
    from playwright.sync_api import sync_playwright

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    captured: list[str] = []

    def _response(response):
        try:
            content_type = response.headers.get("content-type", "").lower()
            if "video/mp4" not in content_type or response.status not in (200, 206):
                return
            media_url = response.url
            # Ignore TikTok's desktop placeholder playback asset. Prefer the
            # actual signed /video/ media response.
            if "tiktok.com/video/" in media_url:
                captured.append(media_url)
                if progress:
                    progress(0.0, f"🌐 Browser menemukan video {label}")
        except Exception:
            pass

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="id-ID",
            timezone_id="Asia/Jakarta",
        )
        page = context.new_page()
        page.on("response", _response)
        try:
            if progress:
                progress(0.0, f"🌐 Browser membuka TikTok {label}...")
            page.goto(url, wait_until="domcontentloaded", timeout=settings.download_timeout * 1000)

            # Give TikTok's client-side player enough time to request the MP4.
            for _ in range(20):
                if captured:
                    break
                page.wait_for_timeout(1000)

            if not captured:
                # A video element being ready is a useful final signal even if
                # the response event was missed by the listener.
                try:
                    page.locator("video").first.wait_for(state="attached", timeout=5000)
                except Exception:
                    pass
                page.wait_for_timeout(3000)

            if not captured:
                raise RuntimeError("browser tidak menemukan response video/mp4 TikTok")

            media_url = captured[-1]
            if progress:
                progress(5.0, f"⬇️ Browser download {label}: 5.0%")

            # BrowserContext.request shares the browser context's cookies. This
            # is important because the signed TikTok media URL may reject a
            # plain requests/curl request with HTTP 403.
            response = context.request.get(
                media_url,
                headers={
                    "Referer": "https://www.tiktok.com/",
                    "Accept": "video/mp4,*/*",
                },
                timeout=settings.download_timeout * 1000,
            )
            if response.status not in (200, 206):
                raise RuntimeError(f"browser media request HTTP {response.status}")

            body = response.body()
            if not body:
                raise RuntimeError("browser media response kosong")
            if len(body) > settings.max_video_mb * 1024 * 1024:
                raise RuntimeError("video melebihi batas ukuran server")

            Path(out).write_bytes(body)
            if progress:
                progress(100.0, f"✅ Browser download {label} selesai")
        finally:
            context.close()
            browser.close()

    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise RuntimeError("browser download menghasilkan file kosong")

    ffprobe = _ffprobe()
    probe = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=codec_type,width,height",
         "-of", "csv=p=0", out],
        capture_output=True,
        text=True,
    )
    if not probe.stdout.strip():
        raise RuntimeError("browser download tidak memiliki video stream")

def _ffprobe():
    # Previously this fell back to the ffmpeg binary name when ffprobe was
    # missing, which made every probe call fail confusingly. Fall back to the
    # plain "ffprobe" command name instead, so a missing ffprobe surfaces as
    # a clear FileNotFoundError.
    return shutil.which("ffprobe") or "ffprobe"


def _duration(path: str) -> float:
    cmd = [
        _ffprobe(),
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ]
    out = _run(cmd).stdout.strip()
    try:
        duration = float(out)
    except ValueError as exc:
        raise RuntimeError("tidak bisa membaca durasi video") from exc
    if duration <= 0 or duration > settings.max_video_duration_sec:
        raise RuntimeError(f"durasi video tidak didukung: {duration:.1f} detik")
    return duration


def _has_audio(path: str) -> bool:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return True
    p = subprocess.run(
        [
            ffprobe, "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=index", "-of", "csv=p=0", path,
        ],
        capture_output=True,
        text=True,
    )
    return bool(p.stdout.strip())


def _run_with_progress(
    cmd,
    total_seconds: float,
    progress: Callable[[float, str], None] | None = None,
    timeout=None,
):
    """Run FFmpeg and convert -progress output into a percentage callback."""
    cmd = list(cmd)
    insert_at = cmd.index("-loglevel") + 2
    cmd[insert_at:insert_at] = ["-progress", "pipe:1", "-nostats"]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    last_percent = -1.0
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms=") and progress:
                try:
                    current = int(line.split("=", 1)[1]) / 1_000_000.0
                    percent = min(
                        100.0,
                        max(0.0, current / max(total_seconds, 0.001) * 100.0),
                    )
                    if percent - last_percent >= 0.5 or percent >= 99.9:
                        last_percent = percent
                        progress(percent, f"▦ Grid: {percent:5.1f}%")
                except ValueError:
                    pass

        stderr = proc.stderr.read() if proc.stderr else ""
        returncode = proc.wait(timeout=timeout)
    except Exception:
        proc.kill()
        proc.wait()
        raise

    if returncode != 0:
        raise subprocess.CalledProcessError(returncode, cmd, output="", stderr=stderr)
    if progress:
        progress(100.0, "✅ Grid selesai")


def _render(
    a: str,
    b: str,
    out: str,
    target: float,
    progress: Callable[[float, str], None] | None = None,
):
    """Single-pass trim + crop/scale + AB/BA grid + encode.

    Inputs may have any dimensions/aspect ratio.
    Each source is scaled to cover 540x960 and center-cropped.
    Final layout is:
        A B
        B A
    Final output is exactly 1080x1920.
    """
    target_text = f"{target:.3f}"

    # Video: crop each source independently to a 9:16 540x960 tile.
    # Explicit labels are intentionally kept as separate string fragments.
    video_filter = (
        f"[0:v]trim=0:{target_text},setpts=PTS-STARTPTS,"
        "scale=540:960:force_original_aspect_ratio=increase:flags=fast_bilinear,"
        "crop=540:960:(iw-540)/2:(ih-960)/2,setsar=1,split=2[a1][a2];"
        f"[1:v]trim=0:{target_text},setpts=PTS-STARTPTS,"
        "scale=540:960:force_original_aspect_ratio=increase:flags=fast_bilinear,"
        "crop=540:960:(iw-540)/2:(ih-960)/2,setsar=1,split=2[b1][b2];"
        "[a1][b1]hstack=inputs=2[top];"
        "[b2][a2]hstack=inputs=2[bottom];"
        "[top][bottom]vstack=inputs=2[grid];"
        "[grid]format=yuv420p[v]"
    )

    if _has_audio(a):
        audio_filter = (
            f"[0:a]atrim=0:{target_text},"
            "asetpts=N/SR/TB[a]"
        )
    else:
        audio_filter = (
            f"anullsrc=r=48000:cl=stereo,"
            f"atrim=0:{target_text},"
            "asetpts=N/SR/TB[a]"
        )

    filter_complex = video_filter + ";" + audio_filter

    # IMPORTANT DEBUG:
    # Show the exact Python string and command arguments in the terminal.
    # Telegram may render '[' and ']' differently when displaying an error.
    print("\n========== FFMPEG FILTERGRAPH REPR ==========")
    print(repr(filter_complex))
    print("=============================================")

    cmd = [
        settings.ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-i", a,
        "-i", b,
        "-filter_complex", filter_complex,
        "-map", "[v]",
        "-map", "[a]",
        "-t", target_text,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-threads", "0",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        out,
    ]

    print("\n========== FFMPEG COMMAND ARGS ==========")
    for i, arg in enumerate(cmd):
        print(f"ARG[{i}] = {arg!r}")
    print("=========================================")

    Path(out).parent.mkdir(parents=True, exist_ok=True)

    try:
        _run_with_progress(
            cmd,
            target,
            progress,
            timeout=max(180, int(target * 10)),
        )
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()

        print("\n========== RAW FFMPEG STDERR ==========")
        print(repr(detail))
        print("=======================================")

        raise RuntimeError(
            f"Grid FFmpeg gagal: {detail[-1000:] or exc}"
        ) from exc

    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise RuntimeError("FFmpeg menghasilkan output kosong")

def make_thumbnail(video_path: str, output_path: str):
    """Create a lightweight preview from the first decoded frame."""
    cmd = [
        settings.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
        "-i", video_path,
        "-frames:v", "1",
        "-vf", "scale=540:-2",
        "-q:v", "5",
        output_path,
    ]
    try:
        _run(cmd, timeout=30)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()
        raise RuntimeError(f"gagal membuat preview: {detail[-600:] or exc}") from exc
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("FFmpeg tidak menghasilkan thumbnail")
    return output_path


def process_pair(link_a: str, link_b: str) -> tuple[str, float]:
    """Compatibility API: download A/B, find shortest duration, render once."""
    job = uuid.uuid4().hex
    job_dir = Path(settings.tmp_dir) / job
    job_dir.mkdir(parents=True, exist_ok=True)
    a = str(job_dir / "source_a.mp4")
    b = str(job_dir / "source_b.mp4")
    out = str(Path(settings.public_dir) / f"{job}_grid.mp4")
    try:
        _download(link_a, a, label="A")
        _download(link_b, b, label="B")
        target = min(_duration(a), _duration(b))
        _render(a, b, out, target)
        return out, target
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


async def process_pair_async(link_a: str, link_b: str):
    return await asyncio.to_thread(process_pair, link_a, link_b)


def cleanup_result(path: str | None):
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def auto_trim_pair(
    link_a: str,
    link_b: str,
    progress: Callable[[float, str], None] | None = None,
):
    """Download and prepare sources without an intermediate video encode.

    The existing bot UI calls this step "Auto Trim", but for performance the
    actual trim is intentionally deferred to the final single-pass grid
    render. This function only downloads both sources and determines the
    shortest duration.
    """
    job = uuid.uuid4().hex
    job_dir = Path(settings.tmp_dir) / job
    job_dir.mkdir(parents=True, exist_ok=True)
    a = job_dir / "source_a.mp4"
    b = job_dir / "source_b.mp4"

    try:
        _download(
            link_a,
            str(a),
            lambda p, t: progress(p * 0.25, t) if progress else None,
            "A",
        )
        _download(
            link_b,
            str(b),
            lambda p, t: progress(25.0 + p * 0.25, t) if progress else None,
            "B",
        )

        da = _duration(str(a))
        db = _duration(str(b))
        target = min(da, db)

        if progress:
            progress(
                50.0,
                f"🔎 Durasi A {da:.1f}s / B {db:.1f}s • target {target:.1f}s",
            )
            progress(
                100.0,
                "✅ Source siap • crop 9:16 + trim dilakukan saat Grid (single-pass)",
            )

        return str(job_dir), str(a), str(b), target
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise


def render_grid_from_trimmed(
    trimmed_a: str,
    trimmed_b: str,
    output: str,
    target: float,
    progress: Callable[[float, str], None] | None = None,
):
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    _render(trimmed_a, trimmed_b, output, target, progress)
    return output


async def auto_trim_pair_async(
    link_a: str,
    link_b: str,
    progress: Callable[[float, str], None] | None = None,
):
    return await asyncio.to_thread(auto_trim_pair, link_a, link_b, progress)


async def render_grid_async(
    trimmed_a: str,
    trimmed_b: str,
    output: str,
    target: float,
    progress: Callable[[float, str], None] | None = None,
):
    return await asyncio.to_thread(
        render_grid_from_trimmed,
        trimmed_a,
        trimmed_b,
        output,
        target,
        progress,
    )


def cleanup_work_dir(path: str | None):
    if path:
        shutil.rmtree(path, ignore_errors=True)
