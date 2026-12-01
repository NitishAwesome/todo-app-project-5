from sqlalchemy import (
    Column, Integer, String, Text, Date, Time, DateTime, Boolean,
    TIMESTAMP, ForeignKey, Enum, UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.base import Base


class TaskRecurrenceRule(Base):
    __tablename__ = "task_recurrence_rules"

    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(
        Integer,
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    frequency = Column(
        Enum(
            "daily",
            "weekdays",
            "weekends",
            "weekly",
            "custom_days",
            "monthly",
            "yearly",
            "custom_interval",
        ),
        nullable=False,
    )
    interval_value = Column(Integer, nullable=False, default=1)
    interval_unit = Column(
        Enum("day", "week", "month", "year"),
        nullable=False,
        default="day",
    )
    weekdays_mask = Column(String(32), nullable=True)
    month_day = Column(Integer, nullable=True)
    start_date = Column(Date, nullable=False)
    scheduled_time = Column(Time, nullable=True)
    timezone = Column(String(50), nullable=False, default="UTC")
    end_type = Column(
        Enum("never", "on_date", "after_count"),
        nullable=False,
        default="never",
    )
    end_date = Column(Date, nullable=True)
    max_occurrences = Column(Integer, nullable=True)
    generated_count = Column(Integer, nullable=False, default=0)
    status = Column(
        Enum("active", "paused", "completed", "archived"),
        nullable=False,
        default="active",
        index=True,
    )
    paused_at = Column(DateTime, nullable=True)
    pause_until = Column(Date, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    task = relationship("Task", back_populates="recurrence_rule")
    occurrences = relationship(
        "TaskOccurrence",
        back_populates="rule",
        cascade="all, delete-orphan",
        order_by="TaskOccurrence.scheduled_date.asc(), TaskOccurrence.occurrence_index.asc()",
    )


class TaskOccurrence(Base):
    __tablename__ = "task_occurrences"

    id = Column(Integer, primary_key=True, index=True)
    recurrence_rule_id = Column(
        Integer,
        ForeignKey("task_recurrence_rules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id = Column(
        Integer,
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    occurrence_index = Column(Integer, nullable=False)
    original_date = Column(Date, nullable=False)
    scheduled_date = Column(Date, nullable=False, index=True)
    scheduled_time = Column(Time, nullable=True)
    scheduled_at_utc = Column(DateTime, nullable=True)
    status = Column(
        Enum("Pending", "InProgress", "Completed", "Skipped", "Missed", "Paused", "Deleted"),
        nullable=False,
        default="Pending",
        index=True,
    )
    completed_at = Column(DateTime, nullable=True)
    skipped_at = Column(DateTime, nullable=True)
    rescheduled_at = Column(DateTime, nullable=True)
    is_exception = Column(Boolean, nullable=False, default=False)
    title_override = Column(String(255), nullable=True)
    description_override = Column(Text, nullable=True)
    priority_override = Column(Enum("Low", "Medium", "High"), nullable=True)
    deleted_at = Column(DateTime, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    rule = relationship("TaskRecurrenceRule", back_populates="occurrences")
    subtask_states = relationship(
        "TaskOccurrenceSubtaskState",
        back_populates="occurrence",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        UniqueConstraint("recurrence_rule_id", "original_date", name="uk_occ_rule_original_date"),
    )


class TaskOccurrenceSubtaskState(Base):
    __tablename__ = "task_occurrence_subtask_states"

    id = Column(Integer, primary_key=True, index=True)
    occurrence_id = Column(
        Integer,
        ForeignKey("task_occurrences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subtask_id = Column(
        Integer,
        ForeignKey("subtasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_completed = Column(Boolean, nullable=False, default=False)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    occurrence = relationship("TaskOccurrence", back_populates="subtask_states")

    __table_args__ = (
        UniqueConstraint("occurrence_id", "subtask_id", name="uk_occ_subtask"),
    )
