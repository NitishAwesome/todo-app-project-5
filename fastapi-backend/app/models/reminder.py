from sqlalchemy import Column, Integer, String, DateTime, Boolean, TIMESTAMP, ForeignKey, Enum
from sqlalchemy.sql import func
from app.database.base import Base


class Reminder(Base):
    __tablename__ = "reminders"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True)
    occurrence_id = Column(Integer, ForeignKey("task_occurrences.id", ondelete="CASCADE"), nullable=True, index=True)
    habit_id = Column(Integer, ForeignKey("habits.id", ondelete="CASCADE"), nullable=True, index=True)
    remind_at = Column(DateTime, nullable=False, index=True)
    preset_type = Column(
        Enum("at_time", "10_min_before", "30_min_before", "1_hour_before", "1_day_before", "custom"),
        nullable=False,
        default="custom",
    )
    offset_minutes = Column(Integer, nullable=True)
    recurrence_enabled = Column(Boolean, nullable=False, default=False)
    snoozed_until = Column(DateTime, nullable=True)
    snooze_count = Column(Integer, nullable=False, default=0)
    timezone = Column(String(50), nullable=False, default="UTC")
    processing_key = Column(String(120), nullable=True, unique=True)
    status = Column(Enum("Pending", "Triggered", "Cancelled"), default="Pending", nullable=False, index=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    triggered_at = Column(DateTime, nullable=True)
