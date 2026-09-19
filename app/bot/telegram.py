import asyncio
import json
from pathlib import Path
import httpx

from ..config import settings


class TelegramBot:
    def __init__(self):
        self.base = f"{settings.telegram_api_base}/bot{settings.telegram_bot_token}"

    async def call(self, method: str, data: dict | None = None, files=None, timeout=60):
        if not settings.telegram_bot_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN belum diisi")
        async with httpx.AsyncClient(timeout=timeout) as client:
            if files:
                r = await client.post(f"{self.base}/{method}", data=data or {}, files=files)
            else:
                r = await client.post(f"{self.base}/{method}", json=data or {})
            r.raise_for_status()
            payload = r.json()
            if not payload.get("ok"):
                raise RuntimeError(payload.get("description", "Telegram API error"))
            return payload["result"]

    async def get_updates(self, offset=None):
        return await self.call("getUpdates", {"offset": offset, "timeout": settings.telegram_poll_timeout}, timeout=settings.telegram_poll_timeout + 10)

    async def send_message(self, chat_id, text, keyboard=None):
        data = {"chat_id": chat_id, "text": text, "parse_mode": "Markdown", "disable_web_page_preview": True}
        if keyboard:
            data["reply_markup"] = keyboard
        return await self.call("sendMessage", data)

    async def edit_message(self, chat_id, message_id, text, keyboard=None):
        data = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "Markdown"}
        if keyboard:
            data["reply_markup"] = keyboard
        return await self.call("editMessageText", data)

    async def answer_callback(self, callback_id, text="", show_alert=False):
        return await self.call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text, "show_alert": show_alert})

    async def send_video(self, chat_id, path, caption="", progress=None):
        class _ProgressFile:
            def __init__(self, fp, total, callback):
                self.fp = fp
                self.total = max(total, 1)
                self.callback = callback
                self.sent = 0

            def __getattr__(self, name):
                return getattr(self.fp, name)

            def read(self, size=-1):
                chunk = self.fp.read(size)
                if chunk:
                    self.sent += len(chunk)
                    self.callback(min(100.0, self.sent / self.total * 100.0))
                return chunk

            def close(self):
                return self.fp.close()

        with open(path, "rb") as raw:
            if progress:
                wrapped = _ProgressFile(raw, Path(path).stat().st_size, progress)
                file_obj = wrapped
            else:
                file_obj = raw
            return await self.call("sendVideo", {"chat_id": str(chat_id), "caption": caption, "supports_streaming": True}, files={"video": (Path(path).name, file_obj, "video/mp4")}, timeout=300)

    async def send_photo(self, chat_id, path, caption=""):
        with open(path, "rb") as f:
            return await self.call("sendPhoto", {"chat_id": str(chat_id), "caption": caption}, files={"photo": (Path(path).name, f, "image/jpeg")})

    async def delete_message(self, chat_id, message_id):
        return await self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    async def set_my_commands(self):
        return await self.call("setMyCommands", {"commands": [
            {"command": "start", "description": "Buka TikTok Grid Bot"},
            {"command": "menu", "description": "Tampilkan menu"},
            {"command": "cancel", "description": "Batalkan proses"},
        ]})


tg = TelegramBot()


def inline_keyboard(rows):
    return {"inline_keyboard": [[{"text": text, "callback_data": data} for text, data in row] for row in rows]}
