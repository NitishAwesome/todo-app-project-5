from datetime import date, time, datetime
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, model_validator

from app.schemas.subtask import SubtaskResponse
from app.utils.recurrence import validate_timezone

RecurrenceFrequency = Literal[
    "daily",
    "weekdays",
    "weekends",
    "weekly",
    "custom_days",
    "monthly",
    "yearly",
    "custom_interval",
]
RecurrenceIntervalUnit = Literal["day", "week", "month", "year"]
RecurrenceEndType = Literal["never", "on_date", "after_count"]
RecurrenceEditScope = Literal["this_occurrence", "this_and_future", "entire_series"]
OccurrenceStatus = Literal[
    "Pending",
    "InProgress",
    "Completed",
    "Skipped",
    "Missed",
    "Paused",
    "Deleted",
]


class RecurrenceRuleConfig(BaseModel):
    frequency: RecurrenceFrequency = "daily"
    interval_value: int = Field(default=1, ge=1, le=365)
    interval_unit: RecurrenceIntervalUnit = "day"
    weekdays: list[int] = Field(default_factory=list, description="ISO weekdays 1=Mon .. 7=Sun")
    month_day: int | None = Field(default=None, ge=1, le=31)
    start_date: date | None = None
    scheduled_time: time | None = None
    timezone: str = "UTC"
    end_type: RecurrenceEndType = "never"
    end_date: date | None = None
    max_occurrences: int | None = Field(default=None, ge=1, le=1000)

    @model_validator(mode="after")
    def validate_rule_consistency(self):
        validate_timezone(self.timezone)
        for d in self.weekdays:
            if d < 1 or d > 7:
                raise ValueError("Weekdays must be ISO integers between 1 (Mon) and 7 (Sun).")
        if self.end_type == "on_date":
            if self.end_date is None:
                raise ValueError("end_date is required when end_type is 'on_date'.")
            if self.start_date and self.end_date < self.start_date:
                raise ValueError("end_date cannot be earlier than start_date.")
        if self.end_type == "after_count" and self.max_occurrences is None:
            raise ValueError("max_occurrences is required when end_type is 'after_count'.")
        return self


class RecurrenceRuleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int
    user_id: int
    frequency: str
    interval_value: int
    interval_unit: str
    weekdays_mask: str | None = None
    weekdays: list[int] = []
    month_day: int | None = None
    start_date: date
    scheduled_time: time | None = None
    timezone: str
    end_type: str
    end_date: date | None = None
    max_occurrences: int | None = None
    generated_count: int
    status: str
    paused_at: datetime | None = None
    pause_until: date | None = None
    human_label: str = ""
    created_at: datetime
    updated_at: datetime


class TaskOccurrenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    recurrence_rule_id: int
    task_id: int
    user_id: int
    occurrence_index: int
    original_date: date
    scheduled_date: date
    scheduled_time: time | None = None
    scheduled_at_utc: datetime | None = None
    status: str
    completed_at: datetime | None = None
    skipped_at: datetime | None = None
    rescheduled_at: datetime | None = None
    is_exception: bool = False
    is_overdue: bool = False
    title_override: str | None = None
    description_override: str | None = None
    priority_override: str | None = None
    subtasks: list[SubtaskResponse] = []
    created_at: datetime
    updated_at: datetime


class OccurrenceStatusUpdate(BaseModel):
    status: Literal["Pending", "InProgress", "Completed"]


class OccurrenceRescheduleRequest(BaseModel):
    scheduled_date: date
    scheduled_time: time | None = None
    title_override: str | None = Field(default=None, min_length=1, max_length=255)
    description_override: str | None = None
    priority_override: Literal["Low", "Medium", "High"] | None = None


class RecurrencePauseRequest(BaseModel):
    pause_until: date | None = None


class RecurrencePreviewRequest(BaseModel):
    rule: RecurrenceRuleConfig
    limit: int = Field(default=6, ge=1, le=20)


class RecurrencePreviewResponse(BaseModel):
    human_label: str
    upcoming_dates: list[date]


class TaskHistoryStats(BaseModel):
    total_scheduled: int
    completed_count: int
    missed_count: int
    skipped_count: int
    paused_count: int
    pending_count: int
    completion_rate: float
    current_streak: int
    longest_streak: int
    skipped_policy_note: str


class TaskHistoryResponse(BaseModel):
    task_id: int
    task_title: str
    recurrence_label: str
    rule_status: str
    paused_until: date | None = None
    period: str
    stats: TaskHistoryStats
    occurrences: list[TaskOccurrenceResponse]
