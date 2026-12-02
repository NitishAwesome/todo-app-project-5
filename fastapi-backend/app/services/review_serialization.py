from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Protocol

from app.schemas.review import (
    ReviewDecision,
    ReviewFeedback,
    ReviewItem,
    ReviewSnapshot,
    ReviewStatus,
    ReviewTargetType,
)


class ReviewFeedbackLike(Protocol):
    reviewed_by: int | None
    reviewer_name: str
    decision: Any
    comments: str | None
    reviewed_at: datetime


class ReviewSubmissionLike(Protocol):
    id: int
    target_type: Any
    target_id: int
    submitted_by: int
    submitter_name: str
    title: str
    source_snapshot: Any
    completion_notes: str
    proof_url: str | None
    review_status: Any
    attempt_number: int
    submitted_at: datetime
    feedback: ReviewFeedbackLike | None


def _get_field(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _normalize_enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def _normalize_optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _serialize_snapshot(raw_snapshot: Any) -> ReviewSnapshot:
    if isinstance(raw_snapshot, ReviewSnapshot):
        return raw_snapshot
    snapshot = raw_snapshot if isinstance(raw_snapshot, Mapping) else {}
    checklist_raw = snapshot.get("checklist") or []
    checklist = [
        {
            "label": str(_get_field(entry, "label", "")).strip(),
            "completed": bool(_get_field(entry, "completed", False)),
        }
        for entry in checklist_raw
    ]
    return ReviewSnapshot.model_validate(
        {
            "description": snapshot.get("description"),
            "instructions": snapshot.get("instructions"),
            "priority": snapshot.get("priority"),
            "due_date": snapshot.get("due_date"),
            "completed_at": snapshot.get("completed_at"),
            "task_id": snapshot.get("task_id"),
            "team_task_id": snapshot.get("team_task_id"),
            "occurrence_date": snapshot.get("occurrence_date"),
            "checklist": checklist,
        }
    )


def _serialize_feedback(feedback_obj: Any, status: ReviewStatus) -> ReviewFeedback | None:
    if status == ReviewStatus.pending_review or feedback_obj is None:
        return None
    decision = ReviewDecision(_normalize_enum_value(_get_field(feedback_obj, "decision")))
    return ReviewFeedback(
        reviewed_by=_get_field(feedback_obj, "reviewed_by"),
        reviewer_name=str(_get_field(feedback_obj, "reviewer_name", "")).strip(),
        decision=decision,
        comments=_normalize_optional_text(_get_field(feedback_obj, "comments")),
        reviewed_at=_get_field(feedback_obj, "reviewed_at"),
    )


def serialize_review(submission: ReviewSubmissionLike | Mapping[str, Any]) -> ReviewItem:
    """Convert a submission model or mapping into the shared ReviewItem DTO."""
    target_type = ReviewTargetType(_normalize_enum_value(_get_field(submission, "target_type")))
    review_status = ReviewStatus(_normalize_enum_value(_get_field(submission, "review_status")))

    raw_feedback = _get_field(submission, "feedback")
    feedback = _serialize_feedback(raw_feedback, review_status)

    snapshot = _serialize_snapshot(_get_field(submission, "source_snapshot"))

    return ReviewItem(
        id=_get_field(submission, "id"),
        target_type=target_type,
        target_id=_get_field(submission, "target_id"),
        submitted_by=_get_field(submission, "submitted_by"),
        submitter_name=str(_get_field(submission, "submitter_name", "")).strip(),
        title=str(_get_field(submission, "title", "")).strip(),
        source_snapshot=snapshot,
        completion_notes=str(_get_field(submission, "completion_notes", "")).strip(),
        proof_url=_normalize_optional_text(_get_field(submission, "proof_url")),
        review_status=review_status,
        attempt_number=_get_field(submission, "attempt_number"),
        submitted_at=_get_field(submission, "submitted_at"),
        feedback=feedback,
    )


__all__ = ["serialize_review"]
