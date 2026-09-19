import asyncio
import math
import os
import time
import urllib.parse
from pathlib import Path

import httpx

from ..config import settings
from ..security import sign_state

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com"


class TikTokError(RuntimeError):
    pass


def connect_url(telegram_user_id: str) -> str:
    if not settings.tiktok_client_key or not settings.tiktok_redirect_uri:
        raise TikTokError("TikTok OAuth belum dikonfigurasi")
    state = sign_state(str(telegram_user_id))
    q = urllib.parse.urlencode({
        "client_key": settings.tiktok_client_key,
        "response_type": "code",
        "scope": settings.tiktok_scopes,
        "redirect_uri": settings.tiktok_redirect_uri,
        "state": state,
    })
    return f"{AUTH_URL}?{q}"


async def exchange_code(code: str) -> dict:
    data = {
        "client_key": settings.tiktok_client_key,
        "client_secret": settings.tiktok_client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": settings.tiktok_redirect_uri,
    }
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{API}/v2/oauth/token/", data=data)
        r.raise_for_status()
        result = r.json()
        if result.get("error"):
            raise TikTokError(result.get("error_description") or result["error"])
        return result


async def refresh_access_token(refresh_token: str) -> dict:
    data = {
        "client_key": settings.tiktok_client_key,
        "client_secret": settings.tiktok_client_secret,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{API}/v2/oauth/token/", data=data)
        r.raise_for_status()
        result = r.json()
        if result.get("error"):
            raise TikTokError(result.get("error_description") or result["error"])
        return result


async def creator_info(access_token: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{API}/v2/post/publish/creator_info/query/",
                         headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"})
        r.raise_for_status()
        body = r.json()
        if body.get("error", {}).get("code") not in (None, "ok"):
            raise TikTokError(body["error"].get("message") or body["error"]["code"])
        return body["data"]


async def direct_post_file(access_token: str, path: str, caption: str, privacy_level: str) -> dict:
    size = os.path.getsize(path)
    # TikTok: chunks 5MB..64MB, final chunk may contain trailing bytes; files <5MB upload whole.
    if size < 5 * 1024 * 1024:
        chunk = size
    else:
        chunk = 10 * 1024 * 1024
    total = math.ceil(size / chunk)
    if total > 1000:
        raise TikTokError("video terlalu besar untuk batas chunk TikTok")

    payload = {
        "post_info": {
            "title": caption[:2200],
            "privacy_level": privacy_level,
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk,
            "total_chunk_count": total,
        },
    }
    async with httpx.AsyncClient(timeout=180) as c:
        r = await c.post(f"{API}/v2/post/publish/video/init/",
                         headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                         json=payload)
        r.raise_for_status()
        body = r.json()
        if body.get("error", {}).get("code") not in (None, "ok"):
            raise TikTokError(body["error"].get("message") or body["error"]["code"])
        data = body["data"]
        upload_url, publish_id = data["upload_url"], data["publish_id"]
        with open(path, "rb") as f:
            offset = 0
            while offset < size:
                chunk_data = f.read(chunk)
                end = offset + len(chunk_data) - 1
                rr = await c.put(upload_url,
                    headers={"Content-Type": "video/mp4", "Content-Length": str(len(chunk_data)),
                             "Content-Range": f"bytes {offset}-{end}/{size}"},
                    content=chunk_data)
                if rr.status_code not in (200, 201, 206):
                    rr.raise_for_status()
                offset = end + 1
        return {"publish_id": publish_id}


async def post_status(access_token: str, publish_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{API}/v2/post/publish/status/fetch/",
                         headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                         json={"publish_id": publish_id})
        r.raise_for_status()
        return r.json()


async def wait_publish(access_token: str, publish_id: str, timeout_sec: int = 90) -> dict:
    deadline = time.monotonic() + timeout_sec
    last = {}
    while time.monotonic() < deadline:
        last = await post_status(access_token, publish_id)
        code = last.get("data", {}).get("status") or last.get("status")
        if code in {"PUBLISH_COMPLETE", "FAILED", "SEND_TO_USER_INBOX", "ERROR"}:
            return last
        await asyncio.sleep(3)
    return last
