import asyncio
import os
import secrets
import time
from pathlib import Path

from ..config import settings
from ..state import get_session, reset_session
from ..services.media import validate_tiktok_url, auto_trim_pair_async, render_grid_async, cleanup_result, cleanup_work_dir, make_thumbnail
from ..services.tiktok import connect_url, creator_info, direct_post_file, refresh_access_token, wait_publish, TikTokError
from ..storage.database import db
from .keyboards import main_menu, cancel_keyboard, export_privacy_keyboard, confirm_export_keyboard
from .telegram import tg, inline_keyboard

job_semaphore = asyncio.Semaphore(settings.max_concurrent_jobs)


class TelegramProgress:
    """Throttled live progress-bar editor for Telegram messages."""

    def __init__(self, chat_id: int):
        self.chat_id = chat_id
        self.message_id = None
        self.latest = (0.0, "Menyiapkan proses...")
        self.last_sent = 0.0
        self.task = None
        self.interval = 1.0  # Telegram-friendly edit frequency.

    @staticmethod
    def _bar(percent: float, width: int = 20) -> str:
        filled = int(round(max(0.0, min(100.0, percent)) / 100.0 * width))
        return "█" * filled + "░" * (width - filled)

    async def start(self, title: str):
        self.message_id = (await tg.send_message(
            self.chat_id,
            f"⏳ *{title}*\n\n[{self._bar(0)}] 0%\nMenyiapkan..."
        ))["message_id"]
        return self

    def schedule(self, percent: float, status: str):
        # This method is called from the event-loop thread. Media workers use
        # call_soon_threadsafe() to get here safely.
        self.latest = (max(0.0, min(100.0, percent)), status)
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._flush())

    async def _flush(self):
        while self.message_id is not None:
            wait = self.interval - (time.monotonic() - self.last_sent)
            if wait > 0:
                await asyncio.sleep(wait)
            percent, status = self.latest
            try:
                await tg.edit_message(
                    self.chat_id,
                    self.message_id,
                    f"⏳ *Proses berjalan*\n\n[{self._bar(percent)}] *{percent:.0f}%*\n{status}"
                )
                self.last_sent = time.monotonic()
            except Exception as exc:
                print(f"telegram progress edit warning: {exc}")
                self.last_sent = time.monotonic()
            # If nothing changed while the request was in flight, we're done.
            if (percent, status) == self.latest:
                self.task = None
                return

    async def finish(self, title: str, detail: str):
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        self.task = None
        if self.message_id is not None:
            await tg.edit_message(
                self.chat_id,
                self.message_id,
                f"✅ *{title}*\n\n[{self._bar(100)}] *100%*\n{detail}"
            )
            self.last_sent = time.monotonic()

    async def fail(self, title: str, detail: str):
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
        self.task = None
        if self.message_id is not None:
            await tg.edit_message(
                self.chat_id,
                self.message_id,
                f"❌ *{title}*\n\n{detail}"
            )


def _thread_progress(reporter: TelegramProgress):
    loop = asyncio.get_running_loop()

    def callback(percent: float, status: str):
        loop.call_soon_threadsafe(reporter.schedule, percent, status)

    return callback


def _uid(update):
    if "message" in update:
        return str(update["message"]["from"]["id"])
    return str(update["callback_query"]["from"]["id"])


def _chat_id(update):
    if "message" in update:
        return update["message"]["chat"]["id"]
    return update["callback_query"]["message"]["chat"]["id"]


async def send_menu(chat_id, user_id, prefix=""):
    s = get_session(user_id)
    await tg.send_message(chat_id, prefix or "🎬 *TikTok Grid Bot*\n\nPilih aksi:", main_menu(s))


