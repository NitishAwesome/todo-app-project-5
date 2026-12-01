from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.activity_log import TaskActivityLog
from app.models.category import Category
from app.models.recurrence import (
    TaskOccurrence,
    TaskOccurrenceSubtaskState,
    TaskRecurrenceRule,
)
from app.models.subtask import Subtask
from app.models.tag import Tag, task_tags
from app.models.task import Task
from app.schemas.recurrence import (
    OccurrenceRescheduleRequest,
    RecurrenceRuleConfig,
    RecurrenceRuleResponse,
    TaskHistoryResponse,
    TaskHistoryStats,
    TaskOccurrenceResponse,
)
from app.schemas.subtask import SubtaskResponse
from app.schemas.task import TaskCreate, TaskResponse, TaskUpdate
from app.utils.recurrence import (
    calculate_occurrence_stats,
    format_human_readable_rule,
    generate_occurrence_dates,
    get_user_today,
    local_date_time_to_utc,
    parse_weekdays_mask,
    serialize_weekdays_mask,
    utc_now_naive,
    validate_timezone,
)

ROLLING_WINDOW_DAYS = 30


def _build_rule_response(rule: TaskRecurrenceRule) -> RecurrenceRuleResponse:
    weekdays = parse_weekdays_mask(rule.weekdays_mask)
    label = format_human_readable_rule(
        frequency=rule.frequency,
        interval_value=rule.interval_value,
        interval_unit=rule.interval_unit,
        weekdays_mask=rule.weekdays_mask,
        month_day=rule.month_day,
        start_date=rule.start_date,
        scheduled_time=rule.scheduled_time,
    )
    return RecurrenceRuleResponse(
        id=rule.id,
        task_id=rule.task_id,
        user_id=rule.user_id,
        frequency=rule.frequency,
        interval_value=rule.interval_value,
        interval_unit=rule.interval_unit,
        weekdays_mask=rule.weekdays_mask,
        weekdays=weekdays,
        month_day=rule.month_day,
        start_date=rule.start_date,
        scheduled_time=rule.scheduled_time,
        timezone=rule.timezone,
        end_type=rule.end_type,
        end_date=rule.end_date,
        max_occurrences=rule.max_occurrences,
        generated_count=rule.generated_count,
        status=rule.status,
        paused_at=rule.paused_at,
        pause_until=rule.pause_until,
        human_label=label,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
    )


def _hydrate_occurrence_subtasks(
    template_subtasks: list[Subtask],
    occ: TaskOccurrence,
) -> list[SubtaskResponse]:
    state_map = {s.subtask_id: s.is_completed for s in (occ.subtask_states or [])}
    hydrated: list[SubtaskResponse] = []
    for sub in sorted(template_subtasks, key=lambda x: (x.sort_order, x.id)):
        hydrated.append(
            SubtaskResponse(
                id=sub.id,
                task_id=sub.task_id,
                user_id=sub.user_id,
                title=sub.title,
                is_completed=state_map.get(sub.id, False),
                sort_order=sub.sort_order,
                created_at=sub.created_at,
                updated_at=sub.updated_at,
            )
        )
    return hydrated


def _to_occurrence_response(
    occ: TaskOccurrence,
    template_subtasks: list[Subtask],
    user_today: date,
    now_utc: datetime,
) -> TaskOccurrenceResponse:
    is_overdue = False
    if occ.status in ("Pending", "InProgress"):
        if occ.scheduled_at_utc is not None:
            is_overdue = occ.scheduled_at_utc < now_utc
        else:
            is_overdue = occ.scheduled_date < user_today

    return TaskOccurrenceResponse(
        id=occ.id,
        recurrence_rule_id=occ.recurrence_rule_id,
        task_id=occ.task_id,
        user_id=occ.user_id,
        occurrence_index=occ.occurrence_index,
        original_date=occ.original_date,
        scheduled_date=occ.scheduled_date,
        scheduled_time=occ.scheduled_time,
        scheduled_at_utc=occ.scheduled_at_utc,
        status=occ.status,
        completed_at=occ.completed_at,
        skipped_at=occ.skipped_at,
        rescheduled_at=occ.rescheduled_at,
        is_exception=occ.is_exception,
        is_overdue=is_overdue,
        title_override=occ.title_override,
        description_override=occ.description_override,
        priority_override=occ.priority_override,
        subtasks=_hydrate_occurrence_subtasks(template_subtasks, occ),
        created_at=occ.created_at,
        updated_at=occ.updated_at,
    )


