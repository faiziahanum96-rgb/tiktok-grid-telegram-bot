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
- Telegram Bot token dari BotFather

## Instalasi

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Isi `.env` minimal:

```env
TELEGRAM_BOT_TOKEN=isi_token_dari_BotFather
BOT_SECRET=ganti_dengan_secret_random
```

**Tidak perlu domain, TikTok Client Key, atau TikTok Client Secret untuk versi ini.**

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
- Grid 2x2 AB-BA, 1080x1920.
- Setiap kotak dipaksa tepat 540x960 dengan center-crop agar empat kotak sejajar tanpa padding kosong.
- Processing server-side.
- Progress bar live di Telegram untuk download A/B, trim A/B, render grid, dan upload hasil.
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
trim + grid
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
