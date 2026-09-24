import time

from fastapi.testclient import TestClient

from app.config import settings
from app.storage.database import Database
from app.affiliate.contracts import CandidateInput, assess_candidate
import app.main as main
import app.affiliate.api as automation_api


def test_media_cleanup_keeps_metadata_candidate_and_review(tmp_path, monkeypatch):
    database = Database(str(tmp_path / "retention.sqlite3"))
    media = tmp_path / "result.mp4"
    media.write_bytes(b"video")
    work_dir = tmp_path / "download"
    work_dir.mkdir()
    (work_dir / "source.mp4").write_bytes(b"source")
    database.upsert_job("job-1", "owner", "grid_ready", result_path=str(media),
                        work_dir=str(work_dir), duration=10)
    candidate = CandidateInput(candidate_id="shoe-1", platform="shopee",
                               source="manual-import", product_name="Sepatu lari olahraga",
                               content_keywords=["sepatu", "lari", "olahraga"])
    score, confidence, reasons, status = assess_candidate(candidate)
    database.upsert_candidate("job-1", "owner", candidate, score, confidence,
                              reasons, status.value)
    database.review_candidate("job-1", "shoe-1", "owner", "approved", "review-1", "Cocok")
    with database._connect() as connection:
        connection.execute("UPDATE jobs SET updated_at=? WHERE job_id='job-1'",
                           (time.time() - 3600,))

    monkeypatch.setattr(main, "db", database)
    monkeypatch.setattr(automation_api, "db", database)
    monkeypatch.setattr(settings, "media_ttl_minutes", 30)
    monkeypatch.setattr(settings, "metadata_retention_days", 90)
    monkeypatch.setattr(settings, "automation_api_secret", "retention-secret")
    main.cleanup_once()

    job = database.get_job("job-1")
    assert job is not None and job["status"] == "grid_ready"
    assert job["result_path"] is None and job["work_dir"] is None
    assert not media.exists() and not work_dir.exists()
    rows = database.list_candidates("job-1", "owner")
    assert len(rows) == 1
    assert rows[0]["match_status"] == "matched"
    assert rows[0]["review_state"] == "approved"
    assert rows[0]["review_reason"] == "Cocok"

    with TestClient(main.app) as client:
        headers = {"X-Automation-Secret": "retention-secret", "X-Actor-User-Id": "owner"}
        response = client.get("/internal/v1/jobs/job-1", headers=headers)
        assert response.status_code == 200
        assert response.json()["media_available"] is False
        assert response.json()["result_available"] is False
        assert client.get("/internal/v1/jobs/job-1/candidates", headers=headers).json()[
            "candidates"][0]["review_state"] == "approved"


def test_api_reports_missing_file_even_before_cleanup(tmp_path, monkeypatch):
    database = Database(str(tmp_path / "missing.sqlite3"))
    database.upsert_job("job-missing", "owner", "grid_ready",
                        result_path=str(tmp_path / "deleted.mp4"))
    monkeypatch.setattr(automation_api, "db", database)
    monkeypatch.setattr(settings, "automation_api_secret", "retention-secret")
    with TestClient(main.app) as client:
        response = client.get("/internal/v1/jobs/job-missing", headers={
            "X-Automation-Secret": "retention-secret", "X-Actor-User-Id": "owner"})
    assert response.status_code == 200
    assert response.json()["media_available"] is False


def test_metadata_retention_is_separate_from_media_ttl(tmp_path):
    database = Database(str(tmp_path / "separate.sqlite3"))
    database.upsert_job("old-job", "owner", "grid_ready")
    with database._connect() as connection:
        connection.execute("UPDATE jobs SET updated_at=? WHERE job_id='old-job'",
                           (time.time() - 100 * 86400,))
    assert database.expire_metadata(90 * 86400) == 1
    assert database.get_job("old-job") is None


def test_legacy_media_ttl_setting_is_supported(monkeypatch):
    monkeypatch.setattr(settings, "media_ttl_minutes", None)
    monkeypatch.setattr(settings, "job_ttl_minutes", 42)
    assert settings.effective_media_ttl_minutes == 42