def create_recurrence_rule_for_task(
    db: Session,
    task: Task,
    config: RecurrenceRuleConfig,
    user_id: int,
) -> TaskRecurrenceRule:
    tz = validate_timezone(config.timezone or task.timezone or "UTC")
    start_date = config.start_date or task.due_date or get_user_today(tz)
    sched_time = config.scheduled_time if config.scheduled_time is not None else task.due_time
    mask = serialize_weekdays_mask(config.weekdays)
    if config.frequency in ("weekly", "custom_days") and not mask:
        mask = str(start_date.isoweekday())

    month_day = config.month_day
    if config.frequency == "monthly" and month_day is None:
        month_day = start_date.day

    rule = TaskRecurrenceRule(
        task_id=task.id,
        user_id=user_id,
        frequency=config.frequency,
        interval_value=config.interval_value,
        interval_unit=config.interval_unit,
        weekdays_mask=mask,
        month_day=month_day,
        start_date=start_date,
        scheduled_time=sched_time,
        timezone=tz,
        end_type=config.end_type,
        end_date=config.end_date,
        max_occurrences=config.max_occurrences,
        status="active",
    )
    db.add(rule)
    db.flush()

    task.is_recurring = True
    task.timezone = tz
    task.due_date = start_date
    task.due_time = sched_time
    task.due_datetime = datetime.combine(start_date, sched_time) if sched_time else None

    return rule


def sync_rule_occurrences(
    db: Session,
    rule: TaskRecurrenceRule,
    window_days: int = ROLLING_WINDOW_DAYS,
    now_utc: Optional[datetime] = None,
) -> list[TaskOccurrence]:
    """
    Idempotent, bounded occurrence generator and catch-up processor.
    - Auto-resumes rules whose pause_until date has elapsed.
    - Generates occurrences up to today + window_days (bounded by end_date/max_occurrences).
    - Marks missed past occurrences while respecting paused periods and skipped exceptions.
    - Uses nested savepoints on inserts to stay safe against concurrent requests.
    """
    if rule.status == "archived":
        return (
            db.query(TaskOccurrence)
            .filter(TaskOccurrence.recurrence_rule_id == rule.id)
            .order_by(TaskOccurrence.scheduled_date.asc(), TaskOccurrence.occurrence_index.asc())
            .all()
        )

    # Acquire row lock upfront on the rule so concurrent sync calls serialize cleanly without InnoDB deadlocks
    locked_rule = (
        db.query(TaskRecurrenceRule)
        .filter(TaskRecurrenceRule.id == rule.id)
        .with_for_update()
        .first()
    )
    if locked_rule:
        rule = locked_rule

    ref_utc = now_utc or utc_now_naive()
    user_today = get_user_today(rule.timezone, ref_utc)

    # Auto-resume rule if pause_until expired
    if rule.status == "paused" and rule.pause_until is not None and user_today > rule.pause_until:
        rule.status = "active"
        rule.paused_at = None
        rule.pause_until = None

    window_end = user_today + timedelta(days=window_days)
    target_pairs = generate_occurrence_dates(
        frequency=rule.frequency,
        start_date=rule.start_date,
        window_end=window_end,
        interval_value=rule.interval_value,
        interval_unit=rule.interval_unit,
        weekdays_mask=rule.weekdays_mask,
        month_day=rule.month_day,
        end_type=rule.end_type,
        end_date=rule.end_date,
        max_occurrences=rule.max_occurrences,
    )

    existing_list = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.recurrence_rule_id == rule.id)
        .all()
    )
    existing_by_orig = {occ.original_date: occ for occ in existing_list}
    pause_start_date = (
        get_user_today(rule.timezone, rule.paused_at)
        if rule.paused_at is not None
        else user_today
    )

    mutated = False

    for occ_idx, orig_date in target_pairs:
        if orig_date in existing_by_orig:
            occ = existing_by_orig[orig_date]
            if occ.status in ("Pending", "InProgress"):
                is_in_paused_window = (
                    rule.status == "paused"
                    and occ.scheduled_date >= pause_start_date
                    and (rule.pause_until is None or occ.scheduled_date <= rule.pause_until)
                )
                if is_in_paused_window:
                    occ.status = "Paused"
                    mutated = True
                elif occ.scheduled_date < user_today:
                    occ.status = "Missed"
                    mutated = True
            elif occ.status == "Paused" and rule.status == "active" and occ.scheduled_date >= user_today:
                occ.status = "Pending"
                mutated = True
            continue

        # Determine initial status for newly synthesized occurrence
        if rule.status == "paused" and orig_date >= pause_start_date and (
            rule.pause_until is None or orig_date <= rule.pause_until
        ):
            init_status = "Paused"
        elif orig_date < user_today:
            init_status = "Missed"
        else:
            init_status = "Pending"

        sched_utc = local_date_time_to_utc(orig_date, rule.scheduled_time, rule.timezone)

        try:
            with db.begin_nested():
                new_occ = TaskOccurrence(
                    recurrence_rule_id=rule.id,
                    task_id=rule.task_id,
                    user_id=rule.user_id,
                    occurrence_index=occ_idx,
                    original_date=orig_date,
                    scheduled_date=orig_date,
                    scheduled_time=rule.scheduled_time,
                    scheduled_at_utc=sched_utc,
                    status=init_status,
                )
                db.add(new_occ)
                db.flush()
            existing_by_orig[orig_date] = new_occ
            mutated = True
        except IntegrityError:
            # Another concurrent request inserted this exact (rule_id, original_date) row first
            pass

    all_occs = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.recurrence_rule_id == rule.id)
        .order_by(TaskOccurrence.scheduled_date.asc(), TaskOccurrence.occurrence_index.asc())
        .all()
    )
    non_deleted_count = sum(1 for o in all_occs if o.status != "Deleted")
    if rule.generated_count != non_deleted_count:
        rule.generated_count = non_deleted_count
        mutated = True

    if (
        rule.end_type == "after_count"
        and rule.max_occurrences is not None
        and non_deleted_count >= rule.max_occurrences
        and all(o.status in ("Completed", "Skipped", "Missed", "Deleted") for o in all_occs)
        and rule.status == "active"
    ):
        rule.status = "completed"
        mutated = True

    if mutated:
        db.commit()
        all_occs = (
            db.query(TaskOccurrence)
            .filter(TaskOccurrence.recurrence_rule_id == rule.id)
            .order_by(TaskOccurrence.scheduled_date.asc(), TaskOccurrence.occurrence_index.asc())
            .all()
        )

    return all_occs


