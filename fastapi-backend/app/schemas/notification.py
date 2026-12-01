from datetime import datetime
from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    task_id: int | None = None
    habit_id: int | None = None
    reminder_id: int | None = None
    assignment_id: int | None = None
    action_url: str | None = None
    actor_name: str | None = None
    type: str
    title: str
    message: str
    is_read: bool
    created_at: datetime
    read_at: datetime | None = None


class UnreadCountResponse(BaseModel):
    unread_count: int
