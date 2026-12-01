from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.habit import Habit, HabitLog
from app.schemas.habit import (
    HabitCalendarDay,
    HabitCalendarResponse,
    HabitCreate,
    HabitDashboardResponse,
    HabitItemResponse,
    HabitLogRequest,
    HabitLogResponse,
    HabitStats,
    HabitUpdate,
)
from app.utils.recurrence import (
    format_human_readable_rule,
    generate_occurrence_dates,
    get_user_today,
    parse_weekdays_mask,
    serialize_weekdays_mask,
    utc_now_naive,
    validate_timezone,
)


def _get_scheduled_dates_for_habit(habit: Habit, up_to: date) -> set[date]:
    """Reuse shared Phase 1 recurrence calculator to determine scheduled dates for fixed-schedule habits."""
    if up_to < habit.start_date:
        return set()

    if habit.frequency_type == "weekly" and habit.target_days_per_week:
        # Flexible weekly goal: any date >= start_date can be logged
        return set()

    freq_map = {
        "daily": ("daily", 1, "day"),
        "weekdays": ("weekdays", 1, "day"),
        "weekends": ("weekends", 1, "day"),
        "custom_days": ("custom_days", 1, "week"),
        "weekly": ("weekly", 1, "week"),
        "interval": ("custom_interval", max(1, habit.interval_days), "day"),
    }
    freq, iv, unit = freq_map.get(habit.frequency_type, ("daily", 1, "day"))
    pairs = generate_occurrence_dates(
        frequency=freq,
        start_date=habit.start_date,
        window_end=up_to,
        interval_value=iv,
        interval_unit=unit,
        weekdays_mask=habit.weekdays_mask,
        max_cap=1500,
    )
    return {d for _, d in pairs}


def _schedule_label(habit: Habit) -> str:
    if habit.frequency_type == "weekly" and habit.target_days_per_week:
        return f"{habit.target_days_per_week} days per week"
    if habit.frequency_type == "interval":
        return format_human_readable_rule("custom_interval", interval_value=habit.interval_days, interval_unit="day")
    return format_human_readable_rule(
        frequency=habit.frequency_type,
        weekdays_mask=habit.weekdays_mask,
        start_date=habit.start_date,
    )


