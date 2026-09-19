# TikTok Grid Telegram Bot

Bot Telegram server-side untuk mengubah **2 URL TikTok publik** menjadi video grid 2x2:

```text
A B
B A
```

## Workflow

```text
🎬 Input URL Video TikTok
        ↓
   URL A → URL B
        ↓
✂️ Auto Trim Video
        ↓
    ▦ Grid Video
        ↓
👁️ Preview (opsional)
        ↓
⬇️ Download Hasil (manual)
```

Download dan FFmpeg berjalan di server. Video final **tidak otomatis dikirim ke HP**; bot hanya mengirimnya ketika tombol `⬇️ Download Hasil` ditekan.

## Prasyarat Windows

- Python 3.11+
- FFmpeg + ffprobe di PATH
- Chromium untuk Playwright (dipasang dengan `python -m playwright install chromium`)
- Telegram Bot token dari BotFather

## Instalasi

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium
copy .env.example .env
```

Isi `.env` minimal:

```env
TELEGRAM_BOT_TOKEN=isi_token_dari_BotFather
BOT_SECRET=ganti_dengan_secret_random
```

**Tidak perlu domain, TikTok Client Key, atau TikTok Client Secret untuk versi ini.**

### TikTok downloader fallback

Bot mencoba `yt-dlp` terlebih dahulu. Jika TikTok hanya mengekspos audio atau hasil tidak memiliki video stream, bot otomatis beralih ke Playwright/Chromium. Browser mengambil MP4 melalui session yang sama; signed MP4 URL tidak dikirim ke `requests`, karena URL tersebut dapat menghasilkan HTTP 403 jika dipanggil di luar browser session.

Untuk instalasi baru, setelah `pip install -r requirements.txt` wajib jalankan:

```powershell
python -m playwright install chromium
```

Jalankan:

```powershell
python run.py
```

Health check:

```text
http://localhost:8000/health
```

Telegram menggunakan long polling, jadi bot dapat berjalan dari PC tanpa webhook Telegram dan tanpa domain publik.

## Fitur

- Interactive Telegram Inline Keyboard.
- Input URL Video A dan B.
- Auto trim memakai durasi video terpendek.
- Grid 2x2 AB-BA, output selalu 1080x1920 (9:16).
- Input A/B boleh berbeda ukuran dan rasio. Setiap video di-scale untuk memenuhi tile 540x960 lalu center-crop ke 540x960, sehingga empat tile selalu sejajar tanpa celah/padding.
- Processing server-side.
- Progress bar live di Telegram untuk download A/B, render grid, dan upload hasil.
- Optional thumbnail preview.
- Download hasil secara manual melalui Telegram.
- Temporary storage + TTL cleanup.
- SQLite job metadata.
- Batas concurrency, ukuran file, dan durasi.

## Catatan download

Telegram Bot API standar memiliki batas upload bot untuk video sekitar **50 MB**. Jika hasil grid lebih besar dari 50 MB, bot tidak akan mengirimkannya dan file tetap berada sementara di server.

## Storage

```text
source A/B
   ↓
single-pass: trim + scale + grid + encode
   ↓
hapus source
   ↓
grid.mp4
   ↓
Download Hasil (jika diminta)
   ↓
TTL cleanup
```

## TikTok export

Integrasi Direct Post TikTok sengaja **ditunda** pada versi ini. Nantinya dapat diaktifkan kembali setelah konfigurasi TikTok Developer/OAuth dan deployment HTTPS siap.

## Legal

Gunakan hanya konten yang berhak kamu proses/unduh dan patuhi Terms of Service serta copyright platform.

## Performance / Single-pass FFmpeg

Untuk mengurangi beban CPU terutama pada VPS gratis/shared CPU, tahap persiapan tidak melakukan re-encode. Bot hanya mengunduh A/B dan membaca durasi. Saat `▦ Grid Video` dijalankan, **satu proses FFmpeg** melakukan trim ke durasi terpendek + scale/crop ke 540x960 + komposisi AB/BA + encode H.264.

Pengaturan speed yang dipakai: `libx264`, `preset veryfast`, `crf 22`, auto threads, dan scale `fast_bilinear`. Download segmented memakai hingga 4 fragment secara paralel bila sumber mendukungnya.

Dengan begitu A/B tidak mengalami encode intermediate sebelum grid, sehingga CPU dan waktu proses lebih hemat.
