# TikTok Grid Telegram Bot

**Bahasa Indonesia** | [English](#english)

Telegram bot untuk membuat video grid vertikal dari dua URL TikTok.

Bot mengunduh dua video sumber, menyamakan durasinya, lalu membuat layout:

```text
A | B
-----
B | A
```

Output akhir adalah video MP4 vertikal **1080x1920 (9:16)** yang dapat dikirim kembali melalui Telegram, atau diekspor langsung ke TikTok (Direct Post).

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
- Export ke TikTok (Direct Post) — OAuth callback + Direct Post FILE_UPLOAD + status polling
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
TELEGRAM_BOT_TOKEN=<token-bot-telegram>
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

## Export ke TikTok (Direct Post)

Setelah grid selesai, tombol **📤 Export ke TikTok** mengirim file dari server langsung ke TikTok tanpa mengunduhnya ke HP:

```text
Grid MP4 di server
      |
      v
TikTok Direct Post (FILE_UPLOAD)
      |
      v
Publish status
      |
      v
Server cleanup
```

Alurnya:

1. Tekan 📤 Export ke TikTok.
2. Jika akun TikTok belum terhubung, bot mengirim tautan OAuth — buka tautan itu, izinkan akses posting video, lalu kembali ke bot.
3. Pilih siapa yang bisa melihat video (privasi) dari opsi yang diberikan TikTok.
4. Konfirmasi export. Bot mengunggah video, memantau status publikasi, lalu menghapus file di server setelah publikasi berhasil.

Syarat konfigurasi (di `.env`):

```env
TIKTOK_CLIENT_KEY=<client-key-aplikasi-tiktok>
TIKTOK_CLIENT_SECRET=<client-secret-aplikasi-tiktok>
TIKTOK_REDIRECT_URI=https://<domain-publik-anda>/tiktok/callback
TIKTOK_CAPTION=<caption-default-opsional>
```

Catatan:

- `TIKTOK_REDIRECT_URI` harus endpoint HTTPS publik yang mengarah ke route `/tiktok/callback` di server ini.
- Direct Post membutuhkan aplikasi TikTok dengan Content Posting API dan scope `video.publish`.
- TikTok membatasi aplikasi yang belum diaudit hanya untuk posting privat — baca dokumentasi resmi TikTok sebelum peluncuran produksi.
- Tombol **⬇️ Download Hasil** tetap mengirim file MP4 ke Telegram (dibatasi 50 MB oleh Bot API); export ke TikTok adalah alur terpisah.

## Testing

Jalankan:

```powershell
pytest -q
```

Baseline yang telah diverifikasi:

```text
11 passed
```

Test export (OAuth link, publikasi, cleanup) tersedia di `tests/test_export.py`.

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

Job lama dibersihkan berdasarkan konfigurasi TTL.

## TikTok Direct Post

Repository memiliki komponen dan pekerjaan historis terkait TikTok OAuth/Direct Post.

Workflow utama baseline saat ini adalah:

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

Direct Post **bukan requirement untuk menjalankan core grid renderer** — core tetap berjalan tanpa kredensial TikTok, dan export hanya aktif bila OAuth sudah dikonfigurasi.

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

Pastikan `BOT_SECRET` di `.env` diisi dengan nilai acak yang kuat — nilai default di `app/config.py` hanya placeholder dan **tidak boleh dipakai di production**, karena kunci enkripsi token TikTok diturunkan dari nilai tersebut.

## Development Rules

Core downloader dan grid renderer yang sudah stabil harus dipertahankan.

Sebelum perubahan besar:

1. Pastikan kondisi Git diketahui.
2. Jalankan test suite.
3. Lakukan perubahan secara terukur.
4. Jalankan test suite kembali.
5. Review `git diff`.
6. Commit hanya setelah baseline kembali hijau.

## License

Proyek ini dilisensikan di bawah MIT License — lihat file [LICENSE](LICENSE).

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

---

<a id="english"></a>

# TikTok Grid Telegram Bot (English)

A Telegram bot that builds a vertical grid video from two TikTok URLs.

The bot downloads two source videos, matches their duration, and renders this layout:

```text
A | B
-----
B | A
```

The final output is a vertical **1080x1920 (9:16)** MP4 video that can be sent back through Telegram, or exported straight to TikTok (Direct Post).

## Current Status

Current baseline:

- Telegram bot using long polling
- Two TikTok URLs as input
- Primary download via `yt-dlp`
- Browser fallback via Playwright + Chromium
- Video validation via `ffprobe`
- Automatic duration matching
- FFmpeg single-pass grid rendering
- H.264/AAC 1080x1920 output
- SQLite job storage
- Temporary-file cleanup
- Telegram result download
- Export to TikTok (Direct Post) — OAuth callback + Direct Post FILE_UPLOAD + status polling
- Automated test suite

The current baseline has been verified with:

```text
11 passed
```

Affiliate automation is not part of this baseline yet. It will be built as the next layer without rebuilding the core grid renderer.

## Requirements

Recommended:

- Windows 10/11
- Python 3.12+
- Git
- FFmpeg + ffprobe
- Telegram Bot Token

Check FFmpeg:

```powershell
ffmpeg -version
ffprobe -version
```

## Installation

Clone the repository:

```powershell
git clone https://github.com/faiziahanum96-rgb/tiktok-grid-telegram-bot.git
cd tiktok-grid-telegram-bot
```

Create a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Upgrade pip and install dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install the Chromium build used by Playwright:

```powershell
python -m playwright install chromium
```

## Configuration

Create `.env` from the template:

```powershell
Copy-Item .env.example .env
```

Then fill in your local configuration in `.env`.

Minimum for Telegram:

```env
TELEGRAM_BOT_TOKEN=<your-telegram-bot-token>
```

`.env.example` is only a template.

**Do not commit `.env` or any real credentials.**

## Running

Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Run the bot:

```powershell
python run.py
```

Health endpoint:

```text
http://localhost:8000/health
```

The Telegram bot uses **long polling**, so local use does not need a public Telegram webhook.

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

The downloader tries `yt-dlp` first.

If TikTok does not expose a usable video stream through the primary path, the downloader can use the Playwright/Chromium browser fallback.

Downloaded files are verified with `ffprobe` before being passed to the renderer.

## Grid Renderer

Output layout:

```text
+---------+---------+
|    A    |    B    |
+---------+---------+
|    B    |    A    |
+---------+---------+
```

Each tile is **540x960**.

Videos are scaled and cropped to fill the tile without forcing an aspect-ratio change.

Main output:

- Resolution: `1080x1920`
- Aspect ratio: `9:16`
- Video codec: H.264
- Pixel format: `yuv420p`
- Audio: AAC
- MP4 fast-start
- Duration follows the shortest source

Audio uses source A when audio is available.

## Export to TikTok (Direct Post)

After the grid is ready, the **📤 Export to TikTok** button sends the file from the server straight to TikTok without downloading it to the phone:

```text
Grid MP4 on the server
      |
      v
TikTok Direct Post (FILE_UPLOAD)
      |
      v
Publish status
      |
      v
Server cleanup
```

Flow:

1. Tap 📤 Export to TikTok.
2. If no TikTok account is linked yet, the bot sends an OAuth link — open it, authorize video posting, then come back to the bot.
3. Pick who can see the video (privacy) from the options TikTok provides.
4. Confirm the export. The bot uploads the video, polls the publish status, then deletes the server file after a successful publish.

Configuration (in `.env`):

```env
TIKTOK_CLIENT_KEY=<your-tiktok-app-client-key>
TIKTOK_CLIENT_SECRET=<your-tiktok-app-client-secret>
TIKTOK_REDIRECT_URI=https://<your-public-domain>/tiktok/callback
TIKTOK_CAPTION=<optional-default-caption>
```

Notes:

- `TIKTOK_REDIRECT_URI` must be a public HTTPS endpoint pointing at this server's `/tiktok/callback` route.
- Direct Post requires a TikTok app with the Content Posting API and the `video.publish` scope.
- TikTok restricts unaudited apps to private posting — read the official TikTok documentation before a production launch.
- The **⬇️ Download Hasil** button still sends the MP4 file to Telegram (limited to 50 MB by the Bot API); exporting to TikTok is a separate flow.

## Testing

Run:

```powershell
pytest -q
```

Verified baseline:

```text
11 passed
```

Export tests (OAuth link, publishing, cleanup) live in `tests/test_export.py`.

After changes to the downloader, renderer, Telegram handler, storage, or dependencies, run the test suite before committing.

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

Runtime data is stored in the `storage/` folder.

Temporary/output files and the SQLite database are not meant to be committed to the Git repository.

Old jobs are cleaned up based on the configured TTL.

## TikTok Direct Post

The repository has components and historical work related to TikTok OAuth/Direct Post.

The current baseline workflow is:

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

Direct Post is **not required to run the core grid renderer** — the core runs without TikTok credentials, and export is only active once OAuth is configured.

If the historical documentation in `docs/` differs from the workflow in this README, use the README as the reference for the current project baseline.

## Documentation

Technical documentation, design decisions, old progress notes, and downloader fix history are available in:

```text
docs/
```

`README.md` is the main guide for the current project baseline.

## Security

Do not commit:

- `.env`
- Telegram bot token
- TikTok client secret
- OAuth access token
- OAuth refresh token
- cookies
- any other private credentials

Use `.env.example` only as a configuration template.

Make sure `BOT_SECRET` in `.env` is set to a strong random value — the default in `app/config.py` is only a placeholder and **must not be used in production**, because the TikTok token encryption key is derived from it.

## Development Rules

The stable core downloader and grid renderer must be preserved.

Before a large change:

1. Make sure the Git state is known.
2. Run the test suite.
3. Make changes in small, measured steps.
4. Run the test suite again.
5. Review `git diff`.
6. Commit only after the baseline is green again.

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file.

## Next Phase

The next development phase is **Affiliate Automation v1**.

The next layer is planned to reuse the existing grid renderer to add:

- content metadata
- hooks
- captions
- CTAs
- hashtags
- content queue
- controlled publishing workflow

The core renderer does not need to be rebuilt.
