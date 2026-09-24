"""Provider-neutral content analysis contract and future provider interface."""

from enum import Enum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator


class AnalysisStatus(str, Enum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class ContentAnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_status: AnalysisStatus
    provider: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_-]+$")
    provider_model: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=100)
    subcategories: list[str] = Field(default_factory=list, max_length=30)
    objects: list[str] = Field(default_factory=list, max_length=50)
    attributes: list[str] = Field(default_factory=list, max_length=50)
    contexts: list[str] = Field(default_factory=list, max_length=50)
    keywords: list[str] = Field(default_factory=list, max_length=50)
    summary: str | None = Field(default=None, max_length=4000)
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    failure_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("subcategories", "objects", "attributes", "contexts", "keywords")
    @classmethod
    def validate_terms(cls, values: list[str]) -> list[str]:
        if any(not term.strip() or len(term) > 100 for term in values):
            raise ValueError("Each term must contain 1–100 characters")
        return values

    @model_validator(mode="after")
    def validate_state(self):
        if self.analysis_status == AnalysisStatus.COMPLETED:
            if not self.category or not self.category.strip() or not self.summary or not self.summary.strip():
                raise ValueError("Completed analysis requires category and summary")
            if self.confidence is None or not (self.keywords or self.objects):
                raise ValueError("Completed analysis requires confidence and keywords or objects")
            if self.failure_reason:
                raise ValueError("Completed analysis cannot contain failure_reason")
        else:
            if any((self.category, self.subcategories, self.objects, self.attributes,
                    self.contexts, self.keywords, self.summary, self.confidence is not None)):
                raise ValueError("Pending/failed analysis cannot contain fabricated content")
            if self.analysis_status == AnalysisStatus.FAILED and not self.failure_reason:
                raise ValueError("Failed analysis requires failure_reason")
            if self.analysis_status == AnalysisStatus.PENDING and self.failure_reason:
                raise ValueError("Pending analysis cannot contain failure_reason")
        return self


class ContentAnalysisProvider(Protocol):
    """Future adapters receive a local media path and return validated data."""

    def analyze(self, job_id: str, media_path: str) -> ContentAnalysisInput: ...


class ManualContentAnalysisProvider:
    """Deterministic adapter for manual/test input; makes no external calls."""

    def __init__(self, submission: ContentAnalysisInput):
        self.submission = submission

    def analyze(self, job_id: str, media_path: str) -> ContentAnalysisInput:
        return self.submission