async def start_trim_job(user_id, chat_id):
    s = get_session(user_id)
    if not s.link_a or not s.link_b:
        await tg.send_message(chat_id, "❌ Dua URL TikTok belum lengkap.", main_menu(s))
        return
    if s.trimmed_a and s.trimmed_b and s.work_dir and os.path.exists(s.trimmed_a) and os.path.exists(s.trimmed_b):
        await tg.send_message(chat_id, f"✅ Auto trim sudah siap: {s.duration:.1f} detik.", main_menu(s))
        return
    s.step = "TRIMMING"
    s.job_id = s.job_id or secrets.token_hex(8)
    db.upsert_job(s.job_id, user_id, "trimming", s.link_a, s.link_b)
    asyncio.create_task(_run_trim_job(user_id, chat_id, s.job_id, s.link_a, s.link_b))


async def _run_trim_job(user_id, chat_id, job_id, a, b):
    async with job_semaphore:
        reporter = await TelegramProgress(chat_id).start("Prepare Video + Download")
        try:
            progress = _thread_progress(reporter)
            work_dir, ta, tb, duration = await auto_trim_pair_async(a, b, progress)
            s = get_session(user_id)
            s.work_dir, s.trimmed_a, s.trimmed_b = work_dir, ta, tb
            s.duration, s.trimmed, s.step = duration, True, "TRIMMED"
            db.upsert_job(job_id, user_id, "trimmed", s.link_a, s.link_b, duration=duration, work_dir=work_dir)
            await reporter.finish(
                "Video siap",
                f"Durasi target: {duration:.1f} detik\nInput A/B boleh beda ukuran/rasio. Saat Grid, FFmpeg akan trim + crop ke 9:16 + susun A-B / B-A dalam satu encode.\n\nTekan ▦ Grid Video untuk membuat hasil 1080×1920."
            )
            await tg.send_message(chat_id, "Pilih langkah berikutnya:", main_menu(s))
        except Exception as e:
            db.upsert_job(job_id, user_id, "failed")
            await reporter.fail("Persiapan video gagal", str(e)[:800])
            reset_session(user_id)
            await tg.send_message(chat_id, "Job gagal. Kamu bisa mencoba lagi.", main_menu(get_session(user_id)))


async def start_grid_job(user_id, chat_id):
    s = get_session(user_id)
    if not s.trimmed_a or not s.trimmed_b or not s.work_dir:
        await tg.send_message(chat_id, "ℹ️ Video belum disiapkan. Bot akan menyiapkan A/B dulu.", main_menu(s))
        await start_trim_job(user_id, chat_id)
        return
    if s.result_path and os.path.exists(s.result_path):
        await tg.send_message(chat_id, f"✅ Grid sudah siap. Durasi {s.duration:.1f} detik.", main_menu(s))
        return
    s.step = "RENDERING"
    asyncio.create_task(_run_grid_job(user_id, chat_id, s.job_id, s.trimmed_a, s.trimmed_b, s.work_dir, s.duration))


async def _run_grid_job(user_id, chat_id, job_id, ta, tb, work_dir, duration):
    async with job_semaphore:
        reporter = await TelegramProgress(chat_id).start("Membuat Grid Video")
        try:
            progress = _thread_progress(reporter)
            out = str(Path(settings.public_dir) / f"{job_id}_grid.mp4")
            await render_grid_async(ta, tb, out, duration, progress)
            cleanup_work_dir(work_dir)
            s = get_session(user_id)
            s.result_path, s.grid_ready, s.step = out, True, "RESULT"
            s.trimmed_a = s.trimmed_b = s.work_dir = None
            db.upsert_job(job_id, user_id, "grid_ready", result_path=out, duration=duration)
            await reporter.finish(
                "Grid selesai",
                f"Layout: A B / B A\nResolusi output: 1080×1920 (9:16)\nDurasi: {duration:.1f} detik\n\nFile masih di server. Tekan ⬇️ Download Hasil jika ingin mengirimnya ke HP."
            )
            await tg.send_message(chat_id, "Pilih langkah berikutnya:", main_menu(s))
        except Exception as e:
            db.upsert_job(job_id, user_id, "failed")
            await reporter.fail("Grid gagal", str(e)[:800])
            reset_session(user_id)
            await tg.send_message(chat_id, "Job gagal. Kamu bisa mencoba lagi.", main_menu(get_session(user_id)))


