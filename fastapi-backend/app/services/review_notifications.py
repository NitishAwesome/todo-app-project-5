from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.models.notification import Notification


_DECISION_METADATA: dict[str, tuple[str, str, str]] = {
    "approved": (
        "review_approved",
        "Task review approved",
        "Your review submission was approved.",
    ),
    "changes_requested": (
        "review_changes_requested",
        "Changes requested on review",
        "An administrator requested changes on your submission.",
    ),
    "rejected": (
        "review_rejected",
        "Task review rejected",
        "Your review submission was rejected.",
    ),
}

_TARGET_LABELS: dict[str, str] = {
    "task": "personal task",
    "occurrence": "recurring occurrence",
    "assignment": "team assignment",
}


def _read_attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _enum_str(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw) if raw is not None else ""


def _clip(value: str | None, max_len: int, fallback: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        return fallback[:max_len]
    return cleaned[:max_len]


def _extract_recipient_id(recipient: Any) -> int | None:
    if isinstance(recipient, int) and not isinstance(recipient, bool):
        return recipient if recipient > 0 else None
    raw_id = _read_attr(recipient, "id")
    if isinstance(raw_id, int) and not isinstance(raw_id, bool) and raw_id > 0:
        return raw_id
    return None


def _is_eligible_admin_recipient(
    recipient: Any,
    *,
    recipient_id: int,
    submitter_id: int,
    target_type: str,
    assigned_admin_id: int | None,
) -> bool:
    if recipient_id == submitter_id:
        return False

    if not isinstance(recipient, int):
        role = _enum_str(_read_attr(recipient, "role"))
        if role and role != "Admin":
            return False
        is_active = _read_attr(recipient, "is_active")
        if is_active is False:
            return False

    if target_type == "assignment":
        return assigned_admin_id is not None and recipient_id == assigned_admin_id

    return True


def notify_review_submitted(
    db: Session,
    submission: Any,
    recipients: Iterable[Any],
) -> list[Notification]:
    """
    Create in-app notifications for eligible admin reviewers in the caller's transaction.

    - Personal tasks and recurring occurrences notify eligible active admins excluding submitter.
    - Assignments notify only the captured assigning admin if eligible.
    - Never exposes completion_notes or proof_url, sets task_id/assignment_id to None, and never commits.
    """
    submission_id = int(_read_attr(submission, "id"))
    submitter_id = int(_read_attr(submission, "submitted_by"))
    target_type = _enum_str(_read_attr(submission, "target_type"))
    assigned_admin_id = _read_attr(submission, "assigned_admin_id")
    submitter_name = _clip(_read_attr(submission, "submitter_name"), 100, "Team Member")

    target_label = _TARGET_LABELS.get(target_type, "task")
    title = _clip("Task submitted for review", 150, "Task submitted for review")
    message = f"{submitter_name} submitted a {target_label} for admin review."
    action_url = f"/app?tab=admin-reviews&review_id={submission_id}"

    created: list[Notification] = []
    seen_recipient_ids: set[int] = set()

    for recipient in recipients or ():
        recipient_id = _extract_recipient_id(recipient)
        if recipient_id is None or recipient_id in seen_recipient_ids:
            continue
        if not _is_eligible_admin_recipient(
            recipient,
            recipient_id=recipient_id,
            submitter_id=submitter_id,
            target_type=target_type,
            assigned_admin_id=assigned_admin_id,
        ):
            continue

        seen_recipient_ids.add(recipient_id)
        dedup_key = f"review:submit:{submission_id}:{recipient_id}"[:120]
        notification = Notification(
            user_id=recipient_id,
            task_id=None,
            habit_id=None,
            reminder_id=None,
            assignment_id=None,
            type="review_submitted",
            title=title,
            message=message,
            action_url=action_url,
            actor_name=submitter_name,
            dedup_key=dedup_key,
            is_read=False,
        )
        db.add(notification)
        created.append(notification)

    return created


def notify_review_decided(
    db: Session,
    submission: Any,
    feedback: Any,
) -> Notification:
    """
    Create an in-app decision notification for the submission owner in the caller's transaction.

    Never exposes private completion notes, proof URLs, or full feedback text; never commits.
    """
    submission_id = int(_read_attr(submission, "id"))
    owner_id = int(_read_attr(submission, "submitted_by"))
    target_type = _enum_str(_read_attr(submission, "target_type"))
    target_id = int(_read_attr(submission, "target_id"))

    decision = _enum_str(_read_attr(feedback, "decision"))
    if decision not in _DECISION_METADATA:
        raise ValueError(f"Unsupported review decision for notification: '{decision}'")

    notif_type, title, base_message = _DECISION_METADATA[decision]
    reviewer_name = _clip(_read_attr(feedback, "reviewer_name"), 100, "Administrator")
    dedup_key = f"review:decision:{submission_id}:{owner_id}"[:120]
    action_url = f"/app?tab=my-reviews&target_type={target_type}&target_id={target_id}"
    message = f"{base_message} Review decision available."

    notification = Notification(
        user_id=owner_id,
        task_id=None,
        habit_id=None,
        reminder_id=None,
        assignment_id=None,
        type=notif_type,
        title=_clip(title, 150, title),
        message=message,
        action_url=action_url,
        actor_name=reviewer_name,
        dedup_key=dedup_key,
        is_read=False,
    )
    db.add(notification)
    return notification


__all__ = ["notify_review_decided", "notify_review_submitted"]
