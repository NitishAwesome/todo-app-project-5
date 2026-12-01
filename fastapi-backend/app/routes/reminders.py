from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.reminder import Reminder
from app.models.user import User
from app.schemas.reminder import (
    ReminderCreate,
    ReminderResponse,
    ReminderSnoozeRequest,
    ReminderUpdate,
)
from app.services import reminder_service

router = APIRouter(
    prefix="/api/reminders",
    tags=["Reminders"]
)


@router.get("/", response_model=list[ReminderResponse])
def get_user_reminders(
    task_id: int | None = None,
    habit_id: int | None = None,
    include_cancelled: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Retrieve reminders for the authenticated user, optionally filtered by task or habit."""
    query = db.query(Reminder).filter(Reminder.user_id == current_user.id)
    if task_id is not None:
        query = query.filter(Reminder.task_id == task_id)
    if habit_id is not None:
        query = query.filter(Reminder.habit_id == habit_id)
    if not include_cancelled:
        query = query.filter(Reminder.status != "Cancelled")
    return query.order_by(Reminder.remind_at.asc()).all()


@router.post("/", response_model=ReminderResponse, status_code=status.HTTP_201_CREATED)
def create_reminder(
    payload: ReminderCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Schedule a reminder using a deadline preset or custom datetime converted cleanly to UTC."""
    try:
        return reminder_service.create_reminder(db, payload, current_user.id)
    except ValueError as err:
        msg = str(err)
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)


@router.patch("/{reminder_id}", response_model=ReminderResponse)
def update_reminder(
    reminder_id: int,
    payload: ReminderUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Reschedule or cancel an existing reminder."""
    try:
        return reminder_service.update_reminder(db, reminder_id, current_user.id, payload)
    except ValueError as err:
        msg = str(err)
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)


@router.post("/{reminder_id}/snooze", response_model=ReminderResponse)
def snooze_reminder(
    reminder_id: int,
    payload: ReminderSnoozeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Snooze a reminder by 5, 15, 30, 60 minutes or custom duration."""
    try:
        return reminder_service.snooze_reminder(db, reminder_id, current_user.id, payload.minutes)
    except ValueError as err:
        msg = str(err)
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(
    reminder_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Cancel or delete a reminder."""
    reminder = db.query(Reminder).filter(Reminder.id == reminder_id, Reminder.user_id == current_user.id).first()
    if not reminder:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found.")

    db.delete(reminder)
    db.commit()
    return None


@router.post("/process-due", summary="Check and trigger due reminders into in-app notifications")
def process_due_reminders(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Idempotently trigger due reminders in UTC and generate deduplicated notifications."""
    return reminder_service.process_due_reminders(db, current_user.id)