def compute_habit_stats(habit: Habit, logs: list[HabitLog], user_today: date) -> HabitStats:
    log_by_date = {l.log_date: l for l in logs}

    # Weekly window (Mon..Sun containing user_today)
    week_start = user_today - timedelta(days=user_today.isoweekday() - 1)
    week_end = week_start + timedelta(days=6)

    if habit.frequency_type == "weekly" and habit.target_days_per_week:
        weekly_target = habit.target_days_per_week
        weekly_completed = sum(
            1
            for l in logs
            if week_start <= l.log_date <= week_end and l.status == "Completed"
        )
        completed_count = sum(1 for l in logs if l.status == "Completed")
        skipped_count = sum(1 for l in logs if l.status == "Skipped")

        # Evaluate closed weeks since start_date's week up to last week + current week
        first_week_start = habit.start_date - timedelta(days=habit.start_date.isoweekday() - 1)
        curr_wk = first_week_start
        running = 0
        longest = 0
        missed_weeks = 0
        completed_weeks = 0
        week_outcomes: list[tuple[date, bool]] = []

        while curr_wk <= week_start:
            wk_end = curr_wk + timedelta(days=6)
            done_days = sum(
                1
                for d_offset in range(7)
                if (curr_wk + timedelta(days=d_offset)) in log_by_date
                and log_by_date[curr_wk + timedelta(days=d_offset)].status == "Completed"
            )
            met = done_days >= weekly_target
            is_current_open_week = curr_wk == week_start
            if met:
                completed_weeks += 1
                running += 1
                if running > longest:
                    longest = running
            elif not is_current_open_week:
                missed_weeks += 1
                running = 0
            week_outcomes.append((curr_wk, met))
            curr_wk += timedelta(days=7)

        # Current weekly streak
        current_streak = 0
        for wk_s, met in reversed(week_outcomes):
            if met:
                current_streak += 1
            elif wk_s == week_start:
                continue
            else:
                break

        denom = completed_weeks + missed_weeks
        rate = round((completed_weeks / denom) * 100, 1) if denom > 0 else (100.0 if weekly_completed >= weekly_target else 0.0)
        return HabitStats(
            completed_count=completed_count,
            missed_count=missed_weeks,
            skipped_count=skipped_count,
            completion_rate=rate,
            current_streak=current_streak,
            longest_streak=longest,
            weekly_completed=weekly_completed,
            weekly_target=weekly_target,
        )

    # Fixed-day scheduled habits
    sched_dates = sorted(_get_scheduled_dates_for_habit(habit, user_today))
    weekly_sched = [d for d in sched_dates if week_start <= d <= week_end]
    # Include full week scheduled count for weekly target display
    full_week_sched = sorted(_get_scheduled_dates_for_habit(habit, week_end))
    weekly_target = max(1, sum(1 for d in full_week_sched if week_start <= d <= week_end))
    weekly_completed = sum(
        1 for d in weekly_sched if d in log_by_date and log_by_date[d].status == "Completed"
    )

    completed_count = 0
    missed_count = 0
    skipped_count = 0
    running = 0
    longest = 0

    for d in sched_dates:
        l = log_by_date.get(d)
        if l and l.status == "Completed":
            completed_count += 1
            running += 1
            if running > longest:
                longest = running
        elif l and l.status == "Skipped":
            skipped_count += 1
            # Skipped is neutral
        elif d < user_today:
            if not habit.is_paused:
                missed_count += 1
                running = 0

    # Calculate current streak walking backwards across actual scheduled days
    current_streak = 0
    for d in reversed(sched_dates):
        l = log_by_date.get(d)
        if l and l.status == "Completed":
            current_streak += 1
        elif l and l.status == "Skipped":
            continue
        elif d == user_today:
            # Today not logged yet does not break yesterday's active streak
            continue
        else:
            break

    denom = completed_count + missed_count
    rate = round((completed_count / denom) * 100, 1) if denom > 0 else 0.0

    return HabitStats(
        completed_count=completed_count,
        missed_count=missed_count,
        skipped_count=skipped_count,
        completion_rate=rate,
        current_streak=current_streak,
        longest_streak=longest,
        weekly_completed=weekly_completed,
        weekly_target=weekly_target,
    )


def _to_habit_item(db: Session, habit: Habit, now_utc: Optional[datetime] = None) -> HabitItemResponse:
    ref = now_utc or utc_now_naive()
    user_today = get_user_today(habit.timezone, ref)

    if habit.is_paused and habit.paused_until is not None and user_today > habit.paused_until:
        habit.is_paused = False
        habit.paused_until = None
        db.commit()

    logs = list(habit.logs or [])
    today_log = next((l for l in logs if l.log_date == user_today), None)

    if habit.frequency_type == "weekly" and habit.target_days_per_week:
        is_sched_today = True
    else:
        sched_today_set = _get_scheduled_dates_for_habit(habit, user_today)
        is_sched_today = user_today in sched_today_set

    stats = compute_habit_stats(habit, logs, user_today)

    return HabitItemResponse(
        id=habit.id,
        user_id=habit.user_id,
        name=habit.name,
        description=habit.description,
        icon=habit.icon,
        color=habit.color,
        habit_type=habit.habit_type,
        target_value=habit.target_value,
        target_unit=habit.target_unit,
        frequency_type=habit.frequency_type,
        interval_days=habit.interval_days,
        weekdays=parse_weekdays_mask(habit.weekdays_mask),
        target_days_per_week=habit.target_days_per_week,
        schedule_label=_schedule_label(habit),
        start_date=habit.start_date,
        reminder_time=habit.reminder_time,
        timezone=habit.timezone,
        is_paused=habit.is_paused,
        paused_until=habit.paused_until,
        is_scheduled_today=is_sched_today,
        today_date=user_today,
        today_log=HabitLogResponse.model_validate(today_log) if today_log else None,
        stats=stats,
        created_at=habit.created_at,
        updated_at=habit.updated_at,
    )


