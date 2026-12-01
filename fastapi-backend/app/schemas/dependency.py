from datetime import datetime
from pydantic import BaseModel


class DependencyAddRequest(BaseModel):
    depends_on_task_id: int


class DependencyTaskSummary(BaseModel):
    id: int
    title: str
    status: str
    priority: str
    in_trash: bool = False
    is_satisfied: bool = False


class TaskDependencyInfoResponse(BaseModel):
    task_id: int
    is_blocked: bool = False
    blocked_reason: str | None = None
    depends_on: list[DependencyTaskSummary] = []
    blocking: list[DependencyTaskSummary] = []


class DependencyLinkResponse(BaseModel):
    id: int
    task_id: int
    depends_on_task_id: int
    created_at: datetime
