import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

URL = "https://vt.tiktok.com/ZSq7RF6JT/"
OUTPUT = Path("test_browser_video.mp4")


async def main():
    print("=" * 70, flush=True)
    print("TIKTOK BROWSER DIRECT DOWNLOAD TEST", flush=True)
    print("=" * 70, flush=True)

    video_urls = []

    async with async_playwright() as p:

        print("[1] Launch Chromium...", flush=True)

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

        async def on_response(response):
            try:
                content_type = (
                    response.headers.get("content-type", "")
                    .lower()
                )

                if "video/mp4" in content_type:
                    print("\n[VIDEO RESPONSE]", flush=True)
                    print("Status:", response.status, flush=True)
                    print("URL:", response.url[:200], flush=True)

                    # Jangan simpan playback1.mp4
                    # Kita fokus ke video TikTok sebenarnya.
                    if "tiktok.com/video/" in response.url:
                        video_urls.append(response.url)

            except Exception as e:
                print(
                    "Response handler error:",
                    repr(e),
                    flush=True,
                )

        page.on("response", on_response)

        print("[2] Opening TikTok...", flush=True)

        response = await page.goto(
            URL,
            wait_until="domcontentloaded",
            timeout=60000,
        )

        print(
            "HTTP:",
            response.status if response else None,
            flush=True,
        )

        print(
            "Final URL:",
            page.url,
            flush=True,
        )

        print("[3] Waiting for video...", flush=True)

        for i in range(15):
            await page.wait_for_timeout(1000)

            videos = await page.locator("video").count()

            print(
                f"  {i + 1}s | video elements: {videos} | "
                f"MP4 captured: {len(video_urls)}",
                flush=True,
            )

            if video_urls:
                break

        print("\n[4] Checking video element...", flush=True)

        videos = await page.locator("video").all()

        for i, video in enumerate(videos, 1):
            try:
                info = await video.evaluate(
                    """el => ({
                        src: el.currentSrc || el.src || "",
                        duration: el.duration,
                        width: el.videoWidth,
                        height: el.videoHeight,
                        readyState: el.readyState
                    })"""
                )

                print(
                    f"VIDEO #{i}: {info}",
                    flush=True,
                )

            except Exception as e:
                print(
                    "Video inspect error:",
                    repr(e),
                    flush=True,
                )

        if not video_urls:
            print("\nNO TIKTOK MP4 URL FOUND", flush=True)
            await browser.close()
            return

        video_url = video_urls[-1]

        print("\n[5] Downloading through Playwright context...", flush=True)
        print(
            "URL:",
            video_url[:200],
            "...",
            flush=True,
        )

        try:
            api_response = await context.request.get(
                video_url,
                headers={
                    "Referer": "https://www.tiktok.com/",
                    "Accept": "video/mp4,*/*",
                },
                timeout=60000,
            )

            print(
                "Download HTTP:",
                api_response.status,
                flush=True,
            )

            print(
                "Content-Type:",
                api_response.headers.get("content-type"),
                flush=True,
            )

            body = await api_response.body()

            print(
                "Downloaded bytes:",
                len(body),
                flush=True,
            )

            if len(body) < 10000:
                print(
                    "WARNING: response terlalu kecil.",
                    flush=True,
                )

                print(
                    body[:500],
                    flush=True,
                )

            else:
                OUTPUT.write_bytes(body)

                print(
                    "SUCCESS!",
                    flush=True,
                )

                print(
                    "Saved:",
                    OUTPUT.resolve(),
                    flush=True,
                )

        except Exception as e:
            print(
                "PLAYWRIGHT DOWNLOAD ERROR:",
                repr(e),
                flush=True,
            )

        await browser.close()

    print("=" * 70, flush=True)


if __name__ == "__main__":
    asyncio.run(main())