def create_habit(db: Session, payload: HabitCreate, user_id: int) -> HabitItemResponse:
    tz = validate_timezone(payload.timezone)
    user_today = get_user_today(tz)
    start_d = payload.start_date or user_today
    mask = serialize_weekdays_mask(payload.weekdays)
    if payload.frequency_type == "custom_days" and not mask:
        mask = str(start_d.isoweekday())

    habit = Habit(
        user_id=user_id,
        name=payload.name.strip(),
        description=payload.description,
        icon=payload.icon or "✨",
        color=payload.color or "#6366f1",
        habit_type=payload.habit_type,
        target_value=1 if payload.habit_type == "boolean" else payload.target_value,
        target_unit=payload.target_unit,
        frequency_type=payload.frequency_type,
        interval_days=payload.interval_days,
        weekdays_mask=mask,
        target_days_per_week=payload.target_days_per_week,
        start_date=start_d,
        reminder_time=payload.reminder_time,
        timezone=tz,
    )
    db.add(habit)
    db.commit()
    db.refresh(habit)
    return _to_habit_item(db, habit)


def update_habit(db: Session, habit_id: int, payload: HabitUpdate, user_id: int) -> HabitItemResponse:
    habit = (
        db.query(Habit)
        .filter(Habit.id == habit_id, Habit.user_id == user_id, Habit.deleted_at.is_(None))
        .first()
    )
    if not habit:
        raise ValueError("Habit not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "timezone" in updates and updates["timezone"]:
        updates["timezone"] = validate_timezone(updates["timezone"])
    if "weekdays" in updates:
        habit.weekdays_mask = serialize_weekdays_mask(updates.pop("weekdays"))
    if "name" in updates and updates["name"]:
        updates["name"] = updates["name"].strip()

    for k, v in updates.items():
        setattr(habit, k, v)

    if habit.habit_type == "boolean":
        habit.target_value = 1

    # Notice: existing HabitLog.target_value_snapshot rows are untouched so past progress is never rewritten!
    db.commit()
    db.refresh(habit)
    return _to_habit_item(db, habit)


def log_habit_progress(
    db: Session,
    habit_id: int,
    payload: HabitLogRequest,
    user_id: int,
) -> HabitLogResponse:
    habit = (
        db.query(Habit)
        .filter(Habit.id == habit_id, Habit.user_id == user_id, Habit.deleted_at.is_(None))
        .with_for_update()
        .first()
    )
    if not habit:
        raise ValueError("Habit not found.")

    ref = utc_now_naive()
    user_today = get_user_today(habit.timezone, ref)
    target_date = payload.log_date or user_today

    existing = (
        db.query(HabitLog)
        .filter(HabitLog.habit_id == habit.id, HabitLog.log_date == target_date)
        .first()
    )

    if payload.status == "Pending":
        if existing:
            db.delete(existing)
            db.commit()
        return HabitLogResponse(
            id=0,
            habit_id=habit.id,
            user_id=user_id,
            log_date=target_date,
            status="Pending",
            logged_value=0,
            target_value_snapshot=habit.target_value,
            notes=None,
            completed_at=None,
        )

    if payload.status == "Skipped":
        new_status = "Skipped"
        val = 0
        comp_at = None
    elif habit.habit_type == "boolean":
        new_status = "Completed"
        val = 1
        comp_at = ref
    else:
        val = payload.logged_value if payload.logged_value is not None else habit.target_value
        if payload.status == "Completed" or val >= habit.target_value:
            new_status = "Completed"
            comp_at = ref
        elif val > 0:
            new_status = "Partial"
            comp_at = None
        else:
            new_status = "Missed"
            comp_at = None

    if existing:
        existing.logged_value = val
        existing.status = new_status
        # Preserve historical snapshot if date < today; update only if logging today with active target
        if target_date >= user_today:
            existing.target_value_snapshot = habit.target_value
            if new_status != "Skipped" and val >= existing.target_value_snapshot:
                existing.status = "Completed"
                existing.completed_at = existing.completed_at or ref
        existing.notes = payload.notes if payload.notes is not None else existing.notes
        if new_status != "Completed":
            existing.completed_at = None
        else:
            existing.completed_at = comp_at or existing.completed_at
        db.commit()
        db.refresh(existing)
        return HabitLogResponse.model_validate(existing)

    log_entry = HabitLog(
        habit_id=habit.id,
        user_id=user_id,
        log_date=target_date,
        status=new_status,
        logged_value=val,
        target_value_snapshot=habit.target_value,
        notes=payload.notes,
        completed_at=comp_at,
    )
    db.add(log_entry)
    try:
        db.commit()
        db.refresh(log_entry)
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(HabitLog)
            .filter(HabitLog.habit_id == habit.id, HabitLog.log_date == target_date)
            .first()
        )
        return HabitLogResponse.model_validate(existing)
    return HabitLogResponse.model_validate(log_entry)


