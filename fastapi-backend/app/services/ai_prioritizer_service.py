"""
AI Smart Task Prioritizer Service for Planova.

Uses deterministic server-side scoring across overdue duration, deadline
proximity, priority weight, incomplete subtasks/workload, and task status so
critical ranking rules can never be overridden by arbitrary LLM numbers.
Supports both single-provider prioritization (`prioritize_user_tasks`) and
concurrent side-by-side Gemini vs Groq comparison (`compare_user_tasks`).
"""

from concurrent.futures import ThreadPoolExecutor
import json
import time
from datetime import date, datetime, time as dt_time, timezone
from typing import Any
from zoneinfo import ZoneInfo
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.ai_config import AIConfig, AIProviderName, get_ai_config
from app.models.category import Category
from app.models.task import Task
from app.models.user import User
from app.models.user_preference import UserPreference
from app.schemas.ai_prioritizer import (
    AICompareResponse,
    AIPrioritizeResponse,
    AIProviderComparisonResult,
    AIProviderExplanationItem,
    AIProviderRawOutput,
    LiveQualityMetrics,
    PrioritizedTaskItem,
    ProviderBenchmarkReference,
    WorkloadSummary,
)
from app.services import team_task_service
from app.services.ai_providers import (
    AIProviderError,
    AIRateLimitError,
    AIResponseValidationError,
    get_ai_provider_adapter,
)

PRIORITY_WEIGHTS: dict[str, float] = {
    "High": 24.0,
    "Medium": 13.0,
    "Low": 4.0,
}

STATUS_WEIGHTS: dict[str, float] = {
    "InProgress": 1.2,
    "Pending": 0.0,
}

# Documented historical evaluation metrics recorded in AI_PROVIDER_COMPARISON.md (2026-11-27)
DOCUMENTED_BENCHMARKS: dict[AIProviderName, ProviderBenchmarkReference] = {
    "gemini": ProviderBenchmarkReference(
        source="AI_PROVIDER_COMPARISON.md (2026-11-27)",
        accuracy_rating=5,
        clarity_rating=5,
        scale_max=5,
        benchmark_avg_sec=1.9677,
    ),
    "groq": ProviderBenchmarkReference(
        source="AI_PROVIDER_COMPARISON.md (2026-11-27)",
        accuracy_rating=4,
        clarity_rating=4,
        scale_max=5,
        benchmark_avg_sec=1.541,
    ),
}

PROVIDER_LABELS: dict[AIProviderName, str] = {
    "gemini": "Google Gemini",
    "groq": "Groq",
}


def _resolve_user_now(tz_name: str) -> tuple[datetime, str]:
    """Return current local-aware datetime in user's timezone, falling back to UTC."""
    clean_tz = (tz_name or "UTC").strip() or "UTC"
    try:
        tz = ZoneInfo(clean_tz)
        return datetime.now(tz), clean_tz
    except Exception:
        return datetime.now(timezone.utc), "UTC"


def _compute_deadline_metrics(
    due_date: date | None,
    due_time: dt_time | None,
    now_dt: datetime,
) -> tuple[str | None, bool, bool, bool, float | None, float]:
    """
    Compute deadline warning, urgency flags, exact overdue days, and deterministic
    deadline score (0..65) monotonically increasing with overdue duration.
    """
    if not due_date:
        return None, False, False, False, None, 0.0

    today = now_dt.date()
    days_diff = (due_date - today).days
    time_suffix = f" at {str(due_time)[:5]}" if due_time else ""

    if days_diff < 0:
        calendar_overdue = float(abs(days_diff))
        if due_time:
            due_dt = datetime.combine(due_date, due_time, tzinfo=now_dt.tzinfo)
            exact_days = max(0.05, (now_dt - due_dt).total_seconds() / 86400.0)
        else:
            exact_days = calendar_overdue

        overdue_days = round(exact_days, 2)
        unit = "day" if int(calendar_overdue) == 1 else "days"
        warning = f"Overdue by {int(calendar_overdue)} {unit}{time_suffix}"

        if exact_days < 1.0:
            deadline_score = 40.0 + 4.0 * exact_days
        elif exact_days <= 10.0:
            deadline_score = 44.0 + (exact_days - 1.0) * 2.1
        else:
            deadline_score = 62.9 + min(2.1, (exact_days - 10.0) * 0.21)

        return warning, True, False, False, overdue_days, round(deadline_score, 3)

    due_time_eff = due_time or dt_time(23, 59, 59)
    due_dt_local = datetime.combine(due_date, due_time_eff, tzinfo=now_dt.tzinfo)
    delta_hours = (due_dt_local - now_dt).total_seconds() / 3600.0

    if days_diff == 0:
        if due_time and delta_hours < 0:
            exact_days = max(0.02, abs(delta_hours) / 24.0)
            deadline_score = 40.0 + min(4.0, 4.0 * exact_days)
            return f"Overdue today{time_suffix}", True, True, False, round(exact_days, 2), round(deadline_score, 3)

        clamped_hours = max(0.0, min(24.0, delta_hours))
        deadline_score = 34.0 + 6.5 * ((24.0 - clamped_hours) / 24.0)
        return f"Due Today{time_suffix}", False, True, False, None, round(deadline_score, 3)

    if days_diff == 1:
        clamped_hours = max(24.0, min(48.0, delta_hours))
        deadline_score = 24.0 + 5.0 * ((48.0 - clamped_hours) / 24.0)
        return f"Due Tomorrow{time_suffix}", False, False, True, None, round(deadline_score, 3)

    if days_diff <= 2:
        clamped_hours = max(48.0, min(72.0, delta_hours))
        deadline_score = 17.0 + 3.0 * ((72.0 - clamped_hours) / 24.0)
        return f"Due in {days_diff} days{time_suffix}", False, False, True, None, round(deadline_score, 3)

    if days_diff <= 7:
        deadline_score = 10.0 + 6.0 * ((7.0 - days_diff) / 5.0)
        return None, False, False, False, None, round(deadline_score, 3)

    deadline_score = 4.0 + 7.5 * max(0.0, 1.0 - min(1.0, (days_diff - 7.0) / 30.0))
    return None, False, False, False, None, round(deadline_score, 3)


