from pathlib import Path
from app.services.media import validate_tiktok_url


def test_valid_tiktok_urls():
    assert validate_tiktok_url("https://www.tiktok.com/@user/video/123")
    assert validate_tiktok_url("https://vm.tiktok.com/ZM123/")
    assert validate_tiktok_url("https://example.tiktok.com/x")


def test_invalid_urls():
    assert not validate_tiktok_url("https://youtube.com/watch?v=1")
    assert not validate_tiktok_url("javascript:alert(1)")
    assert not validate_tiktok_url("not-a-url")


def test_auto_trim_prepares_sources_without_intermediate_reencode(monkeypatch, tmp_path):
    import app.services.media as media

    monkeypatch.setattr(media.settings, "tmp_dir", str(tmp_path))
    calls = {"trim": 0, "downloads": []}

    def fake_download(url, out, progress=None, label="Video"):
        # A/B must be different because production code now validates
        # that distinct TikTok URLs did not resolve to identical media.
        payload = b"fake-a" if label == "A" else b"fake-b"
        Path(out).write_bytes(payload)
        calls["downloads"].append(label)

    monkeypatch.setattr(media, "_download", fake_download)
    monkeypatch.setattr(
        media,
        "_duration",
        lambda path: 12.0 if path.endswith("source_a.mp4") else 9.0,
    )

    work_dir, a, b, target = media.auto_trim_pair("url-a", "url-b")

    assert calls["downloads"] == ["A", "B"]
    assert target == 9.0
    assert a.endswith("source_a.mp4")
    assert b.endswith("source_b.mp4")
    assert (
        (tmp_path / work_dir.split("/")[-1]).exists()
        or (tmp_path / work_dir.split("\\")[-1]).exists()
    )

    media.cleanup_work_dir(work_dir)


def test_render_builds_explicit_ab_ba_filtergraph(monkeypatch, tmp_path):
    import app.services.media as media

    commands = []

    monkeypatch.setattr(media, "_has_audio", lambda path: False)

    def fake_run(cmd, total_seconds, progress=None, timeout=None):
        commands.append(cmd)
        Path(tmp_path / "grid.mp4").write_bytes(b"fake-output")

    monkeypatch.setattr(media, "_run_with_progress", fake_run)
    monkeypatch.setattr(media.settings, "ffmpeg_bin", "ffmpeg")

    out = tmp_path / "grid.mp4"
    media._render("a.mp4", "b.mp4", str(out), 5.0)

    cmd = commands[0]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[0:v]trim=0:5.000" in graph
    assert "[1:v]trim=0:5.000" in graph
    assert "[a1][b1]hstack=inputs=2[top]" in graph
    assert "[b2][a2]hstack=inputs=2[bottom]" in graph
    assert "[top][bottom]vstack=inputs=2[grid]" in graph
    assert "scale=540:960:force_original_aspect_ratio=increase" in graph
    assert "crop=540:960:(iw-540)/2:(ih-960)/2" in graph
    assert "0:vtrim" not in graph
    assert "a1b1hstack" not in graph


def test_render_real_ffmpeg_outputs_1080x1920_and_ab_ba(tmp_path):
    import shutil
    import subprocess
    import app.services.media as media

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        return

    a = tmp_path / "a.mp4"
    b = tmp_path / "b.mp4"
    out = tmp_path / "grid.mp4"

    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=1280x720:r=24",
            "-t",
            "1.2",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(a),
        ],
        check=True,
        capture_output=True,
    )

    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=720x1280:r=24",
            "-t",
            "1.0",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(b),
        ],
        check=True,
        capture_output=True,
    )

    media._render(str(a), str(b), str(out), 1.0)

    probe = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,duration",
            "-of",
            "default=noprint_wrappers=1",
            str(out),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout

    assert "width=1080" in probe
    assert "height=1920" in probe
    assert out.exists() and out.stat().st_size > 0


def test_download_uses_single_extraction_and_requires_video(monkeypatch, tmp_path):
    import sys
    import types
    import app.services.media as media

    calls = []
    out = tmp_path / "source.mp4"

    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            calls.append((url, download, self.opts.get("format")))
            assert download is True
            out.write_bytes(b"fake-video")
            return {
                "requested_formats": [
                    {"vcodec": "h264", "acodec": "aac"}
                ]
            }

    fake_module = types.SimpleNamespace(YoutubeDL=FakeYoutubeDL)
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_module)
    monkeypatch.setattr(media, "_ffprobe", lambda: "ffprobe")

    class Probe:
        stdout = "video,h264,540,960\n"

    monkeypatch.setattr(
        media.subprocess,
        "run",
        lambda *args, **kwargs: Probe(),
    )

    media._download(
        "https://www.tiktok.com/@u/video/1",
        str(out),
    )

    assert calls == [
        (
            "https://www.tiktok.com/@u/video/1",
            True,
            "best[ext=mp4]/bv*+ba/bv*",
        )
    ]


def test_download_falls_back_to_playwright_when_ytdlp_has_no_video(monkeypatch, tmp_path):
    import sys
    import types
    import app.services.media as media

    out = tmp_path / "source.mp4"

    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=False):
            return {
                "requested_formats": [
                    {"vcodec": "none", "acodec": "aac"}
                ]
            }

    monkeypatch.setitem(
        sys.modules,
        "yt_dlp",
        types.SimpleNamespace(YoutubeDL=FakeYoutubeDL),
    )

    monkeypatch.setattr(
        media,
        "_download_with_playwright",
        lambda url, out, progress=None, label="Video":
            Path(out).write_bytes(b"browser-video"),
    )

    monkeypatch.setattr(media, "_ffprobe", lambda: "ffprobe")

    monkeypatch.setattr(
        media.subprocess,
        "run",
        lambda *args, **kwargs:
            types.SimpleNamespace(stdout="video,h264,576,1024\n"),
    )

    media._download(
        "https://www.tiktok.com/@u/video/1",
        str(out),
    )

    assert out.read_bytes() == b"browser-video"
