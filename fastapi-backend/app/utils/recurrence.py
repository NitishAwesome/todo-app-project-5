from __future__ import annotations

import calendar
from datetime import date, time, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Iterable

VALID_FREQUENCIES = (
    "daily",
    "weekdays",
    "weekends",
    "weekly",
    "custom_days",
    "monthly",
    "yearly",
    "custom_interval",
)

VALID_INTERVAL_UNITS = ("day", "week", "month", "year")
VALID_END_TYPES = ("never", "on_date", "after_count")

WEEKDAY_SHORT_NAMES = {
    1: "Mon",
    2: "Tue",
    3: "Wed",
    4: "Thu",
    5: "Fri",
    6: "Sat",
    7: "Sun",
}

WEEKDAY_FULL_NAMES = {
    1: "Monday",
    2: "Tuesday",
    3: "Wednesday",
    4: "Thursday",
    5: "Friday",
    6: "Saturday",
    7: "Sunday",
}


def utc_now_naive() -> datetime:
    """Return current UTC datetime without tzinfo for consistent MySQL DATETIME storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def validate_timezone(tz_name: str | None) -> str:
    """Validate an IANA timezone string and return a safe timezone name."""
    candidate = (tz_name or "UTC").strip() or "UTC"
    try:
        ZoneInfo(candidate)
        return candidate
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unsupported timezone: '{candidate}'") from exc


def get_zoneinfo(tz_name: str | None) -> ZoneInfo:
    """Return ZoneInfo safely, falling back to UTC if tz_name is invalid/empty."""
    candidate = (tz_name or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def get_user_today(tz_name: str | None = "UTC", now_utc: datetime | None = None) -> date:
    """Return today's local date in the specified IANA timezone."""
    tz = get_zoneinfo(tz_name)
    ref = now_utc or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return ref.astimezone(tz).date()


def local_date_time_to_utc(
    local_date: date,
    local_time: time | None,
    tz_name: str | None = "UTC",
) -> datetime | None:
    """
    Convert a scheduled local date + optional local time in tz_name into naive UTC DATETIME.
    Handles DST spring-forward gaps and fall-back folds safely without raising errors.
    """
    if local_time is None:
        return None
    tz = get_zoneinfo(tz_name)
    naive_dt = datetime.combine(local_date, local_time)
    aware_dt = naive_dt.replace(tzinfo=tz, fold=0)
    # Check for DST nonexistent gap (spring forward): round-tripping through UTC shifts local time
    utc_candidate = aware_dt.astimezone(timezone.utc)
    roundtrip = utc_candidate.astimezone(tz).replace(tzinfo=None)
    if roundtrip != naive_dt:
        # Advance forward into valid wall time (usually +1 hour)
        utc_candidate = aware_dt.replace(fold=1).astimezone(timezone.utc)
    return utc_candidate.replace(tzinfo=None)


def parse_weekdays_mask(mask: str | None) -> list[int]:
    """Parse comma-separated ISO weekdays ('1'..'7') into a sorted unique list."""
    if not mask:
        return []
    days: set[int] = set()
    for part in str(mask).split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        val = int(cleaned)
        if 1 <= val <= 7:
            days.add(val)
    return sorted(days)


def serialize_weekdays_mask(days: Iterable[int] | None) -> str | None:
    """Serialize ISO weekdays (1..7) to sorted comma-separated string."""
    if not days:
        return None
    clean = sorted({int(d) for d in days if 1 <= int(d) <= 7})
    return ",".join(str(d) for d in clean) if clean else None


def add_months_clamped(anchor: date, months_to_add: int, preferred_day: int | None = None) -> date:
    """
    Add N calendar months to anchor date, clamping day to the target month's last valid day.
    For example: Jan 31 + 1 month -> Feb 28 (or Feb 29 on leap years), + 2 months -> Mar 31.
    """
    total_months = (anchor.year * 12 + (anchor.month - 1)) + months_to_add
    target_year = total_months // 12
    target_month = (total_months % 12) + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    desired_day = preferred_day if preferred_day is not None else anchor.day
    clamped_day = min(max(1, desired_day), last_day)
    return date(target_year, target_month, clamped_day)


def add_years_clamped(anchor_month: int, anchor_day: int, target_year: int) -> date:
    """Compute a yearly occurrence in target_year, clamping Feb 29 -> Feb 28 in non-leap years."""
    last_day = calendar.monthrange(target_year, anchor_month)[1]
    return date(target_year, anchor_month, min(anchor_day, last_day))


