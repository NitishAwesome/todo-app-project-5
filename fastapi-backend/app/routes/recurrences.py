from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.recurrence import TaskOccurrence
from app.models.task import Task
from app.models.user import User
from app.schemas.recurrence import (
    OccurrenceRescheduleRequest,
    OccurrenceStatusUpdate,
    RecurrencePauseRequest,
    RecurrencePreviewRequest,
    RecurrencePreviewResponse,
    RecurrenceRuleResponse,
    TaskHistoryResponse,
    TaskOccurrenceResponse,
)
from app.services import recurrence_service
from app.utils.recurrence import (
    format_human_readable_rule,
    generate_occurrence_dates,
    get_user_today,
    serialize_weekdays_mask,
    utc_now_naive,
)

router = APIRouter(tags=["Recurrences"])


@router.post("/api/recurrences/preview", response_model=RecurrencePreviewResponse)
def preview_recurrence(
    payload: RecurrencePreviewRequest,
    current_user: User = Depends(get_current_user),
):
    """Preview upcoming occurrence dates and human-readable label before saving a rule."""
    cfg = payload.rule
    start = cfg.start_date or get_user_today(cfg.timezone)
    mask = serialize_weekdays_mask(cfg.weekdays)
    if cfg.frequency in ("weekly", "custom_days") and not mask:
        mask = str(start.isoweekday())

    from datetime import timedelta

    window_end = start + timedelta(days=366 * 3)
    pairs = generate_occurrence_dates(
        frequency=cfg.frequency,
        start_date=start,
        window_end=window_end,
        interval_value=cfg.interval_value,
        interval_unit=cfg.interval_unit,
        weekdays_mask=mask,
        month_day=cfg.month_day or (start.day if cfg.frequency == "monthly" else None),
        end_type=cfg.end_type,
        end_date=cfg.end_date,
        max_occurrences=cfg.max_occurrences,
        max_cap=payload.limit,
    )
    label = format_human_readable_rule(
        frequency=cfg.frequency,
        interval_value=cfg.interval_value,
        interval_unit=cfg.interval_unit,
        weekdays_mask=mask,
        month_day=cfg.month_day,
        start_date=start,
        scheduled_time=cfg.scheduled_time,
    )
    return RecurrencePreviewResponse(
        human_label=label,
        upcoming_dates=[d for _, d in pairs[: payload.limit]],
    )


@router.post("/api/recurrences/sync")
def sync_my_recurrences(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Idempotently generate rolling occurrences and catch up missed/paused states."""
    recurrence_service.sync_user_recurring_tasks(db, current_user.id)
    return {"status": "synced"}


@router.get("/api/tasks/{task_id}/history", response_model=TaskHistoryResponse)
def get_recurring_task_history(
    task_id: int,
    period: str = Query("all", pattern="^(daily|weekly|monthly|all)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieve completion history, timestamps, completion rate, and streaks for a recurring task."""
    try:
        return recurrence_service.get_task_history(db, task_id, current_user.id, period=period)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.get("/api/tasks/{task_id}/occurrences", response_model=list[TaskOccurrenceResponse])
def get_task_occurrences(
    task_id: int,
    from_date: date | None = None,
    to_date: date | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List occurrences for a recurring task owned by the current user."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == current_user.id, Task.deleted_at.is_(None)).first()
    if not task or not task.is_recurring or not task.recurrence_rule:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recurring task not found.")

    ref = utc_now_naive()
    occs = recurrence_service.sync_rule_occurrences(db, task.recurrence_rule, now_utc=ref)
    user_today = get_user_today(task.recurrence_rule.timezone, ref)
    template_subtasks = list(task.subtasks or [])

    results = []
    for o in occs:
        if o.status == "Deleted":
            continue
        if from_date and o.scheduled_date < from_date:
            continue
        if to_date and o.scheduled_date > to_date:
            continue
        results.append(
            recurrence_service._to_occurrence_response(o, template_subtasks, user_today, ref)
        )
    return results


@router.patch("/api/recurrences/occurrences/{occ_id}/status", response_model=TaskOccurrenceResponse)
def update_occurrence_status(
    occ_id: int,
    payload: OccurrenceStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Complete, start, or reopen a single occurrence without affecting other occurrences."""
    try:
        return recurrence_service.update_occurrence_status(
            db, occ_id, current_user.id, payload.status
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post("/api/recurrences/occurrences/{occ_id}/skip", response_model=TaskOccurrenceResponse)
def skip_occurrence(
    occ_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Skip a single occurrence without deleting the series or breaking future occurrences."""
    try:
        return recurrence_service.skip_occurrence(db, occ_id, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post("/api/recurrences/occurrences/{occ_id}/reschedule", response_model=TaskOccurrenceResponse)
def reschedule_occurrence(
    occ_id: int,
    payload: OccurrenceRescheduleRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Move a single occurrence to another date/time without modifying the whole series."""
    try:
        return recurrence_service.reschedule_occurrence(
            db, occ_id, current_user.id, payload
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post("/api/tasks/{task_id}/recurrence/pause", response_model=RecurrenceRuleResponse)
def pause_task_recurrence(
    task_id: int,
    payload: RecurrencePauseRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Temporarily pause a recurring task indefinitely or until a chosen date."""
    try:
        return recurrence_service.pause_recurrence(
            db, task_id, current_user.id, payload.pause_until
        )
    except ValueError as err:
        msg = str(err)
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)


@router.post("/api/tasks/{task_id}/recurrence/resume", response_model=RecurrenceRuleResponse)
def resume_task_recurrence(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually resume a paused recurring task."""
    try:
        return recurrence_service.resume_recurrence(db, task_id, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))
