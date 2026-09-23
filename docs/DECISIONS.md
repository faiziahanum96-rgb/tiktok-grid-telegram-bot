# DECISIONS — TikTok Grid Telegram Bot

## D-001 — Telegram sebagai UI

**Accepted**

Telegram menjadi interface utama dengan Inline Keyboard/Reply Keyboard.

## D-002 — Button-first UX

**Accepted**

User utama cukup melakukan:

```text
🎬 Input URL Video TikTok
✂️ Auto Trim Video
▦ Grid Video
⬇️ Download Hasil
```

Command seperti `/start` hanya sebagai entry point.

## D-003 — Server-side processing

**Accepted**

HP hanya mengirim URL. Download dan FFmpeg dilakukan server-side.

Alasan:

- menghemat storage HP;
- menghemat CPU/baterai HP;
- menghindari upload source dari HP;
- mempermudah automation;
- memungkinkan export langsung ke TikTok.

## D-004 — Tidak otomatis mengirim MP4 penuh ke Telegram

**Accepted**

Setelah grid selesai, bot tidak otomatis mengirim file besar ke user jika tujuan akhirnya adalah TikTok.

Default:

```text
[⬇️ Download Hasil]
[👁️ Preview]
```

User hanya menerima MP4 penuh jika memang meminta download/preview penuh.

## D-005 — Direct server-to-TikTok export

**Accepted**

Export menggunakan file yang masih berada di server.

```text
Server grid.mp4
      ↓
TikTok API
      ↓
cleanup
```

Bukan:

```text
Server
 ↓
Telegram
 ↓
HP
 ↓
TikTok
```

## D-006 — Auto trim berdasarkan video terpendek

**Accepted**

```python
target_duration = min(duration_a, duration_b)
```

## D-007 — Default layout AB-BA

**Accepted**

```text
A B
B A
```

1080x1920.

## D-008 — Temporary files only

**Accepted**

Video tidak menjadi permanent storage.

Retention pendek dan cleanup otomatis.

## D-009 — Thumbnail-first preview

**Accepted**

Preview pertama berupa thumbnail/frame. Full preview MP4 bersifat optional.

## D-010 — Database tidak menyimpan binary

**Accepted**

Database menyimpan metadata job, bukan file video.

## D-011 — In-memory state hanya MVP

**Accepted for development**

Production menggunakan persistent DB.

## D-012 — Worker untuk media processing

**Accepted**

MVP dapat menggunakan `asyncio.to_thread`; production menggunakan queue/worker.

## D-013 — TikTok token encrypted

**Mandatory before production**

Access/refresh token tidak boleh plaintext.

## D-014 — Cleanup on every outcome

**Mandatory**

Cleanup harus berjalan ketika:

- success;
- failed download;
- failed FFmpeg;
- canceled job;
- expired job;
- failed TikTok export.

## D-015 — Storage budget

Server harus memiliki batas:

```text
MAX_VIDEO_MB
MAX_VIDEO_DURATION_SEC
MAX_CONCURRENT_JOBS
JOB_TTL_MINUTES
```

Tujuannya mencegah satu user memenuhi disk server.
