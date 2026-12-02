"""FastAPI routes for Planova AI Smart Task Prioritizer and Provider Comparison."""

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.dependencies.auth import get_current_user
from app.dependencies.database import get_db
from app.models.user import User
from app.schemas.ai_prioritizer import (
    AICompareRequest,
    AICompareResponse,
    AIPrioritizeResponse,
)
from app.services import ai_prioritizer_service
from app.services.ai_providers import AIProviderError

router = APIRouter(
    prefix="/api/ai",
    tags=["AI Prioritizer"],
)


@router.post("/prioritize", response_model=AIPrioritizeResponse)
def prioritize_tasks(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Analyze the authenticated user's incomplete tasks across deadlines,
    priority, status, and workload, returning AI-ranked recommendations.
    """
    try:
        return ai_prioritizer_service.prioritize_user_tasks(db, current_user)
    except AIProviderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from None


@router.post("/compare", response_model=AICompareResponse)
def compare_ai_providers(
    payload: AICompareRequest = Body(default_factory=AICompareRequest),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Run Google Gemini and Groq concurrently on the authenticated user's identical
    deterministic task context (1 live run or 3-trial live latency benchmark).
    """
    return ai_prioritizer_service.compare_user_tasks(
        db=db,
        current_user=current_user,
        trials=payload.trials,
    )
