from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.activity_log import TaskActivityLog
from app.models.category import Category
from app.models.tag import Tag, task_tags
from app.models.task import Task
from app.schemas.bulk import BulkSkippedItem, BulkTaskActionRequest, BulkTaskActionResponse
from app.services import dependency_service, recurrence_service, trash_service
from app.services.dependency_service import DependencyBlockedError


def execute_bulk_action(
    db: Session,
    payload: BulkTaskActionRequest,
    user_id: int,
) -> BulkTaskActionResponse:
    """
    Execute bulk actions atomically for ownership and parameter checks.
    - Enforces max 50 tasks per request (via schema) & strict ownership across every task.
    - For recurring tasks, status changes affect ONLY the active occurrence, never the entire series.
    - Records TaskActivityLog entries for all updated tasks.
    """
    unique_ids = list(dict.fromkeys(payload.task_ids))
    is_restore = payload.action == "restore"

    query = db.query(Task).filter(Task.id.in_(unique_ids), Task.user_id == user_id)
    if is_restore:
        query = query.filter(Task.deleted_at.isnot(None))
    else:
        query = query.filter(Task.deleted_at.is_(None))

    tasks = query.all()
    if len(tasks) != len(unique_ids):
        found_ids = {t.id for t in tasks}
        missing = [tid for tid in unique_ids if tid not in found_ids]
        raise ValueError(
            f"One or more selected tasks were not found or unauthorized: {missing}"
        )

    task_map = {t.id: t for t in tasks}

    # Pre-validate referenced category or tags upfront before modifying any task
    if payload.action == "set_category" and payload.category_id is not None:
        cat = (
            db.query(Category)
            .filter(Category.id == payload.category_id, Category.user_id == user_id)
            .first()
        )
        if not cat:
            raise ValueError("Target category not found or does not belong to you.")

    if payload.action in ("add_tags", "remove_tags"):
        if not payload.tag_ids:
            raise ValueError("tag_ids cannot be empty for tag bulk actions.")
        valid_tags = (
            db.query(Tag)
            .filter(Tag.id.in_(payload.tag_ids), Tag.user_id == user_id)
            .all()
        )
        if len(valid_tags) != len(set(payload.tag_ids)):
            raise ValueError("One or more specified tags do not belong to you.")

    if payload.action == "set_priority" and payload.priority is None:
        raise ValueError("priority is required for set_priority action.")

    if payload.action == "reschedule" and payload.due_date is None:
        raise ValueError("due_date is required for reschedule action.")

    updated_ids: list[int] = []
    skipped_items: list[BulkSkippedItem] = []

    for tid in unique_ids:
        task = task_map[tid]

        if payload.action == "trash":
            trash_service.soft_delete_task(db, task, user_id, scope="series")
            updated_ids.append(tid)
            continue

        if payload.action == "restore":
            trash_service.restore_task(db, tid, user_id)
            updated_ids.append(tid)
            continue

        if payload.action in ("complete", "pending", "in_progress"):
            target_status = (
                "Completed"
                if payload.action == "complete"
                else "InProgress"
                if payload.action == "in_progress"
                else "Pending"
            )
            if task.is_recurring and task.recurrence_rule:
                resp = recurrence_service.build_task_response(db, task, sync_if_recurring=True)
                if not resp.active_occurrence:
                    skipped_items.append(
                        BulkSkippedItem(task_id=tid, reason="No active occurrence available to update.")
                    )
                    continue
                recurrence_service.update_occurrence_status(
                    db, resp.active_occurrence.id, user_id, target_status
                )
                updated_ids.append(tid)
                continue

            if target_status == "Completed" and task.status != "Completed" and not payload.force_override:
                try:
                    dependency_service.ensure_task_unblocked_for_completion(db, tid, user_id)
                except DependencyBlockedError as dep_err:
                    skipped_items.append(BulkSkippedItem(task_id=tid, reason=dep_err.message))
                    continue

            old_status = task.status
            task.status = target_status
            db.add(
                TaskActivityLog(
                    task_id=tid,
                    actor_user_id=user_id,
                    action="bulk_status_update",
                    changed_fields=json.dumps({"status": {"old": old_status, "new": target_status}}),
                )
            )
            updated_ids.append(tid)

        elif payload.action == "set_priority":
            old_p = task.priority
            task.priority = payload.priority
            db.add(
                TaskActivityLog(
                    task_id=tid,
                    actor_user_id=user_id,
                    action="bulk_priority_update",
                    changed_fields=json.dumps({"priority": {"old": old_p, "new": payload.priority}}),
                )
            )
            updated_ids.append(tid)

        elif payload.action == "set_category":
            old_c = task.category_id
            task.category_id = payload.category_id
            db.add(
                TaskActivityLog(
                    task_id=tid,
                    actor_user_id=user_id,
                    action="bulk_category_update",
                    changed_fields=json.dumps({"category_id": {"old": old_c, "new": payload.category_id}}),
                )
            )
            updated_ids.append(tid)

        elif payload.action == "add_tags":
            existing_tag_ids = {
                row[0]
                for row in db.execute(
                    task_tags.select().with_only_columns(task_tags.c.tag_id).where(task_tags.c.task_id == tid)
                ).fetchall()
            }
            added = []
            for tag_id in set(payload.tag_ids):
                if tag_id not in existing_tag_ids:
                    db.execute(task_tags.insert().values(task_id=tid, tag_id=tag_id))
                    added.append(tag_id)
            if added:
                db.add(
                    TaskActivityLog(
                        task_id=tid,
                        actor_user_id=user_id,
                        action="bulk_tags_added",
                        changed_fields=json.dumps({"added_tag_ids": added}),
                    )
                )
            updated_ids.append(tid)

        elif payload.action == "remove_tags":
            db.execute(
                task_tags.delete().where(
                    task_tags.c.task_id == tid,
                    task_tags.c.tag_id.in_(payload.tag_ids),
                )
            )
            db.add(
                TaskActivityLog(
                    task_id=tid,
                    actor_user_id=user_id,
                    action="bulk_tags_removed",
                    changed_fields=json.dumps({"removed_tag_ids": list(set(payload.tag_ids))}),
                )
            )
            updated_ids.append(tid)

        elif payload.action == "reschedule":
            if task.is_recurring and task.recurrence_rule:
                resp = recurrence_service.build_task_response(db, task, sync_if_recurring=True)
                if not resp.active_occurrence:
                    skipped_items.append(
                        BulkSkippedItem(task_id=tid, reason="No active occurrence to reschedule.")
                    )
                    continue
                from app.schemas.recurrence import OccurrenceRescheduleRequest

                recurrence_service.reschedule_occurrence(
                    db,
                    resp.active_occurrence.id,
                    user_id,
                    OccurrenceRescheduleRequest(
                        scheduled_date=payload.due_date,
                        scheduled_time=payload.due_time,
                    ),
                )
                updated_ids.append(tid)
                continue

            old_due = str(task.due_date) if task.due_date else None
            task.due_date = payload.due_date
            if payload.due_time is not None:
                task.due_time = payload.due_time
            task.due_datetime = (
                datetime.combine(task.due_date, task.due_time)
                if (task.due_date and task.due_time)
                else None
            )
            db.add(
                TaskActivityLog(
                    task_id=tid,
                    actor_user_id=user_id,
                    action="bulk_rescheduled",
                    changed_fields=json.dumps({"due_date": {"old": old_due, "new": str(payload.due_date)}}),
                )
            )
            updated_ids.append(tid)

    db.commit()
    return BulkTaskActionResponse(
        action=payload.action,
        requested_count=len(unique_ids),
        updated_count=len(updated_ids),
        skipped_count=len(skipped_items),
        updated_ids=updated_ids,
        skipped_items=skipped_items,
        message=f"Updated {len(updated_ids)} of {len(unique_ids)} selected task(s).",
    )
