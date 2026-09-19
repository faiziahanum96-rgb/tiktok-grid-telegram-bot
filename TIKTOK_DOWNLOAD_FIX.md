# TikTok Download Fix

The downloader now refuses audio-only formats and retries TikTok extraction with mobile API profiles. It validates the downloaded file with ffprobe before grid rendering.

The selector intentionally does not include a generic `b` fallback because some TikTok responses can expose an audio-only best format.