async def handle_message(message):
    user_id = str(message["from"]["id"])
    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()
    s = get_session(user_id)

    if text in {"/start", "/menu"}:
        reset_session(user_id)
        await tg.send_message(chat_id, "🎬 *TikTok Grid Bot*\n\nVideo diproses di server. HP kamu hanya dipakai untuk mengirim URL dan menerima status.", main_menu(get_session(user_id)))
        return
    if text == "/cancel":
        await cancel(user_id, chat_id)
        return

    if s.step == "WAIT_URL_A":
        if not validate_tiktok_url(text):
            await tg.send_message(chat_id, "❌ URL TikTok tidak valid. Kirim URL TikTok publik yang benar.", cancel_keyboard())
            return
        s.link_a = text
        s.step = "WAIT_URL_B"
        await tg.send_message(chat_id, "✅ Video A diterima.\n\nSekarang kirim URL Video B.", cancel_keyboard())
        return

    if s.step == "WAIT_URL_B":
        if not validate_tiktok_url(text):
            await tg.send_message(chat_id, "❌ URL TikTok tidak valid. Kirim URL TikTok publik yang benar.", cancel_keyboard())
            return
        s.link_b = text
        s.step = "URLS_READY"
        await tg.send_message(chat_id, "✅ Video A + B siap.\n\nPilih proses:", main_menu(s))
        return

    await tg.send_message(chat_id, "Pilih fitur melalui tombol di bawah.", main_menu(s))


async def cancel(user_id, chat_id):
    s = get_session(user_id)
    if s.result_path:
        cleanup_result(s.result_path)
    if s.work_dir:
        cleanup_work_dir(s.work_dir)
    reset_session(user_id)
    await tg.send_message(chat_id, "✅ Job dibatalkan dan file temporary dibersihkan.", main_menu(get_session(user_id)))


async def handle_callback(callback):
    callback_id = callback["id"]
    user_id = str(callback["from"]["id"])
    chat_id = callback["message"]["chat"]["id"]
    message_id = callback["message"]["message_id"]
    data = callback.get("data", "")
    s = get_session(user_id)
    # A callback query can expire while another update is being processed.
    # A failed acknowledgement must never prevent the actual button action.
    try:
        await tg.answer_callback(callback_id)
    except Exception as exc:
        print(f"telegram callback ack warning: {exc}")

    if data == "input_urls":
        s.step = "WAIT_URL_A"
        await tg.edit_message(chat_id, message_id, "🎬 *Input URL Video TikTok*\n\nKirim URL TikTok pertama (Video A).", cancel_keyboard())
    elif data == "new_job":
        if s.result_path:
            cleanup_result(s.result_path)
        if s.work_dir:
            cleanup_work_dir(s.work_dir)
        reset_session(user_id)
        s = get_session(user_id)
        await tg.edit_message(chat_id, message_id, "🔄 Job baru.\n\nTekan tombol untuk mulai.", main_menu(s))
    elif data == "cancel":
        await cancel(user_id, chat_id)
    elif data == "auto_trim":
        if not s.link_a or not s.link_b:
            await tg.send_message(chat_id, "❌ Masukkan dua URL terlebih dahulu.", main_menu(s)); return
        # Actual trim is part of the server render pipeline; this button starts it explicitly.
        await tg.edit_message(chat_id, message_id, "✂️ *Siapkan Video*\n\nBot mengunduh A/B dan memakai durasi video yang paling pendek sebagai target. Trim final + crop 9:16 dilakukan saat Grid agar hanya encode sekali.", main_menu(s))
        await start_trim_job(user_id, chat_id)
    elif data == "grid_video":
        await start_grid_job(user_id, chat_id)
    elif data == "preview":
        if not s.result_path or not os.path.exists(s.result_path):
            await tg.send_message(chat_id, "❌ Hasil sudah expired. Buat grid baru.", main_menu(s)); return
        thumb = str(Path(settings.tmp_dir) / f"preview_{user_id}.jpg")
        try:
            Path(settings.tmp_dir).mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(make_thumbnail, s.result_path, thumb)
            await tg.send_photo(chat_id, thumb, f"Preview grid • {s.duration:.1f} detik")
        finally:
            try: os.remove(thumb)
            except OSError: pass
    elif data == "download_result":
        await download_result(user_id, chat_id)
    elif data == "export":
        await start_export(user_id, chat_id)
    elif data.startswith("privacy:"):
        privacy = data.split(":", 1)[1]
        s.pending_privacy = privacy
        await tg.send_message(chat_id, f"Pilih *{privacy}*.\n\nKonfirmasi bahwa kamu memang ingin mengirim video ini ke TikTok.", confirm_export_keyboard())
    elif data == "confirm_export":
        await do_export(user_id, chat_id)
    elif data == "help":
        await tg.send_message(chat_id, "❓ *Cara pakai*\n\n1. Input 2 URL TikTok.\n2. Auto Trim memakai video terpendek.\n3. Grid membuat layout A-B / B-A.\n4. Export mengirim file dari server langsung ke TikTok.\n\nVideo tidak perlu di-download ke HP untuk workflow utama.", main_menu(s))