def sync_user_recurring_tasks(db: Session, user_id: int, now_utc: Optional[datetime] = None) -> None:
    rules = (
        db.query(TaskRecurrenceRule)
        .join(Task, TaskRecurrenceRule.task_id == Task.id)
        .filter(
            TaskRecurrenceRule.user_id == user_id,
            Task.deleted_at.is_(None),
            TaskRecurrenceRule.status.in_(["active", "paused"]),
        )
        .all()
    )
    ref = now_utc or utc_now_naive()
    for rule in rules:
        sync_rule_occurrences(db, rule, window_days=ROLLING_WINDOW_DAYS, now_utc=ref)


def build_task_response(
    db: Session,
    task: Task,
    sync_if_recurring: bool = True,
    now_utc: Optional[datetime] = None,
) -> TaskResponse:
    ref = now_utc or utc_now_naive()

    if not task.is_recurring or not task.recurrence_rule:
        return TaskResponse.model_validate(task)

    rule = task.recurrence_rule
    if sync_if_recurring:
        occs = sync_rule_occurrences(db, rule, window_days=ROLLING_WINDOW_DAYS, now_utc=ref)
    else:
        occs = list(rule.occurrences or [])

    user_today = get_user_today(rule.timezone, ref)
    visible_occs = [o for o in occs if o.status != "Deleted"]

    # Pick active occurrence:
    # 1) Today's occurrence if present (shows today's completion or today's pending work)
    # 2) Earliest upcoming Pending/InProgress occurrence (>= today)
    # 3) Latest occurrence overall as fallback
    today_occs = [o for o in visible_occs if o.scheduled_date == user_today]
    future_pending = [
        o for o in visible_occs
        if o.scheduled_date >= user_today and o.status in ("Pending", "InProgress")
    ]
    active_occ: Optional[TaskOccurrence] = None
    if today_occs:
        active_occ = today_occs[0]
    elif future_pending:
        active_occ = future_pending[0]
    elif visible_occs:
        active_occ = visible_occs[-1]

    template_subtasks = list(task.subtasks or [])
    active_resp = (
        _to_occurrence_response(active_occ, template_subtasks, user_today, ref)
        if active_occ
        else None
    )

    upcoming_list = [
        _to_occurrence_response(o, template_subtasks, user_today, ref)
        for o in visible_occs
        if o.scheduled_date >= user_today
    ][:7]

    rule_resp = _build_rule_response(rule)

    # Surface active occurrence date/status onto TaskResponse for seamless Workspace/Kanban integration
    display_status = task.status
    display_due_date = task.due_date
    display_due_time = task.due_time
    display_title = task.title
    display_desc = task.description
    display_priority = task.priority

    if active_occ:
        if active_occ.status in ("Pending", "InProgress", "Completed"):
            display_status = active_occ.status
        elif active_occ.status == "Skipped":
            # If today was skipped, show next upcoming occurrence's pending status if available
            next_pending = [o for o in visible_occs if o.scheduled_date > user_today and o.status in ("Pending", "InProgress")]
            if next_pending:
                display_status = next_pending[0].status
            else:
                display_status = "Completed"
        display_due_date = active_occ.scheduled_date
        display_due_time = active_occ.scheduled_time
        if active_occ.title_override:
            display_title = active_occ.title_override
        if active_occ.description_override is not None:
            display_desc = active_occ.description_override
        if active_occ.priority_override:
            display_priority = active_occ.priority_override

    return TaskResponse(
        id=task.id,
        user_id=task.user_id,
        category_id=task.category_id,
        title=display_title,
        description=display_desc,
        status=display_status,
        priority=display_priority,
        due_date=display_due_date,
        due_time=display_due_time,
        due_datetime=datetime.combine(display_due_date, display_due_time)
        if (display_due_date and display_due_time)
        else task.due_datetime,
        timezone=rule.timezone,
        is_recurring=True,
        series_root_id=task.series_root_id,
        recurrence_label=rule_resp.human_label,
        recurrence_rule=rule_resp,
        active_occurrence=active_resp,
        upcoming_occurrences=upcoming_list,
        created_at=task.created_at,
        updated_at=task.updated_at,
        subtasks=active_resp.subtasks if active_resp else template_subtasks,
        tags=list(task.tags or []),
    )


