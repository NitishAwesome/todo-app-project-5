from sqlalchemy import (
    Column, Integer, Text, DateTime, TIMESTAMP,
    ForeignKey, Enum, UniqueConstraint, CheckConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.base import Base


class TaskReview(Base):
    __tablename__ = "task_reviews"

    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True)
    assignment_id = Column(Integer, ForeignKey("task_assignments.id", ondelete="CASCADE"), nullable=True, index=True)
    submitted_by = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    attempt_number = Column(Integer, nullable=False, default=1)
    review_status = Column(
        Enum("PendingReview", "Approved", "ChangesRequested", "Rejected"),
        nullable=False,
        default="PendingReview",
        index=True,
    )
    submission_notes = Column(Text, nullable=True)
    admin_comment = Column(Text, nullable=True)
    submitted_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    reviewed_at = Column(DateTime, nullable=True)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    task = relationship("Task", back_populates="reviews")
    assignment = relationship("TaskAssignment", back_populates="reviews")
    submitter = relationship("User", foreign_keys=[submitted_by], lazy="selectin")
    reviewer = relationship("User", foreign_keys=[reviewed_by], lazy="selectin")

    __table_args__ = (
        CheckConstraint(
            "(task_id IS NOT NULL AND assignment_id IS NULL) OR (task_id IS NULL AND assignment_id IS NOT NULL)",
            name="chk_tr_single_target",
        ),
        UniqueConstraint("task_id", "attempt_number", name="uq_tr_task_attempt"),
        UniqueConstraint("assignment_id", "attempt_number", name="uq_tr_assignment_attempt"),
    )