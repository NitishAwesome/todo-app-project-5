from __future__ import annotations

import json
from collections import deque
from typing import Iterable

from sqlalchemy.orm import Session

from app.models.activity_log import TaskActivityLog
from app.models.dependency import TaskDependency
from app.models.task import Task
from app.models.user import User
from app.schemas.dependency import DependencyTaskSummary, TaskDependencyInfoResponse


class DependencyBlockedError(Exception):
    def __init__(self, message: str, blocking_tasks: list[DependencyTaskSummary]):
        super().__init__(message)
        self.message = message
        self.blocking_tasks = blocking_tasks


def _detect_cycle_bfs(
    db: Session,
    user_id: int,
    source_task_id: int,
    target_prereq_id: int,
) -> bool:
    """
    Returns True if adding edge (source_task_id depends_on target_prereq_id) would create a cycle.
    Walks outgoing depends_on edges starting from target_prereq_id; if source_task_id is reachable,
    adding source -> target_prereq creates a cycle.
    """
    all_edges = (
        db.query(TaskDependency.task_id, TaskDependency.depends_on_task_id)
        .filter(TaskDependency.user_id == user_id)
        .all()
    )
    adj: dict[int, list[int]] = {}
    for t_id, prereq_id in all_edges:
        adj.setdefault(t_id, []).append(prereq_id)

    visited = set()
    queue = deque([target_prereq_id])
    while queue:
        cur = queue.popleft()
        if cur == source_task_id:
            return True
        if cur in visited:
            continue
        visited.add(cur)
        for nxt in adj.get(cur, []):
            if nxt not in visited:
                queue.append(nxt)
    return False


def add_dependency(
    db: Session,
    task_id: int,
    depends_on_task_id: int,
    user_id: int,
) -> TaskDependency:
    if task_id == depends_on_task_id:
        raise ValueError("A task cannot depend on itself.")

    # Serialize graph writes per user to guarantee zero concurrent cycle races
    db.query(User).filter(User.id == user_id).with_for_update().first()

    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == user_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise ValueError("Task not found.")

    prereq = (
        db.query(Task)
        .filter(
            Task.id == depends_on_task_id,
            Task.user_id == user_id,
            Task.deleted_at.is_(None),
        )
        .first()
    )
    if not prereq:
        raise ValueError("Prerequisite task not found.")

    if task.is_recurring or prereq.is_recurring:
        raise ValueError("Dependencies are currently supported between personal one-time tasks only.")

    existing = (
        db.query(TaskDependency)
        .filter(
            TaskDependency.task_id == task_id,
            TaskDependency.depends_on_task_id == depends_on_task_id,
        )
        .first()
    )
    if existing:
        raise ValueError("This dependency relationship already exists.")

    if _detect_cycle_bfs(db, user_id, task_id, depends_on_task_id):
        raise ValueError(
            f"Circular dependency detected: '{prereq.title}' directly or indirectly depends on '{task.title}'."
        )

    dep = TaskDependency(
        user_id=user_id,
        task_id=task_id,
        depends_on_task_id=depends_on_task_id,
    )
    db.add(dep)
    db.add(
        TaskActivityLog(
            task_id=task_id,
            actor_user_id=user_id,
            action="dependency_added",
            changed_fields=json.dumps({
                "depends_on_task_id": prereq.id,
                "depends_on_title": prereq.title,
            }),
        )
    )
    db.commit()
    db.refresh(dep)
    return dep


def remove_dependency(
    db: Session,
    task_id: int,
    depends_on_task_id: int,
    user_id: int,
) -> dict:
    dep = (
        db.query(TaskDependency)
        .filter(
            TaskDependency.task_id == task_id,
            TaskDependency.depends_on_task_id == depends_on_task_id,
            TaskDependency.user_id == user_id,
        )
        .first()
    )
    if not dep:
        raise ValueError("Dependency relationship not found.")

    db.delete(dep)
    db.add(
        TaskActivityLog(
            task_id=task_id,
            actor_user_id=user_id,
            action="dependency_removed",
            changed_fields=json.dumps({"removed_depends_on_task_id": depends_on_task_id}),
        )
    )
    db.commit()
    return {"message": "Dependency removed."}


