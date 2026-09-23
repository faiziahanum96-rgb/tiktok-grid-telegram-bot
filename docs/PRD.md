# PRD — TikTok Grid Telegram Bot

## 1. Tujuan

Mengubah project TikTok Grid menjadi Telegram Bot interaktif. User menjalankan workflow utama melalui tombol Telegram, bukan command yang rumit.

Target workflow:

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

## 2. Tombol Interaktif

Menu utama:

- `🎬 Input URL Video TikTok`
- `▦ Grid Video`
- `✂️ Auto Trim Video`
- `⬇️ Download Hasil`
- `🔄 Reset / Buat Baru`
- `❓ Bantuan`

Tombol harus context-aware.

### State kosong

```text
[🎬 Input URL Video TikTok]
```

### URL A+B sudah tersedia

```text
[✂️ Auto Trim Video]
[▦ Grid Video]
```

### Grid selesai

```text
[⬇️ Download Hasil]
[🔄 Buat Baru]
```

## 3. Input URL

Ketika user menekan `🎬 Input URL Video TikTok`:

1. Bot meminta URL Video A.
2. Validasi URL.
3. Bot meminta URL Video B.
4. Validasi URL.
5. Simpan hanya metadata/path job di server.
6. Tampilkan menu proses.

Bot tidak meminta user meng-upload ulang file TikTok ke Telegram.

## 4. Auto Trim

`✂️ Auto Trim Video` melakukan:

```python
target_duration = min(duration_a, duration_b)
```

Kedua video dipotong dari timestamp 0 sampai `target_duration`.

Contoh:

```text
A = 13.7 detik
B = 10.2 detik

Target = 10.2 detik
```

## 5. Grid Video

`▦ Grid Video` menghasilkan default:

```text
A B
B A
```

Output:

- 1080x1920
- 2x2 tile
- H.264
- AAC bila audio tersedia
- yuv420p
- faststart

Jika Auto Trim belum dilakukan, Grid Video boleh memanggil auto-trim otomatis.

## 6. Download Hasil

`⬇️ Download Hasil` harus memproses file **langsung dari server ke TikTok**, tanpa mengharuskan video final di-download ke HP.

Flow:

```text
Grid MP4 di server
      ↓
TikTok Direct Post
      ↓
Publish status
      ↓
Server cleanup
```

Jika OAuth belum ada:

```text
Export
 ↓
[🔐 Hubungkan TikTok]
 ↓
TikTok OAuth
 ↓
Callback
 ↓
Direct Post
```

## 7. Storage Strategy — Prioritas

Tujuan desain: **HP user tidak menjadi tempat penyimpanan source atau hasil intermediate.**

### Jangan lakukan

```text
TikTok
 ↓
Download ke HP
 ↓
Upload ke bot
 ↓
Download lagi
```

### Lakukan

```text
Telegram
  ↓
URL TikTok
  ↓
Server
  ↓
yt-dlp
  ↓
FFmpeg
  ↓
Grid MP4
  ↓
TikTok API
  ↓
Delete temporary files
```

Telegram hanya menjadi remote control.

### Telegram result

Secara default, setelah grid selesai bot dapat menawarkan:

```text
[⬇️ Download Hasil]
[👁️ Preview]
[🔄 Buat Baru]
```

Jangan otomatis mengirim file MP4 penuh jika tujuan user adalah export TikTok. Preview hanya dikirim ketika diminta.

## 8. Preview hemat storage

Jika user meminta preview:

- kirim thumbnail/frame terlebih dahulu;
- opsional kirim preview MP4 beresolusi lebih rendah;
- jangan kirim source A/B;
- jangan mengirim beberapa salinan file.

Preview dapat memiliki TTL dan file server tetap dibersihkan setelah job selesai.

## 9. Storage Lifecycle

Contoh:

```text
job/
 ├── source_a.mp4
 ├── source_b.mp4
 ├── trimmed_a.mp4
 ├── trimmed_b.mp4
 └── grid.mp4
```

Setelah grid berhasil:

```text
delete source_a
delete source_b
delete trimmed_a
delete trimmed_b
```

Setelah TikTok publish berhasil:

```text
delete grid.mp4
```

Jika export gagal, grid disimpan hanya selama retention period yang singkat.

## 10. Limits

Konfigurasi:

```env
MAX_VIDEO_MB=
MAX_VIDEO_DURATION_SEC=
JOB_TTL_MINUTES=
MAX_CONCURRENT_JOBS=
```

Server harus menolak file terlalu besar atau durasi terlalu panjang sebelum menghabiskan resource.

## 11. Acceptance Criteria

- Semua fungsi utama bisa dijalankan melalui tombol.
- User cukup mengirim dua URL TikTok.
- Source video tidak perlu masuk ke storage HP.
- Server mengunduh dan memproses video.
- Auto trim menggunakan video terpendek.
- Grid default AB-BA 1080x1920.
- Export TikTok menggunakan file server.
- Setelah selesai, temporary media dihapus otomatis.
- Preview bersifat opsional.
