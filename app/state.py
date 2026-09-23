import time
from dataclasses import dataclass, field
from threading import Lock

from .storage.database import db


@dataclass
class UserSession:
    step: str = "IDLE"
    link_a: str | None = None
    link_b: str | None = None
    job_id: str | None = None
    result_path: str | None = None
    duration: float | None = None
    work_dir: str | None = None
    trimmed_a: str | None = None
    trimmed_b: str | None = None
    trimmed: bool = False
    grid_ready: bool = False
    pending_privacy: str | None = None

    affiliate_content_id: str | None = None
    affiliate_product_name: str | None = None
    affiliate_category: str | None = None
    affiliate_selling_points: str | None = None
    affiliate_target_audience: str | None = None

    updated_at: float = field(default_factory=time.time)

_sessions: dict[str, UserSession] = {}
_lock = Lock()


def get_session(user_id: str) -> UserSession:
    with _lock:
        s = _sessions.get(user_id)
        if s is None:
            s = UserSession()
            row = db.latest_job(user_id)
            if row and row["status"] == "grid_ready" and row["result_path"]:
                import os
                if os.path.exists(row["result_path"]):
                    s.link_a = row["link_a"]
                    s.link_b = row["link_b"]
                    s.job_id = row["job_id"]
                    s.result_path = row["result_path"]
                    s.work_dir = row["work_dir"]
                    s.duration = row["duration"]
                    s.trimmed = True
                    s.grid_ready = True
                    s.step = "RESULT"
            _sessions[user_id] = s
        s.updated_at = time.time()
        return s


def reset_session(user_id: str):
    with _lock:
        _sessions[user_id] = UserSession()
