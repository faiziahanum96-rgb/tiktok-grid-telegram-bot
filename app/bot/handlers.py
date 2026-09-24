import asyncio
import os
import secrets
import time
from pathlib import Path

from ..config import settings
from ..state import get_session, reset_session
from ..services.media import validate_tiktok_url, auto_trim_pair_async, render_grid_async, cleanup_result, cleanup_work_dir, make_thumbnail
from ..storage.database import db
from ..affiliate.service import create_affiliate_draft, approve_affiliate_content, reject_affiliate_content
from .keyboards import (
    main_menu,
    cancel_keyboard,
    export_privacy_keyboard,
    confirm_export_keyboard,
    affiliate_review_keyboard,
)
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
    # Refresh media retention clock before using the temporary source directory.
    db.upsert_job(s.job_id, user_id, "rendering")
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

    if s.step == "AFFILIATE_PRODUCT":
        if not text:
            await tg.send_message(chat_id, "❌ Nama produk wajib diisi.")
            return

        s.affiliate_product_name = text
        s.step = "AFFILIATE_CATEGORY"

        await tg.send_message(
            chat_id,
            "📦 Masukkan kategori produk.\n\nContoh: fashion pria, sepatu, skincare.",
        )
        return

    if s.step == "AFFILIATE_CATEGORY":
        s.affiliate_category = text
        s.step = "AFFILIATE_SELLING_POINTS"

        await tg.send_message(
            chat_id,
            "✨ Masukkan selling point utama.\n\nContoh: bahan adem, oversize, harga terjangkau.",
        )
        return

    if s.step == "AFFILIATE_SELLING_POINTS":
        s.affiliate_selling_points = text
        s.step = "AFFILIATE_TARGET"

        await tg.send_message(
            chat_id,
            "🎯 Siapa target pembelinya?\n\nContoh: pria 18-30 yang suka outfit casual.",
        )
        return

    if s.step == "AFFILIATE_TARGET":
        s.affiliate_target_audience = text

        try:
            draft = create_affiliate_draft(
                user_id=user_id,
                job_id=s.job_id,
                product_name=s.affiliate_product_name,
                category=s.affiliate_category,
                selling_points=s.affiliate_selling_points,
                target_audience=s.affiliate_target_audience,
            )

            s.affiliate_content_id = draft["content_id"]
            s.step = "AFFILIATE_REVIEW"

            message = (
                "🛍️ *DRAFT AFFILIATE*\n\n"
                f"Produk: {draft['product_name']}\n\n"
                f"🔥 Hook:\n{draft['hook']}\n\n"
                f"📝 Caption:\n{draft['caption']}\n\n"
                f"👉 CTA:\n{draft['cta']}\n\n"
                f"🏷️ Hashtag:\n{draft['hashtags']}\n\n"
                "Status: DRAFT"
            )

            await tg.send_message(
                chat_id,
                message,
                affiliate_review_keyboard(draft["content_id"]),
            )

        except Exception as exc:
            s.step = "RESULT"
            await tg.send_message(
                chat_id,
                f"❌ Gagal membuat draft affiliate: {str(exc)[:500]}",
                main_menu(s),
            )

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
        # Starting URL input always means a completely fresh media job.
        # Telegram keeps old inline keyboards clickable, so never reuse
        # job_id/result_path/work files from a previous completed job.
        if s.result_path:
            cleanup_result(s.result_path)
        if s.work_dir:
            cleanup_work_dir(s.work_dir)

        reset_session(user_id)
        s = get_session(user_id)
        s.step = "WAIT_URL_A"

        await tg.edit_message(
            chat_id,
            message_id,
            "🎬 *Input URL Video TikTok*\n\nKirim URL TikTok pertama (Video A).",
            cancel_keyboard(),
        )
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

    elif data == "affiliate_start":
        if not s.grid_ready or not s.result_path or not os.path.exists(s.result_path):
            await tg.send_message(
                chat_id,
                "❌ Grid belum tersedia. Buat grid terlebih dahulu.",
                main_menu(s),
            )
            return

        s.step = "AFFILIATE_PRODUCT"

        await tg.send_message(
            chat_id,
            "🛍️ *Buat Draft Affiliate*\n\nMasukkan nama produk.",
            cancel_keyboard(),
        )

    elif data.startswith("affiliate_approve:"):
        content_id = data.split(":", 1)[1]

        if not approve_affiliate_content(content_id, user_id):
            await tg.send_message(chat_id, "❌ Draft tidak tersedia atau sudah direview.")
            return

        s.affiliate_content_id = content_id
        s.step = "RESULT"

        await tg.send_message(
            chat_id,
            "✅ Draft affiliate di-APPROVE.\n\nKonten tersimpan di queue dan siap untuk workflow publikasi manual.",
            main_menu(s),
        )

    elif data.startswith("affiliate_reject:"):
        content_id = data.split(":", 1)[1]

        if not reject_affiliate_content(content_id, user_id):
            await tg.send_message(chat_id, "❌ Draft tidak tersedia atau sudah direview.")
            return

        s.affiliate_content_id = content_id
        s.step = "RESULT"

        await tg.send_message(
            chat_id,
            "❌ Draft affiliate di-REJECT.\n\nVideo grid tetap aman dan bisa dibuatkan draft baru.",
            main_menu(s),
        )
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


async def dispatch_update(update):
    if update.get("callback_query"):
        await handle_callback(update["callback_query"])
    elif update.get("message"):
        await handle_message(update["message"])