def update_occurrence_status(
    db: Session,
    occ_id: int,
    user_id: int,
    new_status: str,
    now_utc: Optional[datetime] = None,
) -> TaskOccurrenceResponse:
    occ = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.id == occ_id, TaskOccurrence.user_id == user_id)
        .first()
    )
    if not occ or occ.status == "Deleted":
        raise ValueError("Task occurrence not found.")

    ref = now_utc or utc_now_naive()
    old_status = occ.status
    occ.status = new_status
    if new_status == "Completed":
        occ.completed_at = ref
        occ.skipped_at = None
    else:
        occ.completed_at = None

    task = db.query(Task).filter(Task.id == occ.task_id).first()
    rule = occ.rule

    log = TaskActivityLog(
        task_id=occ.task_id,
        actor_user_id=user_id,
        action="occurrence_completed" if new_status == "Completed" else "occurrence_reopened",
        changed_fields=json.dumps({
            "occurrence_id": occ.id,
            "scheduled_date": str(occ.scheduled_date),
            "status": {"old": old_status, "new": new_status},
        }),
    )
    db.add(log)
    db.commit()
    db.refresh(occ)

    tz_name = rule.timezone if rule else "UTC"
    user_today = get_user_today(tz_name, ref)
    return _to_occurrence_response(occ, list(task.subtasks or []) if task else [], user_today, ref)


def skip_occurrence(
    db: Session,
    occ_id: int,
    user_id: int,
    now_utc: Optional[datetime] = None,
) -> TaskOccurrenceResponse:
    occ = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.id == occ_id, TaskOccurrence.user_id == user_id)
        .first()
    )
    if not occ or occ.status == "Deleted":
        raise ValueError("Task occurrence not found.")

    ref = now_utc or utc_now_naive()
    old_status = occ.status
    occ.status = "Skipped"
    occ.skipped_at = ref
    occ.completed_at = None
    occ.is_exception = True

    log = TaskActivityLog(
        task_id=occ.task_id,
        actor_user_id=user_id,
        action="occurrence_skipped",
        changed_fields=json.dumps({
            "occurrence_id": occ.id,
            "scheduled_date": str(occ.scheduled_date),
            "status": {"old": old_status, "new": "Skipped"},
        }),
    )
    db.add(log)
    db.commit()
    db.refresh(occ)

    task = db.query(Task).filter(Task.id == occ.task_id).first()
    rule = occ.rule
    user_today = get_user_today(rule.timezone if rule else "UTC", ref)
    return _to_occurrence_response(occ, list(task.subtasks or []) if task else [], user_today, ref)


