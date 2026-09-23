import sqlite3
import time
from pathlib import Path

from ..config import settings
from ..security import encrypt, decrypt


class Database:
    def __init__(self, path: str | None = None):
        self.path = path or settings.database_path
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def _init(self):
        with self._connect() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    link_a TEXT,
                    link_b TEXT,
                    status TEXT NOT NULL,
                    result_path TEXT,
                    work_dir TEXT,
                    duration REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_user
                ON jobs(user_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS tiktok_tokens (
                    user_id TEXT PRIMARY KEY,
                    open_id TEXT,
                    access_token TEXT NOT NULL,
                    refresh_token TEXT,
                    expires_at REAL,
                    refresh_expires_at REAL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS affiliate_content (
                    content_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    job_id TEXT,
                    product_name TEXT NOT NULL,
                    category TEXT,
                    selling_points TEXT,
                    target_audience TEXT,
                    hook TEXT,
                    caption TEXT,
                    cta TEXT,
                    hashtags TEXT,
                    status TEXT NOT NULL DEFAULT 'draft',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(job_id)
                );

                CREATE INDEX IF NOT EXISTS idx_affiliate_user_status
                ON affiliate_content(user_id, status, updated_at DESC);
                """
            )

            cols = {
                row[1]
                for row in c.execute(
                    "PRAGMA table_info(jobs)"
                ).fetchall()
            }

            if "work_dir" not in cols:
                c.execute(
                    "ALTER TABLE jobs ADD COLUMN work_dir TEXT"
                )

    def upsert_job(
        self,
        job_id,
        user_id,
        status,
        link_a=None,
        link_b=None,
        result_path=None,
        duration=None,
        work_dir=None,
    ):
        now = time.time()

        with self._connect() as c:
            c.execute(
                """
                INSERT INTO jobs(
                    job_id,
                    user_id,
                    link_a,
                    link_b,
                    status,
                    result_path,
                    work_dir,
                    duration,
                    created_at,
                    updated_at
                )
                VALUES(?,?,?,?,?,?,?,?,?,?)

                ON CONFLICT(job_id) DO UPDATE SET
                    link_a=COALESCE(excluded.link_a, jobs.link_a),
                    link_b=COALESCE(excluded.link_b, jobs.link_b),
                    status=excluded.status,
                    result_path=COALESCE(excluded.result_path, jobs.result_path),
                    work_dir=COALESCE(excluded.work_dir, jobs.work_dir),
                    duration=COALESCE(excluded.duration, jobs.duration),
                    updated_at=excluded.updated_at
                """,
                (
                    job_id,
                    user_id,
                    link_a,
                    link_b,
                    status,
                    result_path,
                    work_dir,
                    duration,
                    now,
                    now,
                ),
            )

    def get_job(self, job_id):
        with self._connect() as c:
            return c.execute(
                "SELECT * FROM jobs WHERE job_id=?",
                (job_id,),
            ).fetchone()

    def latest_job(self, user_id):
        with self._connect() as c:
            return c.execute(
                """
                SELECT *
                FROM jobs
                WHERE user_id=?
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (user_id,),
            ).fetchone()

    def save_token(self, user_id: str, token: dict):
        now = time.time()

        expires_at = (
            now + float(token.get("expires_in", 0))
            if token.get("expires_in")
            else None
        )

        refresh_expires_at = (
            now + float(token.get("refresh_expires_in", 0))
            if token.get("refresh_expires_in")
            else None
        )

        with self._connect() as c:
            c.execute(
                """
                INSERT INTO tiktok_tokens(
                    user_id,
                    open_id,
                    access_token,
                    refresh_token,
                    expires_at,
                    refresh_expires_at,
                    updated_at
                )
                VALUES(?,?,?,?,?,?,?)

                ON CONFLICT(user_id) DO UPDATE SET
                    open_id=excluded.open_id,
                    access_token=excluded.access_token,
                    refresh_token=excluded.refresh_token,
                    expires_at=excluded.expires_at,
                    refresh_expires_at=excluded.refresh_expires_at,
                    updated_at=excluded.updated_at
                """,
                (
                    user_id,
                    token.get("open_id"),
                    encrypt(token["access_token"]),
                    (
                        encrypt(token["refresh_token"])
                        if token.get("refresh_token")
                        else None
                    ),
                    expires_at,
                    refresh_expires_at,
                    now,
                ),
            )

    def get_token(self, user_id: str):
        with self._connect() as c:
            row = c.execute(
                """
                SELECT *
                FROM tiktok_tokens
                WHERE user_id=?
                """,
                (user_id,),
            ).fetchone()

        if not row:
            return None

        return {
            "open_id": row["open_id"],
            "access_token": decrypt(row["access_token"]),
            "refresh_token": (
                decrypt(row["refresh_token"])
                if row["refresh_token"]
                else None
            ),
            "expires_at": row["expires_at"],
            "refresh_expires_at": row["refresh_expires_at"],
        }

    def clear_token(self, user_id: str):
        with self._connect() as c:
            c.execute(
                "DELETE FROM tiktok_tokens WHERE user_id=?",
                (user_id,),
            )

    def create_affiliate_content(
        self,
        content_id: str,
        user_id: str,
        product_name: str,
        job_id: str | None = None,
        category: str | None = None,
        selling_points: str | None = None,
        target_audience: str | None = None,
        hook: str | None = None,
        caption: str | None = None,
        cta: str | None = None,
        hashtags: str | None = None,
        status: str = "draft",
    ):
        now = time.time()

        with self._connect() as c:
            c.execute(
                """
                INSERT INTO affiliate_content(
                    content_id,
                    user_id,
                    job_id,
                    product_name,
                    category,
                    selling_points,
                    target_audience,
                    hook,
                    caption,
                    cta,
                    hashtags,
                    status,
                    created_at,
                    updated_at
                )
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    content_id,
                    user_id,
                    job_id,
                    product_name,
                    category,
                    selling_points,
                    target_audience,
                    hook,
                    caption,
                    cta,
                    hashtags,
                    status,
                    now,
                    now,
                ),
            )

    def get_affiliate_content(self, content_id: str):
        with self._connect() as c:
            return c.execute(
                """
                SELECT *
                FROM affiliate_content
                WHERE content_id=?
                """,
                (content_id,),
            ).fetchone()

    def update_affiliate_status(
        self,
        content_id: str,
        status: str,
    ):
        now = time.time()

        with self._connect() as c:
            c.execute(
                """
                UPDATE affiliate_content
                SET status=?, updated_at=?
                WHERE content_id=?
                """,
                (
                    status,
                    now,
                    content_id,
                ),
            )

    def list_affiliate_content(
        self,
        user_id: str,
        status: str | None = None,
        limit: int = 20,
    ):
        with self._connect() as c:
            if status:
                return c.execute(
                    """
                    SELECT *
                    FROM affiliate_content
                    WHERE user_id=? AND status=?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (
                        user_id,
                        status,
                        limit,
                    ),
                ).fetchall()

            return c.execute(
                """
                SELECT *
                FROM affiliate_content
                WHERE user_id=?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (
                    user_id,
                    limit,
                ),
            ).fetchall()

    def expire_jobs(self, ttl_seconds: int):
        cutoff = time.time() - ttl_seconds

        with self._connect() as c:
            rows = c.execute(
                """
                SELECT job_id, result_path, work_dir
                FROM jobs
                WHERE updated_at<?
                """,
                (cutoff,),
            ).fetchall()

            c.execute(
                """
                DELETE FROM jobs
                WHERE updated_at<?
                """,
                (cutoff,),
            )

        return rows


db = Database()