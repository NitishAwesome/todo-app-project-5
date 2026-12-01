from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.user import User
from app.schemas.dependency import (
    DependencyAddRequest,
    DependencyLinkResponse,
    TaskDependencyInfoResponse,
)
from app.services import dependency_service

router = APIRouter(tags=["Dependencies"])


@router.get("/api/tasks/{task_id}/dependencies", response_model=TaskDependencyInfoResponse)
def get_task_dependencies(
    task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retrieve prerequisites (depends_on), dependent tasks (blocking), and blocked status."""
    try:
        return dependency_service.get_task_dependency_info(db, task_id, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))


@router.post(
    "/api/tasks/{task_id}/dependencies",
    response_model=DependencyLinkResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_task_dependency(
    task_id: int,
    payload: DependencyAddRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a prerequisite dependency with strict cycle, duplicate, and ownership validation."""
    try:
        return dependency_service.add_dependency(
            db, task_id, payload.depends_on_task_id, current_user.id
        )
    except ValueError as err:
        msg = str(err)
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in msg.lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=msg)


@router.delete("/api/tasks/{task_id}/dependencies/{depends_on_task_id}")
def remove_task_dependency(
    task_id: int,
    depends_on_task_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a prerequisite link."""
    try:
        return dependency_service.remove_dependency(db, task_id, depends_on_task_id, current_user.id)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))
