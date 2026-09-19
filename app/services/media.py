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


def _download(url: str, out: str, progress: Callable[[float, str], None] | None = None, label: str = "Video"):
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

    opts = {
        "outtmpl": out,
        "format": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 2,
        "socket_timeout": settings.download_timeout,
        "max_filesize": settings.max_video_mb * 1024 * 1024,
        "progress_hooks": [_hook],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise RuntimeError("download menghasilkan file kosong")
    if os.path.getsize(out) > settings.max_video_mb * 1024 * 1024:
        raise RuntimeError("video melebihi batas ukuran server")


def _ffprobe():
    return shutil.which("ffprobe") or settings.ffmpeg_bin


def _duration(path: str) -> float:
    cmd = [_ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path]
    out = _run(cmd).stdout.strip()
    duration = float(out)
    if duration <= 0 or duration > settings.max_video_duration_sec:
        raise RuntimeError(f"durasi video tidak didukung: {duration:.1f} detik")
    return duration


def _has_audio(path: str) -> bool:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return True
    p = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=index", "-of", "csv=p=0", path], capture_output=True, text=True)
    return bool(p.stdout.strip())


def _render(a: str, b: str, out: str, target: float, progress: Callable[[float, str], None] | None = None):
    af = (
        f"[0:a]atrim=0:{target:.3f},asetpts=N/SR/TB[a]"
        if _has_audio(a)
        else f"anullsrc=r=48000:cl=stereo,atrim=0:{target:.3f},asetpts=N/SR/TB[a]"
    )
    cmd = [settings.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", a, "-i", b,
           "-filter_complex",
           # Every tile is forced to exactly 540x960 (9:16). We scale to cover
           # and center-crop instead of padding, so there are no uneven/empty areas.
           # The composition is explicitly built as AB / BA to avoid xstack layout
           # ambiguity and to guarantee four equal cells in the final 1080x1920 frame.
           f"[0:v]trim=0:{target:.3f},setpts=PTS-STARTPTS,scale=540:960:force_original_aspect_ratio=increase,crop=540:960:(iw-540)/2:(ih-960)/2,setsar=1,split=2[a1][a2];"
           f"[1:v]trim=0:{target:.3f},setpts=PTS-STARTPTS,scale=540:960:force_original_aspect_ratio=increase,crop=540:960:(iw-540)/2:(ih-960)/2,setsar=1,split=2[b1][b2];"
           f"[a1][b1]hstack=inputs=2[top];[b2][a2]hstack=inputs=2[bottom];[top][bottom]vstack=inputs=2[grid];"
           f"[grid]format=yuv420p[v];{af}",
           "-map", "[v]", "-map", "[a]", "-t", f"{target:.3f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out]
    def _report(percent, text):
        if progress:
            progress(percent, f"▦ Grid: {percent:5.1f}%")
    try:
        _run_with_progress(cmd, target, _report, timeout=max(180, int(target * 10)))
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()
        raise RuntimeError(f"Grid FFmpeg gagal: {detail[-600:] or exc}") from exc
    if not os.path.exists(out) or os.path.getsize(out) == 0:
        raise RuntimeError("FFmpeg menghasilkan output kosong")


def make_thumbnail(video_path: str, output_path: str):
    """Create a preview without relying on a non-keyframe seek.

    Some TikTok-derived H.264 files can return FFmpeg's AVERROR_INVALIDDATA
    when seeking directly to 0.5s. Decoding from the beginning and taking the
    first decoded frame is more robust for generated grid files.
    """
    cmd = [settings.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
           "-i", video_path, "-frames:v", "1", "-vf", "scale=540:-2",
           "-q:v", "5", output_path]
    try:
        _run(cmd, timeout=30)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()
        raise RuntimeError(f"gagal membuat preview: {detail[-600:] or exc}") from exc
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        raise RuntimeError("FFmpeg tidak menghasilkan thumbnail")
    return output_path


def process_pair(link_a: str, link_b: str) -> tuple[str, float]:
    job = uuid.uuid4().hex
    job_dir = Path(settings.tmp_dir) / job
    job_dir.mkdir(parents=True, exist_ok=True)
    a = str(job_dir / "source_a.mp4")
    b = str(job_dir / "source_b.mp4")
    out = str(Path(settings.public_dir) / f"{job}_grid.mp4")
    try:
        _download(link_a, a)
        _download(link_b, b)
        da, db = _duration(a), _duration(b)
        target = min(da, db)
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


def _run_with_progress(cmd, total_seconds: float, progress: Callable[[float, str], None] | None = None, timeout=None):
    """Run FFmpeg with machine-readable progress on stdout."""
    cmd = list(cmd)
    # -progress emits out_time_ms while FFmpeg is encoding, allowing Telegram
    # to show a real progress percentage instead of a fake spinner.
    cmd[cmd.index("-loglevel") + 2:cmd.index("-loglevel") + 2] = ["-progress", "pipe:1", "-nostats"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    last_percent = -1.0
    try:
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms=") and progress:
                try:
                    current = int(line.split("=", 1)[1]) / 1_000_000.0
                    percent = min(100.0, max(0.0, current / max(total_seconds, 0.001) * 100.0))
                    if percent - last_percent >= 0.5 or percent >= 99.9:
                        last_percent = percent
                        progress(percent, f"✂️ Trim: {percent:5.1f}%")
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
        progress(100.0, "✅ Trim selesai")


def _trim_one(source: str, output: str, target: float, progress: Callable[[float, str], None] | None = None, label: str = ""):
    # Re-encode trim so the resulting files are independent and ready for the grid stage.
    cmd = [settings.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", source,
           "-t", f"{target:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", output]
    if not _has_audio(source):
        cmd = [settings.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", source,
               "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{target:.3f}",
               "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", output]
    def _report(percent, text):
        if progress:
            progress(percent, f"✂️ Trim {label}: {percent:5.1f}%")
    try:
        _run_with_progress(cmd, target, _report, timeout=max(180, int(target * 12)))
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()
        raise RuntimeError(f"Auto trim gagal: {detail[-600:] or exc}") from exc
    if not os.path.exists(output) or os.path.getsize(output) == 0:
        raise RuntimeError("Auto trim menghasilkan file kosong")


def auto_trim_pair(link_a: str, link_b: str, progress: Callable[[float, str], None] | None = None):
    job = uuid.uuid4().hex
    job_dir = Path(settings.tmp_dir) / job
    job_dir.mkdir(parents=True, exist_ok=True)
    a = job_dir / "source_a.mp4"
    b = job_dir / "source_b.mp4"
    ta = job_dir / "trimmed_a.mp4"
    tb = job_dir / "trimmed_b.mp4"
    try:
        _download(link_a, str(a), lambda p, t: progress(p * 0.25, t) if progress else None, "A")
        _download(link_b, str(b), lambda p, t: progress(25.0 + p * 0.25, t) if progress else None, "B")
        da, db = _duration(str(a)), _duration(str(b))
        target = min(da, db)
        if progress:
            progress(50.0, f"🔎 Durasi ditemukan • A {da:.1f}s / B {db:.1f}s • target {target:.1f}s")
        _trim_one(str(a), str(ta), target, lambda p, t: progress(50.0 + p * 0.25, t) if progress else None, "A")
        _trim_one(str(b), str(tb), target, lambda p, t: progress(75.0 + p * 0.25, t) if progress else None, "B")
        # Source files are no longer needed after successful trim.
        a.unlink(missing_ok=True)
        b.unlink(missing_ok=True)
        return str(job_dir), str(ta), str(tb), target
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise


def render_grid_from_trimmed(trimmed_a: str, trimmed_b: str, output: str, target: float, progress: Callable[[float, str], None] | None = None):
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    _render(trimmed_a, trimmed_b, output, target, progress)
    return output


async def auto_trim_pair_async(link_a: str, link_b: str, progress: Callable[[float, str], None] | None = None):
    return await asyncio.to_thread(auto_trim_pair, link_a, link_b, progress)


async def render_grid_async(trimmed_a: str, trimmed_b: str, output: str, target: float, progress: Callable[[float, str], None] | None = None):
    return await asyncio.to_thread(render_grid_from_trimmed, trimmed_a, trimmed_b, output, target, progress)


def cleanup_work_dir(path: str | None):
    if path:
        shutil.rmtree(path, ignore_errors=True)
