from typing import Any, Literal

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class ReviewSubmissionCreate(BaseModel):
    completion_notes: str = Field(default="", max_length=10000)
    proof_url: str | None = Field(default=None, max_length=2048)


class ReviewFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reviewer_name: str
    decision: Literal["approved", "changes_requested", "rejected"]
    comments: str | None
    reviewed_at: datetime


class ReviewSubmissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    target_type: Literal["task", "occurrence", "assignment"]
    target_id: int
    submitted_by: int
    submitter_name: str
    assigned_admin_id: int | None
    title: str
    source_snapshot: dict[str, Any]
    completion_notes: str
    proof_url: str | None
    review_status: Literal[
        "pending_review",
        "approved",
        "changes_requested",
        "rejected"
    ]
    attempt_number: int
    submitted_at: datetime
    feedback: ReviewFeedbackResponse | None = None
