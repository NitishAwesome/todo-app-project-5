"""
Admin Review service layer for Planova T-004.

Handles object-level administrator authorization, filtered/paginated listing,
database-side statistics aggregation, isolated target attempt history, and
atomic row-locked review decisions with shared notification integration.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
import time
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Query, Session, selectinload

from app.models.user import User
from app.schemas.review import (
    ReviewDecisionRequest,
    ReviewFilters,
    ReviewItem,
    ReviewPage,
    ReviewStats,
    ReviewStatus,
)
from app.services.review_notifications import notify_review_decided
from app.services.review_serialization import serialize_review

try:
    from app.models.review import TaskReviewFeedback, TaskReviewSubmission
except ImportError:  # Pending Sarthak's database PR merge into develop/task-004
    TaskReviewSubmission = None  # type: ignore[assignment,misc]
    TaskReviewFeedback = None  # type: ignore[assignment,misc]

logger = logging.getLogger("planova.admin_reviews")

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


def _require_review_models() -> tuple[Any, Any]:
    """Ensure TaskReviewSubmission and TaskReviewFeedback ORM models are loaded."""
    if TaskReviewSubmission is None or TaskReviewFeedback is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Review database models are not yet available.",
        )
    return TaskReviewSubmission, TaskReviewFeedback


def _safe_rollback(db: Session) -> None:
    """Roll back the current session defensively even if the underlying connection dropped."""
    try:
        db.rollback()
    except SQLAlchemyError as exc:
        logger.warning("Rollback failed after database error (%s)", type(exc).__name__)


def _ensure_active_admin(admin_user: User) -> int:
    """Defense-in-depth check requiring an active Admin account and returning its integer ID."""
    admin_id = getattr(admin_user, "id", None) if admin_user is not None else None
    if (
        not admin_user
        or not isinstance(admin_id, int)
        or isinstance(admin_id, bool)
        or admin_id <= 0
        or admin_user.role != "Admin"
        or getattr(admin_user, "is_active", True) is False
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active administrator privileges required.",
        )
    return admin_id


def _enum_str(value: Any) -> str:
    raw = getattr(value, "value", value)
    return str(raw) if raw is not None else ""


def build_admin_visibility_filter(SubmissionModel: Any, admin_id: int) -> Any:
    """
    Centralized SQL object-level administrator authorization predicate:
    - Administrators cannot view or decide their own submissions.
    - Personal tasks ('task') and recurring occurrences ('occurrence') are visible
      to any active administrator other than the submitter.
    - Team assignments ('assignment') are visible ONLY when assigned_admin_id is
      non-null and matches the authenticated administrator's ID.
    """
    return and_(
        SubmissionModel.submitted_by != admin_id,
        or_(
            SubmissionModel.target_type.in_(["task", "occurrence"]),
            and_(
                SubmissionModel.target_type == "assignment",
                SubmissionModel.assigned_admin_id.isnot(None),
                SubmissionModel.assigned_admin_id == admin_id,
            ),
        ),
    )


def _paginate_submissions(
    query: Query[Any],
    SubmissionModel: Any,
    page: int,
    page_size: int,
) -> ReviewPage:
    """Execute count + offset/limit query with eager feedback loading and DTO serialization."""
    total = int(query.with_entities(func.count(SubmissionModel.id)).order_by(None).scalar() or 0)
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
        query.options(selectinload(SubmissionModel.feedback))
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


def _get_visible_submission(
    db: Session,
    SubmissionModel: Any,
    admin_id: int,
    submission_id: int,
    *,
    for_update: bool = False,
) -> Any:
    """Fetch a single submission strictly within the admin's visible scope (404 otherwise)."""
    query = (
        db.query(SubmissionModel)
        .filter(
            SubmissionModel.id == submission_id,
            build_admin_visibility_filter(SubmissionModel, admin_id),
        )
    )
    if for_update:
        query = query.populate_existing().with_for_update()
    else:
        query = query.options(selectinload(SubmissionModel.feedback))

    submission = query.first()
    if submission is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Review submission not found.",
        )
    return submission


