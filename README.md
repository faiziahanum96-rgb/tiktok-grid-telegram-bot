# TikTok Grid Telegram Bot

Telegram bot untuk membuat video grid vertikal dari dua URL TikTok.

Bot mengunduh dua video sumber, menyamakan durasinya, lalu membuat layout:

```text
A | B
-----
B | A
```

Output akhir adalah video MP4 vertikal **1080x1920 (9:16)** yang dapat dikirim kembali melalui Telegram.

## Current Status

Baseline saat ini:

- Telegram bot menggunakan long polling
- Input 2 URL TikTok
- Download utama menggunakan `yt-dlp`
- Browser fallback menggunakan Playwright + Chromium
- Validasi video menggunakan `ffprobe`
- Automatic duration matching
- FFmpeg single-pass grid rendering
- Output H.264/AAC 1080x1920
- SQLite job storage
- Temporary-file cleanup
- Telegram result download
- Automated test suite

Baseline saat ini telah diverifikasi dengan:

```text
11 passed
```

Affiliate automation belum menjadi bagian dari baseline ini. Fitur tersebut akan dibangun sebagai layer berikutnya tanpa membangun ulang core grid renderer.

## Requirements

Direkomendasikan:

- Windows 10/11
- Python 3.12+
- Git
- FFmpeg + ffprobe
- Telegram Bot Token

Cek FFmpeg:

```powershell
ffmpeg -version
ffprobe -version
```

## Installation

Clone repository:

```powershell
git clone https://github.com/faiziahanum96-rgb/tiktok-grid-telegram-bot.git
cd tiktok-grid-telegram-bot
```

Buat virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Upgrade pip dan install dependency:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install Chromium yang digunakan Playwright:

```powershell
python -m playwright install chromium
```

## Configuration

Buat `.env` dari template:

```powershell
Copy-Item .env.example .env
```

Kemudian isi konfigurasi lokal di `.env`.

Minimal untuk Telegram:

```env
TELEGRAM_BOT_TOKEN=YOUR_TELEGRAM_BOT_TOKEN
```

`.env.example` hanya merupakan template.

**Jangan commit `.env` atau credential asli.**

## Running

Aktifkan virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Jalankan bot:

```powershell
python run.py
```

Health endpoint:

```text
http://localhost:8000/health
```

Telegram bot menggunakan **long polling**, sehingga penggunaan lokal tidak membutuhkan public Telegram webhook.

## Main Workflow

```text
Telegram
   |
   v
TikTok URL A + B
   |
   v
Downloader
   |
   +---- yt-dlp
   |
   +---- Playwright/Chromium fallback
   |
   v
ffprobe validation
   |
   v
Duration matching
   |
   v
FFmpeg grid renderer
   |
   v
1080x1920 MP4
   |
   v
Telegram result
```

Downloader mencoba `yt-dlp` terlebih dahulu.

Jika TikTok tidak menyediakan video stream yang dapat digunakan melalui jalur utama, downloader dapat menggunakan browser fallback berbasis Playwright/Chromium.

File hasil download diverifikasi menggunakan `ffprobe` sebelum diteruskan ke renderer.

## Grid Renderer

Layout output:

```text
+---------+---------+
|    A    |    B    |
+---------+---------+
|    B    |    A    |
+---------+---------+
```

Setiap tile berukuran **540x960**.

Video di-scale dan di-crop untuk mengisi tile tanpa memaksa perubahan aspect ratio.

Output utama:

- Resolution: `1080x1920`
- Aspect ratio: `9:16`
- Video codec: H.264
- Pixel format: `yuv420p`
- Audio: AAC
- MP4 fast-start
- Duration mengikuti sumber terpendek

Audio menggunakan sumber A jika audio tersedia.

## Testing

Jalankan:

```powershell
pytest -q
```

Baseline yang telah diverifikasi:

```text
11 passed
```

Setelah perubahan pada downloader, renderer, Telegram handler, storage, atau dependency, jalankan test suite sebelum commit.

## Project Structure

```text
tiktok-grid-telegram-bot/
|
+-- app/
|   +-- bot/
|   +-- services/
|   +-- storage/
|
+-- docs/
|   +-- ARCHITECTURE.md
|   +-- DECISIONS.md
|   +-- PRD.md
|   +-- PROGRESS.md
|   +-- PROJECT_CONTEXT.md
|   +-- TIKTOK_DOWNLOAD_FIX.md
|   +-- TIKTOK_DOWNLOAD_FIX_V3.md
|
+-- storage/
+-- tests/
|
+-- .env.example
+-- .gitignore
+-- pytest.ini
+-- requirements.txt
+-- README.md
+-- run.py
```

## Storage

Runtime data disimpan di folder `storage/`.

Temporary/output files dan SQLite database tidak dimaksudkan untuk dimasukkan ke Git repository.

File media lama dibersihkan berdasarkan `MEDIA_TTL_MINUTES` (default 30 menit).
Metadata job dan kandidat tetap tersedia setelah file dihapus; retensinya diatur
terpisah melalui `METADATA_RETENTION_DAYS` (default 90 hari). Konfigurasi lama
`JOB_TTL_MINUTES` tetap digunakan sebagai fallback jika `MEDIA_TTL_MINUTES`
belum diisi. Lihat `docs/AUTOMATION_FOUNDATION.md` untuk detailnya.

Structured content analysis juga disimpan sebagai metadata per job dan tetap
tersedia setelah file media dibersihkan. API dan kontrak provider dijelaskan
di `docs/AUTOMATION_FOUNDATION.md`; belum ada provider AI yang aktif.

## TikTok Direct Post

Repository memiliki komponen dan pekerjaan historis terkait TikTok OAuth/Direct Post.

Namun workflow utama baseline saat ini adalah:

```text
TikTok sources
      |
      v
Grid renderer
      |
      v
MP4 result
      |
      v
Telegram
```

Direct Post **bukan requirement untuk menjalankan core grid renderer**.

Jika dokumentasi historis di `docs/` berbeda dengan workflow pada README ini, gunakan README sebagai referensi baseline project saat ini.

## Documentation

Dokumentasi teknis, keputusan desain, progress lama, dan riwayat perbaikan downloader tersedia di:

```text
docs/
```

`README.md` merupakan panduan utama untuk baseline project saat ini.

## Security

Jangan commit:

- `.env`
- Telegram bot token
- TikTok client secret
- OAuth access token
- OAuth refresh token
- cookies
- private credentials lainnya

Gunakan `.env.example` hanya sebagai template konfigurasi.

## Development Rules

Core downloader dan grid renderer yang sudah stabil harus dipertahankan.

Sebelum perubahan besar:

1. Pastikan kondisi Git diketahui.
2. Jalankan test suite.
3. Lakukan perubahan secara terukur.
4. Jalankan test suite kembali.
5. Review `git diff`.
6. Commit hanya setelah baseline kembali hijau.

## Next Phase

Tahap pengembangan berikutnya adalah **Affiliate Automation v1**.

Layer berikutnya direncanakan memanfaatkan grid renderer yang sudah ada untuk menambahkan:

- metadata konten
- hook
- caption
- CTA
- hashtag
- content queue
- workflow publikasi yang terkontrol

Core renderer tidak perlu dibangun ulang.
