from datetime import datetime, timezone
from sqlalchemy import (
    Column, Integer, String, Text, Enum, JSON,
    ForeignKey, UniqueConstraint, CheckConstraint, Index
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import relationship
from app.database.base import Base


def _utc_now_naive() -> datetime:
    """Return current UTC time as a naive datetime for MySQL DATETIME(6)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TaskReviewSubmission(Base):
    __tablename__ = "task_review_submissions"

    id = Column(Integer, primary_key=True, index=True)
    target_type = Column(
        Enum("task", "occurrence", "assignment"),
        nullable=False,
    )
    target_id = Column(Integer, nullable=False)
    submitted_by = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    submitter_name = Column(String(100), nullable=False)
    assigned_admin_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    title = Column(String(255), nullable=False)
    source_snapshot = Column(JSON, nullable=False)
    completion_notes = Column(Text, nullable=False)
    proof_url = Column(String(2048), nullable=True)
    review_status = Column(
        Enum("pending_review", "approved", "changes_requested", "rejected"),
        nullable=False,
        default="pending_review",
    )
    attempt_number = Column(Integer, nullable=False)
    submitted_at = Column(DATETIME(fsp=6), nullable=False, default=_utc_now_naive)

    feedback = relationship(
        "TaskReviewFeedback",
        back_populates="submission",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    submitter = relationship("User", foreign_keys=[submitted_by], lazy="selectin")
    assigned_admin = relationship("User", foreign_keys=[assigned_admin_id], lazy="selectin")

    __table_args__ = (
        CheckConstraint("target_id > 0", name="chk_trs_target_id_positive"),
        CheckConstraint("attempt_number > 0", name="chk_trs_attempt_positive"),
        UniqueConstraint(
            "submitted_by",
            "target_type",
            "target_id",
            "attempt_number",
            name="uq_review_target_attempt",
        ),
        Index("ix_review_status_date", "review_status", "submitted_at", "id"),
        Index("ix_review_admin_status", "assigned_admin_id", "review_status", "submitted_at"),
        Index("ix_review_owner_date", "submitted_by", "submitted_at", "id"),
    )


class TaskReviewFeedback(Base):
    __tablename__ = "task_review_feedback"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(
        Integer,
        ForeignKey("task_review_submissions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    reviewed_by = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewer_name = Column(String(100), nullable=False)
    decision = Column(
        Enum("approved", "changes_requested", "rejected"),
        nullable=False,
    )
    comments = Column(Text, nullable=True)
    reviewed_at = Column(DATETIME(fsp=6), nullable=False, default=_utc_now_naive)

    submission = relationship("TaskReviewSubmission", back_populates="feedback")
    reviewer = relationship("User", foreign_keys=[reviewed_by], lazy="selectin")

    __table_args__ = (
        Index("ix_review_feedback_reviewer", "reviewed_by", "reviewed_at"),
    )
