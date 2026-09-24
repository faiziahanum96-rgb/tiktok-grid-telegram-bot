"""Authenticated internal automation boundary; n8n carries data, Python owns policy."""

import hmac
import json
import os

from fastapi import APIRouter, Depends, Header, HTTPException

from ..config import settings
from ..storage.database import db
from .contracts import CandidateInput, ReviewInput, assess_candidate
from .content_analysis import ContentAnalysisInput


router = APIRouter(prefix="/internal/v1", tags=["internal-automation"])


def actor(
    x_automation_secret: str | None = Header(default=None),
    x_actor_user_id: str | None = Header(default=None),
) -> str:
    if (not settings.automation_api_secret or not x_automation_secret
            or not hmac.compare_digest(x_automation_secret, settings.automation_api_secret)):
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not x_actor_user_id or not x_actor_user_id.strip():
        raise HTTPException(status_code=400, detail="X-Actor-User-Id is required")
    return x_actor_user_id.strip()


def owned_job(job_id: str, user_id: str):
    job = db.get_job(job_id)
    if not job or job["user_id"] != user_id:
        # Do not reveal whether another user's job exists.
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def source_media_available(job) -> bool:
    if job["result_path"] and os.path.isfile(job["result_path"]):
        return True
    if job["work_dir"]:
        return all(os.path.isfile(os.path.join(job["work_dir"], filename))
                   for filename in ("source_a.mp4", "source_b.mp4"))
    return False


def public_analysis(row: dict) -> dict:
    return {
        key: (json.loads(row[key]) if key in {
            "subcategories", "objects", "attributes", "contexts", "keywords"
        } else row[key])
        for key in ("job_id", "category", "subcategories", "objects", "attributes",
                    "contexts", "keywords", "summary", "confidence", "analysis_status",
                    "provider", "provider_model", "failure_reason", "created_at", "updated_at")
    }


def public_candidate(row: dict) -> dict:
    return {
        key: (json.loads(row[key]) if key == "match_reasons" else row[key])
        for key in (
            "job_id", "candidate_id", "platform", "source", "external_product_id",
            "product_name", "product_url", "relevance_score", "confidence",
            "match_reasons", "commission_pct", "match_status", "review_state",
            "review_reason", "created_at", "updated_at",
        )
    }


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user_id: str = Depends(actor)):
    job = owned_job(job_id, user_id)
    return {key: job[key] for key in (
        "job_id", "user_id", "status", "link_a", "link_b", "duration",
        "created_at", "updated_at",
    )} | {
        "media_available": bool(job["result_path"] and os.path.isfile(job["result_path"])),
        "result_available": bool(job["result_path"] and os.path.isfile(job["result_path"])),
    }


@router.get("/jobs/{job_id}/analysis")
def get_analysis(job_id: str, user_id: str = Depends(actor)):
    job = owned_job(job_id, user_id)
    row = db.get_analysis(job_id, user_id)
    if row:
        return public_analysis(row)
    if not source_media_available(job):
        raise HTTPException(status_code=409, detail="media_unavailable")
    raise HTTPException(status_code=404, detail="analysis_not_found")


@router.put("/jobs/{job_id}/analysis")
def put_analysis(job_id: str, submission: ContentAnalysisInput,
                 user_id: str = Depends(actor)):
    job = owned_job(job_id, user_id)
    previous = db.get_analysis(job_id, user_id)
    # A failed in-flight analysis can be recorded even if the media disappeared.
    if not source_media_available(job) and not (
        previous and (previous["analysis_status"] == "completed"
                      or (previous["analysis_status"] == "pending"
                          and submission.analysis_status.value == "failed"))
    ):
        raise HTTPException(status_code=409, detail="media_unavailable")
    try:
        row = db.upsert_analysis(job_id, user_id, submission)
    except ValueError as exc:
        if str(exc) == "job_not_found":
            raise HTTPException(status_code=404, detail="Job not found") from exc
        raise HTTPException(status_code=409, detail="Invalid analysis transition") from exc
    return public_analysis(row)


@router.put("/jobs/{job_id}/candidates/{candidate_id}")
def put_candidate(job_id: str, candidate_id: str, candidate: CandidateInput,
                  user_id: str = Depends(actor)):
    job = owned_job(job_id, user_id)
    if candidate_id != candidate.candidate_id:
        raise HTTPException(status_code=422, detail="Candidate ID mismatch")
    if job["status"] not in {"trimmed", "grid_ready"}:
        raise HTTPException(status_code=409, detail="Job is not ready for matching")
    analysis = db.get_analysis(job_id, user_id)
    if not candidate.content_keywords and not (
        analysis and analysis["analysis_status"] == "completed"
    ):
        raise HTTPException(status_code=409, detail="analysis_not_ready")
    try:
        relevance, confidence, reasons, status = assess_candidate(candidate, analysis)
        row = db.upsert_candidate(
            job_id, user_id, candidate, relevance, confidence, reasons, status.value,
            analysis["input_json"] if analysis and analysis["analysis_status"] == "completed" else None,
        )
    except ValueError as exc:
        if str(exc) == "job_not_found":
            raise HTTPException(status_code=404, detail="Job not found") from exc
        raise HTTPException(status_code=409, detail="Reviewed candidate cannot be changed") from exc
    return public_candidate(row)


@router.get("/jobs/{job_id}/candidates")
def get_candidates(job_id: str, user_id: str = Depends(actor)):
    owned_job(job_id, user_id)
    return {"candidates": [public_candidate(row) for row in db.list_candidates(job_id, user_id)]}


@router.put("/jobs/{job_id}/candidates/{candidate_id}/review")
def put_review(job_id: str, candidate_id: str, review: ReviewInput,
               user_id: str = Depends(actor)):
    owned_job(job_id, user_id)
    try:
        row = db.review_candidate(
            job_id, candidate_id, user_id, review.decision.value,
            review.idempotency_key, review.reason,
        )
    except ValueError as exc:
        if str(exc) in {"job_not_found", "candidate_not_found"}:
            raise HTTPException(status_code=404, detail="Candidate not found") from exc
        raise HTTPException(status_code=409, detail="Invalid review transition or retry") from exc
    return public_candidate(row)
