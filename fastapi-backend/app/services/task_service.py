import json
from datetime import date, datetime
from sqlalchemy.orm import Session

from app.models.task import Task
from app.models.category import Category
from app.models.activity_log import TaskActivityLog
from app.schemas.task import TaskCreate, TaskUpdate
from app.services import dependency_service, recurrence_service, trash_service
from app.services.dependency_service import DependencyBlockedError
from app.utils.recurrence import utc_now_naive, validate_timezone


def _attach_dependencies_to_responses(db: Session, user_id: int, responses: list):
    if not responses:
        return responses
    dep_map = dependency_service.compute_dependency_map(
        db, [r.id for r in responses], user_id
    )
    for r in responses:
        info = dep_map.get(r.id)
        if info:
            r.is_blocked = info.is_blocked
            r.blocked_reason = info.blocked_reason
            r.depends_on = info.depends_on
            r.blocking = info.blocking
    return responses


def create_task(db: Session, task_data: TaskCreate, user_id: int):
    if task_data.category_id is not None:
        category = db.query(Category).filter(
            Category.id == task_data.category_id,
            Category.user_id == user_id
        ).first()

        if not category:
            raise ValueError("Invalid category or category does not belong to you.")

    tz_name = validate_timezone(task_data.timezone or "UTC")

    due_dt = None
    if task_data.due_date and task_data.due_time:
        due_dt = datetime.combine(task_data.due_date, task_data.due_time)

    task = Task(
        user_id=user_id,
        category_id=task_data.category_id,
        title=task_data.title.strip(),
        description=task_data.description,
        status=task_data.status,
        priority=task_data.priority,
        due_date=task_data.due_date,
        due_time=task_data.due_time,
        due_datetime=due_dt,
        timezone=tz_name,
        is_recurring=bool(task_data.recurrence),
    )

    db.add(task)
    db.flush()

    if task_data.recurrence is not None:
        rule = recurrence_service.create_recurrence_rule_for_task(
            db, task, task_data.recurrence, user_id
        )
        recurrence_service.sync_rule_occurrences(db, rule)

    # Record activity log
    log = TaskActivityLog(
        task_id=task.id,
        actor_user_id=user_id,
        action="created",
        changed_fields=json.dumps({
            "title": task.title,
            "priority": task.priority,
            "status": task.status,
            "due_date": str(task.due_date) if task.due_date else None,
            "is_recurring": task.is_recurring,
        })
    )
    db.add(log)

    db.commit()
    db.refresh(task)

    resp = recurrence_service.build_task_response(db, task, sync_if_recurring=False)
    _attach_dependencies_to_responses(db, user_id, [resp])
    return resp


def get_user_tasks(
    db: Session,
    user_id: int,
    q: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    sort: str = "newest"
):
    # Sync recurring occurrences first so catch-up/missed/paused states are up-to-date
    recurrence_service.sync_user_recurring_tasks(db, user_id)

    query = db.query(Task).filter(Task.user_id == user_id, Task.deleted_at.is_(None))

    if q:
        query = query.filter(Task.title.ilike(f"%{q}%"))

    if priority:
        query = query.filter(Task.priority == priority)

    if sort == "due_soon":
        query = query.order_by(Task.due_date.asc())
    elif sort == "priority_high":
        query = query.order_by(Task.priority.desc())
    else:
        query = query.order_by(Task.created_at.desc())

    raw_tasks = query.all()
    responses = [
        recurrence_service.build_task_response(db, t, sync_if_recurring=False)
        for t in raw_tasks
    ]

    if status:
        responses = [r for r in responses if r.status == status]

    return _attach_dependencies_to_responses(db, user_id, responses)


def get_task_by_id(db: Session, task_id: int, user_id: int):
    return db.query(Task).filter(
        Task.id == task_id,
        Task.user_id == user_id,
        Task.deleted_at.is_(None),
    ).first()


def get_task_response_by_id(db: Session, task_id: int, user_id: int):
    task = get_task_by_id(db, task_id, user_id)
    if not task:
        return None
    resp = recurrence_service.build_task_response(db, task, sync_if_recurring=True)
    _attach_dependencies_to_responses(db, user_id, [resp])
    return resp


