from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.dependencies.database import get_db
from app.dependencies.auth import get_current_user
from app.models.user import User
from app.models.task import Task
from app.models.team_task import TaskAssignment
from app.models.review import TaskReviewSubmission
from app.schemas.review_submission import (
    ReviewSubmissionCreate,
    ReviewSubmissionResponse,
)

router = APIRouter(
    prefix="/api/review-submissions",
    tags=["Review Submissions"],
)


def _latest_submission(db: Session, user_id: int, target_type: str, target_id: int):
    return (
        db.query(TaskReviewSubmission)
        .filter(
            TaskReviewSubmission.submitted_by == user_id,
            TaskReviewSubmission.target_type == target_type,
            TaskReviewSubmission.target_id == target_id,
        )
        .order_by(TaskReviewSubmission.attempt_number.desc())
        .first()
    )


def _create_submission(
    db: Session,
    current_user: User,
    target_type: str,
    target_id: int,
    title: str,
    source_snapshot: dict,
    assigned_admin_id: int | None,
    submission_data: ReviewSubmissionCreate,
):
    latest = _latest_submission(db, current_user.id, target_type, target_id)

    if latest:
        if latest.review_status == "changes_requested":
            raise HTTPException(
                status_code=409,
                detail="Changes were requested. Use the resubmit endpoint instead.",
            )
        raise HTTPException(
            status_code=409,
            detail="This item has already been submitted and cannot be submitted again.",
        )

    submission = TaskReviewSubmission(
        target_type=target_type,
        target_id=target_id,
        submitted_by=current_user.id,
        submitter_name=current_user.name,
        assigned_admin_id=assigned_admin_id,
        title=title,
        source_snapshot=source_snapshot,
        completion_notes=submission_data.completion_notes,
        proof_url=submission_data.proof_url,
        review_status="pending_review",
        attempt_number=1,
    )

    db.add(submission)
    db.commit()
    db.refresh(submission)
    return submission