def reschedule_occurrence(
    db: Session,
    occ_id: int,
    user_id: int,
    payload: OccurrenceRescheduleRequest,
    now_utc: Optional[datetime] = None,
) -> TaskOccurrenceResponse:
    occ = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.id == occ_id, TaskOccurrence.user_id == user_id)
        .first()
    )
    if not occ or occ.status == "Deleted":
        raise ValueError("Task occurrence not found.")

    ref = now_utc or utc_now_naive()
    rule = occ.rule
    tz_name = rule.timezone if rule else "UTC"

    old_date = str(occ.scheduled_date)
    occ.scheduled_date = payload.scheduled_date
    if payload.scheduled_time is not None:
        occ.scheduled_time = payload.scheduled_time
    occ.scheduled_at_utc = local_date_time_to_utc(occ.scheduled_date, occ.scheduled_time, tz_name)
    occ.rescheduled_at = ref
    occ.is_exception = True

    if payload.title_override is not None:
        occ.title_override = payload.title_override.strip()
    if payload.description_override is not None:
        occ.description_override = payload.description_override
    if payload.priority_override is not None:
        occ.priority_override = payload.priority_override

    user_today = get_user_today(tz_name, ref)
    if occ.status in ("Missed", "Skipped") and occ.scheduled_date >= user_today:
        occ.status = "Pending"
        occ.skipped_at = None

    log = TaskActivityLog(
        task_id=occ.task_id,
        actor_user_id=user_id,
        action="occurrence_rescheduled",
        changed_fields=json.dumps({
            "occurrence_id": occ.id,
            "scheduled_date": {"old": old_date, "new": str(occ.scheduled_date)},
        }),
    )
    db.add(log)
    db.commit()
    db.refresh(occ)

    task = db.query(Task).filter(Task.id == occ.task_id).first()
    return _to_occurrence_response(occ, list(task.subtasks or []) if task else [], user_today, ref)


def pause_recurrence(
    db: Session,
    task_id: int,
    user_id: int,
    pause_until: Optional[date] = None,
    now_utc: Optional[datetime] = None,
) -> RecurrenceRuleResponse:
    rule = (
        db.query(TaskRecurrenceRule)
        .filter(TaskRecurrenceRule.task_id == task_id, TaskRecurrenceRule.user_id == user_id)
        .first()
    )
    if not rule:
        raise ValueError("Recurrence rule not found for this task.")

    ref = now_utc or utc_now_naive()
    user_today = get_user_today(rule.timezone, ref)
    if pause_until is not None and pause_until < user_today:
        raise ValueError("Pause until date cannot be in the past.")

    rule.status = "paused"
    rule.paused_at = ref
    rule.pause_until = pause_until

    # Convert active pending future/today occurrences within pause range to Paused
    pending_occs = (
        db.query(TaskOccurrence)
        .filter(
            TaskOccurrence.recurrence_rule_id == rule.id,
            TaskOccurrence.scheduled_date >= user_today,
            TaskOccurrence.status.in_(["Pending", "InProgress"]),
        )
        .all()
    )
    for occ in pending_occs:
        if pause_until is None or occ.scheduled_date <= pause_until:
            occ.status = "Paused"

    log = TaskActivityLog(
        task_id=task_id,
        actor_user_id=user_id,
        action="recurrence_paused",
        changed_fields=json.dumps({
            "pause_until": str(pause_until) if pause_until else "indefinite",
        }),
    )
    db.add(log)
    db.commit()
    db.refresh(rule)
    return _build_rule_response(rule)


