from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

ReminderPreset = Literal[
    "at_time",
    "10_min_before",
    "30_min_before",
    "1_hour_before",
    "1_day_before",
    "custom",
]


class ReminderCreate(BaseModel):
    task_id: int | None = None
    occurrence_id: int | None = None
    habit_id: int | None = None
    preset_type: ReminderPreset = "custom"
    remind_at: datetime | None = None
    recurrence_enabled: bool = False
    timezone: str = "UTC"


class ReminderUpdate(BaseModel):
    remind_at: datetime | None = None
    preset_type: ReminderPreset | None = None
    recurrence_enabled: bool | None = None
    timezone: str | None = None
    status: Literal["Pending", "Triggered", "Cancelled"] | None = None


class ReminderSnoozeRequest(BaseModel):
    minutes: int = Field(default=15, ge=1, le=1440)


class ReminderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    task_id: int | None = None
    occurrence_id: int | None = None
    habit_id: int | None = None
    remind_at: datetime
    preset_type: str = "custom"
    offset_minutes: int | None = None
    recurrence_enabled: bool = False
    snoozed_until: datetime | None = None
    snooze_count: int = 0
    timezone: str = "UTC"
    status: str
    created_at: datetime
    triggered_at: datetime | None = None
