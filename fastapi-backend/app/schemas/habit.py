from datetime import date, time, datetime
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

from app.utils.recurrence import validate_timezone

HabitType = Literal["boolean", "quantitative"]
HabitFrequencyType = Literal["daily", "weekdays", "weekends", "weekly", "custom_days", "interval"]
HabitLogStatus = Literal["Completed", "Partial", "Skipped", "Missed", "Pending"]


class HabitCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = None
    icon: str = Field(default="✨", max_length=32)
    color: str = Field(default="#6366f1", max_length=20)
    habit_type: HabitType = "boolean"
    target_value: int = Field(default=1, ge=1, le=10000)
    target_unit: str | None = Field(default=None, max_length=30)
    frequency_type: HabitFrequencyType = "daily"
    interval_days: int = Field(default=1, ge=1, le=365)
    weekdays: list[int] = Field(default_factory=list)
    target_days_per_week: int | None = Field(default=None, ge=1, le=7)
    start_date: date | None = None
    reminder_time: time | None = None
    timezone: str = "UTC"

    @model_validator(mode="after")
    def validate_habit(self):
        validate_timezone(self.timezone)
        for d in self.weekdays:
            if d < 1 or d > 7:
                raise ValueError("Weekdays must be ISO integers between 1 (Mon) and 7 (Sun).")
        if self.habit_type == "boolean":
            self.target_value = 1
        return self


class HabitUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    icon: str | None = Field(default=None, max_length=32)
    color: str | None = Field(default=None, max_length=20)
    habit_type: HabitType | None = None
    target_value: int | None = Field(default=None, ge=1, le=10000)
    target_unit: str | None = Field(default=None, max_length=30)
    frequency_type: HabitFrequencyType | None = None
    interval_days: int | None = Field(default=None, ge=1, le=365)
    weekdays: list[int] | None = None
    target_days_per_week: int | None = Field(default=None, ge=1, le=7)
    reminder_time: time | None = None
    timezone: str | None = None
    is_paused: bool | None = None
    paused_until: date | None = None


class HabitLogRequest(BaseModel):
    log_date: date | None = None
    logged_value: int | None = Field(default=None, ge=0, le=100000)
    status: Literal["Completed", "Partial", "Skipped", "Pending"] | None = None
    notes: str | None = Field(default=None, max_length=255)


class HabitLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    habit_id: int
    user_id: int
    log_date: date
    status: str
    logged_value: int
    target_value_snapshot: int
    notes: str | None = None
    completed_at: datetime | None = None


class HabitStats(BaseModel):
    completed_count: int
    missed_count: int
    skipped_count: int
    completion_rate: float
    current_streak: int
    longest_streak: int
    weekly_completed: int
    weekly_target: int


class HabitItemResponse(BaseModel):
    id: int
    user_id: int
    name: str
    description: str | None = None
    icon: str
    color: str
    habit_type: str
    target_value: int
    target_unit: str | None = None
    frequency_type: str
    interval_days: int
    weekdays: list[int] = []
    target_days_per_week: int | None = None
    schedule_label: str
    start_date: date
    reminder_time: time | None = None
    timezone: str
    is_paused: bool
    paused_until: date | None = None
    is_scheduled_today: bool
    today_date: date
    today_log: HabitLogResponse | None = None
    stats: HabitStats
    created_at: datetime
    updated_at: datetime


class HabitDashboardResponse(BaseModel):
    today_date: date
    total_active_habits: int
    scheduled_today_count: int
    completed_today_count: int
    overall_completion_rate: float
    best_current_streak: int
    habits: list[HabitItemResponse]


class HabitCalendarDay(BaseModel):
    date: date
    scheduled: bool
    status: str
    logged_value: int = 0
    target_value_snapshot: int = 1
    notes: str | None = None


class HabitCalendarResponse(BaseModel):
    habit_id: int
    habit_name: str
    year: int
    month: int
    stats: HabitStats
    days: list[HabitCalendarDay]
    recent_logs: list[HabitLogResponse]