def resume_recurrence(
    db: Session,
    task_id: int,
    user_id: int,
    now_utc: Optional[datetime] = None,
) -> RecurrenceRuleResponse:
    rule = (
        db.query(TaskRecurrenceRule)
        .filter(TaskRecurrenceRule.task_id == task_id, TaskRecurrenceRule.user_id == user_id)
        .first()
    )
    if not rule:
        raise ValueError("Recurrence rule not found for this task.")

    ref = now_utc or utc_now_naive()
    user_today = get_user_today(rule.timezone, ref)

    rule.status = "active"
    rule.paused_at = None
    rule.pause_until = None

    # Restore paused occurrences >= today back to Pending (historical paused dates stay Paused)
    paused_future = (
        db.query(TaskOccurrence)
        .filter(
            TaskOccurrence.recurrence_rule_id == rule.id,
            TaskOccurrence.scheduled_date >= user_today,
            TaskOccurrence.status == "Paused",
        )
        .all()
    )
    for occ in paused_future:
        occ.status = "Pending"

    db.flush()
    sync_rule_occurrences(db, rule, window_days=ROLLING_WINDOW_DAYS, now_utc=ref)

    log = TaskActivityLog(
        task_id=task_id,
        actor_user_id=user_id,
        action="recurrence_resumed",
        changed_fields=json.dumps({"resumed_at": str(user_today)}),
    )
    db.add(log)
    db.commit()
    db.refresh(rule)
    return _build_rule_response(rule)