def _compute_workload_score(
    incomplete_subtasks: int,
    total_subtasks: int,
    is_urgent_or_overdue: bool,
    progress_percent: int | None = None,
    has_blocker: bool = False,
) -> float:
    """Compute bounded workload score (0..5.0) from subtasks/checklists, progress, and blockers."""
    subtask_load = min(3.0, incomplete_subtasks * 0.6)
    early_start_bonus = 0.8 if (incomplete_subtasks >= 3 and is_urgent_or_overdue) else 0.0

    subtask_ratio = 0.0
    if total_subtasks > 0 and incomplete_subtasks > 0:
        completed = total_subtasks - incomplete_subtasks
        if completed > 0:
            subtask_ratio = completed / total_subtasks

    assign_ratio = 0.0
    if progress_percent is not None and 0 < progress_percent < 100:
        assign_ratio = progress_percent / 100.0

    effective_ratio = max(subtask_ratio, assign_ratio)
    progress_bonus = 1.2 * effective_ratio if effective_ratio > 0 else 0.0
    blocker_weight = 0.5 if has_blocker else 0.0
    return round(min(5.0, subtask_load + early_start_bonus + progress_bonus + blocker_weight), 3)


def _extract_checklist_counts(
    checklist_state: Any,
    task_checklist: Any,
) -> tuple[int, int, list[str]]:
    """Extract total checklist count, remaining count, and remaining labels for an assignment."""
    items = checklist_state if isinstance(checklist_state, list) and checklist_state else (
        task_checklist if isinstance(task_checklist, list) else []
    )
    remaining_titles: list[str] = []
    for entry in items:
        if isinstance(entry, dict):
            if not bool(entry.get("done", False)):
                label = str(entry.get("text") or entry.get("title") or "").strip()
                if label:
                    remaining_titles.append(label)
        elif entry is not None:
            label = str(entry).strip()
            if label:
                remaining_titles.append(label)
    return len(items), len(remaining_titles), remaining_titles


def _score_and_rank_item(
    *,
    item_key: str,
    source_id: int,
    priority: str,
    status: str,
    due_date: date | None,
    due_time: dt_time | None,
    now_dt: datetime,
    incomplete_subtasks: int,
    total_subtasks: int,
    progress_percent: int | None = None,
    has_blocker: bool = False,
) -> dict:
    """Compute complete deterministic ranking metrics and sort key for personal or assigned items."""
    warning, is_overdue, is_today, is_soon, overdue_days, deadline_score = _compute_deadline_metrics(
        due_date, due_time, now_dt
    )
    priority_score = PRIORITY_WEIGHTS.get(priority, 4.0)
    status_score = STATUS_WEIGHTS.get(status, 0.0)
    workload_score = _compute_workload_score(
        incomplete_subtasks=incomplete_subtasks,
        total_subtasks=total_subtasks,
        is_urgent_or_overdue=(is_overdue or is_today or is_soon),
        progress_percent=progress_percent,
        has_blocker=has_blocker,
    )

    raw_total = min(100.0, deadline_score + priority_score + workload_score + status_score)
    display_score = max(1, min(100, int(round(raw_total))))

    # Identical ranking rules across sources: zero bonus or penalty for Admin assignment vs Personal.
    sort_key = (
        -round(raw_total, 4),
        -(overdue_days or 0.0),
        -priority_score,
        -status_score,
        -incomplete_subtasks,
        item_key,
    )

    return {
        "source_id": source_id,
        "deadline_warning": warning,
        "is_overdue": is_overdue,
        "is_due_today": is_today,
        "is_soon": is_soon,
        "overdue_days": overdue_days,
        "raw_score": round(raw_total, 3),
        "score": display_score,
        "score_breakdown": {
            "deadline": deadline_score,
            "priority": priority_score,
            "workload": workload_score,
            "status": status_score,
        },
        "sort_key": sort_key,
    }