def get_habit_dashboard(db: Session, user_id: int) -> HabitDashboardResponse:
    habits = (
        db.query(Habit)
        .filter(Habit.user_id == user_id, Habit.deleted_at.is_(None))
        .order_by(Habit.created_at.asc())
        .all()
    )
    ref = utc_now_naive()
    items = [_to_habit_item(db, h, now_utc=ref) for h in habits]

    active_items = [i for i in items if not i.is_paused]
    sched_today = [i for i in active_items if i.is_scheduled_today]
    done_today = [i for i in sched_today if i.today_log and i.today_log.status == "Completed"]
    best_streak = max([i.stats.current_streak for i in items], default=0)
    avg_rate = (
        round(sum(i.stats.completion_rate for i in active_items) / len(active_items), 1)
        if active_items
        else 0.0
    )
    today_date = items[0].today_date if items else get_user_today("UTC", ref)

    return HabitDashboardResponse(
        today_date=today_date,
        total_active_habits=len(active_items),
        scheduled_today_count=len(sched_today),
        completed_today_count=len(done_today),
        overall_completion_rate=avg_rate,
        best_current_streak=best_streak,
        habits=items,
    )


def get_habit_calendar(
    db: Session,
    habit_id: int,
    user_id: int,
    year: int,
    month: int,
) -> HabitCalendarResponse:
    habit = (
        db.query(Habit)
        .filter(Habit.id == habit_id, Habit.user_id == user_id, Habit.deleted_at.is_(None))
        .first()
    )
    if not habit:
        raise ValueError("Habit not found.")

    ref = utc_now_naive()
    user_today = get_user_today(habit.timezone, ref)
    logs = list(habit.logs or [])
    log_by_date = {l.log_date: l for l in logs}

    last_day = calendar.monthrange(year, month)[1]
    month_end = date(year, month, last_day)
    sched_set = _get_scheduled_dates_for_habit(habit, max(month_end, user_today))
    is_weekly_flex = habit.frequency_type == "weekly" and bool(habit.target_days_per_week)

    days: list[HabitCalendarDay] = []
    for d_num in range(1, last_day + 1):
        cur_d = date(year, month, d_num)
        log = log_by_date.get(cur_d)
        is_sched = (cur_d >= habit.start_date) if is_weekly_flex else (cur_d in sched_set)

        if log:
            st = log.status
            val = log.logged_value
            snap = log.target_value_snapshot
            notes = log.notes
        elif not is_sched:
            st = "Off"
            val = 0
            snap = habit.target_value
            notes = None
        elif habit.is_paused:
            st = "Paused"
            val = 0
            snap = habit.target_value
            notes = None
        elif cur_d < user_today and not is_weekly_flex:
            st = "Missed"
            val = 0
            snap = habit.target_value
            notes = None
        else:
            st = "Pending"
            val = 0
            snap = habit.target_value
            notes = None

        days.append(
            HabitCalendarDay(
                date=cur_d,
                scheduled=is_sched,
                status=st,
                logged_value=val,
                target_value_snapshot=snap,
                notes=notes,
            )
        )

    stats = compute_habit_stats(habit, logs, user_today)
    return HabitCalendarResponse(
        habit_id=habit.id,
        habit_name=habit.name,
        year=year,
        month=month,
        stats=stats,
        days=days,
        recent_logs=[HabitLogResponse.model_validate(l) for l in logs[:30]],
    )


def delete_habit(db: Session, habit_id: int, user_id: int) -> dict:
    habit = (
        db.query(Habit)
        .filter(Habit.id == habit_id, Habit.user_id == user_id, Habit.deleted_at.is_(None))
        .first()
    )
    if not habit:
        raise ValueError("Habit not found.")
    habit.deleted_at = utc_now_naive()
    db.commit()
    return {"message": f"Deleted habit '{habit.name}'."}