async def download_result(user_id, chat_id):
    s = get_session(user_id)
    if not s.result_path or not os.path.exists(s.result_path):
        await tg.send_message(chat_id, "❌ Hasil sudah expired. Buat grid baru.", main_menu(s))
        return
    size_mb = os.path.getsize(s.result_path) / (1024 * 1024)
    if size_mb > 50:
        await tg.send_message(
            chat_id,
            f"⚠️ File hasil berukuran {size_mb:.1f} MB. Telegram Bot API membatasi upload video bot sampai 50 MB.\n\nFile tetap aman di server.",
            main_menu(s),
        )
        return

    reporter = await TelegramProgress(chat_id).start("Mengirim Hasil ke HP")
    loop = asyncio.get_running_loop()
    try:
        def upload_progress(percent):
            loop.call_soon_threadsafe(
                reporter.schedule,
                percent,
                f"⬆️ Upload hasil ke Telegram: {percent:5.1f}%"
            )

        await tg.send_video(
            chat_id,
            s.result_path,
            f"TikTok Grid • {s.duration:.1f} detik • {size_mb:.1f} MB",
            progress=upload_progress,
        )
        await reporter.finish(
            "Upload selesai",
            "Video hasil sudah dikirim ke Telegram dan siap disimpan ke HP."
        )
        await tg.send_message(chat_id, "✅ Selesai.", main_menu(s))
    except Exception as e:
        await reporter.fail("Upload gagal", str(e)[:800])
        await tg.send_message(chat_id, "❌ Gagal mengirim video hasil.", main_menu(s))


async def _fresh_access_token(user_id):
    """Return a usable TikTok access token, refreshing it when expired.

    Returns None when there is no stored token, or when the token is expired
    and cannot be refreshed (no refresh token stored).
    """
    token = db.get_token(user_id)
    if not token:
        return None
    access = token["access_token"]
    if token.get("expires_at") and token["expires_at"] <= time.time() + 60:
        if not token.get("refresh_token"):
            return None
        refreshed = await refresh_access_token(token["refresh_token"])
        db.save_token(user_id, refreshed)
        access = refreshed["access_token"]
    return access


