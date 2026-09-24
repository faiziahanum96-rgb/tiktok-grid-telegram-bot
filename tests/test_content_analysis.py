import time

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import settings
from app.storage.database import Database
from app.affiliate.content_analysis import ContentAnalysisInput, ManualContentAnalysisProvider
from app.affiliate.contracts import CandidateInput, assess_candidate
import app.affiliate.api as automation_api
import app.main as main


def headers(user="owner", secret="analysis-secret"):
    return {"X-Automation-Secret": secret, "X-Actor-User-Id": user}


def completed():
    return {"analysis_status": "completed", "provider": "manual",
            "provider_model": None, "category": "fashion_pria",
            "subcategories": ["tshirt"], "objects": ["kaos"],
            "attributes": ["hitam", "oversized"], "contexts": ["streetwear"],
            "keywords": ["kaos pria", "kaos oversized", "kaos hitam"],
            "summary": "Pria mengenakan kaos hitam oversized.", "confidence": 0.91}


@pytest.fixture
def api(monkeypatch, tmp_path):
    database = Database(str(tmp_path / "analysis.sqlite3"))
    media = tmp_path / "grid.mp4"
    media.write_bytes(b"video")
    database.upsert_job("job-1", "owner", "grid_ready", result_path=str(media))
    database.upsert_job("job-2", "other", "grid_ready", result_path=str(media))
    database.upsert_job("missing", "owner", "grid_ready", result_path=str(tmp_path / "lost.mp4"))
    monkeypatch.setattr(automation_api, "db", database)
    monkeypatch.setattr(main, "db", database)
    monkeypatch.setattr(settings, "automation_api_secret", "analysis-secret")
    monkeypatch.setattr(settings, "media_ttl_minutes", 30)
    monkeypatch.setattr(settings, "metadata_retention_days", 90)
    with TestClient(main.app) as client:
        yield client, database, media


def test_contract_validation_and_manual_provider():
    model = ContentAnalysisInput.model_validate(completed())
    assert ManualContentAnalysisProvider(model).analyze("job-1", "unused") == model
    with pytest.raises(ValidationError):
        ContentAnalysisInput.model_validate({**completed(), "confidence": 1.3})
    with pytest.raises(ValidationError):
        ContentAnalysisInput.model_validate({**completed(), "category": ""})
    with pytest.raises(ValidationError):
        ContentAnalysisInput.model_validate({"analysis_status": "pending", "provider": "manual",
                                              "summary": "Fabricated"})
    with pytest.raises(ValidationError):
        ContentAnalysisInput.model_validate({"analysis_status": "failed", "provider": "manual"})


def test_matching_confidence_is_bounded_by_analysis_confidence():
    import json
    analysis = completed()
    analysis["confidence"] = 0.2
    for key in ("keywords", "objects", "attributes", "contexts"):
        analysis[key] = json.dumps(analysis[key])
    product = CandidateInput(candidate_id="kaos-1", platform="tiktok", source="manual",
                             product_name="Kaos pria hitam oversized streetwear fashion")
    relevance, confidence, _, status = assess_candidate(product, analysis)
    assert relevance > 0
    assert confidence == 0.2
    assert status.value == "needs_review"


def test_auth_owner_status_and_idempotent_upsert(api):
    client, _, _ = api
    url = "/internal/v1/jobs/job-1/analysis"
    assert client.get(url).status_code == 401
    assert client.put(url, headers=headers(secret="wrong"), json=completed()).status_code == 401
    assert client.get("/internal/v1/jobs/job-2/analysis", headers=headers()).status_code == 404
    assert client.put("/internal/v1/jobs/job-2/analysis", headers=headers(),
                      json=completed()).status_code == 404
    pending = {"analysis_status": "pending", "provider": "manual"}
    assert client.put(url, headers=headers(), json=pending).json()["analysis_status"] == "pending"
    assert client.put(url, headers=headers(), json=pending).json()["analysis_status"] == "pending"
    done = client.put(url, headers=headers(), json=completed())
    assert done.status_code == 200
    assert done.json()["keywords"] == completed()["keywords"]
    assert client.put(url, headers=headers(), json=completed()).json() == done.json()
    assert client.put(url, headers=headers(), json=pending).status_code == 409


def test_failed_then_retry_and_missing_media(api):
    client, _, _ = api
    missing = "/internal/v1/jobs/missing/analysis"
    assert client.get(missing, headers=headers()).json()["detail"] == "media_unavailable"
    assert client.put(missing, headers=headers(), json=completed()).json()["detail"] == "media_unavailable"
    url = "/internal/v1/jobs/job-1/analysis"
    assert client.put(url, headers=headers(), json={
        "analysis_status": "pending", "provider": "manual"}).status_code == 200
    assert client.put(url, headers=headers(), json={
        "analysis_status": "failed", "provider": "manual",
        "failure_reason": "Input tidak terbaca"}).json()["analysis_status"] == "failed"
    assert client.put(url, headers=headers(), json={
        "analysis_status": "pending", "provider": "manual"}).status_code == 200


def test_completed_analysis_survives_media_cleanup_and_drives_matching(api):
    client, database, media = api
    url = "/internal/v1/jobs/job-1/analysis"
    assert client.put(url, headers=headers(), json=completed()).status_code == 200
    candidate = {"candidate_id": "shirt-1", "platform": "shopee", "source": "manual",
                 "product_name": "Kaos pria hitam oversized streetwear",
                 "product_keywords": ["fashion"], "commission_pct": 99}
    result = client.put("/internal/v1/jobs/job-1/candidates/shirt-1",
                        headers=headers(), json=candidate)
    assert result.status_code == 200
    assert result.json()["relevance_score"] > 0
    assert result.json()["confidence"] > 0
    with database._connect() as connection:
        connection.execute("UPDATE jobs SET updated_at=? WHERE job_id='job-1'",
                           (time.time() - 3600,))
    main.cleanup_once()
    assert not media.exists()
    assert database.get_job("job-1") is not None
    assert client.get(url, headers=headers()).json()["analysis_status"] == "completed"
    assert client.get("/internal/v1/jobs/job-1", headers=headers()).json()["media_available"] is False
    assert client.get("/internal/v1/jobs/job-1/candidates", headers=headers()).json()[
        "candidates"][0]["candidate_id"] == "shirt-1"


def test_recent_analysis_prevents_metadata_expiration(api):
    client, database, media = api
    assert client.put("/internal/v1/jobs/job-1/analysis", headers=headers(),
                      json=completed()).status_code == 200
    media.unlink()
    database.clear_media_path("job-1", "result_path", str(media))
    with database._connect() as connection:
        connection.execute("UPDATE jobs SET updated_at=? WHERE job_id='job-1'",
                           (time.time() - 100 * 86400,))
    database.expire_metadata(90 * 86400)
    assert database.get_job("job-1") is not None
