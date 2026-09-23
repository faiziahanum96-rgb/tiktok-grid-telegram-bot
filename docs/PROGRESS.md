# PROGRESS — TikTok Grid Telegram Bot

## Status

**MVP implementation complete.**

The original WhatsApp-oriented project has been migrated to a Telegram-first architecture with server-side media processing.

## Implemented

- [x] Telegram Bot API adapter using long polling
- [x] Interactive inline keyboards
- [x] `/start`, `/menu`, `/cancel`
- [x] `🎬 Input URL Video TikTok`
- [x] Two-step URL A / URL B input
- [x] TikTok URL validation
- [x] `✂️ Auto Trim Video`
- [x] Target duration = shortest video
- [x] Source files deleted after single-pass grid render
- [x] `▦ Grid Video` (single-pass trim + scale + grid + encode)
- [x] AB-BA layout
- [x] 1080x1920 H.264/AAC output
- [x] `👁️ Preview` thumbnail on demand
- [x] `⬇️ Download Hasil`
- [x] TikTok OAuth callback
- [x] Encrypted TikTok token storage
- [x] Refresh-token handling
- [x] Creator Info privacy options
- [x] Explicit export confirmation
- [x] Direct Post FILE_UPLOAD
- [x] TikTok publish status polling
- [x] Server-side cleanup
- [x] SQLite job metadata
- [x] Job TTL cleanup
- [x] Concurrent processing limit
- [x] Video size/duration limits
- [x] Unit tests

## Storage Design

The phone is not used as processing storage.

```text
Phone
  ↓ URL only
Telegram
  ↓
Bot Server
  ├── yt-dlp
  ├── temporary source
  ├── auto-trim
  ├── grid.mp4
  └── TikTok upload
          ↓
       cleanup
```

The bot does not automatically send the final MP4 to Telegram. A thumbnail preview is generated only when requested.

## Performance optimization

- [x] Removed intermediate A/B re-encoding from Auto Trim.
- [x] Final Grid performs trim + 540x960 scaling + AB/BA composition + H.264 encode in one FFmpeg pass.
- [x] Kept 1080x1920 output and existing quality settings.
- [x] This reduces CPU and disk I/O for small/free VPS deployments without changing the target layout.

## Final User Flow

```text
/start
 ↓
🎬 Input URL Video TikTok
 ↓
URL A
 ↓
URL B
 ↓
✂️ Auto Trim Video
 ↓
▦ Grid Video
 ↓
👁️ Preview   (optional)
 ↓
⬇️ Download Hasil
 ↓
privacy selection
 ↓
confirmation
 ↓
TikTok Direct Post
```

## Tests

Current local validation:

```text
6 passed
```

A synthetic integration check also verified that a 9:16 source plus a landscape source render to exactly `1080x1920` with quadrant order `A B / B A`.

Syntax compilation also passes.

## Remaining Production Work

These are deployment/hardening tasks rather than MVP feature gaps:

- [ ] Put bot behind a process supervisor/systemd/Docker.
- [ ] HTTPS public endpoint for TikTok OAuth callback.
- [ ] Production secret manager.
- [ ] PostgreSQL if running multiple app instances.
- [ ] Redis/worker queue for high concurrency.
- [ ] Disk/CPU monitoring.
- [ ] External rate limiting if public-facing.
- [ ] TikTok app audit if public posting is required beyond private-mode restrictions.

## Important Platform Constraint

TikTok Direct Post requires the appropriate Content Posting API configuration and `video.publish` authorization. TikTok currently restricts unaudited clients to private viewing. See the official TikTok documentation before production launch.

## Final grid pipeline update — 2026-09-19

- Input A/B no longer require exact 1080x1920 dimensions.
- A/B may use different dimensions/aspect ratios.
- Final output is always exactly 1080x1920 (9:16).
- Each source is scaled to cover a 540x960 tile and center-cropped; no padding/gaps.
- Grid layout is explicitly A B / B A.
- Auto Trim preparation no longer re-encodes intermediate files.
- Final FFmpeg render performs trim + scale/crop + grid + H.264 encode in one pass.
- FFmpeg uses `veryfast`, CRF 22, automatic threads, and `fast_bilinear` scaling for lower CPU time.
- yt-dlp enables up to 4 concurrent fragment downloads when supported by the source.
- Added tests for the explicit filtergraph and real FFmpeg 1080x1920 output.
- Latest local test result: 9 passed.


## TikTok Browser Fallback — 2026-09-19

- yt-dlp was verified to expose only an audio format for one public TikTok URL.
- Playwright/Chromium was verified to receive a real `video/mp4` response: HTTP 200, H.264, 576x1024, 9:16, 30 FPS.
- A signed TikTok MP4 URL returned HTTP 403 when downloaded with plain `requests` after closing the browser.
- Downloader implementation now falls back to Playwright when yt-dlp cannot produce a video stream.
- Playwright uses the same BrowserContext for the media request so browser cookies/session state are preserved.
- `requirements.txt` now includes Playwright and README installation includes `python -m playwright install chromium`.
- Test suite after the fallback patch: `11 passed`.

Next test on Windows:
1. `pip install -r requirements.txt`
2. `python -m playwright install chromium`
3. `pytest -q`
4. Run the Telegram bot and test the previously failing TikTok URL.