async def start_export(user_id, chat_id):
    """Entry point for TikTok Direct Post (PRD §6, D-005).

    If no TikTok account is linked yet, send the OAuth connect link.
    Otherwise show the privacy options from TikTok creator info.
    """
    s = get_session(user_id)
    if not s.result_path or not os.path.exists(s.result_path):
        await tg.send_message(chat_id, "❌ Hasil sudah expired. Buat grid baru.", main_menu(s))
        return
    token = db.get_token(user_id)
    if not token:
        try:
            url = connect_url(user_id)
        except TikTokError as exc:
            await tg.send_message(chat_id, f"❌ TikTok OAuth belum dikonfigurasi: {exc}", main_menu(s))
            return
        await tg.send_message(
            chat_id,
            "🔐 *Hubungkan TikTok dulu*\n\nBuka tautan ini, izinkan akses posting video, lalu kembali ke bot dan tekan 📤 Export ke TikTok lagi.\n\n" + url,
            main_menu(s),
        )
        return
    try:
        access = await _fresh_access_token(user_id)
    except TikTokError as exc:
        await tg.send_message(chat_id, f"❌ Token TikTok tidak bisa diperbarui: {exc}\n\nHubungkan ulang TikTok lewat tombol 📤 Export ke TikTok.", main_menu(s))
        return
    if access is None:
        await tg.send_message(chat_id, "❌ Token TikTok kedaluwarsa. Hubungkan ulang TikTok lewat tombol 📤 Export ke TikTok.", main_menu(s))
        return
    try:
        info = await creator_info(access)
    except TikTokError as exc:
        await tg.send_message(chat_id, f"❌ Gagal membaca info kreator TikTok: {exc}", main_menu(s))
        return
    options = info.get("privacy_level_options") or ["SELF_ONLY"]
    await tg.send_message(chat_id, "📤 *Export ke TikTok*\n\nPilih siapa yang bisa melihat video ini.", export_privacy_keyboard(options))


async def do_export(user_id, chat_id):
    """Publish the finished grid to TikTok (called from the confirm button)."""
    s = get_session(user_id)
    if not s.result_path or not os.path.exists(s.result_path):
        await tg.send_message(chat_id, "❌ Hasil sudah expired. Buat grid baru.", main_menu(s))
        return
    if not db.get_token(user_id):
        await tg.send_message(chat_id, "❌ Akun TikTok belum terhubung. Tekan 📤 Export ke TikTok untuk menghubungkan.", main_menu(s))
        return
    privacy = s.pending_privacy or "SELF_ONLY"
    asyncio.create_task(_run_export_job(user_id, chat_id, s.job_id, s.result_path, privacy))


async def _run_export_job(user_id, chat_id, job_id, result_path, privacy_level):
    reporter = await TelegramProgress(chat_id).start("Export ke TikTok")
    try:
        access = await _fresh_access_token(user_id)
        if access is None:
            raise TikTokError("akun TikTok belum terhubung atau token kedaluwarsa; hubungkan ulang TikTok")
        reporter.schedule(10.0, "⬆️ Upload video ke TikTok...")
        result = await direct_post_file(access, result_path, settings.tiktok_caption, privacy_level)
        reporter.schedule(60.0, "⏳ Menunggu status publikasi TikTok...")
        status = await wait_publish(access, result["publish_id"], timeout_sec=300)
        code = (status.get("data", {}) or {}).get("status") or status.get("status") or "UNKNOWN"
        if code != "PUBLISH_COMPLETE":
            raise TikTokError(f"status publikasi TikTok: {code}")
        if job_id:
            db.upsert_job(job_id, user_id, "published", result_path=result_path)
        cleanup_result(result_path)
        s = get_session(user_id)
        s.result_path = None
        s.grid_ready = False
        s.step = "EXPORTED"
        await reporter.finish(
            "Export selesai",
            "Video grid berhasil dipublikasikan ke TikTok.\n\nFile di server sudah dihapus.",
        )
        await tg.send_message(chat_id, "Pilih langkah berikutnya:", main_menu(get_session(user_id)))
    except Exception as e:
        await reporter.fail("Export gagal", str(e)[:800])
        await tg.send_message(chat_id, "❌ Export gagal. File grid tetap tersimpan di server selama masa retensi; kamu bisa mencoba lagi.", main_menu(get_session(user_id)))


async def dispatch_update(update):
    if update.get("callback_query"):
        await handle_callback(update["callback_query"])
    elif update.get("message"):
        await handle_message(update["message"])
