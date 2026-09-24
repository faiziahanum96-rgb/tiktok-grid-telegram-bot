import sqlite3
import time
import json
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

            # Additive schema: no existing table or row is rewritten.
            c.executescript("""
                CREATE TABLE IF NOT EXISTS product_candidates (
                    job_id TEXT NOT NULL,
                    candidate_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    source TEXT NOT NULL,
                    external_product_id TEXT,
                    product_name TEXT NOT NULL,
                    product_url TEXT,
                    relevance_score REAL NOT NULL,
                    confidence REAL NOT NULL,
                    match_reasons TEXT NOT NULL,
                    commission_pct REAL,
                    match_status TEXT NOT NULL,
                    review_state TEXT NOT NULL DEFAULT 'pending',
                    review_reason TEXT,
                    review_idempotency_key TEXT,
                    input_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (job_id, candidate_id)
                );
                CREATE INDEX IF NOT EXISTS idx_candidates_job
                ON product_candidates(job_id, user_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS content_analysis (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    analysis_status TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    provider_model TEXT,
                    category TEXT,
                    subcategories TEXT NOT NULL,
                    objects TEXT NOT NULL,
                    attributes TEXT NOT NULL,
                    contexts TEXT NOT NULL,
                    keywords TEXT NOT NULL,
                    summary TEXT,
                    confidence REAL,
                    failure_reason TEXT,
                    input_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_analysis_owner
                ON content_analysis(user_id, updated_at DESC);
            """)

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

    def get_analysis(self, job_id: str, user_id: str):
        with self._connect() as c:
            row = c.execute(
                "SELECT * FROM content_analysis WHERE job_id=? AND user_id=?",
                (job_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def upsert_analysis(self, job_id: str, user_id: str, submission):
        payload = submission.model_dump(mode="json")
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        now = time.time()
        with self._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            job = c.execute("SELECT user_id FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if not job or job["user_id"] != user_id:
                raise ValueError("job_not_found")
            old = c.execute("SELECT * FROM content_analysis WHERE job_id=?", (job_id,)).fetchone()
            if old and old["input_json"] == canonical:
                return dict(old)
            new_status = submission.analysis_status.value
            if old and (old["analysis_status"], new_status) not in {
                    ("pending", "completed"), ("pending", "failed"), ("failed", "pending")}:
                raise ValueError("invalid_transition")
            values = (
                new_status, submission.provider, submission.provider_model,
                submission.category, json.dumps(submission.subcategories, ensure_ascii=False),
                json.dumps(submission.objects, ensure_ascii=False),
                json.dumps(submission.attributes, ensure_ascii=False),
                json.dumps(submission.contexts, ensure_ascii=False),
                json.dumps(submission.keywords, ensure_ascii=False),
                submission.summary, submission.confidence, submission.failure_reason,
                canonical, now,
            )
            if old:
                c.execute("""UPDATE content_analysis SET analysis_status=?, provider=?,
                    provider_model=?, category=?, subcategories=?, objects=?, attributes=?,
                    contexts=?, keywords=?, summary=?, confidence=?, failure_reason=?,
                    input_json=?, updated_at=? WHERE job_id=?""", (*values, job_id))
            else:
                c.execute("""INSERT INTO content_analysis (job_id, user_id,
                    analysis_status, provider, provider_model, category, subcategories,
                    objects, attributes, contexts, keywords, summary, confidence,
                    failure_reason, input_json, updated_at, created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (job_id, user_id, *values, now))
            return dict(c.execute("SELECT * FROM content_analysis WHERE job_id=?",
                                  (job_id,)).fetchone())

    def upsert_candidate(self, job_id, user_id, candidate, relevance, confidence,
                         reasons, match_status, analysis_fingerprint=None):
        """Atomic retry-safe upsert. Reviewed records cannot be overwritten."""
        payload = candidate.model_dump(mode="json")
        if analysis_fingerprint is not None:
            payload["analysis_fingerprint"] = analysis_fingerprint
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        now = time.time()
        with self._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            job = c.execute("SELECT user_id FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if not job or job["user_id"] != user_id:
                raise ValueError("job_not_found")
            current = c.execute(
                "SELECT * FROM product_candidates WHERE job_id=? AND candidate_id=?",
                (job_id, candidate.candidate_id),
            ).fetchone()
            if current:
                if current["input_json"] == canonical:
                    return dict(current)
                if current["review_state"] != "pending":
                    raise ValueError("reviewed_candidate")
                c.execute("""UPDATE product_candidates SET
                    platform=?, source=?, external_product_id=?, product_name=?, product_url=?,
                    relevance_score=?, confidence=?, match_reasons=?, commission_pct=?,
                    match_status=?, input_json=?, updated_at=?
                    WHERE job_id=? AND candidate_id=?""", (
                    candidate.platform, candidate.source, candidate.external_product_id,
                    candidate.product_name, candidate.product_url, relevance,
                    confidence, json.dumps(reasons, ensure_ascii=False),
                    candidate.commission_pct, match_status, canonical, now,
                    job_id, candidate.candidate_id,
                ))
            else:
                c.execute("""INSERT INTO product_candidates (
                    job_id, candidate_id, user_id, platform, source, external_product_id,
                    product_name, product_url, relevance_score, confidence, match_reasons,
                    commission_pct, match_status, input_json, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                    job_id, candidate.candidate_id, user_id, candidate.platform, candidate.source,
                    candidate.external_product_id, candidate.product_name, candidate.product_url,
                    relevance, confidence,
                    json.dumps(reasons, ensure_ascii=False),
                    candidate.commission_pct, match_status, canonical, now, now,
                ))
            return dict(c.execute(
                "SELECT * FROM product_candidates WHERE job_id=? AND candidate_id=?",
                (job_id, candidate.candidate_id),
            ).fetchone())

    def list_candidates(self, job_id, user_id):
        with self._connect() as c:
            return [dict(row) for row in c.execute(
                "SELECT * FROM product_candidates WHERE job_id=? AND user_id=? "
                "ORDER BY relevance_score DESC, confidence DESC, candidate_id ASC",
                (job_id, user_id),
            ).fetchall()]

    def review_candidate(self, job_id, candidate_id, user_id, decision, key, reason):
        with self._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            job = c.execute("SELECT user_id FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if not job or job["user_id"] != user_id:
                raise ValueError("job_not_found")
            row = c.execute(
                "SELECT * FROM product_candidates WHERE job_id=? AND candidate_id=? AND user_id=?",
                (job_id, candidate_id, user_id),
            ).fetchone()
            if not row:
                raise ValueError("candidate_not_found")
            if row["review_state"] != "pending":
                if (row["review_idempotency_key"] == key
                        and row["review_state"] == decision
                        and row["review_reason"] == reason):
                    return dict(row)
                raise ValueError("invalid_transition")
            if decision not in {"approved", "rejected"}:
                raise ValueError("invalid_transition")
            status = "matched" if decision == "approved" else "rejected"
            c.execute("""UPDATE product_candidates SET review_state=?, match_status=?,
                review_reason=?, review_idempotency_key=?, updated_at=?
                WHERE job_id=? AND candidate_id=?""", (
                decision, status, reason, key, time.time(), job_id, candidate_id,
            ))
            return dict(c.execute(
                "SELECT * FROM product_candidates WHERE job_id=? AND candidate_id=?",
                (job_id, candidate_id),
            ).fetchone())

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
        user_id: str | None = None,
    ):
        if status not in {"approved", "rejected"} or not user_id:
            raise ValueError("A draft owner and a valid decision are required")
        now = time.time()

        with self._connect() as c:
            result = c.execute(
                """
                UPDATE affiliate_content
                SET status=?, updated_at=?
                WHERE content_id=? AND user_id=? AND status='draft'
                """,
                (
                    status,
                    now,
                    content_id,
                    user_id,
                ),
            )
            return result.rowcount == 1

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

    def expired_media(self, ttl_seconds: int):
        cutoff = time.time() - ttl_seconds
        with self._connect() as c:
            return c.execute(
                """
                SELECT job_id, result_path, work_dir
                FROM jobs
                WHERE updated_at<? AND (result_path IS NOT NULL OR work_dir IS NOT NULL)
                """,
                (cutoff,),
            ).fetchall()

    def clear_media_path(self, job_id: str, field: str, path: str):
        if field not in {"result_path", "work_dir"}:
            raise ValueError("invalid media field")
        with self._connect() as c:
            # Guard against overwriting a path that a concurrent job changed.
            c.execute(
                f"UPDATE jobs SET {field}=NULL WHERE job_id=? AND {field}=?",
                (job_id, path),
            )

    def expire_metadata(self, retention_seconds: int):
        """Separate long-term retention, based on job and related activity."""
        cutoff = time.time() - retention_seconds
        with self._connect() as c:
            c.execute("BEGIN IMMEDIATE")
            rows = c.execute("""
                SELECT job_id FROM jobs AS j WHERE j.updated_at<?
                AND NOT EXISTS (SELECT 1 FROM product_candidates AS p
                                WHERE p.job_id=j.job_id AND p.updated_at>=?)
                AND NOT EXISTS (SELECT 1 FROM affiliate_content AS a
                                WHERE a.job_id=j.job_id AND a.updated_at>=?)
                AND NOT EXISTS (SELECT 1 FROM content_analysis AS x
                                WHERE x.job_id=j.job_id AND x.updated_at>=?)
                AND j.result_path IS NULL AND j.work_dir IS NULL
            """, (cutoff, cutoff, cutoff, cutoff)).fetchall()
            c.executemany("DELETE FROM content_analysis WHERE job_id=?",
                          ((row["job_id"],) for row in rows))
            c.executemany("DELETE FROM product_candidates WHERE job_id=?",
                          ((row["job_id"],) for row in rows))
            c.executemany("DELETE FROM jobs WHERE job_id=?",
                          ((row["job_id"],) for row in rows))
            return len(rows)


db = Database()
