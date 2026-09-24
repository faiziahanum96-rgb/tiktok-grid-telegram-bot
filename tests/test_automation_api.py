import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.storage.database import Database
import app.affiliate.api as automation_api


@pytest.fixture
def api(monkeypatch, tmp_path):
    database = Database(str(tmp_path / "bot.sqlite3"))
    database.upsert_job("job-1", "owner", "grid_ready", "a", "b", duration=8)
    database.upsert_job("job-2", "other", "grid_ready", "a", "b", duration=8)
    database.upsert_job("job-failed", "owner", "failed", "a", "b")
    monkeypatch.setattr(automation_api, "db", database)
    monkeypatch.setattr(settings, "automation_api_secret", "test-automation-secret")
    with TestClient(app) as client:
        yield client, database


def headers(user="owner", secret="test-automation-secret"):
    return {"X-Automation-Secret": secret, "X-Actor-User-Id": user}


def candidate(strong=True, commission=1):
    return {
        "candidate_id": "product-1", "platform": "shopee", "source": "catalog-import",
        "external_product_id": "sku-1", "product_name": "Sepatu lari",
        "content_keywords": (["sepatu", "lari", "olahraga"] if strong else ["sepatu"]),
        "product_keywords": ["olahraga"],
        "commission_pct": commission,
    }


def url(job="job-1"):
    return f"/internal/v1/jobs/{job}/candidates/product-1"


def test_authentication_disabled_and_wrong_secret(api, monkeypatch):
    client, _ = api
    endpoint = "/internal/v1/jobs/job-1"
    assert client.get(endpoint).status_code == 401
    assert client.get(endpoint, headers=headers(secret="wrong")).status_code == 401
    monkeypatch.setattr(settings, "automation_api_secret", "")
    assert client.get(endpoint, headers=headers()).status_code == 401


def test_owner_required_for_job_candidate_and_review(api):
    client, _ = api
    assert client.get("/internal/v1/jobs/job-1", headers=headers()).status_code == 200
    assert client.get("/internal/v1/jobs/job-2", headers=headers()).status_code == 404
    assert client.put(url("job-2"), headers=headers(), json=candidate()).status_code == 404
    assert client.get("/internal/v1/jobs/job-2/candidates", headers=headers()).status_code == 404
    assert client.put(url(), headers=headers(), json=candidate()).status_code == 200
    review = {"decision": "approved", "idempotency_key": "review-1"}
    assert client.put(url() + "/review", headers=headers("other"), json=review).status_code == 404


def test_retry_and_invalid_transitions(api):
    client, _ = api
    assert client.put(url("job-failed"), headers=headers(), json=candidate()).status_code == 409
    first = client.put(url(), headers=headers(), json=candidate())
    assert first.status_code == 200
    again = client.put(url(), headers=headers(), json=candidate())
    assert again.status_code == 200
    assert first.json() == again.json()
    rows = client.get("/internal/v1/jobs/job-1/candidates", headers=headers()).json()["candidates"]
    assert len(rows) == 1
    assert rows[0]["match_status"] == "eligible"
    assert rows[0]["review_state"] == "pending"
    assert client.put(url() + "/review", headers=headers(), json={
        "decision": "pending", "idempotency_key": "bad"}).status_code == 409
    review = {"decision": "approved", "idempotency_key": "review-1", "reason": "Sesuai video"}
    approved = client.put(url() + "/review", headers=headers(), json=review)
    assert approved.status_code == 200
    assert approved.json()["match_status"] == "matched"
    assert client.put(url() + "/review", headers=headers(), json=review).json() == approved.json()
    assert client.put(url() + "/review", headers=headers(), json={
        "decision": "rejected", "idempotency_key": "review-2"}).status_code == 409
    assert client.put(url(), headers=headers(), json=candidate(strong=False)).status_code == 409


def test_low_confidence_or_low_relevance_needs_review_even_high_commission(api):
    client, _ = api
    result = client.put(url(), headers=headers(), json=candidate(False, 99)).json()
    assert result["match_status"] == "needs_review"
    assert result["review_state"] == "pending"
    assert result["commission_pct"] == 99
    lower_relevance = candidate()
    lower_relevance["content_keywords"] = ["sepatu", "lari", "olahraga", "rumah", "dapur"]
    assert client.put(url(), headers=headers(), json=lower_relevance).json()["match_status"] == "needs_review"
    assert client.put(url(), headers=headers(), json={**candidate(), "confidence": 1.5}).status_code == 422


def test_existing_affiliate_approval_checks_owner_and_draft_state(tmp_path):
    database = Database(str(tmp_path / "legacy.sqlite3"))
    database.create_affiliate_content("draft-1", "owner", "Sepatu")
    assert database.update_affiliate_status("draft-1", "approved", "other") is False
    assert database.update_affiliate_status("draft-1", "approved", "owner") is True
    assert database.update_affiliate_status("draft-1", "rejected", "owner") is False


def test_schema_upgrade_keeps_existing_job(tmp_path):
    path = tmp_path / "existing.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE jobs (
            job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, link_a TEXT, link_b TEXT,
            status TEXT NOT NULL, result_path TEXT, duration REAL,
            created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
        connection.execute("INSERT INTO jobs VALUES ('legacy','owner',NULL,NULL,'grid_ready',NULL,8,1,1)")
    database = Database(str(path))
    assert database.get_job("legacy")["status"] == "grid_ready"
    assert database.get_job("legacy")["work_dir"] is None
    assert database.list_candidates("legacy", "owner") == []