def list_admin_reviews(
    db: Session,
    admin_user: User,
    filters: ReviewFilters,
) -> ReviewPage:
    """List paginated review attempts visible to the authenticated administrator."""
    admin_id = _ensure_active_admin(admin_user)
    SubmissionModel, _ = _require_review_models()

    try:
        query = db.query(SubmissionModel).filter(
            build_admin_visibility_filter(SubmissionModel, admin_id)
        )

        if filters.review_status is not None:
            query = query.filter(SubmissionModel.review_status == filters.review_status.value)

        if filters.target_type is not None:
            query = query.filter(SubmissionModel.target_type == filters.target_type.value)

        if filters.q:
            escaped_q = filters.q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{escaped_q}%"
            query = query.filter(
                or_(
                    SubmissionModel.title.ilike(pattern, escape="\\"),
                    SubmissionModel.submitter_name.ilike(pattern, escape="\\"),
                )
            )

        query = query.order_by(SubmissionModel.submitted_at.desc(), SubmissionModel.id.desc())
        return _paginate_submissions(query, SubmissionModel, filters.page, filters.page_size)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error listing admin reviews (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while loading reviews. Please try again.",
        ) from None


def get_admin_review_stats(
    db: Session,
    admin_user: User,
) -> ReviewStats:
    """Aggregate attempt counts by status using database-side GROUP BY within admin scope."""
    admin_id = _ensure_active_admin(admin_user)
    SubmissionModel, _ = _require_review_models()

    try:
        rows = (
            db.query(SubmissionModel.review_status, func.count(SubmissionModel.id))
            .filter(build_admin_visibility_filter(SubmissionModel, admin_id))
            .group_by(SubmissionModel.review_status)
            .all()
        )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error aggregating admin review stats (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while loading review statistics. Please try again.",
        ) from None

    counts = {
        ReviewStatus.pending_review.value: 0,
        ReviewStatus.approved.value: 0,
        ReviewStatus.changes_requested.value: 0,
        ReviewStatus.rejected.value: 0,
    }
    for raw_status, raw_count in rows:
        key = _enum_str(raw_status)
        if key in counts:
            counts[key] = int(raw_count or 0)

    total = sum(counts.values())
    return ReviewStats(
        total=total,
        pending_review=counts[ReviewStatus.pending_review.value],
        approved=counts[ReviewStatus.approved.value],
        changes_requested=counts[ReviewStatus.changes_requested.value],
        rejected=counts[ReviewStatus.rejected.value],
    )


def get_admin_review_detail(
    db: Session,
    admin_user: User,
    submission_id: int,
) -> ReviewItem:
    """Retrieve a single authorized review submission and its stored snapshot/feedback."""
    admin_id = _ensure_active_admin(admin_user)
    SubmissionModel, _ = _require_review_models()
    try:
        submission = _get_visible_submission(db, SubmissionModel, admin_id, submission_id)
        return serialize_review(submission)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error loading admin review detail (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while loading review details. Please try again.",
        ) from None


def get_admin_review_history(
    db: Session,
    admin_user: User,
    submission_id: int,
    page: int,
    page_size: int,
) -> ReviewPage:
    """
    Retrieve paginated submission history for the same owner + target_type + target_id,
    applying the same object-level administrator authorization predicate to every attempt.
    """
    admin_id = _ensure_active_admin(admin_user)
    SubmissionModel, _ = _require_review_models()

    try:
        ref_submission = _get_visible_submission(db, SubmissionModel, admin_id, submission_id)
        ref_target_type = _enum_str(ref_submission.target_type)

        query = (
            db.query(SubmissionModel)
            .filter(
                SubmissionModel.submitted_by == ref_submission.submitted_by,
                SubmissionModel.target_type == ref_target_type,
                SubmissionModel.target_id == ref_submission.target_id,
                build_admin_visibility_filter(SubmissionModel, admin_id),
            )
            .order_by(SubmissionModel.attempt_number.desc(), SubmissionModel.id.desc())
        )
        return _paginate_submissions(query, SubmissionModel, page, page_size)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        _safe_rollback(db)
        logger.warning("Database error loading admin review history (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable while loading review history. Please try again.",
        ) from None


def _is_transient_db_conflict(exc: BaseException) -> bool:
    """Identify retryable deadlock / lock wait exceptions safely after rollback."""
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ()) if orig is not None else ()
    if args and isinstance(args[0], int) and args[0] in _TRANSIENT_MYSQL_CODES:
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _TRANSIENT_LOCK_MARKERS)


