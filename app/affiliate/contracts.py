"""Stable internal contract and policy for candidate matching (v1)."""

from enum import Enum
import re
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator


MIN_RELEVANCE = 0.70
MIN_CONFIDENCE = 0.75


class MatchStatus(str, Enum):
    ELIGIBLE = "eligible"
    NEEDS_REVIEW = "needs_review"
    MATCHED = "matched"
    REJECTED = "rejected"


class ReviewState(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class CandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    platform: str = Field(min_length=1, max_length=50, pattern=r"^[a-z][a-z0-9_-]*$")
    source: str = Field(min_length=1, max_length=100)
    external_product_id: str | None = Field(default=None, max_length=255)
    product_name: str = Field(min_length=1, max_length=500)
    product_url: str | None = Field(default=None, max_length=2048)
    content_keywords: list[str] = Field(default_factory=list, max_length=30)
    product_keywords: list[str] = Field(default_factory=list, max_length=30)
    commission_pct: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)

    @field_validator("content_keywords", "product_keywords")
    @classmethod
    def validate_keywords(cls, value: list[str]) -> list[str]:
        if any(not word.strip() or len(word) > 80 for word in value):
            raise ValueError("Each keyword must contain 1–80 characters")
        return value

    @field_validator("product_url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        if value is not None and urlparse(value).scheme not in {"http", "https"}:
            raise ValueError("Product URL must be HTTP(S)")
        return value


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ReviewState
    idempotency_key: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    reason: str | None = Field(default=None, max_length=1000)


def assess_candidate(candidate: CandidateInput, analysis: dict | None = None) -> tuple[float, float, list[str], MatchStatus]:
    """Conservative lexical baseline; no score is accepted from the caller."""
    def terms(values: list[str]) -> set[str]:
        return {token for value in values for token in re.findall(r"\w+", value.casefold().replace("_", " "))
                if len(token) >= 3}

    if analysis and analysis["analysis_status"] == "completed":
        import json
        content_fields = ([analysis["category"]] + [
            item for field in ("keywords", "objects", "attributes", "contexts")
            for item in json.loads(analysis[field])
        ])
    else:
        content_fields = candidate.content_keywords
    content = terms(content_fields)
    product = terms([candidate.product_name, *candidate.product_keywords])
    shared = sorted(content & product)
    relevance = round(len(shared) / len(content), 4) if content else 0.0
    # One coincidental word is weak evidence. Even a perfect keyword match
    # cannot exceed 0.85 confidence without a richer analysis model.
    confidence = min(0.85, round(0.30 + 0.15 * len(shared), 4)) if shared else 0.0
    if analysis and analysis["analysis_status"] == "completed":
        confidence = min(confidence, analysis["confidence"])
    reasons = ([f"Kata kunci konten dan produk cocok: {', '.join(shared[:10])}"]
               if shared else ["Belum ada kecocokan kata kunci konten dan produk"])
    status = (MatchStatus.ELIGIBLE if relevance >= MIN_RELEVANCE
              and confidence >= MIN_CONFIDENCE else MatchStatus.NEEDS_REVIEW)
    return relevance, confidence, reasons, status
