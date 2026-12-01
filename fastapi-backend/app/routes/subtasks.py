from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
import json

from app.dependencies.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.models.task import Task
from app.models.subtask import Subtask
from app.models.recurrence import TaskOccurrence, TaskOccurrenceSubtaskState
from app.models.activity_log import TaskActivityLog
from app.schemas.subtask import SubtaskCreate, SubtaskUpdate, SubtaskResponse
from app.utils.recurrence import utc_now_naive

router = APIRouter(
    tags=["Subtasks"]
)


def _get_or_upsert_occurrence_subtask_state(
    db: Session,
    subtask: Subtask,
    occ_id: int,
    new_completed: bool,
) -> SubtaskResponse:
    occ = (
        db.query(TaskOccurrence)
        .filter(
            TaskOccurrence.id == occ_id,
            TaskOccurrence.task_id == subtask.task_id,
            TaskOccurrence.user_id == subtask.user_id,
        )
        .first()
    )
    if not occ:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Occurrence not found for this task")

    state = (
        db.query(TaskOccurrenceSubtaskState)
        .filter(
            TaskOccurrenceSubtaskState.occurrence_id == occ_id,
            TaskOccurrenceSubtaskState.subtask_id == subtask.id,
        )
        .first()
    )
    now_utc = utc_now_naive()
    if state:
        state.is_completed = new_completed
        state.completed_at = now_utc if new_completed else None
    else:
        state = TaskOccurrenceSubtaskState(
            occurrence_id=occ_id,
            subtask_id=subtask.id,
            is_completed=new_completed,
            completed_at=now_utc if new_completed else None,
        )
        db.add(state)

    log = TaskActivityLog(
        task_id=subtask.task_id,
        actor_user_id=subtask.user_id,
        action="subtask_completed" if new_completed else "subtask_reopened",
        changed_fields=json.dumps({
            "subtask_id": subtask.id,
            "occurrence_id": occ_id,
            "is_completed": new_completed,
        }),
    )
    db.add(log)
    db.commit()

    return SubtaskResponse(
        id=subtask.id,
        task_id=subtask.task_id,
        user_id=subtask.user_id,
        title=subtask.title,
        is_completed=new_completed,
        sort_order=subtask.sort_order,
        created_at=subtask.created_at,
        updated_at=subtask.updated_at,
    )


@router.get("/api/tasks/{task_id}/subtasks", response_model=list[SubtaskResponse])
def get_task_subtasks(
    task_id: int,
    occurrence_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve all subtasks for a task; for recurring tasks with occurrence_id, returns per-occurrence completion state."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == current_user.id, Task.deleted_at.is_(None)).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    subtasks = (
        db.query(Subtask)
        .filter(Subtask.task_id == task_id)
        .order_by(Subtask.sort_order.asc(), Subtask.id.asc())
        .all()
    )

    if occurrence_id is not None:
        states = (
            db.query(TaskOccurrenceSubtaskState)
            .filter(TaskOccurrenceSubtaskState.occurrence_id == occurrence_id)
            .all()
        )
        state_map = {s.subtask_id: s.is_completed for s in states}
        return [
            SubtaskResponse(
                id=s.id,
                task_id=s.task_id,
                user_id=s.user_id,
                title=s.title,
                is_completed=state_map.get(s.id, False),
                sort_order=s.sort_order,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
            for s in subtasks
        ]

    return subtasks


@router.post("/api/tasks/{task_id}/subtasks", response_model=SubtaskResponse, status_code=status.HTTP_201_CREATED)
def create_subtask(
    task_id: int,
    payload: SubtaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a subtask checklist item under a task."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == current_user.id, Task.deleted_at.is_(None)).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    subtask = Subtask(
        task_id=task_id,
        user_id=current_user.id,
        title=payload.title.strip(),
        is_completed=False,
        sort_order=payload.sort_order,
    )
    db.add(subtask)

    log = TaskActivityLog(
        task_id=task_id,
        actor_user_id=current_user.id,
        action="subtask_created",
        changed_fields=json.dumps({"subtask_title": subtask.title}),
    )
    db.add(log)

    db.commit()
    db.refresh(subtask)
    return subtask


@router.patch("/api/subtasks/{subtask_id}", response_model=SubtaskResponse)
def update_subtask(
    subtask_id: int,
    payload: SubtaskUpdate,
    occurrence_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update subtask properties (or occurrence-specific completion if occurrence_id is provided)."""
    subtask = (
        db.query(Subtask)
        .join(Task, Subtask.task_id == Task.id)
        .filter(Subtask.id == subtask_id, Subtask.user_id == current_user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not subtask:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subtask not found")

    if occurrence_id is not None and payload.is_completed is not None and payload.title is None and payload.sort_order is None:
        return _get_or_upsert_occurrence_subtask_state(db, subtask, occurrence_id, payload.is_completed)

    changes = {}
    if payload.title is not None and payload.title.strip():
        changes["title"] = {"old": subtask.title, "new": payload.title.strip()}
        subtask.title = payload.title.strip()
    if payload.sort_order is not None:
        subtask.sort_order = payload.sort_order

    if occurrence_id is not None and payload.is_completed is not None:
        db.commit()
        db.refresh(subtask)
        return _get_or_upsert_occurrence_subtask_state(db, subtask, occurrence_id, payload.is_completed)

    if payload.is_completed is not None:
        changes["is_completed"] = {"old": subtask.is_completed, "new": payload.is_completed}
        subtask.is_completed = payload.is_completed

    if changes:
        log = TaskActivityLog(
            task_id=subtask.task_id,
            actor_user_id=current_user.id,
            action="subtask_updated",
            changed_fields=json.dumps(changes),
        )
        db.add(log)

    db.commit()
    db.refresh(subtask)
    return subtask


@router.patch("/api/subtasks/{subtask_id}/toggle", response_model=SubtaskResponse)
def toggle_subtask(
    subtask_id: int,
    occurrence_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Toggle subtask completion state (independently per occurrence for recurring tasks)."""
    subtask = (
        db.query(Subtask)
        .join(Task, Subtask.task_id == Task.id)
        .filter(Subtask.id == subtask_id, Subtask.user_id == current_user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not subtask:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subtask not found")

    if occurrence_id is not None:
        existing_state = (
            db.query(TaskOccurrenceSubtaskState)
            .filter(
                TaskOccurrenceSubtaskState.occurrence_id == occurrence_id,
                TaskOccurrenceSubtaskState.subtask_id == subtask.id,
            )
            .first()
        )
        current_done = existing_state.is_completed if existing_state else False
        return _get_or_upsert_occurrence_subtask_state(db, subtask, occurrence_id, not current_done)

    subtask.is_completed = not subtask.is_completed
    log = TaskActivityLog(
        task_id=subtask.task_id,
        actor_user_id=current_user.id,
        action="subtask_completed" if subtask.is_completed else "subtask_reopened",
        changed_fields=json.dumps({"subtask_id": subtask.id, "is_completed": subtask.is_completed}),
    )
    db.add(log)

    db.commit()
    db.refresh(subtask)
    return subtask


@router.delete("/api/subtasks/{subtask_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subtask(
    subtask_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a subtask."""
    subtask = (
        db.query(Subtask)
        .join(Task, Subtask.task_id == Task.id)
        .filter(Subtask.id == subtask_id, Subtask.user_id == current_user.id, Task.deleted_at.is_(None))
        .first()
    )
    if not subtask:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subtask not found")

    db.delete(subtask)
    db.commit()
    return None