def _submission_already_finalized_after_rollback(
    db: Session,
    SubmissionModel: Any,
    FeedbackModel: Any,
    admin_id: int,
    submission_id: int,
) -> bool:
    """Inspect committed state after IntegrityError rollback to identify a concurrent win."""
    try:
        db.expire_all()
        sub = (
            db.query(SubmissionModel)
            .filter(
                SubmissionModel.id == submission_id,
                build_admin_visibility_filter(SubmissionModel, admin_id),
            )
            .first()
        )
        if sub is None:
            return False
        if _enum_str(sub.review_status) != ReviewStatus.pending_review.value:
            return True
        existing_fb = (
            db.query(FeedbackModel.id)
            .filter(FeedbackModel.submission_id == submission_id)
            .first()
        )
        return existing_fb is not None
    except Exception:
        _safe_rollback(db)
        return False


def decide_admin_review(
    db: Session,
    admin_user: User,
    submission_id: int,
    payload: ReviewDecisionRequest,
) -> ReviewItem:
    """
    Finalize a pending review submission in one atomic database transaction:
    - Locks ONLY the exact authorized TaskReviewSubmission row (SELECT ... FOR UPDATE).
    - Reads committed status + performs a current locking check on feedback uniqueness.
    - Persists TaskReviewFeedback, updates submission.review_status, attaches notification.
    - Flushes and validates final ReviewItem before committing once.
    - Retries cleanly only on pre-commit rolled-back transient lock/deadlock errors.
    - Never asserts that writes did not persist when commit() outcome is indeterminate.
    """
    admin_id = _ensure_active_admin(admin_user)
    SubmissionModel, FeedbackModel = _require_review_models()

    reviewer_name = (getattr(admin_user, "name", "") or "").strip()[:100] or "Administrator"
    max_attempts = 3

    for attempt in range(1, max_attempts + 1):
        commit_attempted = False
        try:
            db.expire_all()
            submission = _get_visible_submission(
                db,
                SubmissionModel,
                admin_id,
                submission_id,
                for_update=True,
            )

            current_status = _enum_str(submission.review_status)
            if current_status != ReviewStatus.pending_review.value:
                _safe_rollback(db)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Submission has already been finalized with status '{current_status}'.",
                )

            existing_feedback_id = (
                db.query(FeedbackModel.id)
                .filter(FeedbackModel.submission_id == submission.id)
                .with_for_update()
                .first()
            )
            if existing_feedback_id is not None:
                _safe_rollback(db)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Feedback has already been recorded for this submission.",
                )

            feedback = FeedbackModel(
                submission_id=submission.id,
                reviewed_by=admin_id,
                reviewer_name=reviewer_name,
                decision=payload.decision.value,
                comments=payload.comments,
                reviewed_at=_utc_now_naive(),
            )
            db.add(feedback)

            submission.review_status = payload.decision.value
            submission.feedback = feedback

            notify_review_decided(db, submission, feedback)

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
            logger.warning("Review decision integrity conflict (%s)", type(exc).__name__)
            if _submission_already_finalized_after_rollback(
                db, SubmissionModel, FeedbackModel, admin_id, submission_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Submission has already received a review decision.",
                ) from None
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database constraint failure while recording review decision. Please try again.",
            ) from None
        except (OperationalError, DBAPIError) as exc:
            _safe_rollback(db)
            logger.warning(
                "Transient/database error on decision (commit_attempted=%s, %s)",
                commit_attempted,
                type(exc).__name__,
            )
            if not commit_attempted and _is_transient_db_conflict(exc) and attempt < max_attempts:
                time.sleep(0.05 * attempt)
                continue
            detail = (
                "Unable to verify whether the review decision was saved. Please refresh before trying again."
                if commit_attempted
                else "Database temporarily unavailable while recording review decision. Please try again."
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=detail,
            ) from None
        except Exception as exc:
            _safe_rollback(db)
            logger.error(
                "Unexpected failure recording review decision (commit_attempted=%s, %s)",
                commit_attempted,
                type(exc).__name__,
            )
            detail = (
                "Unable to verify whether the review decision was saved. Please refresh before trying again."
                if commit_attempted
                else "Unable to complete review decision right now. Please try again."
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=detail,
            ) from None

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database temporarily unavailable while recording review decision. Please try again.",
    )
