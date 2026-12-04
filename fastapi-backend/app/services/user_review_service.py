"""
User Review service layer for Planova T-004.

Implements contract-compliant submission, resubmission, My Reviews listing
(latest attempt selected before filtering), paginated target history with
post-deletion preservation, batched target status lookups, consistent
source-first InnoDB locking, immutable snapshot construction, and atomic
notification delivery.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import logging
import math
import time
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Query, Session, selectinload

from app.models.recurrence import TaskOccurrence, TaskOccurrenceSubtaskState
from app.models.review import TaskReviewSubmission
from app.models.subtask import Subtask
from app.models.task import Task
from app.models.team_task import TaskAssignment, TeamTask
from app.models.user import User
from app.schemas.review import (
    ReviewFilters,
    ReviewItem,
    ReviewPage,
    ReviewSnapshot,
    ReviewStatus,
    ReviewStatusEntry,
    ReviewStatusLookupRequest,
    ReviewStatuses,
    ReviewSubmitRequest,
    ReviewTarget,
    ReviewTargetType,
)
from app.services.review_notifications import notify_review_submitted
from app.services.review_serialization import serialize_review

logger = logging.getLogger("planova.user_reviews")

_TRANSIENT_LOCK_MARKERS = (
    "deadlock",
    "lock wait timeout",
    "database is locked",
    "try restarting transaction",
)
_TRANSIENT_MYSQL_CODES = {1205, 1213}


def _utc_now_naive() -> datetime:
    """Return current UTC datetime as naive UTC matching MySQL DATETIME(6) storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _format_utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        utc_dt = value.replace(tzinfo=timezone.utc)
    else:
        utc_dt = value.astimezone(timezone.utc)
    return utc_dt.isoformat().replace("+00:00", "Z")


def _enum_str(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw) if raw is not None else ""


def _safe_rollback(db: Session) -> None:
    """Roll back defensively even if the underlying connection dropped."""
    try:
        db.rollback()
    except SQLAlchemyError as exc:
        logger.warning("Rollback failed after database error (%s)", type(exc).__name__)


def _ensure_active_user(current_user: User) -> int:
    """Defense-in-depth check ensuring a valid active authenticated user ID."""
    user_id = getattr(current_user, "id", None) if current_user is not None else None
    if (
        not current_user
        or not isinstance(user_id, int)
        or isinstance(user_id, bool)
        or user_id <= 0
        or getattr(current_user, "is_active", True) is False
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active authenticated account required.",
        )
    return user_id


def _is_transient_db_conflict(exc: BaseException) -> bool:
    """Identify retryable deadlock / lock wait exceptions safely after rollback."""
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ()) if orig is not None else ()
    if args and isinstance(args[0], int) and args[0] in _TRANSIENT_MYSQL_CODES:
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _TRANSIENT_LOCK_MARKERS)


def _build_task_snapshot(
    db: Session,
    task: Task,
) -> tuple[str, dict[str, Any]]:
    """Capture immutable snapshot for an ordinary completed personal task."""
    subtasks = (
        db.query(Subtask)
        .filter(Subtask.task_id == task.id)
        .order_by(Subtask.sort_order.asc(), Subtask.id.asc())
        .all()
    )
    checklist: list[dict[str, Any]] = []
    for st in subtasks:
        label = (st.title or "").strip()
        if label:
            checklist.append({"label": label, "completed": st.is_completed is True})

    title = (task.title or "").strip()[:255] or "Untitled Task"
    snapshot_model = ReviewSnapshot.model_validate(
        {
            "description": task.description,
            "instructions": None,
            "priority": _enum_str(task.priority) or "Medium",
            "due_date": task.due_date.isoformat() if task.due_date else None,
            # Ordinary Task has no authentic completion timestamp; contract requires null.
            "completed_at": None,
            "task_id": task.id,
            "team_task_id": None,
            "occurrence_date": None,
            "checklist": checklist,
        }
    )
    return title, snapshot_model.model_dump(mode="json")


