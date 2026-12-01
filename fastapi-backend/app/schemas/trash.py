from datetime import date, datetime
from pydantic import BaseModel, Field


class TrashedTaskItem(BaseModel):
    id: int
    user_id: int
    category_id: int | None = None
    title: str
    description: str | None = None
    status: str
    priority: str
    due_date: date | None = None
    is_recurring: bool = False
    recurrence_label: str | None = None
    subtask_count: int = 0
    tag_count: int = 0
    deleted_at: datetime
    purge_after: datetime | None = None
    days_remaining: int = 30


class TrashedOccurrenceItem(BaseModel):
    id: int
    task_id: int
    task_title: str
    scheduled_date: date
    deleted_at: datetime


class TrashListResponse(BaseModel):
    tasks: list[TrashedTaskItem] = []
    occurrences: list[TrashedOccurrenceItem] = []


class SoftDeleteResponse(BaseModel):
    message: str
    deleted_scope: str
    task_id: int
    occurrence_id: int | None = None
    deleted_at: datetime
    purge_after: datetime | None = None


class TrashBulkRequest(BaseModel):
    task_ids: list[int] = Field(..., min_length=1, max_length=50)


class EmptyTrashRequest(BaseModel):
    confirm: bool = Field(..., description="Explicit confirmation required to empty Trash permanently")
