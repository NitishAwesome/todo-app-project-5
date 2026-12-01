from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.user import User
from app.schemas.task import TaskResponse
from app.schemas.trash import (
    EmptyTrashRequest,
    TrashBulkRequest,
    TrashListResponse,
)
from app.services import recurrence_service, trash_service

router = APIRouter(prefix="/api/trash", tags=["Trash & Restore"])


@router.get("/", response_model=TrashListResponse)
def get_trash(
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List soft-deleted tasks and occurrences in Trash with 30-day retention dates."""
    return trash_service.list_trash(db, current_user.id, q=q)


@router.post("/{task_id}/restore", response_model=TaskResponse)
def restore_trashed_task(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Restore a soft-deleted task (including subtasks, tags, and recurrence)."""
    try:
        restored = trash_service.restore_task(db, task_id, current_user.id)
        return recurrence_service.build_task_response(db, restored, sync_if_recurring=False)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post("/occurrences/{occ_id}/restore")
def restore_trashed_occurrence(
    occ_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Restore a single deleted occurrence of an active recurring task."""
    try:
        occ = trash_service.restore_occurrence(db, occ_id, current_user.id)
        return {"message": "Occurrence restored.", "occurrence_id": occ.id, "status": occ.status}
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.delete("/{task_id}/permanent")
def permanent_delete_trashed_task(
    task_id: int,
    confirm: bool = Query(False, description="Must be true to permanently delete"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Permanently delete a single task already in Trash."""
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit confirmation (confirm=true) is required for permanent deletion.",
        )
    try:
        return trash_service.permanent_delete_task(db, task_id, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post("/bulk-restore")
def bulk_restore_trash(
    payload: TrashBulkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Restore multiple trashed tasks owned by the current user."""
    try:
        return trash_service.bulk_restore_tasks(db, payload.task_ids, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post("/bulk-delete")
def bulk_permanent_delete_trash(
    payload: TrashBulkRequest,
    confirm: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Permanently delete multiple selected trashed tasks."""
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit confirmation (confirm=true) is required for permanent deletion.",
        )
    try:
        return trash_service.bulk_permanent_delete(db, payload.task_ids, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.delete("/empty")
def empty_user_trash(
    payload: EmptyTrashRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Permanently delete all items in the authenticated user's Trash."""
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit confirmation is required to empty Trash.",
        )
    return trash_service.empty_trash(db, current_user.id)


@router.post("/cleanup-expired")
def cleanup_expired_user_trash(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Purge trashed tasks whose 30-day retention period has expired."""
    return trash_service.cleanup_expired_trash(db, user_id=current_user.id)