def _build_occurrence_snapshot(
    db: Session,
    occ: TaskOccurrence,
    parent: Task,
) -> tuple[str, dict[str, Any]]:
    """Capture immutable snapshot for an individual recurring occurrence."""
    parent_subtasks = (
        db.query(Subtask)
        .filter(Subtask.task_id == parent.id)
        .order_by(Subtask.sort_order.asc(), Subtask.id.asc())
        .all()
    )
    occ_states = (
        db.query(TaskOccurrenceSubtaskState)
        .filter(TaskOccurrenceSubtaskState.occurrence_id == occ.id)
        .all()
    )
    occ_done_by_subtask = {
        state.subtask_id: (state.is_completed is True) for state in occ_states
    }

    checklist: list[dict[str, Any]] = []
    for st in parent_subtasks:
        label = (st.title or "").strip()
        if label:
            # Occurrence checklist uses occurrence-specific state only; missing defaults False.
            checklist.append(
                {
                    "label": label,
                    "completed": occ_done_by_subtask.get(st.id, False) is True,
                }
            )

    raw_title = (
        occ.title_override
        if occ.title_override is not None and occ.title_override.strip()
        else parent.title
    )
    title = (raw_title or "").strip()[:255] or "Untitled Occurrence"
    description = (
        occ.description_override
        if occ.description_override is not None
        else parent.description
    )
    priority = (
        _enum_str(occ.priority_override)
        if occ.priority_override is not None
        else (_enum_str(parent.priority) or "Medium")
    )
    scheduled_str = occ.scheduled_date.isoformat() if occ.scheduled_date else None

    snapshot_model = ReviewSnapshot.model_validate(
        {
            "description": description,
            "instructions": None,
            "priority": priority,
            "due_date": scheduled_str,
            "completed_at": _format_utc_iso(occ.completed_at),
            "task_id": parent.id,
            "team_task_id": None,
            "occurrence_date": scheduled_str,
            "checklist": checklist,
        }
    )
    return title, snapshot_model.model_dump(mode="json")


def _build_assignment_snapshot(
    team_task: TeamTask,
    assignment: TaskAssignment,
) -> tuple[str, dict[str, Any]]:
    """Capture immutable snapshot for a 100% completed team assignment."""
    assignee_done_by_id: dict[Any, bool] = {}
    if isinstance(assignment.checklist_state, list):
        for entry in assignment.checklist_state:
            if isinstance(entry, Mapping):
                entry_id = entry.get("id")
                done_val = entry.get("done")
                if entry_id is not None:
                    assignee_done_by_id[entry_id] = done_val is True

    checklist: list[dict[str, Any]] = []
    if isinstance(team_task.checklist, list):
        for tpl in team_task.checklist:
            if not isinstance(tpl, Mapping):
                continue
            label = str(tpl.get("text") or tpl.get("label") or "").strip()
            if not label:
                continue
            tpl_id = tpl.get("id")
            completed = (
                assignee_done_by_id.get(tpl_id, False) is True
                if tpl_id is not None
                else False
            )
            checklist.append({"label": label, "completed": completed})

    title = (team_task.title or "").strip()[:255] or "Untitled Assignment"
    snapshot_model = ReviewSnapshot.model_validate(
        {
            "description": team_task.description,
            "instructions": team_task.instructions,
            "priority": _enum_str(team_task.priority) or "Medium",
            "due_date": team_task.due_date.isoformat() if team_task.due_date else None,
            "completed_at": _format_utc_iso(assignment.completed_at),
            "task_id": None,
            "team_task_id": team_task.id,
            "occurrence_date": None,
            "checklist": checklist,
        }
    )
    return title, snapshot_model.model_dump(mode="json")