def generate_occurrence_dates(
    frequency: str,
    start_date: date,
    window_end: date,
    interval_value: int = 1,
    interval_unit: str = "day",
    weekdays_mask: str | None = None,
    month_day: int | None = None,
    end_type: str = "never",
    end_date: date | None = None,
    max_occurrences: int | None = None,
    max_cap: int = 400,
) -> list[tuple[int, date]]:
    """
    Deterministically generate (1-based occurrence_index, occurrence_date) tuples from start_date
    up to window_end (inclusive), respecting end_type, end_date, and max_occurrences.
    Bounded by max_cap to guarantee no runaway infinite generation.
    """
    if frequency not in VALID_FREQUENCIES:
        raise ValueError(f"Unsupported recurrence frequency: '{frequency}'")

    interval = max(1, int(interval_value or 1))
    effective_end = window_end
    if end_type == "on_date" and end_date is not None:
        effective_end = min(window_end, end_date)

    if effective_end < start_date:
        return []

    limit = max_cap
    if end_type == "after_count" and max_occurrences is not None:
        limit = min(max_cap, max(1, int(max_occurrences)))

    results: list[tuple[int, date]] = []

    if frequency == "daily" or (frequency == "custom_interval" and interval_unit == "day"):
        step_days = 1 if frequency == "daily" else interval
        current = start_date
        idx = 1
        while current <= effective_end and len(results) < limit:
            results.append((idx, current))
            idx += 1
            current = current + timedelta(days=step_days)
        return results

    if frequency == "weekdays":
        current = start_date
        idx = 1
        while current <= effective_end and len(results) < limit:
            if current.isoweekday() <= 5:
                results.append((idx, current))
                idx += 1
            current = current + timedelta(days=1)
        return results

    if frequency == "weekends":
        current = start_date
        idx = 1
        while current <= effective_end and len(results) < limit:
            if current.isoweekday() >= 6:
                results.append((idx, current))
                idx += 1
            current = current + timedelta(days=1)
        return results

    if frequency in ("weekly", "custom_days") or (
        frequency == "custom_interval" and interval_unit == "week"
    ):
        selected_days = parse_weekdays_mask(weekdays_mask)
        if not selected_days:
            selected_days = [start_date.isoweekday()]
        step_weeks = interval if frequency in ("weekly", "custom_days", "custom_interval") else 1

        # Anchor week starts on Monday of start_date's week
        anchor_monday = start_date - timedelta(days=start_date.isoweekday() - 1)
        week_idx = 0
        occ_idx = 1
        while len(results) < limit:
            week_monday = anchor_monday + timedelta(weeks=week_idx * step_weeks)
            if week_monday > effective_end:
                break
            for iso_day in selected_days:
                candidate = week_monday + timedelta(days=iso_day - 1)
                if candidate < start_date:
                    continue
                if candidate > effective_end:
                    break
                results.append((occ_idx, candidate))
                occ_idx += 1
                if len(results) >= limit:
                    break
            week_idx += 1
        return results

    if frequency == "monthly" or (frequency == "custom_interval" and interval_unit == "month"):
        preferred_day = month_day if month_day is not None else start_date.day
        month_step = 0
        occ_idx = 1
        while len(results) < limit:
            candidate = add_months_clamped(start_date, month_step * interval, preferred_day)
            if candidate > effective_end:
                break
            if candidate >= start_date:
                results.append((occ_idx, candidate))
                occ_idx += 1
            month_step += 1
        return results

    if frequency == "yearly" or (frequency == "custom_interval" and interval_unit == "year"):
        year_step = 0
        occ_idx = 1
        while len(results) < limit:
            target_year = start_date.year + (year_step * interval)
            candidate = add_years_clamped(start_date.month, start_date.day, target_year)
            if candidate > effective_end:
                break
            if candidate >= start_date:
                results.append((occ_idx, candidate))
                occ_idx += 1
            year_step += 1
        return results

    return results


def format_time_12h(t: time | None) -> str:
    """Format a time object cleanly (e.g. '8:00 PM')."""
    if t is None:
        return ""
    hour = t.hour
    minute = t.minute
    suffix = "AM" if hour < 12 else "PM"
    display_hour = hour % 12 or 12
    return f"{display_hour}:{minute:02d} {suffix}"