def compute_dependency_map(
    db: Session,
    task_ids: Iterable[int],
    user_id: int,
) -> dict[int, TaskDependencyInfoResponse]:
    id_list = list(set(task_ids))
    if not id_list:
        return {}

    edges = (
        db.query(TaskDependency)
        .filter(
            TaskDependency.user_id == user_id,
            (TaskDependency.task_id.in_(id_list)) | (TaskDependency.depends_on_task_id.in_(id_list)),
        )
        .all()
    )

    related_task_ids = set(id_list)
    for e in edges:
        related_task_ids.add(e.task_id)
        related_task_ids.add(e.depends_on_task_id)

    related_tasks = (
        db.query(Task)
        .filter(Task.id.in_(related_task_ids), Task.user_id == user_id)
        .all()
    )
    task_lookup = {t.id: t for t in related_tasks}

    result: dict[int, TaskDependencyInfoResponse] = {
        tid: TaskDependencyInfoResponse(task_id=tid) for tid in id_list
    }

    for e in edges:
        # e.task_id depends on e.depends_on_task_id
        if e.task_id in result:
            prereq = task_lookup.get(e.depends_on_task_id)
            if prereq:
                in_trash = prereq.deleted_at is not None
                satisfied = (not in_trash) and (prereq.status == "Completed")
                result[e.task_id].depends_on.append(
                    DependencyTaskSummary(
                        id=prereq.id,
                        title=prereq.title,
                        status=prereq.status,
                        priority=prereq.priority,
                        in_trash=in_trash,
                        is_satisfied=satisfied,
                    )
                )

        if e.depends_on_task_id in result:
            dep_task = task_lookup.get(e.task_id)
            if dep_task and dep_task.deleted_at is None:
                result[e.depends_on_task_id].blocking.append(
                    DependencyTaskSummary(
                        id=dep_task.id,
                        title=dep_task.title,
                        status=dep_task.status,
                        priority=dep_task.priority,
                        in_trash=False,
                        is_satisfied=(dep_task.status == "Completed"),
                    )
                )

    for tid, info in result.items():
        incomplete = [p for p in info.depends_on if not p.in_trash and p.status != "Completed"]
        trashed = [p for p in info.depends_on if p.in_trash]
        if incomplete:
            info.is_blocked = True
            names = ", ".join(p.title for p in incomplete[:3])
            suffix = f" (+{len(incomplete) - 3} more)" if len(incomplete) > 3 else ""
            info.blocked_reason = f"Blocked by {len(incomplete)} prerequisite(s): {names}{suffix}"
        elif trashed:
            # Explicit non-silent notice when a prerequisite sits in Trash
            info.is_blocked = False
            info.blocked_reason = f"Prerequisite in Trash: {', '.join(p.title for p in trashed[:2])}"

    return result


def get_task_dependency_info(db: Session, task_id: int, user_id: int) -> TaskDependencyInfoResponse:
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.user_id == user_id, Task.deleted_at.is_(None))
        .first()
    )
    if not task:
        raise ValueError("Task not found.")
    return compute_dependency_map(db, [task_id], user_id).get(
        task_id, TaskDependencyInfoResponse(task_id=task_id)
    )


def ensure_task_unblocked_for_completion(db: Session, task_id: int, user_id: int) -> None:
    info = get_task_dependency_info(db, task_id, user_id)
    blocking = [p for p in info.depends_on if not p.in_trash and p.status != "Completed"]
    if blocking:
        raise DependencyBlockedError(
            info.blocked_reason or "Task is blocked by incomplete prerequisites.",
            blocking_tasks=blocking,
        )
