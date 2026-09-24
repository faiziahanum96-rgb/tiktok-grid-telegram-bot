from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_base_url: str = "http://localhost:8000"
    bot_secret: str = "change-me"
    automation_api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_poll_timeout: int = 30
    telegram_api_base: str = "https://api.telegram.org"

    tmp_dir: str = "./storage/tmp"
    public_dir: str = "./storage/public"
    max_video_mb: int = 200
    max_video_duration_sec: int = 180
    max_concurrent_jobs: int = 2
    # JOB_TTL_MINUTES remains a fallback for existing VPS environments.
    job_ttl_minutes: int = 30
    media_ttl_minutes: int | None = None
    metadata_retention_days: int = 90
    send_preview_by_default: bool = False

    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_redirect_uri: str = ""
    tiktok_scopes: str = "video.publish"
    tiktok_caption: str = ""

    download_timeout: int = 120
    ffmpeg_bin: str = "ffmpeg"

    database_path: str = "./storage/bot.sqlite3"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def effective_media_ttl_minutes(self) -> int:
        return self.media_ttl_minutes if self.media_ttl_minutes is not None else self.job_ttl_minutes


settings = Settings()
