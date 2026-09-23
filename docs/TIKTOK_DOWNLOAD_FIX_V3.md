# TikTok Download Fix V3

## Root cause found

The bot was doing two separate yt-dlp operations per attempt:

1. `extract_info(url, download=False)` to inspect formats
2. `download([url])` which extracts the TikTok URL again

TikTok can return a different format list on the second extraction. This caused the bot to report `Requested format is not available` even though a direct `yt-dlp -F` showed valid MP4 video+audio formats.

## V3 fix

Each attempt now performs exactly one operation:

`extract_info(url, download=True)`

The returned result is validated for a selected video codec, then the actual output file is checked with ffprobe for a real video stream.

The preferred selector is:

`best[ext=mp4]/bv*+ba/bv*`

`best` requires both video and audio; the fallback paths require video as well.

## Tests

10 tests passed locally after this change.