def _lock_and_validate_source_and_reviewers(
    db: Session,
    user_id: int,
    target_type: ReviewTargetType,
    target_id: int,
) -> tuple[str, dict[str, Any], int | None, list[User]]:
    """
    Acquire parent-first row locks on the review target source, verify ownership,
    completion/progress eligibility, build snapshot, and resolve eligible admins.
    """
    if target_type == ReviewTargetType.task:
        task = (
            db.query(Task)
            .filter(Task.id == target_id, Task.user_id == user_id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        if task is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Task not found.",
            )
        if task.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Trashed tasks cannot be submitted for review.",
            )
        if bool(task.is_recurring):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Recurring parent tasks cannot be submitted directly; submit an individual occurrence instead.",
            )
        if _enum_str(task.status) != "Completed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only completed tasks can be submitted for review.",
            )

        recipients = (
            db.query(User)
            .filter(
                User.role == "Admin",
                User.is_active == True,  # noqa: E712
                User.id != user_id,
            )
            .order_by(User.id.asc())
            .all()
        )
        if not recipients:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No eligible administrator is currently available to review this submission.",
            )

        title, snapshot = _build_task_snapshot(db, task)
        return title, snapshot, None, recipients

    if target_type == ReviewTargetType.occurrence:
        # Parent-first lock order (Task -> TaskOccurrence) to stay deadlock-free with task mutations.
        occ_task_id = (
            db.query(TaskOccurrence.task_id)
            .filter(TaskOccurrence.id == target_id, TaskOccurrence.user_id == user_id)
            .scalar()
        )
        if occ_task_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Recurring occurrence not found.",
            )

        parent = (
            db.query(Task)
            .filter(Task.id == occ_task_id, Task.user_id == user_id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        occ = (
            db.query(TaskOccurrence)
            .filter(
                TaskOccurrence.id == target_id,
                TaskOccurrence.user_id == user_id,
                TaskOccurrence.task_id == occ_task_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if parent is None or occ is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Recurring occurrence not found.",
            )
        if (
            parent.deleted_at is not None
            or occ.deleted_at is not None
            or _enum_str(occ.status) == "Deleted"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Deleted or trashed recurring occurrences cannot be submitted for review.",
            )
        if _enum_str(occ.status) != "Completed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only completed recurring occurrences can be submitted for review.",
            )

        recipients = (
            db.query(User)
            .filter(
                User.role == "Admin",
                User.is_active == True,  # noqa: E712
                User.id != user_id,
            )
            .order_by(User.id.asc())
            .all()
        )
        if not recipients:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No eligible administrator is currently available to review this submission.",
            )

        title, snapshot = _build_occurrence_snapshot(db, occ, parent)
        return title, snapshot, None, recipients

    if target_type == ReviewTargetType.assignment:
        # Parent-first lock order (TeamTask -> TaskAssignment).
        parent_team_task_id = (
            db.query(TaskAssignment.team_task_id)
            .filter(TaskAssignment.id == target_id, TaskAssignment.user_id == user_id)
            .scalar()
        )
        if parent_team_task_id is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Team assignment not found.",
            )

        team_task = (
            db.query(TeamTask)
            .filter(TeamTask.id == parent_team_task_id)
            .populate_existing()
            .with_for_update()
            .first()
        )
        assignment = (
            db.query(TaskAssignment)
            .filter(
                TaskAssignment.id == target_id,
                TaskAssignment.user_id == user_id,
                TaskAssignment.team_task_id == parent_team_task_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if team_task is None or assignment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Team assignment not found.",
            )
        if _enum_str(assignment.status) != "Completed" or int(assignment.progress_percent or 0) != 100:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only completed team assignments at 100% progress can be submitted for review.",
            )

        assigned_admin_id = team_task.admin_id
        assigning_admin = (
            db.query(User)
            .filter(
                User.id == assigned_admin_id,
                User.role == "Admin",
                User.is_active == True,  # noqa: E712
                User.id != user_id,
            )
            .first()
            if assigned_admin_id
            else None
        )
        if assigning_admin is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The assigning administrator is unavailable or ineligible to review this assignment.",
            )

        title, snapshot = _build_assignment_snapshot(team_task, assignment)
        return title, snapshot, int(assigned_admin_id), [assigning_admin]

    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail="Unsupported review target type.",
    )


