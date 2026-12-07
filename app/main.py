import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse

from .config import settings
from .security import verify_state
from .services.tiktok import exchange_code, TikTokError
from .storage.database import db
from .bot.telegram import tg
from .bot.handlers import dispatch_update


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


async def cleanup_loop():
    while True:
        try:
            await asyncio.sleep(60)
            rows = db.expire_jobs(settings.job_ttl_minutes * 60)
            for row in rows:
                path = row["result_path"]
                if path:
                    try: os.remove(path)
                    except OSError: pass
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


@app.get("/health")
async def health():
    return {"status": "ok", "telegram_configured": bool(settings.telegram_bot_token)}


@app.get("/tiktok/callback", response_class=HTMLResponse)
async def tiktok_callback(code: str = "", state: str = "", error: str = ""):
    """TikTok OAuth callback (PRD §6).

    TikTok redirects here after the user authorizes the app. The ``state``
    value is the signed Telegram user id produced by
    :func:`app.services.tiktok.connect_url`. The exchanged token is stored
    encrypted (see :mod:`app.storage.database`); the user then returns to
    Telegram and taps Export again.
    """
    if error:
        return HTMLResponse(
            f"<h1>TikTok authorization failed</h1><p>{error}</p>",
            status_code=400,
        )
    if not code or not state:
        raise HTTPException(status_code=400, detail="code/state tidak lengkap")
    try:
        telegram_user_id = verify_state(state)
    except Exception:
        raise HTTPException(status_code=400, detail="state tidak valid atau kedaluwarsa")
    try:
        token = await exchange_code(code)
    except TikTokError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)[:300])
    db.save_token(telegram_user_id, token)
    return HTMLResponse(
        "<h1>Akun TikTok terhubung</h1>"
        "<p>Video dapat diekspor dari bot Telegram. Kembali ke Telegram dan tekan 📤 Export ke TikTok.</p>"
    )
