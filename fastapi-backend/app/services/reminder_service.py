from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.habit import Habit, HabitLog
from app.models.notification import Notification
from app.models.recurrence import TaskOccurrence
from app.models.reminder import Reminder
from app.models.task import Task
from app.models.user_preference import UserPreference
from app.schemas.notification import NotificationResponse
from app.schemas.reminder import ReminderCreate, ReminderUpdate
from app.utils.recurrence import (
    get_user_today,
    get_zoneinfo,
    local_date_time_to_utc,
    utc_now_naive,
    validate_timezone,
)

PRESET_OFFSETS = {
    "at_time": 0,
    "10_min_before": 10,
    "30_min_before": 30,
    "1_hour_before": 60,
    "1_day_before": 1440,
}


def normalize_to_utc_naive(dt: datetime, tz_name: str) -> datetime:
    """Convert aware datetime or naive local datetime in tz_name into canonical naive UTC."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    tz = get_zoneinfo(tz_name)
    return dt.replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)


def create_reminder(db: Session, payload: ReminderCreate, user_id: int) -> Reminder:
    if payload.task_id is None and payload.habit_id is None:
        raise ValueError("Either task_id or habit_id must be provided.")

    tz = validate_timezone(payload.timezone or "UTC")
    task: Optional[Task] = None
    occ: Optional[TaskOccurrence] = None
    habit: Optional[Habit] = None

    if payload.task_id is not None:
        task = (
            db.query(Task)
            .filter(Task.id == payload.task_id, Task.user_id == user_id, Task.deleted_at.is_(None))
            .first()
        )
        if not task:
            raise ValueError("Task not found.")
        if payload.timezone == "UTC" and task.timezone:
            tz = validate_timezone(task.timezone)

        if payload.occurrence_id is not None:
            occ = (
                db.query(TaskOccurrence)
                .filter(
                    TaskOccurrence.id == payload.occurrence_id,
                    TaskOccurrence.task_id == task.id,
                    TaskOccurrence.user_id == user_id,
                    TaskOccurrence.status != "Deleted",
                )
                .first()
            )
            if not occ:
                raise ValueError("Task occurrence not found.")

    if payload.habit_id is not None:
        habit = (
            db.query(Habit)
            .filter(Habit.id == payload.habit_id, Habit.user_id == user_id, Habit.deleted_at.is_(None))
            .first()
        )
        if not habit:
            raise ValueError("Habit not found.")
        if payload.timezone == "UTC" and habit.timezone:
            tz = validate_timezone(habit.timezone)

    offset_mins: Optional[int] = PRESET_OFFSETS.get(payload.preset_type)

    if payload.preset_type == "custom":
        if payload.remind_at is None:
            raise ValueError("remind_at is required for custom reminders.")
        remind_utc = normalize_to_utc_naive(payload.remind_at, tz)
    else:
        # Compute base deadline UTC from occurrence, task, or habit
        if occ is not None:
            base_utc = occ.scheduled_at_utc or local_date_time_to_utc(
                occ.scheduled_date, occ.scheduled_time or time(9, 0), tz
            )
        elif task is not None:
            if not task.due_date:
                raise ValueError("Task must have a due_date to use preset reminders.")
            base_utc = local_date_time_to_utc(task.due_date, task.due_time or time(9, 0), tz)
        elif habit is not None:
            user_today = get_user_today(tz)
            base_utc = local_date_time_to_utc(user_today, habit.reminder_time or time(9, 0), tz)
        else:
            base_utc = None

        if base_utc is None:
            raise ValueError("Unable to compute reminder timestamp for preset.")
        remind_utc = base_utc - timedelta(minutes=offset_mins or 0)

    proc_key = (
        f"u{user_id}_t{payload.task_id or 0}_o{payload.occurrence_id or 0}_h{payload.habit_id or 0}"
        f"_{payload.preset_type}_{remind_utc.strftime('%Y%m%d%H%M')}"
    )
    existing = (
        db.query(Reminder)
        .filter(Reminder.processing_key == proc_key, Reminder.status == "Pending")
        .first()
    )
    if existing:
        return existing

    # Check if stale key exists on triggered/cancelled -> allow creating fresh key with microsecond suffix
    collision = db.query(Reminder).filter(Reminder.processing_key == proc_key).first()
    if collision:
        proc_key = f"{proc_key}_{int(utc_now_naive().timestamp())}"

    reminder = Reminder(
        user_id=user_id,
        task_id=payload.task_id,
        occurrence_id=payload.occurrence_id,
        habit_id=payload.habit_id,
        remind_at=remind_utc,
        preset_type=payload.preset_type,
        offset_minutes=offset_mins,
        recurrence_enabled=bool(payload.recurrence_enabled),
        timezone=tz,
        processing_key=proc_key,
        status="Pending",
    )
    db.add(reminder)
    db.commit()
    db.refresh(reminder)
    return reminder


def snooze_reminder(db: Session, reminder_id: int, user_id: int, minutes: int) -> Reminder:
    rem = (
        db.query(Reminder)
        .filter(Reminder.id == reminder_id, Reminder.user_id == user_id)
        .first()
    )
    if not rem:
        raise ValueError("Reminder not found.")
    if rem.status == "Cancelled":
        raise ValueError("Cannot snooze a cancelled reminder.")

    now_utc = utc_now_naive()
    target = now_utc + timedelta(minutes=minutes)
    rem.remind_at = target
    rem.snoozed_until = target
    rem.snooze_count = (rem.snooze_count or 0) + 1
    rem.status = "Pending"
    rem.triggered_at = None
    db.commit()
    db.refresh(rem)
    return rem


def update_reminder(db: Session, reminder_id: int, user_id: int, payload: ReminderUpdate) -> Reminder:
    rem = (
        db.query(Reminder)
        .filter(Reminder.id == reminder_id, Reminder.user_id == user_id)
        .first()
    )
    if not rem:
        raise ValueError("Reminder not found.")

    tz = validate_timezone(payload.timezone or rem.timezone or "UTC")
    if payload.timezone:
        rem.timezone = tz
    if payload.remind_at is not None:
        rem.remind_at = normalize_to_utc_naive(payload.remind_at, tz)
        rem.snoozed_until = None
        if rem.status == "Triggered":
            rem.status = "Pending"
            rem.triggered_at = None
    if payload.preset_type is not None:
        rem.preset_type = payload.preset_type
        rem.offset_minutes = PRESET_OFFSETS.get(payload.preset_type)
    if payload.recurrence_enabled is not None:
        rem.recurrence_enabled = payload.recurrence_enabled
    if payload.status is not None:
        rem.status = payload.status

    db.commit()
    db.refresh(rem)
    return rem


def _schedule_next_recurring_reminder(db: Session, rem: Reminder, task: Task) -> None:
    if not rem.recurrence_enabled or not task.is_recurring or not task.recurrence_rule:
        return
    rule = task.recurrence_rule
    if rule.status != "active":
        return

    current_date = get_user_today(rem.timezone, rem.remind_at)
    if rem.occurrence_id:
        curr_occ = db.query(TaskOccurrence).filter(TaskOccurrence.id == rem.occurrence_id).first()
        if curr_occ:
            current_date = curr_occ.scheduled_date

    next_occ = (
        db.query(TaskOccurrence)
        .filter(
            TaskOccurrence.recurrence_rule_id == rule.id,
            TaskOccurrence.scheduled_date > current_date,
            TaskOccurrence.status.in_(["Pending", "InProgress"]),
            TaskOccurrence.deleted_at.is_(None),
        )
        .order_by(TaskOccurrence.scheduled_date.asc())
        .first()
    )
    if not next_occ:
        return

    base_utc = next_occ.scheduled_at_utc or local_date_time_to_utc(
        next_occ.scheduled_date, next_occ.scheduled_time or time(9, 0), rem.timezone
    )
    if base_utc is None:
        return

    offset = rem.offset_minutes or 0
    next_remind_utc = base_utc - timedelta(minutes=offset)
    proc_key = (
        f"u{rem.user_id}_t{task.id}_o{next_occ.id}_h0"
        f"_{rem.preset_type}_{next_remind_utc.strftime('%Y%m%d%H%M')}"
    )
    exists = db.query(Reminder).filter(Reminder.processing_key == proc_key).first()
    if exists:
        return

    db.add(
        Reminder(
            user_id=rem.user_id,
            task_id=task.id,
            occurrence_id=next_occ.id,
            remind_at=next_remind_utc,
            preset_type=rem.preset_type,
            offset_minutes=rem.offset_minutes,
            recurrence_enabled=True,
            timezone=rem.timezone,
            processing_key=proc_key,
            status="Pending",
        )
    )


def process_due_reminders(db: Session, user_id: int) -> dict:
    """
    Idempotent, transaction-safe catch-up & trigger processor for due reminders.
    Guards against:
    - Trashed tasks/habits
    - Completed tasks or completed/skipped/paused occurrences
    - Disabled user notification preferences
    - Concurrent duplicate notification creation via atomic UPDATE claim + dedup_key
    """
    now_utc = utc_now_naive()
    pref = db.query(UserPreference).filter(UserPreference.user_id == user_id).first()
    notifications_enabled = pref.notifications_enabled if pref else True

    due_list = (
        db.query(Reminder)
        .filter(
            Reminder.user_id == user_id,
            Reminder.status == "Pending",
            Reminder.remind_at <= now_utc,
        )
        .order_by(Reminder.remind_at.asc())
        .all()
    )

    triggered_notifs: list[Notification] = []

    for rem in due_list:
        task: Optional[Task] = None
        occ: Optional[TaskOccurrence] = None
        habit: Optional[Habit] = None

        should_cancel = False
        notif_title = "Planova Reminder"
        notif_msg = "You have a scheduled reminder."

        if rem.task_id is not None:
            task = db.query(Task).filter(Task.id == rem.task_id, Task.user_id == user_id).first()
            if not task or task.deleted_at is not None:
                should_cancel = True
            elif rem.occurrence_id is not None:
                occ = db.query(TaskOccurrence).filter(TaskOccurrence.id == rem.occurrence_id).first()
                if (
                    not occ
                    or occ.deleted_at is not None
                    or occ.status in ("Completed", "Skipped", "Paused", "Deleted")
                ):
                    should_cancel = True
                elif task.recurrence_rule and task.recurrence_rule.status == "paused":
                    should_cancel = True
            elif task.is_recurring and task.recurrence_rule and task.recurrence_rule.status == "paused":
                should_cancel = True
            elif not task.is_recurring and task.status == "Completed":
                should_cancel = True

            if task and not should_cancel:
                title_text = (occ.title_override if occ and occ.title_override else task.title)
                is_catchup = (now_utc - rem.remind_at) > timedelta(minutes=2)
                notif_title = f"Reminder: {title_text}"
                notif_msg = (
                    f"{'Overdue reminder catch-up' if is_catchup else 'Scheduled reminder'} for '{title_text}' "
                    f"(Priority: {task.priority})."
                )

        elif rem.habit_id is not None:
            habit = db.query(Habit).filter(Habit.id == rem.habit_id, Habit.user_id == user_id).first()
            if not habit or habit.deleted_at is not None or habit.is_paused:
                should_cancel = True
            else:
                today_d = get_user_today(habit.timezone, now_utc)
                h_log = (
                    db.query(HabitLog)
                    .filter(HabitLog.habit_id == habit.id, HabitLog.log_date == today_d)
                    .first()
                )
                if h_log and h_log.status in ("Completed", "Skipped"):
                    should_cancel = True
                else:
                    notif_title = f"Habit Reminder: {habit.name}"
                    notif_msg = f"Time for your habit '{habit.name}' ({habit.schedule_label if hasattr(habit, 'schedule_label') else habit.frequency_type})."

        if should_cancel:
            db.execute(
                update(Reminder)
                .where(Reminder.id == rem.id, Reminder.status == "Pending")
                .values(status="Cancelled")
            )
            db.commit()
            continue

        # Atomic claim: only ONE concurrent worker/tab can win this UPDATE
        claim = db.execute(
            update(Reminder)
            .where(Reminder.id == rem.id, Reminder.status == "Pending")
            .values(status="Triggered", triggered_at=now_utc)
        )
        if claim.rowcount != 1:
            db.rollback()
            continue

        if not notifications_enabled:
            if task and rem.recurrence_enabled:
                _schedule_next_recurring_reminder(db, rem, task)
            db.commit()
            continue

        dedup_key = f"rem_{rem.id}_s{rem.snooze_count or 0}"
        notif = Notification(
            user_id=user_id,
            task_id=rem.task_id,
            habit_id=rem.habit_id,
            reminder_id=rem.id,
            type="reminder",
            title=notif_title[:150],
            message=notif_msg,
            dedup_key=dedup_key,
            is_read=False,
        )
        try:
            with db.begin_nested():
                db.add(notif)
                db.flush()
            triggered_notifs.append(notif)
        except IntegrityError:
            pass

        if task and rem.recurrence_enabled:
            _schedule_next_recurring_reminder(db, rem, task)

        db.commit()

    for n in triggered_notifs:
        db.refresh(n)

    return {
        "triggered_count": len(triggered_notifs),
        "triggered_notifications": [NotificationResponse.model_validate(n) for n in triggered_notifs],
    }