def _submission_conflict_after_rollback(
    db: Session,
    user_id: int,
    target_type: str,
    target_id: int,
) -> bool:
    """Inspect committed rows after IntegrityError rollback to detect concurrent submission wins."""
    try:
        db.expire_all()
        latest = (
            db.query(TaskReviewSubmission)
            .filter(
                TaskReviewSubmission.submitted_by == user_id,
                TaskReviewSubmission.target_type == target_type,
                TaskReviewSubmission.target_id == target_id,
            )
            .order_by(
                TaskReviewSubmission.attempt_number.desc(),
                TaskReviewSubmission.id.desc(),
            )
            .first()
        )
        if latest is None:
            return False
        return _enum_str(latest.review_status) in (
            ReviewStatus.pending_review.value,
            ReviewStatus.approved.value,
            ReviewStatus.rejected.value,
        ) or int(latest.attempt_number) >= 1
    except Exception:
        _safe_rollback(db)
        return False


def submit_user_review(
    db: Session,
    current_user: User,
    payload: ReviewSubmitRequest,
) -> ReviewItem:
    """
    Create an initial review submission (attempt 1) or resubmission (attempt N+1)
    atomically with source locking, latest-attempt locking, snapshot capture,
    and admin notification generation.
    """
    user_id = _ensure_active_user(current_user)
    submitter_name = (getattr(current_user, "name", "") or "").strip()[:100] or "Planova User"
    target_type_enum = payload.target_type
    target_type_val = target_type_enum.value
    target_id = payload.target_id
    max_attempts = 3

    for attempt in range(1, max_attempts + 1):
        commit_attempted = False
        try:
            db.expire_all()

            # 1. Source-first locking & eligibility validation (DAG: Source -> Submissions)
            title, snapshot, assigned_admin_id, recipients = _lock_and_validate_source_and_reviewers(
                db, user_id, target_type_enum, target_id
            )

            # 2. Locking read of existing submission attempts for this owner + target
            existing_attempts = (
                db.query(TaskReviewSubmission)
                .filter(
                    TaskReviewSubmission.submitted_by == user_id,
                    TaskReviewSubmission.target_type == target_type_val,
                    TaskReviewSubmission.target_id == target_id,
                )
                .populate_existing()
                .with_for_update()
                .order_by(
                    TaskReviewSubmission.attempt_number.desc(),
                    TaskReviewSubmission.id.desc(),
                )
                .all()
            )

            latest = existing_attempts[0] if existing_attempts else None
            if latest is None:
                next_attempt = 1
            else:
                latest_status = _enum_str(latest.review_status)
                if latest_status == ReviewStatus.pending_review.value:
                    _safe_rollback(db)
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="A review submission is already pending for this target.",
                    )
                if latest_status in (ReviewStatus.approved.value, ReviewStatus.rejected.value):
                    _safe_rollback(db)
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"This target already has a final '{latest_status}' review and cannot be resubmitted.",
                    )
                if latest_status != ReviewStatus.changes_requested.value:
                    _safe_rollback(db)
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Review target is not eligible for resubmission.",
                    )
                next_attempt = int(latest.attempt_number) + 1

            submission = TaskReviewSubmission(
                target_type=target_type_val,
                target_id=target_id,
                submitted_by=user_id,
                submitter_name=submitter_name,
                assigned_admin_id=assigned_admin_id,
                title=title,
                source_snapshot=snapshot,
                completion_notes=payload.completion_notes,
                proof_url=payload.proof_url,
                review_status=ReviewStatus.pending_review.value,
                attempt_number=next_attempt,
                submitted_at=_utc_now_naive(),
            )
            db.add(submission)
            db.flush()

            created_notifications = notify_review_submitted(db, submission, recipients)
            if not created_notifications:
                _safe_rollback(db)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="No eligible administrator is currently available to review this submission.",
                )

            db.flush()
            result = serialize_review(submission)
            commit_attempted = True
            db.commit()
            return result

        except HTTPException:
            _safe_rollback(db)
            raise
        except IntegrityError as exc:
            _safe_rollback(db)
            logger.warning("User review submission integrity conflict (%s)", type(exc).__name__)
            if _submission_conflict_after_rollback(db, user_id, target_type_val, target_id):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A concurrent review submission was already recorded for this target. Please refresh and try again.",
                ) from None
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database constraint failure while submitting review. Please try again.",
            ) from None
        except (OperationalError, DBAPIError) as exc:
            _safe_rollback(db)
            logger.warning(
                "Transient/database error on user review submit (commit_attempted=%s, %s)",
                commit_attempted,
                type(exc).__name__,
            )
            if not commit_attempted and _is_transient_db_conflict(exc) and attempt < max_attempts:
                time.sleep(0.05 * attempt)
                continue
            detail = (
                "Unable to verify whether your submission was saved. Please refresh before trying again."
                if commit_attempted
                else "Database temporarily unavailable while submitting review. Please try again."
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=detail,
            ) from None
        except Exception as exc:
            _safe_rollback(db)
            logger.error(
                "Unexpected failure submitting user review (commit_attempted=%s, %s)",
                commit_attempted,
                type(exc).__name__,
            )
            detail = (
                "Unable to verify whether your submission was saved. Please refresh before trying again."
                if commit_attempted
                else "Unable to submit review right now. Please try again."
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=detail,
            ) from None

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database temporarily unavailable while submitting review. Please try again.",
    )