def _strip_code_fences(raw_text: str) -> str:
    """Remove optional Markdown JSON fences if emitted by a provider."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].lstrip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _resolve_explanation_key(item: AIProviderExplanationItem) -> str:
    """Resolve canonical item_key from AI response item (supporting legacy task_id mocks)."""
    if item.item_key and item.item_key.strip():
        return item.item_key.strip()
    if item.task_id is not None:
        return f"task:{item.task_id}"
    return ""


def _parse_and_validate_ai_output(
    raw_text: str,
    expected_keys: set[str],
) -> tuple[str, dict[str, AIProviderExplanationItem]]:
    """Parse AI JSON output strictly and enforce item ownership + completeness."""
    cleaned = _strip_code_fences(raw_text)
    try:
        parsed_json = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise AIResponseValidationError(
            "AI provider returned malformed JSON that could not be parsed."
        ) from exc

    try:
        validated = AIProviderRawOutput.model_validate(parsed_json)
    except ValidationError as exc:
        raise AIResponseValidationError(
            "AI provider response did not match the required prioritization schema."
        ) from exc

    resolved_keys = [_resolve_explanation_key(item) for item in validated.prioritized_tasks]
    if any(not k for k in resolved_keys):
        raise AIResponseValidationError(
            "AI provider omitted required item_key identifiers."
        )

    if len(resolved_keys) != len(set(resolved_keys)):
        raise AIResponseValidationError(
            "AI provider returned duplicate item identifiers in prioritization results."
        )

    returned_set = set(resolved_keys)
    if not returned_set.issubset(expected_keys):
        raise AIResponseValidationError(
            "AI provider returned unknown or unauthorized item identifiers."
        )

    if returned_set != expected_keys:
        raise AIResponseValidationError(
            "AI provider omitted one or more active tasks from its recommendations."
        )

    explanations_by_key = {
        _resolve_explanation_key(item): item for item in validated.prioritized_tasks
    }
    return validated.summary, explanations_by_key


def _build_explanation_prompt(
    now_dt: datetime,
    tz_label: str,
    workload_summary: WorkloadSummary,
    ordered_task_payloads: list[dict],
) -> str:
    """Build deterministic combined ranking prompt shared identically across providers."""
    return (
        "You are Planova's AI Smart Task Prioritizer assistant.\n"
        f"Current reference timestamp ({tz_label}): {now_dt.isoformat(timespec='seconds')}.\n"
        "Combined user workload context (My Tasks + Assigned to Me):\n"
        f"- Total active tasks: {workload_summary.total_pending_tasks} "
        f"({workload_summary.personal_tasks_count} Personal, {workload_summary.assigned_tasks_count} Assigned; "
        f"{workload_summary.in_progress_status_count} InProgress, {workload_summary.pending_status_count} Pending)\n"
        f"- Overdue tasks: {workload_summary.overdue_tasks}, Due today: {workload_summary.due_today_tasks}, "
        f"Due soon: {workload_summary.due_soon_tasks}\n"
        f"- Remaining subtasks & checklist items: {workload_summary.incomplete_subtasks_total}\n"
        f"- Reported blockers across assigned tasks: {workload_summary.blocked_tasks_count}\n\n"
        "The backend has ALREADY computed the mandatory deterministic rank (1 = highest urgency) "
        "and score (0-100) across both Personal Tasks and Assigned Tasks using overdue duration, "
        "deadlines, priority weight, incomplete subtasks/checklists, assignment progress %, blockers, and status.\n"
        "Your job is to:\n"
        "1. Write a concise 1-2 sentence overall execution strategy across personal and assigned tasks.\n"
        "2. For EVERY `item_key` below (e.g., \"task:12\" or \"assignment:5\"), write a concrete `recommended_action` "
        "and a clear `reason` explaining why it sits at its assigned rank/score (referencing its source type, "
        "deadline/overdue days, priority, status, progress/blockers, and workload).\n"
        "Do NOT omit, duplicate, invent, or re-order any `item_key`.\n\n"
        "Return ONLY valid JSON matching this exact structure:\n"
        "{\n"
        '  "summary": "1-2 sentence overall execution strategy",\n'
        '  "prioritized_tasks": [\n'
        "    {\n"
        '      "item_key": "task:1",\n'
        '      "recommended_action": "Short concrete next step",\n'
        '      "reason": "Clear explanation referencing assigned rank, source type, deadline/overdue days, priority, and workload"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        f"Deterministically Ranked Combined Tasks JSON:\n{json.dumps(ordered_task_payloads, indent=2)}"
    )


def _snapshot_task_for_item(entry: dict) -> dict:
    """Extract serializable immutable fields from a combined scored entry before multithreading."""
    return {
        "item_key": entry["item_key"],
        "source_type": entry["source_type"],
        "source_label": entry["source_label"],
        "source_id": entry["source_id"],
        "team_task_id": entry["team_task_id"],
        "task_id": entry["source_id"],
        "rank": entry["rank"],
        "score": entry["score"],
        "title": entry["title"],
        "description": entry["description"],
        "priority": entry["priority"],
        "status": entry["status"],
        "category_name": entry["category_name"],
        "due_date": entry["due_date"],
        "due_time": entry["due_time"],
        "deadline_warning": entry["deadline_warning"],
        "overdue_days": entry["overdue_days"],
        "is_overdue": entry["is_overdue"],
        "is_due_today": entry["is_due_today"],
        "incomplete_subtasks": entry["incomplete_subtasks"],
        "total_subtasks": entry["total_subtasks"],
        "tags": entry["tags"],
        "progress_percent": entry["progress_percent"],
        "assigned_by_name": entry["assigned_by_name"],
        "assigned_by_email": entry["assigned_by_email"],
        "blockers": entry["blockers"],
        "instructions": entry["instructions"],
        "score_breakdown": entry["score_breakdown"],
    }


def _prepare_prioritization_context(db: Session, current_user: User) -> dict:
    """
    Query the user's personal tasks AND assigned team tasks ONCE, exclude completed
    items from both sources, and compute unified deterministic ranks, scores, and prompt.
    """
    pref = db.query(UserPreference).filter(UserPreference.user_id == current_user.id).first()
    now_dt, tz_label = _resolve_user_now(pref.timezone if pref else "UTC")

    all_personal = db.query(Task).filter(Task.user_id == current_user.id).all()
    active_personal = [t for t in all_personal if t.status != "Completed"]

    all_assignments = team_task_service.get_user_assigned_tasks(db, current_user)
    active_assignments = [a for a in all_assignments if a.status != "Completed"]

    total_workspace_items = len(all_personal) + len(all_assignments)
    categories = db.query(Category).filter(Category.user_id == current_user.id).all()
    category_map = {c.id: c.name for c in categories}

    if not active_personal and not active_assignments:
        summary_msg = (
            "You have no personal or assigned tasks yet. Create or receive a task to get AI prioritization recommendations."
            if total_workspace_items == 0
            else f"All {total_workspace_items} personal and assigned tasks are completed! Nothing active to prioritize."
        )
        workload_summary = WorkloadSummary(
            total_tasks_in_workspace=total_workspace_items,
            total_pending_tasks=0,
            personal_tasks_count=0,
            assigned_tasks_count=0,
            pending_status_count=0,
            in_progress_status_count=0,
            urgent_tasks=0,
            overdue_tasks=0,
            due_today_tasks=0,
            due_soon_tasks=0,
            high_priority_count=0,
            medium_priority_count=0,
            low_priority_count=0,
            incomplete_subtasks_total=0,
            active_team_assignments_count=0,
            blocked_tasks_count=0,
            summary_text=summary_msg,
        )
        return {
            "now_dt": now_dt,
            "tz_label": tz_label,
            "workload_summary": workload_summary,
            "empty_message": summary_msg,
            "snapshots": [],
            "prompt": None,
            "expected_keys": set(),
        }

    scored_entries: list[dict] = []
    overdue_count = due_today_count = due_soon_count = 0
    incomplete_subtasks_total = pending_count = in_progress_count = 0
    high_cnt = med_cnt = low_cnt = blocked_cnt = 0

    def _register_entry(
        *,
        item_key: str,
        source_type: str,
        source_label: str,
        source_id: int,
        team_task_id: int | None,
        title: str,
        description: str | None,
        priority: str,
        status: str,
        category_name: str | None,
        due_date: date | None,
        due_time: dt_time | None,
        total_subtasks: int,
        incomplete_subtasks: int,
        remaining_subtask_titles: list[str],
        tags: list[str],
        progress_percent: int | None,
        assigned_by_name: str | None,
        assigned_by_email: str | None,
        blockers: str | None,
        instructions: str | None,
    ) -> None:
        nonlocal overdue_count, due_today_count, due_soon_count
        nonlocal incomplete_subtasks_total, pending_count, in_progress_count
        nonlocal high_cnt, med_cnt, low_cnt, blocked_cnt

        if status == "InProgress":
            in_progress_count += 1
        else:
            pending_count += 1

        if priority == "High":
            high_cnt += 1
        elif priority == "Medium":
            med_cnt += 1
        else:
            low_cnt += 1

        clean_blocker = blockers.strip() if blockers and blockers.strip() else None
        if clean_blocker:
            blocked_cnt += 1

        incomplete_subtasks_total += incomplete_subtasks
        metrics = _score_and_rank_item(
            item_key=item_key,
            source_id=source_id,
            priority=priority,
            status=status,
            due_date=due_date,
            due_time=due_time,
            now_dt=now_dt,
            incomplete_subtasks=incomplete_subtasks,
            total_subtasks=total_subtasks,
            progress_percent=progress_percent,
            has_blocker=bool(clean_blocker),
        )

        if metrics["is_overdue"]:
            overdue_count += 1
        if metrics["is_due_today"] and not metrics["is_overdue"]:
            due_today_count += 1
        if metrics["is_soon"]:
            due_soon_count += 1

        scored_entries.append({
            "item_key": item_key,
            "source_type": source_type,
            "source_label": source_label,
            "team_task_id": team_task_id,
            "title": title,
            "description": description,
            "priority": priority,
            "status": status,
            "category_name": category_name,
            "due_date": due_date,
            "due_time": due_time,
            "tags": tags,
            "total_subtasks": total_subtasks,
            "incomplete_subtasks": incomplete_subtasks,
            "remaining_subtask_titles": remaining_subtask_titles[:10],
            "progress_percent": progress_percent,
            "assigned_by_name": assigned_by_name,
            "assigned_by_email": assigned_by_email,
            "blockers": clean_blocker,
            "instructions": instructions,
            **metrics,
        })

    for task in active_personal:
        subtasks = list(task.subtasks or [])
        inc_titles = [s.title for s in subtasks if not s.is_completed]
        _register_entry(
            item_key=f"task:{task.id}",
            source_type="personal",
            source_label="Personal Task",
            source_id=task.id,
            team_task_id=None,
            title=task.title,
            description=task.description,
            priority=task.priority,
            status=task.status,
            category_name=category_map.get(task.category_id) if task.category_id else None,
            due_date=task.due_date,
            due_time=task.due_time,
            total_subtasks=len(subtasks),
            incomplete_subtasks=len(inc_titles),
            remaining_subtask_titles=inc_titles,
            tags=[tg.name for tg in (task.tags or [])],
            progress_percent=None,
            assigned_by_name=None,
            assigned_by_email=None,
            blockers=None,
            instructions=None,
        )

    for assign in active_assignments:
        tot_chk, inc_chk, rem_chk = _extract_checklist_counts(
            assign.checklist_state,
            assign.task_checklist,
        )
        eff_due_date = assign.task_due_date or (
            assign.task_due_datetime.date() if assign.task_due_datetime else None
        )
        eff_due_time = assign.task_due_time or (
            assign.task_due_datetime.time() if assign.task_due_datetime else None
        )
        _register_entry(
            item_key=f"assignment:{assign.id}",
            source_type="assigned",
            source_label="Assigned Task",
            source_id=assign.id,
            team_task_id=assign.team_task_id,
            title=assign.task_title or f"Assigned Task #{assign.team_task_id}",
            description=assign.task_description,
            priority=assign.task_priority or "Medium",
            status=assign.status,
            category_name="Assigned to Me",
            due_date=eff_due_date,
            due_time=eff_due_time,
            total_subtasks=tot_chk,
            incomplete_subtasks=inc_chk,
            remaining_subtask_titles=rem_chk,
            tags=[],
            progress_percent=assign.progress_percent,
            assigned_by_name=assign.admin_name,
            assigned_by_email=assign.admin_email,
            blockers=assign.blockers,
            instructions=assign.task_instructions,
        )

    scored_entries.sort(key=lambda entry: entry["sort_key"])

    ordered_prompt_payloads: list[dict] = []
    snapshots: list[dict] = []
    for idx, entry in enumerate(scored_entries, start=1):
        entry["rank"] = idx
        snapshots.append(_snapshot_task_for_item(entry))
        ordered_prompt_payloads.append({
            "item_key": entry["item_key"],
            "source_type": entry["source_type"],
            "source_label": entry["source_label"],
            "assigned_rank": idx,
            "deterministic_score": entry["score"],
            "score_breakdown": entry["score_breakdown"],
            "title": entry["title"],
            "description": entry["description"],
            "priority": entry["priority"],
            "status": entry["status"],
            "category": entry["category_name"],
            "due_date": str(entry["due_date"]) if entry["due_date"] else None,
            "due_time": str(entry["due_time"])[:8] if entry["due_time"] else None,
            "overdue_days": entry["overdue_days"],
            "deadline_warning": entry["deadline_warning"],
            "total_subtasks_or_checklist": entry["total_subtasks"],
            "incomplete_subtasks_or_checklist": entry["incomplete_subtasks"],
            "remaining_items": entry["remaining_subtask_titles"],
            "assignment_progress_percent": entry["progress_percent"],
            "assigned_by": entry["assigned_by_name"],
            "blockers": entry["blockers"],
            "tags": entry["tags"],
        })

    urgent_total = overdue_count + due_today_count + due_soon_count
    total_active = len(active_personal) + len(active_assignments)
    workload_text = (
        f"{total_active} active task(s) ({len(active_personal)} personal, {len(active_assignments)} assigned; "
        f"{in_progress_count} in progress, {pending_count} pending), "
        f"{incomplete_subtasks_total} remaining subtask/checklist item(s)"
    )
    if blocked_cnt > 0:
        workload_text += f", {blocked_cnt} blocker(s) reported"

    workload_summary = WorkloadSummary(
        total_tasks_in_workspace=total_workspace_items,
        total_pending_tasks=total_active,
        personal_tasks_count=len(active_personal),
        assigned_tasks_count=len(active_assignments),
        pending_status_count=pending_count,
        in_progress_status_count=in_progress_count,
        urgent_tasks=urgent_total,
        overdue_tasks=overdue_count,
        due_today_tasks=due_today_count,
        due_soon_tasks=due_soon_count,
        high_priority_count=high_cnt,
        medium_priority_count=med_cnt,
        low_priority_count=low_cnt,
        incomplete_subtasks_total=incomplete_subtasks_total,
        active_team_assignments_count=len(active_assignments),
        blocked_tasks_count=blocked_cnt,
        summary_text=workload_text,
    )

    prompt = _build_explanation_prompt(
        now_dt=now_dt,
        tz_label=tz_label,
        workload_summary=workload_summary,
        ordered_task_payloads=ordered_prompt_payloads,
    )
    expected_keys = {s["item_key"] for s in snapshots}
    return {
        "now_dt": now_dt,
        "tz_label": tz_label,
        "workload_summary": workload_summary,
        "empty_message": None,
        "snapshots": snapshots,
        "prompt": prompt,
        "expected_keys": expected_keys,
    }


def _assemble_items(
    snapshots: list[dict],
    explanations_by_key: dict[str, AIProviderExplanationItem],
) -> list[PrioritizedTaskItem]:
    """Combine immutable server-ranked snapshots with validated AI explanations."""
    items: list[PrioritizedTaskItem] = []
    for snap in snapshots:
        ai_expl = explanations_by_key[snap["item_key"]]
        items.append(
            PrioritizedTaskItem(
                **snap,
                recommended_action=ai_expl.recommended_action,
                reason=ai_expl.reason,
            )
        )
    return items


def _evaluate_live_quality(
    items: list[PrioritizedTaskItem],
    expected_count: int,
    strategy: str,
) -> LiveQualityMetrics:
    """Compute objective, rule-based quality checks directly on a live AI response."""
    if expected_count == 0:
        return LiveQualityMetrics(
            json_validation_status="Skipped",
            tasks_explained=0,
            tasks_expected=0,
            deadline_mentions_ratio=1.0,
            priority_mentions_ratio=1.0,
            workload_mentions_ratio=1.0,
            live_accuracy_check="No pending tasks to analyze",
            live_clarity_check="Skipped AI call (0 active tasks)",
        )

    if not items:
        return LiveQualityMetrics(
            json_validation_status="Invalid",
            tasks_explained=0,
            tasks_expected=expected_count,
            deadline_mentions_ratio=0.0,
            priority_mentions_ratio=0.0,
            workload_mentions_ratio=0.0,
            live_accuracy_check="Failed (no validated items)",
            live_clarity_check="Failed (empty or invalid response)",
        )

    deadline_hits = 0
    priority_hits = 0
    workload_hits = 0
    actionable_count = 0

    for item in items:
        combined = f"{item.reason} {item.recommended_action}".lower()
        if any(
            kw in combined
            for kw in ("overdue", "due", "deadline", "today", "tomorrow", "days", "date", "undated", "no deadline")
        ):
            deadline_hits += 1
        if item.priority.lower() in combined or "priority" in combined or "score" in combined:
            priority_hits += 1
        if any(
            kw in combined
            for kw in (
                "subtask",
                "checklist",
                "workload",
                "effort",
                "pending",
                "inprogress",
                "in progress",
                "remaining",
                "status",
                "progress",
                "%",
                "blocker",
                "blocked",
                "assigned",
            )
        ):
            workload_hits += 1
        if len(item.recommended_action.strip()) >= 8 and len(item.reason.strip()) >= 15:
            actionable_count += 1

    n = len(items)
    d_ratio = round(deadline_hits / n, 2)
    p_ratio = round(priority_hits / n, 2)
    w_ratio = round(workload_hits / n, 2)

    acc_pct = int(round(((d_ratio + p_ratio + w_ratio) / 3.0) * 100))
    clarity_ok = bool(strategy.strip()) and actionable_count == n

    return LiveQualityMetrics(
        json_validation_status="Valid",
        tasks_explained=n,
        tasks_expected=expected_count,
        deadline_mentions_ratio=d_ratio,
        priority_mentions_ratio=p_ratio,
        workload_mentions_ratio=w_ratio,
        live_accuracy_check=f"Grounded {n}/{expected_count} tasks ({acc_pct}% factor coverage)",
        live_clarity_check="All tasks have strategy + actionable next steps"
        if clarity_ok
        else f"{actionable_count}/{n} detailed recommendations",
    )


def _execute_provider_trials(
    provider: AIProviderName,
    config: AIConfig,
    prompt: str,
    expected_keys: set[str],
    snapshots: list[dict],
    trials: int,
) -> AIProviderComparisonResult:
    """Execute 1 or 3 live requests for a single provider with full error isolation."""
    benchmark_ref = DOCUMENTED_BENCHMARKS[provider]
    label = PROVIDER_LABELS[provider]
    configured_model = config.gemini_model if provider == "gemini" else config.groq_model

    try:
        adapter = get_ai_provider_adapter(config, provider)
        configured_model = adapter.model
    except AIProviderError as exc:
        return AIProviderComparisonResult(
            provider=provider,
            provider_label=label,
            model_used=configured_model,
            status="Failed",
            json_valid=False,
            error_message=str(exc),
            trials_requested=trials,
            trials_succeeded=0,
            benchmark_reference=benchmark_ref,
            live_quality=_evaluate_live_quality([], len(snapshots), ""),
        )

    trial_times_ms: list[int] = []
    trial_times_sec: list[float] = []
    last_summary: str = ""
    last_explanations: dict[str, AIProviderExplanationItem] | None = None
    last_error: str | None = None
    last_json_valid = False
    remaining_rate_retries = 3 if trials > 1 else 1

    for _ in range(trials):
        while True:
            t0 = time.perf_counter()
            try:
                raw_text = adapter.generate_json_text(prompt)
                elapsed_sec = time.perf_counter() - t0
                summary, explanations_by_key = _parse_and_validate_ai_output(raw_text, expected_keys)

                elapsed_ms = int(round(elapsed_sec * 1000))
                trial_times_ms.append(elapsed_ms)
                trial_times_sec.append(round(elapsed_sec, 3))
                last_summary = summary
                last_explanations = explanations_by_key
                last_json_valid = True
                break
            except AIRateLimitError as exc:
                elapsed_sec = time.perf_counter() - t0
                can_wait = (
                    remaining_rate_retries > 0
                    and (trials > 1 or (exc.retry_after_sec is not None and exc.retry_after_sec <= 22.0))
                )
                if can_wait:
                    remaining_rate_retries -= 1
                    cooldown = min(32.0, max(3.0, (exc.retry_after_sec or 15.0) + 1.5))
                    time.sleep(cooldown)
                    continue
                last_error = str(exc)
                last_json_valid = False
                if trials == 1:
                    trial_times_ms.append(int(round(elapsed_sec * 1000)))
                    trial_times_sec.append(round(elapsed_sec, 3))
                break
            except AIProviderError as exc:
                elapsed_sec = time.perf_counter() - t0
                last_error = str(exc)
                last_json_valid = False
                if trials == 1:
                    trial_times_ms.append(int(round(elapsed_sec * 1000)))
                    trial_times_sec.append(round(elapsed_sec, 3))
                break
            except Exception:
                elapsed_sec = time.perf_counter() - t0
                last_error = f"Unexpected error calling {label}."
                last_json_valid = False
                if trials == 1:
                    trial_times_ms.append(int(round(elapsed_sec * 1000)))
                    trial_times_sec.append(round(elapsed_sec, 3))
                break

    if last_explanations is not None and len(trial_times_ms) > 0:
        succeeded = len(trial_times_ms)
        avg_ms = int(round(sum(trial_times_ms) / succeeded))
        avg_sec = round(avg_ms / 1000.0, 3)
        latest_ms = trial_times_ms[-1]
        latest_sec = trial_times_sec[-1]
        items = _assemble_items(snapshots, last_explanations)
        return AIProviderComparisonResult(
            provider=provider,
            provider_label=label,
            model_used=adapter.model,
            status="Success",
            json_valid=True,
            error_message=last_error if succeeded < trials else None,
            trials_requested=trials,
            trials_succeeded=succeeded,
            response_time_ms=latest_ms,
            response_time_sec=latest_sec,
            average_response_time_ms=avg_ms,
            average_response_time_sec=avg_sec,
            trial_times_ms=trial_times_ms,
            trial_times_sec=trial_times_sec,
            benchmark_reference=benchmark_ref,
            live_quality=_evaluate_live_quality(items, len(snapshots), last_summary),
            overall_strategy=last_summary,
            suggested_next_task=items[0] if items else None,
            prioritized_tasks=items,
        )

    latest_ms = trial_times_ms[-1] if trial_times_ms else None
    latest_sec = trial_times_sec[-1] if trial_times_sec else None
    return AIProviderComparisonResult(
        provider=provider,
        provider_label=label,
        model_used=adapter.model,
        status="Failed",
        json_valid=last_json_valid,
        error_message=last_error or f"{label} failed to produce valid prioritization output.",
        trials_requested=trials,
        trials_succeeded=0,
        response_time_ms=latest_ms,
        response_time_sec=latest_sec,
        average_response_time_ms=latest_ms,
        average_response_time_sec=latest_sec,
        trial_times_ms=trial_times_ms,
        trial_times_sec=trial_times_sec,
        benchmark_reference=benchmark_ref,
        live_quality=_evaluate_live_quality([], len(snapshots), ""),
    )


def prioritize_user_tasks(db: Session, current_user: User) -> AIPrioritizeResponse:
    """Analyze the authenticated user's incomplete personal & assigned tasks."""
    t_start = time.perf_counter()

    config = get_ai_config()
    adapter = get_ai_provider_adapter(config)
    ctx = _prepare_prioritization_context(db, current_user)
    workload_summary: WorkloadSummary = ctx["workload_summary"]

    if ctx["empty_message"] is not None:
        elapsed_ms = int((time.perf_counter() - t_start) * 1000)
        return AIPrioritizeResponse(
            provider_used=adapter.provider_name,
            model_used=adapter.model,
            generated_at=datetime.now(timezone.utc),
            response_time_ms=elapsed_ms,
            scoring_method="deterministic_hybrid",
            workload_summary=workload_summary,
            overall_strategy=ctx["empty_message"],
            suggested_next_task=None,
            prioritized_tasks=[],
        )

    raw_ai_text = adapter.generate_json_text(ctx["prompt"])
    overall_strategy, explanations_by_key = _parse_and_validate_ai_output(
        raw_ai_text,
        ctx["expected_keys"],
    )
    prioritized_list = _assemble_items(ctx["snapshots"], explanations_by_key)

    elapsed_ms = int((time.perf_counter() - t_start) * 1000)
    return AIPrioritizeResponse(
        provider_used=adapter.provider_name,
        model_used=adapter.model,
        generated_at=datetime.now(timezone.utc),
        response_time_ms=elapsed_ms,
        scoring_method="deterministic_hybrid",
        workload_summary=workload_summary,
        overall_strategy=overall_strategy,
        suggested_next_task=prioritized_list[0] if prioritized_list else None,
        prioritized_tasks=prioritized_list,
    )