def update_task(
    db: Session,
    task: Task,
    task_data: TaskUpdate,
    user_id: int
):
    updates = task_data.model_dump(exclude_unset=True)

    # If editing a recurring task via scoped edit, recurrence update, or status toggle on active occurrence
    if task.is_recurring and task.recurrence_rule:
        # Plain status toggle from TaskCard/Kanban without explicit series fields -> toggle active occurrence only!
        non_meta_keys = {k for k in updates.keys() if k not in ("edit_scope", "occurrence_id")}
        if non_meta_keys == {"status"} and task_data.status:
            occ_id = task_data.occurrence_id
            if occ_id is None:
                resp = recurrence_service.build_task_response(db, task, sync_if_recurring=True)
                if resp.active_occurrence:
                    occ_id = resp.active_occurrence.id
            if occ_id:
                recurrence_service.update_occurrence_status(db, occ_id, user_id, task_data.status)
                db.refresh(task)
                return recurrence_service.build_task_response(db, task, sync_if_recurring=False)

        return recurrence_service.edit_recurring_task_with_scope(db, task, task_data, user_id)

    # Non-recurring task update (or upgrading one-time task to recurring)
    if "title" in updates:
        if updates["title"] is None or not updates["title"].strip():
            raise ValueError("Title cannot be empty.")
        updates["title"] = updates["title"].strip()

    if "category_id" in updates and updates["category_id"] is not None:
        category = db.query(Category).filter(
            Category.id == updates["category_id"],
            Category.user_id == user_id
        ).first()

        if not category:
            raise ValueError("Invalid category or category does not belong to you.")

    if "timezone" in updates and updates["timezone"]:
        updates["timezone"] = validate_timezone(updates["timezone"])

    # Enforce dependency guard before marking a personal one-time task as Completed
    if updates.get("status") == "Completed" and task.status != "Completed":
        if not task_data.force_override:
            dependency_service.ensure_task_unblocked_for_completion(db, task.id, user_id)
        else:
            # Check if overriding an actual block to record explicit audit trail
            try:
                dependency_service.ensure_task_unblocked_for_completion(db, task.id, user_id)
            except DependencyBlockedError:
                db.add(
                    TaskActivityLog(
                        task_id=task.id,
                        actor_user_id=user_id,
                        action="completed_with_dependency_override",
                        changed_fields=json.dumps({"override": True}),
                    )
                )

    # Track changed fields for activity logging
    changed = {}
    action_type = "updated"

    for key, value in updates.items():
        if key in ("recurrence", "edit_scope", "occurrence_id", "force_override"):
            continue
        old_val = getattr(task, key)
        if old_val != value:
            old_str = str(old_val) if isinstance(old_val, (date,)) else old_val
            new_str = str(value) if isinstance(value, (date,)) else value
            changed[key] = {"old": old_str, "new": new_str}

            if key == "status":
                if value == "Completed":
                    action_type = "completed"
                elif old_val == "Completed":
                    action_type = "reopened"
                else:
                    action_type = "status_changed"
            elif key == "priority" and action_type == "updated":
                action_type = "priority_changed"

            setattr(task, key, value)

    if "due_date" in updates or "due_time" in updates:
        d = task.due_date
        t = task.due_time
        task.due_datetime = datetime.combine(d, t) if (d and t) else None

    if task_data.recurrence is not None:
        rule = recurrence_service.create_recurrence_rule_for_task(
            db, task, task_data.recurrence, user_id
        )
        recurrence_service.sync_rule_occurrences(db, rule)
        changed["is_recurring"] = {"old": False, "new": True}

    if changed:
        log = TaskActivityLog(
            task_id=task.id,
            actor_user_id=user_id,
            action=action_type,
            changed_fields=json.dumps(changed, default=str)
        )
        db.add(log)

    db.commit()
    db.refresh(task)

    resp = recurrence_service.build_task_response(db, task, sync_if_recurring=False)
    _attach_dependencies_to_responses(db, user_id, [resp])
    return resp


def delete_task(db: Session, task: Task, scope: str = "series", occurrence_id: int | None = None):
    return trash_service.soft_delete_task(db, task, task.user_id, scope=scope, occurrence_id=occurrence_id)
