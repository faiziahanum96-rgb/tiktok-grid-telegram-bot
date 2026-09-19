# PROJECT_CONTEXT — TikTok Grid Telegram Bot

## Project Goal

Membangun bot Telegram untuk membuat video grid TikTok secara server-side.

User tidak perlu mengunduh video TikTok ke HP.

## Target UX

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
⬇️ Download Hasil
```

## Main Buttons

```text
🎬 Input URL Video TikTok
✂️ Auto Trim Video
▦ Grid Video
⬇️ Download Hasil
🔄 Reset / Buat Baru
❓ Bantuan
```

## Storage Strategy

Ini merupakan keputusan penting project:

**Video diproses di server, bukan di HP.**

User hanya mengirim URL.

```text
HP
 ↓
URL
 ↓
Telegram
 ↓
Bot Server
 ↓
yt-dlp
 ↓
FFmpeg
 ↓
TikTok API
 ↓
cleanup
```

Source video tidak perlu masuk ke storage HP.

## Telegram Behavior

Setelah grid:

```text
✅ Grid selesai

Durasi: 10.2 detik
Resolusi: 1080x1920

[⬇️ Download Hasil]
[👁️ Preview]
[🔄 Buat Baru]
```

Bot tidak otomatis mengirim full MP4 agar tidak menyebabkan download/cache yang tidak diperlukan.

Jika user menekan Preview:

```text
thumbnail / preview
```

dapat dikirim.

## Existing Core

Project awal memiliki media engine yang harus dipertahankan sebisa mungkin:

- TikTok URL validation
- yt-dlp
- ffprobe
- FFmpeg
- duration detection
- auto trim
- AB-BA grid
- TikTok OAuth
- TikTok Direct Post

## Target Structure

```text
tiktok_grid_telegram/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── security.py
│   ├── bot/
│   │   ├── handlers.py
│   │   ├── keyboards.py
│   │   └── states.py
│   ├── services/
│   │   ├── telegram.py
│   │   ├── media.py
│   │   ├── tiktok.py
│   │   └── jobs.py
│   └── storage/
│       ├── database.py
│       └── models.py
├── storage/
│   └── jobs/
├── tests/
├── .env.example
├── requirements.txt
├── README.md
├── PRD.md
├── ARCHITECTURE.md
├── DECISIONS.md
├── PROJECT_CONTEXT.md
└── PROGRESS.md
```

## Environment

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_WEBHOOK_URL=

TIKTOK_CLIENT_KEY=
TIKTOK_CLIENT_SECRET=
TIKTOK_REDIRECT_URI=
TIKTOK_SCOPES=video.publish

FFMPEG_BIN=ffmpeg
TMP_DIR=storage/jobs

MAX_VIDEO_MB=100
MAX_VIDEO_DURATION_SEC=180
MAX_CONCURRENT_JOBS=2
JOB_TTL_MINUTES=30
```

## Important Rule

Jangan menyimpan:

- source video secara permanen;
- trimmed video secara permanen;
- grid video setelah job selesai.

Storage bersifat temporary.

## Export Rule

Jika user menekan:

```text
⬇️ Download Hasil
```

server langsung meng-upload `grid.mp4` ke TikTok.

Tidak perlu:

```text
download ke HP → upload ulang ke TikTok
```

## Future

- Multiple layouts.
- Custom crop.
- Caption generator.
- Scheduled posting.
- Redis.
- PostgreSQL.
- Object storage jika volume meningkat.
- Job analytics.
