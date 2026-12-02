from __future__ import annotations

from datetime import date, datetime, timezone
from enum import Enum
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)


class ReviewTargetType(str, Enum):
    task = "task"
    occurrence = "occurrence"
    assignment = "assignment"


class ReviewStatus(str, Enum):
    pending_review = "pending_review"
    approved = "approved"
    changes_requested = "changes_requested"
    rejected = "rejected"


class ReviewDecision(str, Enum):
    approved = "approved"
    changes_requested = "changes_requested"
    rejected = "rejected"


_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_DATE_STR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PositiveInt = Annotated[StrictInt, Field(gt=0)]


def _format_utc_datetime(value: datetime) -> str:
    if value.tzinfo is None:
        utc_dt = value.replace(tzinfo=timezone.utc)
    else:
        utc_dt = value.astimezone(timezone.utc)
    return utc_dt.isoformat().replace("+00:00", "Z")


UTCDatetime = Annotated[
    datetime,
    PlainSerializer(_format_utc_datetime, return_type=str, when_used="always"),
]


def _normalize_optional_date_str(value: str | date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        raise ValueError("Date field must be a YYYY-MM-DD string or null")
    cleaned = value.strip()
    if not cleaned:
        return None
    if not _DATE_STR_RE.match(cleaned):
        raise ValueError("Date field must use YYYY-MM-DD format")
    date.fromisoformat(cleaned)
    return cleaned


def _normalize_optional_utc_str(value: str | datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _format_utc_datetime(value)
    if not isinstance(value, str):
        raise ValueError("Timestamp must be an ISO 8601 UTC string or null")
    cleaned = value.strip()
    if not cleaned:
        return None
    if _CONTROL_CHAR_RE.search(cleaned):
        raise ValueError("Timestamp contains invalid control characters")
    parsed_input = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed = datetime.fromisoformat(parsed_input)
    except ValueError as exc:
        raise ValueError("Timestamp must be a valid ISO 8601 datetime") from exc
    return _format_utc_datetime(parsed)


def _validate_proof_url(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("proof_url must be a string or null")
    if _CONTROL_CHAR_RE.search(value):
        raise ValueError("proof_url cannot contain control characters")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 2048:
        raise ValueError("proof_url cannot exceed 2048 characters")
    if any(ch.isspace() for ch in cleaned):
        raise ValueError("proof_url cannot contain whitespace")

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError("proof_url must use http or https")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("proof_url must not contain URL credentials")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("proof_url must be an absolute URL with a valid host")
    if "@" in parsed.netloc:
        raise ValueError("proof_url must not contain URL credentials")
    return cleaned


class ReviewTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: ReviewTargetType
    target_id: PositiveInt


class ReviewChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=500)
    completed: StrictBool


class ReviewSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str | None = None
    instructions: str | None = None
    priority: Literal["Low", "Medium", "High"]
    due_date: str | None = None
    completed_at: str | None = None
    task_id: PositiveInt | None = None
    team_task_id: PositiveInt | None = None
    occurrence_date: str | None = None
    checklist: list[ReviewChecklistItem] = Field(default_factory=list)

    @field_validator("description", "instructions", mode="before")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Text field must be a string or null")
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("due_date", "occurrence_date", mode="before")
    @classmethod
    def normalize_dates(cls, value: str | date | None) -> str | None:
        return _normalize_optional_date_str(value)

    @field_validator("completed_at", mode="before")
    @classmethod
    def normalize_completed_at(cls, value: str | datetime | None) -> str | None:
        return _normalize_optional_utc_str(value)


class ReviewFeedback(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reviewed_by: PositiveInt | None = None
    reviewer_name: str = Field(min_length=1, max_length=100)
    decision: ReviewDecision
    comments: str | None = Field(default=None, max_length=2000)
    reviewed_at: UTCDatetime

    @field_validator("comments", mode="before")
    @classmethod
    def normalize_comments(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("comments must be a string or null")
        cleaned = value.strip()
        return cleaned if cleaned else None


class ReviewItem(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: PositiveInt
    target_type: ReviewTargetType
    target_id: PositiveInt
    submitted_by: PositiveInt
    submitter_name: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=255)
    source_snapshot: ReviewSnapshot
    completion_notes: str = Field(min_length=1, max_length=2000)
    proof_url: str | None = None
    review_status: ReviewStatus
    attempt_number: PositiveInt
    submitted_at: UTCDatetime
    feedback: ReviewFeedback | None = None

    @model_validator(mode="after")
    def validate_feedback_consistency(self) -> ReviewItem:
        if self.review_status == ReviewStatus.pending_review:
            if self.feedback is not None:
                raise ValueError("feedback must be null while review_status is pending_review")
        elif self.feedback is not None:
            if self.feedback.decision.value != self.review_status.value:
                raise ValueError("feedback.decision must match review_status")
        return self


class ReviewSubmitRequest(ReviewTarget):
    model_config = ConfigDict(extra="forbid")

    completion_notes: StrictStr
    proof_url: StrictStr | None = None

    @field_validator("completion_notes", mode="before")
    @classmethod
    def validate_completion_notes(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("completion_notes must be a string")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("completion_notes cannot be empty")
        if len(cleaned) > 2000:
            raise ValueError("completion_notes cannot exceed 2000 characters")
        return cleaned

    @field_validator("proof_url", mode="before")
    @classmethod
    def validate_optional_proof_url(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("proof_url must be a string or null")
        return _validate_proof_url(value)


class ReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: ReviewDecision
    comments: StrictStr | None = None

    @field_validator("comments", mode="before")
    @classmethod
    def validate_comments_text(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("comments must be a string or null")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > 2000:
            raise ValueError("comments cannot exceed 2000 characters")
        return cleaned

    @model_validator(mode="after")
    def validate_required_comments(self) -> ReviewDecisionRequest:
        if (
            self.decision in (ReviewDecision.changes_requested, ReviewDecision.rejected)
            and self.comments is None
        ):
            raise ValueError(
                f"comments are required when decision is '{self.decision.value}'"
            )
        return self


class ReviewStatusLookupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    targets: list[ReviewTarget] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_distinct_targets(self) -> ReviewStatusLookupRequest:
        seen: set[tuple[ReviewTargetType, int]] = set()
        for target in self.targets:
            key = (target.target_type, target.target_id)
            if key in seen:
                raise ValueError(
                    f"Duplicate target in lookup batch: {target.target_type.value}:{target.target_id}"
                )
            seen.add(key)
        return self


class ReviewFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = None
    review_status: ReviewStatus | None = None
    target_type: ReviewTargetType | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=50)

    @field_validator("q", mode="before")
    @classmethod
    def validate_search_query(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("q must be a string or null")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > 100:
            raise ValueError("q cannot exceed 100 characters")
        return cleaned


class ReviewPage(BaseModel):
    items: list[ReviewItem]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=50)
    total_pages: int = Field(ge=1)


class ReviewStatusEntry(ReviewTarget):
    latest: ReviewItem | None = None


class ReviewStatuses(BaseModel):
    items: list[ReviewStatusEntry]


class ReviewStats(BaseModel):
    total: int = Field(ge=0)
    pending_review: int = Field(ge=0)
    approved: int = Field(ge=0)
    changes_requested: int = Field(ge=0)
    rejected: int = Field(ge=0)


__all__ = [
    "PositiveInt",
    "ReviewChecklistItem",
    "ReviewDecision",
    "ReviewDecisionRequest",
    "ReviewFeedback",
    "ReviewFilters",
    "ReviewItem",
    "ReviewPage",
    "ReviewSnapshot",
    "ReviewStats",
    "ReviewStatus",
    "ReviewStatusEntry",
    "ReviewStatusLookupRequest",
    "ReviewStatuses",
    "ReviewSubmitRequest",
    "ReviewTarget",
    "ReviewTargetType",
    "UTCDatetime",
]
