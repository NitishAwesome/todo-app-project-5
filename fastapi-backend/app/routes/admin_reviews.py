"""Admin Review API routes for Planova T-004."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies.auth import require_admin
from app.models.user import User
from app.schemas.review import (
    ReviewDecisionRequest,
    ReviewFilters,
    ReviewItem,
    ReviewPage,
    ReviewStats,
    ReviewStatus,
    ReviewTargetType,
)
from app.services import admin_review_service

router = APIRouter(prefix="/api/admin/reviews", tags=["Admin Reviews"])


def _validate_review_filters(
    q: str | None = None,
    review_status: ReviewStatus | None = None,
    target_type: ReviewTargetType | None = None,
    page: int = 1,
    page_size: int = 20,
) -> ReviewFilters:
    """Validate and normalize review filter parameters against shared ReviewFilters."""
    try:
        return ReviewFilters(
            q=q,
            review_status=review_status,
            target_type=target_type,
            page=page,
            page_size=page_size,
        )
    except ValidationError as exc:
        messages = "; ".join(err.get("msg", "Invalid query parameter") for err in exc.errors())
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=messages or "Invalid review query parameters.",
        ) from None


@router.get("", response_model=ReviewPage)
@router.get("/", response_model=ReviewPage, include_in_schema=False)
def list_admin_reviews(
    q: str | None = Query(default=None, description="Search by submission title or submitter name (trimmed max 100 chars)"),
    review_status: ReviewStatus | None = Query(default=None, description="Filter by review status"),
    target_type: ReviewTargetType | None = Query(default=None, description="Filter by target type"),
    page: int = Query(default=1, ge=1, description="Page number (>= 1)"),
    page_size: int = Query(default=20, ge=1, le=50, description="Items per page (1-50)"),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ReviewPage:
    """List paginated review attempts visible to the authenticated administrator."""
    filters = _validate_review_filters(
        q=q,
        review_status=review_status,
        target_type=target_type,
        page=page,
        page_size=page_size,
    )
    return admin_review_service.list_admin_reviews(db, current_admin, filters)


@router.get("/stats", response_model=ReviewStats)
def get_admin_review_stats(
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ReviewStats:
    """Return attempt counts across all time for reviews visible to the authenticated administrator."""
    return admin_review_service.get_admin_review_stats(db, current_admin)


@router.get("/{submission_id}", response_model=ReviewItem)
def get_admin_review_detail(
    submission_id: Annotated[int, Path(gt=0, description="Positive review submission ID")],
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ReviewItem:
    """Retrieve full details and source snapshot for an authorized review submission."""
    return admin_review_service.get_admin_review_detail(db, current_admin, submission_id)


@router.get("/{submission_id}/history", response_model=ReviewPage)
def get_admin_review_history(
    submission_id: Annotated[int, Path(gt=0, description="Positive review submission ID")],
    page: int = Query(default=1, ge=1, description="Page number (>= 1)"),
    page_size: int = Query(default=20, ge=1, le=50, description="Items per page (1-50)"),
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ReviewPage:
    """Retrieve all authorized submission attempts for the referenced submission's owner and target."""
    filters = _validate_review_filters(page=page, page_size=page_size)
    return admin_review_service.get_admin_review_history(
        db,
        current_admin,
        submission_id,
        filters.page,
        filters.page_size,
    )


@router.post("/{submission_id}/decision", response_model=ReviewItem)
def decide_admin_review(
    submission_id: Annotated[int, Path(gt=0, description="Positive review submission ID")],
    payload: ReviewDecisionRequest,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ReviewItem:
    """Approve, request changes, or reject a pending review submission atomically."""
    return admin_review_service.decide_admin_review(db, current_admin, submission_id, payload)
