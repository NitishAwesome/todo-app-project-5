from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.user import User
from app.schemas.habit import (
    HabitCalendarResponse,
    HabitCreate,
    HabitDashboardResponse,
    HabitItemResponse,
    HabitLogRequest,
    HabitLogResponse,
    HabitUpdate,
)
from app.services import habit_service

router = APIRouter(prefix="/api/habits", tags=["Habits"])


@router.get("/dashboard", response_model=HabitDashboardResponse)
def get_habit_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieve user's habit tracker dashboard, daily status, streaks & completion metrics."""
    return habit_service.get_habit_dashboard(db, current_user.id)


@router.get("/", response_model=list[HabitItemResponse])
def list_habits(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all active/paused habits for the current user."""
    return habit_service.get_habit_dashboard(db, current_user.id).habits


@router.post("/", response_model=HabitItemResponse, status_code=status.HTTP_201_CREATED)
def create_habit(
    payload: HabitCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a boolean or quantitative habit."""
    try:
        return habit_service.create_habit(db, payload, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))


@router.patch("/{habit_id}", response_model=HabitItemResponse)
def update_habit(
    habit_id: int,
    payload: HabitUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a habit without rewriting historical target snapshots in habit_logs."""
    try:
        return habit_service.update_habit(db, habit_id, payload, current_user.id)
    except ValueError as err:
        msg = str(err)
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)


@router.post("/{habit_id}/log", response_model=HabitLogResponse)
def log_habit(
    habit_id: int,
    payload: HabitLogRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Log or update daily progress/completion/skip for a habit idempotently."""
    try:
        return habit_service.log_habit_progress(db, habit_id, payload, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.get("/{habit_id}/calendar", response_model=HabitCalendarResponse)
def get_habit_calendar(
    habit_id: int,
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieve monthly habit calendar cells and historical logs."""
    try:
        return habit_service.get_habit_calendar(db, habit_id, current_user.id, year, month)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.delete("/{habit_id}")
def delete_habit(
    habit_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Soft delete a habit."""
    try:
        return habit_service.delete_habit(db, habit_id, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))
