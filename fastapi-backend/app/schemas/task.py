from datetime import date, time, datetime
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict
from app.schemas.subtask import SubtaskResponse
from app.schemas.tag import TagResponse
from app.schemas.recurrence import (
    RecurrenceRuleConfig,
    RecurrenceRuleResponse,
    RecurrenceEditScope,
    TaskOccurrenceResponse,
)
from app.schemas.dependency import DependencyTaskSummary


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str | None = None
    status: Literal["Pending", "InProgress", "Completed"] = "Pending"
    priority: Literal["Low", "Medium", "High"] = "Medium"
    due_date: date | None = None
    due_time: time | None = None
    due_datetime: datetime | None = None
    timezone: str = "UTC"
    category_id: int | None = None
    recurrence: RecurrenceRuleConfig | None = None


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    status: Literal["Pending", "InProgress", "Completed"] | None = None
    priority: Literal["Low", "Medium", "High"] | None = None
    due_date: date | None = None
    due_time: time | None = None
    due_datetime: datetime | None = None
    timezone: str | None = None
    category_id: int | None = None
    recurrence: RecurrenceRuleConfig | None = None
    edit_scope: RecurrenceEditScope = "entire_series"
    occurrence_id: int | None = None
    force_override: bool = False


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    category_id: int | None
    title: str
    description: str | None
    status: str
    priority: str
    due_date: date | None
    due_time: time | None = None
    due_datetime: datetime | None = None
    timezone: str = "UTC"
    is_recurring: bool = False
    series_root_id: int | None = None
    recurrence_label: str | None = None
    recurrence_rule: RecurrenceRuleResponse | None = None
    active_occurrence: TaskOccurrenceResponse | None = None
    upcoming_occurrences: list[TaskOccurrenceResponse] = []
    is_blocked: bool = False
    blocked_reason: str | None = None
    depends_on: list[DependencyTaskSummary] = []
    blocking: list[DependencyTaskSummary] = []
    created_at: datetime
    updated_at: datetime
    subtasks: list[SubtaskResponse] = []
    tags: list[TagResponse] = []
