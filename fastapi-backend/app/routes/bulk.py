from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.user import User
from app.schemas.bulk import BulkTaskActionRequest, BulkTaskActionResponse
from app.services import bulk_service

router = APIRouter(prefix="/api/tasks", tags=["Bulk Actions"])


@router.post("/bulk", response_model=BulkTaskActionResponse)
def bulk_task_action(
    payload: BulkTaskActionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Apply bulk operations safely across selected tasks owned by the authenticated user."""
    try:
        return bulk_service.execute_bulk_action(db, payload, current_user.id)
    except ValueError as err:
        msg = str(err)
        code = status.HTTP_404_NOT_FOUND if "not found" in msg.lower() or "unauthorized" in msg.lower() else status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)