def format_human_readable_rule(
    frequency: str,
    interval_value: int = 1,
    interval_unit: str = "day",
    weekdays_mask: str | None = None,
    month_day: int | None = None,
    start_date: date | None = None,
    scheduled_time: time | None = None,
) -> str:
    """Generate a concise human-readable recurrence summary for UI badges."""
    interval = max(1, int(interval_value or 1))
    time_part = f" at {format_time_12h(scheduled_time)}" if scheduled_time else ""
    days = parse_weekdays_mask(weekdays_mask)

    if frequency == "daily":
        base = "Every day"
    elif frequency == "weekdays":
        base = "Every weekday (Mon–Fri)"
    elif frequency == "weekends":
        base = "Every weekend (Sat–Sun)"
    elif frequency == "weekly":
        if days:
            names = ", ".join(WEEKDAY_FULL_NAMES[d] if len(days) == 1 else WEEKDAY_SHORT_NAMES[d] for d in days)
            base = f"Every {names}" if interval == 1 else f"Every {interval} weeks on {names}"
        elif start_date:
            base = f"Every {WEEKDAY_FULL_NAMES[start_date.isoweekday()]}" if interval == 1 else f"Every {interval} weeks"
        else:
            base = "Every week" if interval == 1 else f"Every {interval} weeks"
    elif frequency == "custom_days":
        if days:
            names = ", ".join(WEEKDAY_SHORT_NAMES[d] for d in days)
            base = f"Every {names}" if interval == 1 else f"Every {interval} weeks ({names})"
        else:
            base = "Selected days"
    elif frequency == "monthly":
        day_num = month_day or (start_date.day if start_date else 1)
        base = f"Monthly on day {day_num}" if interval == 1 else f"Every {interval} months on day {day_num}"
    elif frequency == "yearly":
        if start_date:
            base = f"Yearly on {start_date.strftime('%b')} {start_date.day}"
        else:
            base = "Every year"
    elif frequency == "custom_interval":
        unit_label = interval_unit + ("s" if interval > 1 else "")
        if interval_unit == "week" and days:
            names = ", ".join(WEEKDAY_SHORT_NAMES[d] for d in days)
            base = f"Every {interval} {unit_label} ({names})"
        else:
            base = f"Every {interval} {unit_label}"
    else:
        base = "Repeats"

    return f"{base}{time_part}"


def calculate_occurrence_stats(
    occurrences: list[dict],
    user_today: date,
) -> dict:
    """
    Calculate real completion statistics & streaks from stored occurrence records.

    Policy on Skipped / Paused / Future occurrences:
    - Completed: increments completed_count, increments current_streak & longest_streak, counts in denominator.
    - Missed: past occurrence not completed/skipped; breaks current_streak, counts in denominator.
    - Skipped & Paused: neutral/excused — does NOT break current_streak and is EXCLUDED from
      the completion_rate denominator: completion_rate = completed / (completed + missed).
    - Future Pending (scheduled_date > user_today): never counts as missed and never breaks streaks.
    - Today's Pending (scheduled_date == user_today): still actionable today, so does not break a
      streak accumulated through yesterday.
    """
    completed_count = 0
    missed_count = 0
    skipped_count = 0
    paused_count = 0
    pending_count = 0

    # Sort chronologically by scheduled_date ascending, then occurrence_index
    ordered = sorted(
        occurrences,
        key=lambda o: (o["scheduled_date"], o.get("occurrence_index", 0)),
    )

    longest_streak = 0
    running_streak = 0

    for occ in ordered:
        status = occ["status"]
        sched_date = occ["scheduled_date"]

        if status == "Deleted":
            continue

        if status == "Completed":
            completed_count += 1
            running_streak += 1
            if running_streak > longest_streak:
                longest_streak = running_streak
        elif status == "Missed":
            missed_count += 1
            running_streak = 0
        elif status == "Skipped":
            skipped_count += 1
            # Neutral: does not increment or reset streak
        elif status == "Paused":
            paused_count += 1
            # Neutral: does not increment or reset streak
        elif status in ("Pending", "InProgress"):
            pending_count += 1
            # Only past pending occurrences that weren't synced yet break streaks if < user_today
            if sched_date < user_today:
                missed_count += 1
                running_streak = 0

    # For current_streak: check from most recent actionable/resolved occurrence backwards
    current_streak = 0
    for occ in reversed(ordered):
        status = occ["status"]
        sched_date = occ["scheduled_date"]
        if status == "Deleted":
            continue
        if status == "Completed":
            current_streak += 1
        elif status in ("Skipped", "Paused"):
            # Excused / neutral — bridge across
            continue
        elif status in ("Pending", "InProgress") and sched_date >= user_today:
            # Today's or future pending hasn't been missed yet
            continue
        else:
            # Missed or past uncompleted stops the current streak
            break

    denom = completed_count + missed_count
    completion_rate = round((completed_count / denom) * 100, 1) if denom > 0 else 0.0

    return {
        "total_scheduled": completed_count + missed_count + skipped_count + paused_count + pending_count,
        "completed_count": completed_count,
        "missed_count": missed_count,
        "skipped_count": skipped_count,
        "paused_count": paused_count,
        "pending_count": pending_count,
        "completion_rate": completion_rate,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
    }
