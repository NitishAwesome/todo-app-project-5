"""User Review API routes for Planova T-004."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.schemas.review import (
    ReviewFilters,
    ReviewItem,
    ReviewPage,
    ReviewStatus,
    ReviewStatusLookupRequest,
    ReviewStatuses,
    ReviewSubmitRequest,
    ReviewTargetType,
)
from app.services import user_review_service

router = APIRouter(prefix="/api/reviews", tags=["User Reviews"])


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
        messages = "; ".join(
            err.get("msg", "Invalid query parameter") for err in exc.errors()
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=messages or "Invalid review query parameters.",
        ) from None


@router.post(
    "/submit",
    response_model=ReviewItem,
    status_code=status.HTTP_201_CREATED,
)
@router.post(
    "/submit/",
    response_model=ReviewItem,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def submit_review(
    payload: ReviewSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewItem:
    """Submit a completed task, recurring occurrence, or assignment for admin review (or resubmit after changes_requested)."""
    return user_review_service.submit_user_review(db, current_user, payload)


@router.get("/me", response_model=ReviewPage)
@router.get("/me/", response_model=ReviewPage, include_in_schema=False)
def list_my_reviews(
    q: str | None = Query(
        default=None,
        description="Search by submission title (trimmed max 100 chars)",
    ),
    review_status: ReviewStatus | None = Query(
        default=None,
        description="Filter latest target attempts by review status",
    ),
    target_type: ReviewTargetType | None = Query(
        default=None,
        description="Filter latest target attempts by target type",
    ),
    page: int = Query(default=1, ge=1, description="Page number (>= 1)"),
    page_size: int = Query(default=20, ge=1, le=50, description="Items per page (1-50)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewPage:
    """List paginated latest review attempts per target for the authenticated user."""
    filters = _validate_review_filters(
        q=q,
        review_status=review_status,
        target_type=target_type,
        page=page,
        page_size=page_size,
    )
    return user_review_service.list_my_reviews(db, current_user, filters)


@router.get("/history/{target_type}/{target_id}", response_model=ReviewPage)
@router.get(
    "/history/{target_type}/{target_id}/",
    response_model=ReviewPage,
    include_in_schema=False,
)
def get_my_review_history(
    target_type: ReviewTargetType,
    target_id: Annotated[int, Path(gt=0, description="Positive target ID")],
    page: int = Query(default=1, ge=1, description="Page number (>= 1)"),
    page_size: int = Query(default=20, ge=1, le=50, description="Items per page (1-50)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewPage:
    """List paginated submission attempts (newest first) for an owned target."""
    filters = _validate_review_filters(page=page, page_size=page_size)
    return user_review_service.get_my_review_history(
        db,
        current_user,
        target_type,
        target_id,
        filters.page,
        filters.page_size,
    )


@router.post("/statuses", response_model=ReviewStatuses)
@router.post("/statuses/", response_model=ReviewStatuses, include_in_schema=False)
def lookup_review_statuses(
    payload: ReviewStatusLookupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewStatuses:
    """Batch lookup latest review status for up to 50 distinct owned targets."""
    return user_review_service.lookup_review_statuses(db, current_user, payload)
