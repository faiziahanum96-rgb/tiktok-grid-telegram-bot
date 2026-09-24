import asyncio
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse

from .config import settings
from .storage.database import db
from .bot.telegram import tg
from .bot.handlers import dispatch_update
from .affiliate.api import router as automation_router


def ensure_dirs():
    Path(settings.tmp_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.public_dir).mkdir(parents=True, exist_ok=True)


async def telegram_polling():
    offset = None
    while True:
        try:
            updates = await tg.get_updates(offset)
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    await dispatch_update(update)
                except Exception as exc:
                    # Keep polling even if one user update fails.
                    print(f"telegram update error: {exc}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"telegram polling error: {exc}")
            await asyncio.sleep(3)


def cleanup_once():
    rows = db.expired_media(settings.effective_media_ttl_minutes * 60)
    for row in rows:
        if row["result_path"]:
            try:
                os.remove(row["result_path"])
            except FileNotFoundError:
                pass
            db.clear_media_path(row["job_id"], "result_path", row["result_path"])
        if row["work_dir"]:
            try:
                shutil.rmtree(row["work_dir"])
            except FileNotFoundError:
                pass
            db.clear_media_path(row["job_id"], "work_dir", row["work_dir"])
    db.expire_metadata(settings.metadata_retention_days * 86400)


async def cleanup_loop():
    while True:
        try:
            await asyncio.sleep(60)
            await asyncio.to_thread(cleanup_once)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"cleanup error: {exc}")


@asynccontextmanager
async def lifespan(app):
    ensure_dirs()
    tasks = []
    if settings.telegram_bot_token:
        try:
            await tg.set_my_commands()
        except Exception as exc:
            print(f"Telegram setup warning: {exc}")
        tasks.append(asyncio.create_task(telegram_polling()))
    else:
        print("TELEGRAM_BOT_TOKEN belum diisi; bot polling tidak dijalankan.")
    tasks.append(asyncio.create_task(cleanup_loop()))
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="TikTok Grid Telegram Bot", lifespan=lifespan)
app.include_router(automation_router)


@app.get("/health")
async def health():
    return {"status": "ok", "telegram_configured": bool(settings.telegram_bot_token)}