def edit_recurring_task_with_scope(
    db: Session,
    task: Task,
    task_data: TaskUpdate,
    user_id: int,
    now_utc: Optional[datetime] = None,
) -> TaskResponse:
    """
    Handles editing recurring tasks across 3 explicit scopes:
    - this_occurrence: creates an exception override on a single occurrence.
    - entire_series: updates template + rule and regenerates future unmodified Pending occurrences.
    - this_and_future: caps old rule at pivot_date - 1 and creates a linked continuation task
      with series_root_id preserved so historical completions are never altered or lost.
    """
    ref = now_utc or utc_now_naive()
    rule = task.recurrence_rule
    if not rule:
        raise ValueError("Task does not have a recurrence rule.")

    scope = task_data.edit_scope or "entire_series"
    user_today = get_user_today(rule.timezone, ref)
    updates = task_data.model_dump(exclude_unset=True)

    # Validate category if changing
    if "category_id" in updates and updates["category_id"] is not None:
        cat = db.query(Category).filter(
            Category.id == updates["category_id"],
            Category.user_id == user_id,
        ).first()
        if not cat:
            raise ValueError("Invalid category or category does not belong to you.")

    if scope == "this_occurrence":
        occ = None
        if task_data.occurrence_id:
            occ = (
                db.query(TaskOccurrence)
                .filter(
                    TaskOccurrence.id == task_data.occurrence_id,
                    TaskOccurrence.task_id == task.id,
                    TaskOccurrence.user_id == user_id,
                )
                .first()
            )
        else:
            occ = (
                db.query(TaskOccurrence)
                .filter(
                    TaskOccurrence.recurrence_rule_id == rule.id,
                    TaskOccurrence.scheduled_date >= user_today,
                    TaskOccurrence.status != "Deleted",
                )
                .order_by(TaskOccurrence.scheduled_date.asc())
                .first()
            )
        if not occ:
            raise ValueError("Target occurrence not found for this_occurrence edit.")

        if "title" in updates and updates["title"]:
            occ.title_override = updates["title"].strip()
        if "description" in updates:
            occ.description_override = updates["description"]
        if "priority" in updates and updates["priority"]:
            occ.priority_override = updates["priority"]
        if "due_date" in updates and updates["due_date"]:
            occ.scheduled_date = updates["due_date"]
            occ.rescheduled_at = ref
        if "due_time" in updates:
            occ.scheduled_time = updates["due_time"]
        occ.scheduled_at_utc = local_date_time_to_utc(occ.scheduled_date, occ.scheduled_time, rule.timezone)
        occ.is_exception = True
        if "status" in updates and updates["status"]:
            occ.status = updates["status"]
            occ.completed_at = ref if updates["status"] == "Completed" else None

        db.commit()
        db.refresh(task)
        return build_task_response(db, task, sync_if_recurring=False, now_utc=ref)

    if scope == "this_and_future":
        pivot_date = user_today
        if task_data.occurrence_id:
            target_occ = (
                db.query(TaskOccurrence)
                .filter(TaskOccurrence.id == task_data.occurrence_id, TaskOccurrence.task_id == task.id)
                .first()
            )
            if target_occ:
                pivot_date = target_occ.scheduled_date

        # Close out old rule before pivot_date while preserving past completed/skipped/missed records
        cutoff = pivot_date - timedelta(days=1)
        if cutoff < rule.start_date:
            rule.status = "archived"
        else:
            rule.end_type = "on_date"
            rule.end_date = cutoff

        # Remove future uncompleted occurrences on old rule >= pivot_date
        future_to_prune = (
            db.query(TaskOccurrence)
            .filter(
                TaskOccurrence.recurrence_rule_id == rule.id,
                TaskOccurrence.scheduled_date >= pivot_date,
                TaskOccurrence.status.in_(["Pending", "InProgress", "Paused"]),
            )
            .all()
        )
        for focc in future_to_prune:
            db.delete(focc)

        # Create continuation task linked via series_root_id
        root_id = task.series_root_id or task.id
        if task.series_root_id is None:
            task.series_root_id = root_id

        new_title = updates.get("title", task.title)
        if new_title:
            new_title = new_title.strip()
        new_desc = updates.get("description", task.description)
        new_prio = updates.get("priority", task.priority)
        new_cat = updates.get("category_id", task.category_id)
        rec_cfg = task_data.recurrence
        new_tz = validate_timezone(
            (rec_cfg.timezone if rec_cfg else None) or updates.get("timezone") or rule.timezone
        )
        new_start = (rec_cfg.start_date if rec_cfg and rec_cfg.start_date else None) or updates.get("due_date") or pivot_date
        new_time = (
            rec_cfg.scheduled_time if rec_cfg and rec_cfg.scheduled_time is not None else updates.get("due_time", rule.scheduled_time)
        )

        new_task = Task(
            user_id=user_id,
            category_id=new_cat,
            title=new_title,
            description=new_desc,
            status="Pending",
            priority=new_prio,
            due_date=new_start,
            due_time=new_time,
            due_datetime=datetime.combine(new_start, new_time) if new_time else None,
            timezone=new_tz,
            is_recurring=True,
            series_root_id=root_id,
        )
        db.add(new_task)
        db.flush()

        # Copy template subtasks and tags
        for sub in task.subtasks or []:
            db.add(
                Subtask(
                    task_id=new_task.id,
                    user_id=user_id,
                    title=sub.title,
                    is_completed=False,
                    sort_order=sub.sort_order,
                )
            )
        for t in task.tags or []:
            db.execute(task_tags.insert().values(task_id=new_task.id, tag_id=t.id))

        if rec_cfg is None:
            rec_cfg = RecurrenceRuleConfig(
                frequency=rule.frequency,
                interval_value=rule.interval_value,
                interval_unit=rule.interval_unit,
                weekdays=parse_weekdays_mask(rule.weekdays_mask),
                month_day=rule.month_day,
                start_date=new_start,
                scheduled_time=new_time,
                timezone=new_tz,
                end_type=rule.end_type,
                end_date=rule.end_date,
                max_occurrences=rule.max_occurrences,
            )
        else:
            rec_cfg.start_date = new_start
            rec_cfg.timezone = new_tz

        new_rule = create_recurrence_rule_for_task(db, new_task, rec_cfg, user_id)
        db.flush()
        sync_rule_occurrences(db, new_rule, window_days=ROLLING_WINDOW_DAYS, now_utc=ref)

        db.commit()
        db.refresh(new_task)
        return build_task_response(db, new_task, sync_if_recurring=False, now_utc=ref)

    # Default: entire_series
    if "title" in updates and updates["title"]:
        task.title = updates["title"].strip()
    if "description" in updates:
        task.description = updates["description"]
    if "priority" in updates and updates["priority"]:
        task.priority = updates["priority"]
    if "category_id" in updates:
        task.category_id = updates["category_id"]

    if task_data.recurrence:
        cfg = task_data.recurrence
        new_tz = validate_timezone(cfg.timezone or rule.timezone)
        rule.frequency = cfg.frequency
        rule.interval_value = cfg.interval_value
        rule.interval_unit = cfg.interval_unit
        mask = serialize_weekdays_mask(cfg.weekdays)
        if cfg.frequency in ("weekly", "custom_days") and not mask:
            mask = str((cfg.start_date or rule.start_date).isoweekday())
        rule.weekdays_mask = mask
        rule.month_day = cfg.month_day or (
            (cfg.start_date or rule.start_date).day if cfg.frequency == "monthly" else None
        )
        if cfg.start_date:
            rule.start_date = cfg.start_date
        if cfg.scheduled_time is not None or "due_time" in updates:
            rule.scheduled_time = cfg.scheduled_time if cfg.scheduled_time is not None else updates.get("due_time")
        rule.timezone = new_tz
        rule.end_type = cfg.end_type
        rule.end_date = cfg.end_date
        rule.max_occurrences = cfg.max_occurrences
        task.timezone = new_tz
        task.due_time = rule.scheduled_time
    elif "due_time" in updates:
        rule.scheduled_time = updates["due_time"]
        task.due_time = updates["due_time"]

    # Prune future unmodified Pending/Paused occurrences so updated schedule regenerates cleanly
    future_unmodified = (
        db.query(TaskOccurrence)
        .filter(
            TaskOccurrence.recurrence_rule_id == rule.id,
            TaskOccurrence.scheduled_date >= user_today,
            TaskOccurrence.status.in_(["Pending", "InProgress", "Paused"]),
            TaskOccurrence.is_exception == False,
        )
        .all()
    )
    for focc in future_unmodified:
        db.delete(focc)

    db.flush()
    sync_rule_occurrences(db, rule, window_days=ROLLING_WINDOW_DAYS, now_utc=ref)
    db.commit()
    db.refresh(task)
    return build_task_response(db, task, sync_if_recurring=False, now_utc=ref)