def compare_user_tasks(
    db: Session,
    current_user: User,
    trials: int = 1,
) -> AICompareResponse:
    """
    Execute Gemini and Groq concurrently using identical deterministic task context
    and prompt, returning independent timings, validation status, and explanations.
    """
    config = get_ai_config()
    ctx = _prepare_prioritization_context(db, current_user)
    workload_summary: WorkloadSummary = ctx["workload_summary"]

    if ctx["empty_message"] is not None:
        empty_msg = ctx["empty_message"]
        empty_quality = _evaluate_live_quality([], 0, empty_msg)
        gemini_empty = AIProviderComparisonResult(
            provider="gemini",
            provider_label=PROVIDER_LABELS["gemini"],
            model_used=config.gemini_model,
            status="Success",
            json_valid=True,
            trials_requested=trials,
            trials_succeeded=0,
            response_time_ms=0,
            response_time_sec=0.0,
            average_response_time_ms=0,
            average_response_time_sec=0.0,
            benchmark_reference=DOCUMENTED_BENCHMARKS["gemini"],
            live_quality=empty_quality,
            overall_strategy=empty_msg,
        )
        groq_empty = AIProviderComparisonResult(
            provider="groq",
            provider_label=PROVIDER_LABELS["groq"],
            model_used=config.groq_model,
            status="Success",
            json_valid=True,
            trials_requested=trials,
            trials_succeeded=0,
            response_time_ms=0,
            response_time_sec=0.0,
            average_response_time_ms=0,
            average_response_time_sec=0.0,
            benchmark_reference=DOCUMENTED_BENCHMARKS["groq"],
            live_quality=empty_quality,
            overall_strategy=empty_msg,
        )
        return AICompareResponse(
            generated_at=datetime.now(timezone.utc),
            reference_timestamp=ctx["now_dt"].isoformat(timespec="seconds"),
            timezone_used=ctx["tz_label"],
            trials_run=trials,
            fastest_provider=None,
            workload_summary=workload_summary,
            gemini=gemini_empty,
            groq=groq_empty,
        )

    # Execute Gemini and Groq concurrently on the exact same prompt & snapshots
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_gemini = pool.submit(
            _execute_provider_trials,
            "gemini",
            config,
            ctx["prompt"],
            ctx["expected_keys"],
            ctx["snapshots"],
            trials,
        )
        f_groq = pool.submit(
            _execute_provider_trials,
            "groq",
            config,
            ctx["prompt"],
            ctx["expected_keys"],
            ctx["snapshots"],
            trials,
        )
        gemini_res = f_gemini.result()
        groq_res = f_groq.result()

    # Determine fastest provider strictly from live measured average response times
    fastest: str | None = None
    g_ok = gemini_res.status == "Success" and gemini_res.average_response_time_ms is not None
    q_ok = groq_res.status == "Success" and groq_res.average_response_time_ms is not None

    if g_ok and q_ok:
        assert gemini_res.average_response_time_ms is not None
        assert groq_res.average_response_time_ms is not None
        if gemini_res.average_response_time_ms < groq_res.average_response_time_ms:
            fastest = "gemini"
            gemini_res.is_fastest = True
        elif groq_res.average_response_time_ms < gemini_res.average_response_time_ms:
            fastest = "groq"
            groq_res.is_fastest = True
        else:
            fastest = "tie"
    elif g_ok:
        fastest = "gemini"
        gemini_res.is_fastest = True
    elif q_ok:
        fastest = "groq"
        groq_res.is_fastest = True

    return AICompareResponse(
        generated_at=datetime.now(timezone.utc),
        reference_timestamp=ctx["now_dt"].isoformat(timespec="seconds"),
        timezone_used=ctx["tz_label"],
        trials_run=trials,
        fastest_provider=fastest,
        workload_summary=workload_summary,
        gemini=gemini_res,
        groq=groq_res,
    )