@router.post("/tasks/{task_id}", response_model=ReviewSubmissionResponse, status_code=201)
def submit_personal_task(
    task_id: int,
    submission_data: ReviewSubmissionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    task = (
        db.query(Task)
        .filter(
            Task.id == task_id,
            Task.user_id == current_user.id,
            Task.deleted_at.is_(None),
        )
        .with_for_update()
        .first()
    )

    if not task:
        raise HTTPException(status_code=404, detail="Task not found.")

    if task.status != "Completed":
        raise HTTPException(
            status_code=400,
            detail="Only completed tasks can be submitted for review.",
        )

    return _create_submission(
        db=db,
        current_user=current_user,
        target_type="task",
        target_id=task.id,
        title=task.title,
        source_snapshot={
            "title": task.title,
            "description": task.description,
            "status": task.status,
            "priority": task.priority,
        },
        assigned_admin_id=None,
        submission_data=submission_data,
    )


@router.post(
    "/assignments/{assignment_id}",
    response_model=ReviewSubmissionResponse,
    status_code=201,
)
def submit_team_assignment(
    assignment_id: int,
    submission_data: ReviewSubmissionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assignment = (
        db.query(TaskAssignment)
        .filter(
            TaskAssignment.id == assignment_id,
            TaskAssignment.user_id == current_user.id,
        )
        .with_for_update()
        .first()
    )

    if not assignment:
        raise HTTPException(status_code=404, detail="Assignment not found.")

    if assignment.status != "Completed":
        raise HTTPException(
            status_code=400,
            detail="Only completed assignments can be submitted for review.",
        )

    team_task = assignment.team_task

    return _create_submission(
        db=db,
        current_user=current_user,
        target_type="assignment",
        target_id=assignment.id,
        title=team_task.title,
        source_snapshot={
            "title": team_task.title,
            "description": team_task.description,
            "instructions": team_task.instructions,
            "assignment_status": assignment.status,
            "progress_percent": assignment.progress_percent,
            "assignment_notes": assignment.notes,
        },
        assigned_admin_id=team_task.admin_id,
        submission_data=submission_data,
    )


@router.get("/my", response_model=list[ReviewSubmissionResponse])
def get_my_submissions(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return (
        db.query(TaskReviewSubmission)
        .filter(TaskReviewSubmission.submitted_by == current_user.id)
        .order_by(TaskReviewSubmission.submitted_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/{submission_id}", response_model=ReviewSubmissionResponse)
def get_my_submission(
    submission_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    submission = (
        db.query(TaskReviewSubmission)
        .filter(
            TaskReviewSubmission.id == submission_id,
            TaskReviewSubmission.submitted_by == current_user.id,
        )
        .first()
    )

    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found.")

    return submission


@router.post(
    "/{submission_id}/resubmit",
    response_model=ReviewSubmissionResponse,
    status_code=201,
)
def resubmit_submission(
    submission_id: int,
    submission_data: ReviewSubmissionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    previous = (
        db.query(TaskReviewSubmission)
        .filter(
            TaskReviewSubmission.id == submission_id,
            TaskReviewSubmission.submitted_by == current_user.id,
        )
        .with_for_update()
        .first()
    )

    if not previous:
        raise HTTPException(status_code=404, detail="Submission not found.")

    latest = _latest_submission(
        db,
        current_user.id,
        previous.target_type,
        previous.target_id,
    )

    if latest.id != previous.id:
        raise HTTPException(
            status_code=409,
            detail="Only the latest submission can be resubmitted.",
        )

    if previous.review_status != "changes_requested":
        raise HTTPException(
            status_code=409,
            detail="Resubmission is allowed only when changes are requested.",
        )

    assigned_admin_id = previous.assigned_admin_id

    if previous.target_type == "task":
        task = (
            db.query(Task)
            .filter(
                Task.id == previous.target_id,
                Task.user_id == current_user.id,
                Task.deleted_at.is_(None),
            )
            .with_for_update()
            .first()
        )

        if not task:
            raise HTTPException(status_code=404, detail="Task not found.")

        if task.status != "Completed":
            raise HTTPException(status_code=400, detail="Task must remain completed.")

        title = task.title
        source_snapshot = {
            "title": task.title,
            "description": task.description,
            "status": task.status,
            "priority": task.priority,
        }

    elif previous.target_type == "assignment":
        assignment = (
            db.query(TaskAssignment)
            .filter(
                TaskAssignment.id == previous.target_id,
                TaskAssignment.user_id == current_user.id,
            )
            .with_for_update()
            .first()
        )

        if not assignment:
            raise HTTPException(status_code=404, detail="Assignment not found.")

        if assignment.status != "Completed":
            raise HTTPException(
                status_code=400,
                detail="Assignment must remain completed.",
            )

        team_task = assignment.team_task
        title = team_task.title
        assigned_admin_id = team_task.admin_id
        source_snapshot = {
            "title": team_task.title,
            "description": team_task.description,
            "instructions": team_task.instructions,
            "assignment_status": assignment.status,
            "progress_percent": assignment.progress_percent,
            "assignment_notes": assignment.notes,
        }

    else:
        raise HTTPException(
            status_code=400,
            detail="This submission type is not supported for resubmission.",
        )

    next_attempt = (
        db.query(func.max(TaskReviewSubmission.attempt_number))
        .filter(
            TaskReviewSubmission.submitted_by == current_user.id,
            TaskReviewSubmission.target_type == previous.target_type,
            TaskReviewSubmission.target_id == previous.target_id,
        )
        .scalar()
        or 0
    ) + 1

    new_submission = TaskReviewSubmission(
        target_type=previous.target_type,
        target_id=previous.target_id,
        submitted_by=current_user.id,
        submitter_name=current_user.name,
        assigned_admin_id=assigned_admin_id,
        title=title,
        source_snapshot=source_snapshot,
        completion_notes=submission_data.completion_notes,
        proof_url=submission_data.proof_url,
        review_status="pending_review",
        attempt_number=next_attempt,
    )

    db.add(new_submission)
    db.commit()
    db.refresh(new_submission)

    return new_submission