def get_task_history(
    db: Session,
    task_id: int,
    user_id: int,
    period: str = "all",
    now_utc: Optional[datetime] = None,
) -> TaskHistoryResponse:
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == user_id, Task.deleted_at.is_(None)).first()
    if not task:
        raise ValueError("Task not found.")
    if not task.is_recurring or not task.recurrence_rule:
        raise ValueError("Task is not a recurring task.")

    ref = now_utc or utc_now_naive()
    rule = task.recurrence_rule
    sync_rule_occurrences(db, rule, window_days=ROLLING_WINDOW_DAYS, now_utc=ref)

    user_today = get_user_today(rule.timezone, ref)

    # Include linked series segments if task was split with "this_and_future"
    if task.series_root_id:
        series_tasks = (
            db.query(Task)
            .filter(Task.user_id == user_id, Task.series_root_id == task.series_root_id)
            .all()
        )
        task_ids = [t.id for t in series_tasks]
    else:
        task_ids = [task.id]

    all_occs = (
        db.query(TaskOccurrence)
        .filter(TaskOccurrence.task_id.in_(task_ids), TaskOccurrence.user_id == user_id)
        .order_by(TaskOccurrence.scheduled_date.desc(), TaskOccurrence.occurrence_index.desc())
        .all()
    )

    stats_raw = calculate_occurrence_stats(
        [{"scheduled_date": o.scheduled_date, "occurrence_index": o.occurrence_index, "status": o.status} for o in all_occs],
        user_today=user_today,
    )

    # Filter displayed list by requested period ('daily', 'weekly', 'monthly', 'all')
    if period == "daily":
        cutoff_start = user_today
        cutoff_end = user_today
        filtered_occs = [o for o in all_occs if cutoff_start <= o.scheduled_date <= cutoff_end]
    elif period == "weekly":
        cutoff_start = user_today - timedelta(days=6)
        cutoff_end = user_today + timedelta(days=7)
        filtered_occs = [o for o in all_occs if cutoff_start <= o.scheduled_date <= cutoff_end]
    elif period == "monthly":
        cutoff_start = user_today - timedelta(days=30)
        cutoff_end = user_today + timedelta(days=30)
        filtered_occs = [o for o in all_occs if cutoff_start <= o.scheduled_date <= cutoff_end]
    else:
        filtered_occs = all_occs

    template_subtasks = list(task.subtasks or [])
    occ_responses = [
        _to_occurrence_response(o, template_subtasks, user_today, ref)
        for o in filtered_occs
        if o.status != "Deleted"
    ]

    rule_resp = _build_rule_response(rule)
    return TaskHistoryResponse(
        task_id=task.id,
        task_title=task.title,
        recurrence_label=rule_resp.human_label,
        rule_status=rule.status,
        paused_until=rule.pause_until,
        period=period,
        stats=TaskHistoryStats(
            **stats_raw,
            skipped_policy_note="Skipped and Paused dates preserve streaks and are excluded from the completion percentage denominator.",
        ),
        occurrences=occ_responses,
    )