def _paginate_submissions(
    query: Query[Any],
    page: int,
    page_size: int,
) -> ReviewPage:
    """Count total rows, slice requested page, eager-load feedback, and serialize DTOs."""
    total = int(
        query.with_entities(func.count(TaskReviewSubmission.id)).order_by(None).scalar() or 0
    )
    total_pages = max(1, math.ceil(total / page_size))
    offset = (page - 1) * page_size

    if total == 0 or offset >= total:
        return ReviewPage(
            items=[],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    rows = (
        query.options(selectinload(TaskReviewSubmission.feedback))
        .offset(offset)
        .limit(page_size)
        .all()
    )
    return ReviewPage(
        items=[serialize_review(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def list_my_reviews(
    db: Session,
    current_user: User,
    filters: ReviewFilters,
) -> ReviewPage:
    """
    List the authenticated user's review submissions:
    selects the latest attempt per owned target BEFORE applying search/status filters.
    """
    user_id = _ensure_active_user(current_user)

    try:
        latest_attempts_sq = (
            db.query(
                TaskReviewSubmission.target_type.label("t_type"),
                TaskReviewSubmission.target_id.label("t_id"),
                func.max(TaskReviewSubmission.attempt_number).label("max_attempt"),
            )
            .filter(TaskReviewSubmission.submitted_by == user_id)
            .group_by(TaskReviewSubmission.target_type, TaskReviewSubmission.target_id)
            .subquery()
        )

        query = (
            db.query(TaskReviewSubmission)
            .join(
                latest_attempts_sq,
                and_(
                    TaskReviewSubmission.submitted_by == user_id,
                    TaskReviewSubmission.target_type == latest_attempts_sq.c.t_type,
                    TaskReviewSubmission.target_id == latest_attempts_sq.c.t_id,
                    TaskReviewSubmission.attempt_number == latest_attempts_sq.c.max_attempt,
                ),
            )
        )

        if filters.review_status is not None:
            query = query.filter(
                TaskReviewSubmission.review_status == filters.review_status.value
            )

        if filters.target_type is not None:
            query = query.filter(
                TaskReviewSubmission.target_type == filters.target_type.value
            )

        if filters.q:
            escaped_q = (
                filters.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            pattern = f"%{escaped_q}%"
            query = query.filter(
                or_(
                    TaskReviewSubmission.title.ilike(pattern, escape="\\"),
                    TaskReviewSubmission.submitter_name.ilike(pattern, escape="\\"),
                )
            )

        query = query.order_by(
            TaskReviewSubmission.submitted_at.desc(),
            TaskReviewSubmission.id.desc(),
        )
        return _paginate_submissions(query, filters.page, filters.page_size)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error listing user reviews (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while loading reviews. Please try again.",
        ) from None


def _owned_live_source_exists(
    db: Session,
    user_id: int,
    target_type: ReviewTargetType,
    target_id: int,
) -> bool:
    """Check whether the authenticated user owns a live matching source record."""
    if target_type == ReviewTargetType.task:
        found = (
            db.query(Task.id)
            .filter(
                Task.id == target_id,
                Task.user_id == user_id,
                Task.deleted_at.is_(None),
                Task.is_recurring == False,  # noqa: E712
            )
            .first()
        )
        return found is not None

    if target_type == ReviewTargetType.occurrence:
        found = (
            db.query(TaskOccurrence.id)
            .join(Task, Task.id == TaskOccurrence.task_id)
            .filter(
                TaskOccurrence.id == target_id,
                TaskOccurrence.user_id == user_id,
                TaskOccurrence.deleted_at.is_(None),
                TaskOccurrence.status != "Deleted",
                Task.user_id == user_id,
                Task.deleted_at.is_(None),
            )
            .first()
        )
        return found is not None

    if target_type == ReviewTargetType.assignment:
        found = (
            db.query(TaskAssignment.id)
            .join(TeamTask, TeamTask.id == TaskAssignment.team_task_id)
            .filter(
                TaskAssignment.id == target_id,
                TaskAssignment.user_id == user_id,
            )
            .first()
        )
        return found is not None

    return False


def get_my_review_history(
    db: Session,
    current_user: User,
    target_type: ReviewTargetType,
    target_id: int,
    page: int,
    page_size: int,
) -> ReviewPage:
    """
    Return paginated attempt history (newest first) for an owned target.
    Preserves historical records even after source deletion or assignment revocation;
    returns 404 when neither owned history nor an owned source exists.
    """
    user_id = _ensure_active_user(current_user)

    try:
        base_query = db.query(TaskReviewSubmission).filter(
            TaskReviewSubmission.submitted_by == user_id,
            TaskReviewSubmission.target_type == target_type.value,
            TaskReviewSubmission.target_id == target_id,
        )
        history_count = int(
            base_query.with_entities(func.count(TaskReviewSubmission.id)).scalar() or 0
        )

        if history_count == 0:
            if not _owned_live_source_exists(db, user_id, target_type, target_id):
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Review history not found.",
                )
            return ReviewPage(
                items=[],
                total=0,
                page=page,
                page_size=page_size,
                total_pages=1,
            )

        ordered_query = base_query.order_by(
            TaskReviewSubmission.attempt_number.desc(),
            TaskReviewSubmission.id.desc(),
        )
        return _paginate_submissions(ordered_query, page, page_size)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error loading user review history (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while loading review history. Please try again.",
        ) from None


def lookup_review_statuses(
    db: Session,
    current_user: User,
    payload: ReviewStatusLookupRequest,
) -> ReviewStatuses:
    """
    Batched read-only status lookup (1..50 distinct targets):
    - Returns latest ReviewItem when owned submission history exists (even if source removed).
    - Returns explicit null when authorized live source exists without submission history.
    - Omits unknown, unauthorized, or out-of-scope targets completely.
    """
    user_id = _ensure_active_user(current_user)

    try:
        ids_by_type: dict[str, list[int]] = {
            ReviewTargetType.task.value: [],
            ReviewTargetType.occurrence.value: [],
            ReviewTargetType.assignment.value: [],
        }
        for target in payload.targets:
            ids_by_type[target.target_type.value].append(target.target_id)

        # 1. Batch-fetch existing review history across requested targets
        latest_by_key: dict[tuple[str, int], TaskReviewSubmission] = {}
        type_predicates = []
        for t_type, ids in ids_by_type.items():
            if ids:
                type_predicates.append(
                    and_(
                        TaskReviewSubmission.target_type == t_type,
                        TaskReviewSubmission.target_id.in_(ids),
                    )
                )

        if type_predicates:
            sub_rows = (
                db.query(TaskReviewSubmission)
                .options(selectinload(TaskReviewSubmission.feedback))
                .filter(
                    TaskReviewSubmission.submitted_by == user_id,
                    or_(*type_predicates),
                )
                .order_by(
                    TaskReviewSubmission.attempt_number.desc(),
                    TaskReviewSubmission.id.desc(),
                )
                .all()
            )
            for row in sub_rows:
                key = (_enum_str(row.target_type), int(row.target_id))
                if key not in latest_by_key:
                    latest_by_key[key] = row

        # 2. For targets lacking review history, batch-check live authorized source ownership
        missing_task_ids = [
            tid
            for tid in ids_by_type[ReviewTargetType.task.value]
            if (ReviewTargetType.task.value, tid) not in latest_by_key
        ]
        missing_occ_ids = [
            oid
            for oid in ids_by_type[ReviewTargetType.occurrence.value]
            if (ReviewTargetType.occurrence.value, oid) not in latest_by_key
        ]
        missing_assign_ids = [
            aid
            for aid in ids_by_type[ReviewTargetType.assignment.value]
            if (ReviewTargetType.assignment.value, aid) not in latest_by_key
        ]

        authorized_unsubmitted: set[tuple[str, int]] = set()

        if missing_task_ids:
            valid_tasks = (
                db.query(Task.id)
                .filter(
                    Task.id.in_(missing_task_ids),
                    Task.user_id == user_id,
                    Task.deleted_at.is_(None),
                    Task.is_recurring == False,  # noqa: E712
                )
                .all()
            )
            for (tid,) in valid_tasks:
                authorized_unsubmitted.add((ReviewTargetType.task.value, int(tid)))

        if missing_occ_ids:
            valid_occs = (
                db.query(TaskOccurrence.id)
                .join(Task, Task.id == TaskOccurrence.task_id)
                .filter(
                    TaskOccurrence.id.in_(missing_occ_ids),
                    TaskOccurrence.user_id == user_id,
                    TaskOccurrence.deleted_at.is_(None),
                    TaskOccurrence.status != "Deleted",
                    Task.user_id == user_id,
                    Task.deleted_at.is_(None),
                )
                .all()
            )
            for (oid,) in valid_occs:
                authorized_unsubmitted.add((ReviewTargetType.occurrence.value, int(oid)))

        if missing_assign_ids:
            valid_assigns = (
                db.query(TaskAssignment.id)
                .join(TeamTask, TeamTask.id == TaskAssignment.team_task_id)
                .filter(
                    TaskAssignment.id.in_(missing_assign_ids),
                    TaskAssignment.user_id == user_id,
                )
                .all()
            )
            for (aid,) in valid_assigns:
                authorized_unsubmitted.add((ReviewTargetType.assignment.value, int(aid)))

        entries: list[ReviewStatusEntry] = []
        for target in payload.targets:
            key = (target.target_type.value, target.target_id)
            if key in latest_by_key:
                entries.append(
                    ReviewStatusEntry(
                        target_type=target.target_type,
                        target_id=target.target_id,
                        latest=serialize_review(latest_by_key[key]),
                    )
                )
            elif key in authorized_unsubmitted:
                entries.append(
                    ReviewStatusEntry(
                        target_type=target.target_type,
                        target_id=target.target_id,
                        latest=None,
                    )
                )

        return ReviewStatuses(items=entries)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error looking up review statuses (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while checking review statuses. Please try again.",
        ) from None
