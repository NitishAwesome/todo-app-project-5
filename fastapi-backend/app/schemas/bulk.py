from datetime import date, time
from typing import Literal
from pydantic import BaseModel, Field

BulkActionType = Literal[
    "complete",
    "pending",
    "in_progress",
    "set_priority",
    "set_category",
    "add_tags",
    "remove_tags",
    "reschedule",
    "trash",
    "restore",
]


class BulkTaskActionRequest(BaseModel):
    task_ids: list[int] = Field(..., min_length=1, max_length=50)
    action: BulkActionType
    priority: Literal["Low", "Medium", "High"] | None = None
    category_id: int | None = None
    tag_ids: list[int] = Field(default_factory=list, max_length=25)
    due_date: date | None = None
    due_time: time | None = None
    force_override: bool = False


class BulkSkippedItem(BaseModel):
    task_id: int
    reason: str


class BulkTaskActionResponse(BaseModel):
    action: str
    requested_count: int
    updated_count: int
    skipped_count: int
    updated_ids: list[int]
    skipped_items: list[BulkSkippedItem] = []
    message: str
