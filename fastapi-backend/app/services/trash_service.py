from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.models.activity_log import TaskActivityLog
from app.models.recurrence import TaskOccurrence, TaskRecurrenceRule
from app.models.reminder import Reminder
from app.models.task import Task
from app.schemas.trash import (
    SoftDeleteResponse,
    TrashListResponse,
    TrashedOccurrenceItem,
    TrashedTaskItem,
)
from app.services import recurrence_service
from app.utils.recurrence import format_human_readable_rule, get_user_today, utc_now_naive

RETENTION_DAYS = 30


def soft_delete_task(
    db: Session,
    task: Task,
    user_id: int,
    scope: str = "series",
    occurrence_id: Optional[int] = None,
    now_utc: Optional[datetime] = None,
) -> SoftDeleteResponse:
    """
    Move either a single recurring occurrence OR an entire task series to Trash.
    Preserves subtasks, tags, recurrence rules, and completion history until permanent purge.
    """
    ref = now_utc or utc_now_naive()

    if scope == "occurrence" and task.is_recurring:
        if not occurrence_id:
            raise ValueError("occurrence_id is required when deleting a single occurrence.")
        occ = (
            db.query(TaskOccurrence)
            .filter(
                TaskOccurrence.id == occurrence_id,
                TaskOccurrence.task_id == task.id,
                TaskOccurrence.user_id == user_id,
                TaskOccurrence.deleted_at.is_(None),
            )
            .first()
        )
        if not occ:
            raise ValueError("Occurrence not found or already deleted.")

        occ.status = "Deleted"
        occ.deleted_at = ref

        db.add(
            TaskActivityLog(
                task_id=task.id,
                actor_user_id=user_id,
                action="occurrence_trashed",
                changed_fields=json.dumps({
                    "occurrence_id": occ.id,
                    "scheduled_date": str(occ.scheduled_date),
                }),
            )
        )
        db.commit()
        return SoftDeleteResponse(
            message=f"Moved occurrence ({occ.scheduled_date}) to Trash.",
            deleted_scope="occurrence",
            task_id=task.id,
            occurrence_id=occ.id,
            deleted_at=ref,
            purge_after=None,
        )

    purge_dt = ref + timedelta(days=RETENTION_DAYS)
    task.deleted_at = ref
    task.deleted_by = user_id
    task.purge_after = purge_dt

    # Suspend active recurrence rule while in Trash using exact timestamp marker
    if task.is_recurring and task.recurrence_rule and task.recurrence_rule.status == "active":
        task.recurrence_rule.status = "paused"
        task.recurrence_rule.paused_at = ref

    # Cancel active pending reminders so trashed tasks never trigger alerts
    pending_reminders = (
        db.query(Reminder)
        .filter(Reminder.task_id == task.id, Reminder.status == "Pending")
        .all()
    )
    for rem in pending_reminders:
        rem.status = "Cancelled"

    db.add(
        TaskActivityLog(
            task_id=task.id,
            actor_user_id=user_id,
            action="trashed",
            changed_fields=json.dumps({
                "deleted_at": ref.isoformat(),
                "purge_after": purge_dt.isoformat(),
            }),
        )
    )
    db.commit()

    return SoftDeleteResponse(
        message=f"Moved '{task.title}' to Trash.",
        deleted_scope="series",
        task_id=task.id,
        occurrence_id=None,
        deleted_at=ref,
        purge_after=purge_dt,
    )


def list_trash(
    db: Session,
    user_id: int,
    q: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> TrashListResponse:
    ref = now_utc or utc_now_naive()
    query = db.query(Task).filter(Task.user_id == user_id, Task.deleted_at.isnot(None))
    if q and q.strip():
        search = f"%{q.strip()}%"
        query = query.filter(Task.title.ilike(search))

    trashed_tasks = query.order_by(Task.deleted_at.desc()).all()
    task_items: list[TrashedTaskItem] = []

    for t in trashed_tasks:
        purge_dt = t.purge_after or (t.deleted_at + timedelta(days=RETENTION_DAYS))
        remaining = max(0, (purge_dt - ref).days + (1 if (purge_dt - ref).seconds > 0 and purge_dt > ref else 0))
        rec_label = None
        if t.is_recurring and t.recurrence_rule:
            r = t.recurrence_rule
            rec_label = format_human_readable_rule(
                r.frequency, r.interval_value, r.interval_unit, r.weekdays_mask, r.month_day, r.start_date, r.scheduled_time
            )
        task_items.append(
            TrashedTaskItem(
                id=t.id,
                user_id=t.user_id,
                category_id=t.category_id,
                title=t.title,
                description=t.description,
                status=t.status,
                priority=t.priority,
                due_date=t.due_date,
                is_recurring=bool(t.is_recurring),
                recurrence_label=rec_label,
                subtask_count=len(t.subtasks or []),
                tag_count=len(t.tags or []),
                deleted_at=t.deleted_at,
                purge_after=purge_dt,
                days_remaining=min(RETENTION_DAYS, remaining),
            )
        )

    # Also surface individually trashed occurrences of active recurring tasks
    occ_query = (
        db.query(TaskOccurrence, Task)
        .join(Task, TaskOccurrence.task_id == Task.id)
        .filter(
            TaskOccurrence.user_id == user_id,
            TaskOccurrence.deleted_at.isnot(None),
            Task.deleted_at.is_(None),
        )
    )
    if q and q.strip():
        occ_query = occ_query.filter(Task.title.ilike(f"%{q.strip()}%"))

    occ_items = [
        TrashedOccurrenceItem(
            id=occ.id,
            task_id=task.id,
            task_title=occ.title_override or task.title,
            scheduled_date=occ.scheduled_date,
            deleted_at=occ.deleted_at,
        )
        for occ, task in occ_query.order_by(TaskOccurrence.deleted_at.desc()).all()
    ]

    return TrashListResponse(tasks=task_items, occurrences=occ_items)


def restore_task(db: Session, task_id: int, user_id: int) -> Task:
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == user_id, Task.deleted_at.isnot(None))
        .first()
    )
    if not task:
        raise ValueError("Trashed task not found.")

    old_deleted_at = task.deleted_at
    task.deleted_at = None
    task.deleted_by = None
    task.purge_after = None

    # Resume recurrence only if it was auto-paused by this soft delete
    if task.is_recurring and task.recurrence_rule:
        rule = task.recurrence_rule
        if rule.status == "paused" and rule.paused_at == old_deleted_at:
            rule.status = "active"
            rule.paused_at = None
            rule.pause_until = None
            db.flush()
            recurrence_service.sync_rule_occurrences(db, rule)

    db.add(
        TaskActivityLog(
            task_id=task.id,
            actor_user_id=user_id,
            action="restored",
            changed_fields=json.dumps({"restored_from": old_deleted_at.isoformat() if old_deleted_at else None}),
        )
    )
    db.commit()
    db.refresh(task)
    return task


