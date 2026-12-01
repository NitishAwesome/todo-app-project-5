from sqlalchemy import (
    Column, Integer, String, Text, Date, Time, DateTime, Boolean,
    TIMESTAMP, ForeignKey, Enum, UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.base import Base


class Habit(Base):
    __tablename__ = "habits"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    icon = Column(String(32), nullable=False, default="✨")
    color = Column(String(20), nullable=False, default="#6366f1")
    habit_type = Column(Enum("boolean", "quantitative"), nullable=False, default="boolean")
    target_value = Column(Integer, nullable=False, default=1)
    target_unit = Column(String(30), nullable=True)
    frequency_type = Column(
        Enum("daily", "weekdays", "weekends", "weekly", "custom_days", "interval"),
        nullable=False,
        default="daily",
    )
    interval_days = Column(Integer, nullable=False, default=1)
    weekdays_mask = Column(String(32), nullable=True)
    target_days_per_week = Column(Integer, nullable=True)
    start_date = Column(Date, nullable=False)
    reminder_time = Column(Time, nullable=True)
    timezone = Column(String(50), nullable=False, default="UTC")
    is_paused = Column(Boolean, nullable=False, default=False)
    paused_until = Column(Date, nullable=True)
    deleted_at = Column(DateTime, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    logs = relationship(
        "HabitLog",
        back_populates="habit",
        cascade="all, delete-orphan",
        order_by="HabitLog.log_date.desc()",
    )


class HabitLog(Base):
    __tablename__ = "habit_logs"

    id = Column(Integer, primary_key=True, index=True)
    habit_id = Column(Integer, ForeignKey("habits.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    log_date = Column(Date, nullable=False, index=True)
    status = Column(
        Enum("Completed", "Partial", "Skipped", "Missed"),
        nullable=False,
        default="Completed",
    )
    logged_value = Column(Integer, nullable=False, default=0)
    target_value_snapshot = Column(Integer, nullable=False, default=1)
    notes = Column(String(255), nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.current_timestamp(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        nullable=False,
    )

    habit = relationship("Habit", back_populates="logs")

    __table_args__ = (
        UniqueConstraint("habit_id", "log_date", name="uk_habit_log_date"),
    )
