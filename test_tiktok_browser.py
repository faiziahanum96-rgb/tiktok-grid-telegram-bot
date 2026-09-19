import asyncio
import re
from pathlib import Path

from playwright.async_api import async_playwright


URL = "https://vt.tiktok.com/ZSq7RF6JT/"


async def main():
    print("=" * 70)
    print("TIKTOK BROWSER EXTRACTION TEST")
    print("=" * 70)
    print(f"URL: {URL}")
    print()

    media_urls = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )

        context = await browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="id-ID",
            timezone_id="Asia/Jakarta",
        )

        page = await context.new_page()

        # Tangkap URL media yang muncul di network
        async def handle_response(response):
            try:
                url = response.url
                content_type = response.headers.get("content-type", "").lower()

                interesting = (
                    "video/" in content_type
                    or "application/vnd.apple.mpegurl" in content_type
                    or ".m3u8" in url.lower()
                    or ".mp4" in url.lower()
                )

                if interesting:
                    media_urls.add(url)
                    print()
                    print("[MEDIA RESPONSE]")
                    print("Content-Type:", content_type)
                    print("URL:", url[:1000])

            except Exception:
                pass

        page.on("response", handle_response)

        print("[1/6] Membuka TikTok...")

        try:
            response = await page.goto(
                URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )

            if response:
                print("HTTP:", response.status)
                print("Final URL:", page.url)

        except Exception as e:
            print("PAGE LOAD ERROR:", repr(e))

        print()
        print("[2/6] Menunggu JavaScript TikTok...")

        try:
            await page.wait_for_timeout(10000)
        except Exception:
            pass

        print("[3/6] Mencari elemen video...")

        videos = await page.locator("video").all()

        print("Jumlah <video>:", len(videos))

        for i, video in enumerate(videos):
            print()
            print(f"--- VIDEO #{i + 1} ---")

            try:
                current_src = await video.evaluate(
                    "(el) => el.currentSrc || el.src || ''"
                )

                print("currentSrc:", current_src)

            except Exception as e:
                print("currentSrc ERROR:", repr(e))

            try:
                attrs = await video.evaluate(
                    """(el) => ({
                        src: el.getAttribute('src'),
                        poster: el.getAttribute('poster'),
                        preload: el.getAttribute('preload'),
                        readyState: el.readyState,
                        duration: el.duration,
                        width: el.videoWidth,
                        height: el.videoHeight
                    })"""
                )

                print("attributes:", attrs)

            except Exception as e:
                print("ATTR ERROR:", repr(e))

        print()
        print("[4/6] Mencari URL media dari DOM...")

        html = await page.content()

        patterns = [
            r'https?://[^"\']+\.mp4[^"\']*',
            r'https?://[^"\']+\.m3u8[^"\']*',
            r'https?://[^"\']+video[^"\']*',
            r'https?://[^"\']+playAddr[^"\']*',
            r'https?://[^"\']+downloadAddr[^"\']*',
        ]

        dom_matches = set()

        for pattern in patterns:
            for match in re.findall(pattern, html, re.IGNORECASE):
                dom_matches.add(match)

        for url in dom_matches:
            media_urls.add(url)

        print("Kandidat URL dari DOM:", len(dom_matches))

        for url in list(dom_matches)[:20]:
            print("-", url[:1000])

        print()
        print("[5/6] Menyimpan HTML untuk debugging...")

        debug_file = Path("tiktok_browser_debug.html")
        debug_file.write_text(html, encoding="utf-8")

        print("Saved:", debug_file.resolve())

        print()
        print("[6/6] HASIL")
        print("=" * 70)

        if media_urls:
            print(f"Ditemukan {len(media_urls)} kandidat media URL:")
            print()

            for i, url in enumerate(media_urls, 1):
                print(f"[{i}] {url[:1000]}")

        else:
            print("TIDAK DITEMUKAN MEDIA URL.")

        print("=" * 70)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())