def restore_occurrence(db: Session, occ_id: int, user_id: int) -> TaskOccurrence:
    occ = (
        db.query(TaskOccurrence)
        .join(Task, TaskOccurrence.task_id == Task.id)
        .filter(
            TaskOccurrence.id == occ_id,
            TaskOccurrence.user_id == user_id,
            TaskOccurrence.deleted_at.isnot(None),
            Task.deleted_at.is_(None),
        )
        .first()
    )
    if not occ:
        raise ValueError("Trashed occurrence not found or parent task is in Trash.")

    rule = occ.rule
    tz_name = rule.timezone if rule else "UTC"
    user_today = get_user_today(tz_name)
    occ.deleted_at = None
    occ.status = "Pending" if occ.scheduled_date >= user_today else "Missed"

    db.add(
        TaskActivityLog(
            task_id=occ.task_id,
            actor_user_id=user_id,
            action="occurrence_restored",
            changed_fields=json.dumps({"occurrence_id": occ.id, "scheduled_date": str(occ.scheduled_date)}),
        )
    )
    db.commit()
    db.refresh(occ)
    return occ


def permanent_delete_task(db: Session, task_id: int, user_id: int) -> dict:
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == user_id, Task.deleted_at.isnot(None))
        .first()
    )
    if not task:
        raise ValueError("Task not found in Trash. Tasks must be moved to Trash before permanent deletion.")

    title = task.title
    db.delete(task)
    db.commit()
    return {"message": f"Permanently deleted '{title}'.", "task_id": task_id}


def bulk_restore_tasks(db: Session, task_ids: list[int], user_id: int) -> dict:
    unique_ids = list(dict.fromkeys(task_ids))
    tasks = (
        db.query(Task)
        .filter(Task.id.in_(unique_ids), Task.user_id == user_id, Task.deleted_at.isnot(None))
        .all()
    )
    if len(tasks) != len(unique_ids):
        raise ValueError("One or more selected tasks were not found in your Trash.")

    restored_ids = []
    for t in tasks:
        restore_task(db, t.id, user_id)
        restored_ids.append(t.id)
    return {"restored_count": len(restored_ids), "task_ids": restored_ids}


def bulk_permanent_delete(db: Session, task_ids: list[int], user_id: int) -> dict:
    unique_ids = list(dict.fromkeys(task_ids))
    tasks = (
        db.query(Task)
        .filter(Task.id.in_(unique_ids), Task.user_id == user_id, Task.deleted_at.isnot(None))
        .all()
    )
    if len(tasks) != len(unique_ids):
        raise ValueError("One or more selected tasks were not found in your Trash.")

    for t in tasks:
        db.delete(t)
    db.commit()
    return {"deleted_count": len(unique_ids), "task_ids": unique_ids}


def empty_trash(db: Session, user_id: int) -> dict:
    trashed_tasks = (
        db.query(Task)
        .filter(Task.user_id == user_id, Task.deleted_at.isnot(None))
        .all()
    )
    trashed_occs = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.user_id == user_id, TaskOccurrence.deleted_at.isnot(None))
        .all()
    )
    t_count = len(trashed_tasks)
    o_count = len(trashed_occs)
    for t in trashed_tasks:
        db.delete(t)
    for o in trashed_occs:
        db.delete(o)
    db.commit()
    return {"deleted_tasks": t_count, "deleted_occurrences": o_count}


def cleanup_expired_trash(db: Session, user_id: Optional[int] = None, now_utc: Optional[datetime] = None) -> dict:
    ref = now_utc or utc_now_naive()
    query = db.query(Task).filter(
        Task.deleted_at.isnot(None),
        Task.purge_after.isnot(None),
        Task.purge_after <= ref,
    )
    if user_id is not None:
        query = query.filter(Task.user_id == user_id)
    expired = query.all()
    count = len(expired)
    for t in expired:
        db.delete(t)
    db.commit()
    return {"purged_count": count}
