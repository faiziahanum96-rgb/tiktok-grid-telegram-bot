# ARCHITECTURE — TikTok Grid Telegram Bot

## 1. High-Level

```text
User Phone
   │
   │ URL + Button
   ▼
Telegram Bot API
   │
   ▼
Telegram Adapter
   │
   ▼
Job Manager
   │
   ├───────────────┐
   ▼               ▼
Database          Worker
                   │
          ┌────────┴────────┐
          ▼                 ▼
        yt-dlp            FFmpeg
          │                 │
          └────────┬────────┘
                   ▼
                grid.mp4
                   │
          ┌────────┴────────┐
          ▼                 ▼
      TikTok API       Optional Preview
          │                 │
          ▼                 ▼
       Publish           Telegram
          │
          ▼
     Server Cleanup
```

## 2. Prinsip Storage Utama

**HP user bukan processing storage.**

User hanya mengirim:

```text
https://www.tiktok.com/...
```

Server yang melakukan download.

```text
HP
 │
 └── URL
      ↓
 Telegram
      ↓
 Bot Server
      ↓
 Server Temporary Storage
```

Dengan desain ini, source dan intermediate files tidak perlu disimpan di galeri/download folder HP.

## 3. Direct-to-TikTok Strategy

Untuk tombol Export:

```text
grid.mp4
   ↓
TikTok upload
   ↓
publish
   ↓
delete grid.mp4
```

Tidak perlu:

```text
grid.mp4
 ↓
Telegram
 ↓
HP
 ↓
TikTok
```

Ini menghemat bandwidth user dan storage HP.

## 4. Media Pipeline

```text
URL A ──┐
        ├── yt-dlp ── source A
URL B ──┘            source B
                         │
                         ▼
                      ffprobe
                         │
                         ▼
                 min(duration A,B)
                         │
                         ▼
                    FFmpeg trim
                         │
                         ▼
                     xstack
                         │
                         ▼
                     grid.mp4
```

## 5. Storage Lifecycle

Recommended directory:

```text
storage/
└── jobs/
    └── <job_id>/
        ├── source_a.mp4
        ├── source_b.mp4
        ├── trimmed_a.mp4
        ├── trimmed_b.mp4
        └── grid.mp4
```

Tahapan cleanup:

```text
Download
  ↓
source files
  ↓
Trim
  ↓
delete source files
  ↓
Grid
  ↓
delete trimmed files
  ↓
TikTok export
  ↓
delete grid
```

Untuk menghemat disk lebih jauh, implementasi dapat memakai FFmpeg temporary files dan menghapus source segera setelah tidak diperlukan.

## 6. Optional Preview

Preview tidak wajib.

Urutan UX:

```text
Grid selesai

[⬇️ Download Hasil]
[👁️ Preview]
[🔄 Buat Baru]
```

Jika Preview:

```text
grid.mp4
 ↓
thumbnail
 ↓
Telegram
```

Thumbnail jauh lebih hemat storage/bandwidth daripada full MP4.

## 7. Bot State

```text
IDLE
 ↓
WAITING_URL_A
 ↓
WAITING_URL_B
 ↓
URLS_READY
 ↓
DOWNLOADING
 ↓
TRIMMING
 ↓
GRID_READY
 ↓
EXPORTING
 ↓
PUBLISHED
```

## 8. Worker

FFmpeg dan yt-dlp tidak boleh memblokir event loop.

MVP:

```python
await asyncio.to_thread(...)
```

Production:

```text
Telegram → Redis → Worker → FFmpeg
```

Batasi concurrent jobs agar disk/CPU tidak habis.

## 9. Database

Production schema minimal:

```text
users
sessions
jobs
tiktok_accounts
oauth_states
```

Job menyimpan metadata:

```text
job_id
telegram_user_id
status
duration_a
duration_b
target_duration
output_path
created_at
expires_at
```

Database tidak menyimpan binary video.

## 10. Security

- Telegram user ID sebagai principal.
- Callback hanya boleh diproses oleh pemilik job.
- TikTok OAuth state signed.
- Token TikTok encrypted at rest.
- TikTok URL allowlist.
- File size limit.
- Duration limit.
- Rate limit.
- Random job directory.
- Jangan pernah menerima arbitrary filesystem path.
- Cleanup wajib dijalankan pada success maupun failure.

## 11. Recommended Deployment

MVP:

```text
1 VPS
 ├── FastAPI
 ├── Telegram Bot
 ├── FFmpeg
 └── temporary disk
```

Production:

```text
App Server
   │
   ├── PostgreSQL
   ├── Redis
   └── Worker Server
          │
          └── temporary SSD
```

Tidak perlu menyimpan video permanen di database.
