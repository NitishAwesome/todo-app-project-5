"""Schema and ORM verification suite for Planova T-004 (v9 migration).
Runs against local .env database inside a rolled-back transaction so existing data is untouched.
"""

from datetime import datetime, timezone
import argparse
import os
import sys

from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import configure_mappers

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv

parser = argparse.ArgumentParser(description="Planova T-004 Schema Verification")
parser.add_argument("--env", type=str, default=None, help="Path to local MySQL env file")
args, _ = parser.parse_known_args()

if args.env:
    env_target = args.env if os.path.isabs(args.env) else os.path.abspath(os.path.join(os.getcwd(), args.env))
    load_dotenv(env_target, override=True)
else:
    load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)

_host = (os.getenv("DB_HOST") or "localhost").strip().lower()
_port = int((os.getenv("DB_PORT") or "3306").strip())
_ssl = (os.getenv("DB_SSL") or "false").strip().lower()
if "tidb" in _host or _port == 4000 or _ssl in ("true", "1", "yes"):
    raise RuntimeError(
        f"BLOCKED_CLOUD_DB: Refusing to run schema verification against non-local/TLS target {_host}:{_port}."
    )

from app.database.session import engine, SessionLocal
from app.models import User, TaskReviewSubmission, TaskReviewFeedback


def verify_schema() -> None:
    print("=" * 70)
    print("PLANOVA T-004 — DATABASE SCHEMA & ORM VERIFICATION")
    print("=" * 70)

    configure_mappers()
    print("[PASS] SQLAlchemy mappers configured cleanly")

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    expected_22 = {
        "assignment_discussions",
        "categories",
        "habit_logs",
        "habits",
        "notifications",
        "reminders",
        "schema_migrations",
        "subtasks",
        "tags",
        "task_activity_logs",
        "task_assignments",
        "task_dependencies",
        "task_occurrence_subtask_states",
        "task_occurrences",
        "task_recurrence_rules",
        "task_review_feedback",
        "task_review_submissions",
        "task_tags",
        "tasks",
        "team_tasks",
        "user_preferences",
        "users",
    }
    missing = sorted(expected_22 - tables)
    assert not missing, f"Missing expected tables: {missing}"
    print(f"[PASS] All 22 expected tables exist (total discovered: {len(tables)})")

    trs_cols = [c["name"] for c in inspector.get_columns("task_review_submissions")]
    expected_trs = [
        "id", "target_type", "target_id", "submitted_by", "submitter_name",
        "assigned_admin_id", "title", "source_snapshot", "completion_notes",
        "proof_url", "review_status", "attempt_number", "submitted_at",
    ]
    assert trs_cols == expected_trs, f"task_review_submissions mismatch: {trs_cols}"
    print("[PASS] task_review_submissions has exact 13 columns in order")

    trf_cols = [c["name"] for c in inspector.get_columns("task_review_feedback")]
    expected_trf = [
        "id", "submission_id", "reviewed_by", "reviewer_name",
        "decision", "comments", "reviewed_at",
    ]
    assert trf_cols == expected_trf, f"task_review_feedback mismatch: {trf_cols}"
    print("[PASS] task_review_feedback has exact 7 columns in order")

    # Verify existing Task / TaskAssignment columns were NOT altered
    task_cols = {c["name"] for c in inspector.get_columns("tasks")}
    ta_cols = {c["name"] for c in inspector.get_columns("task_assignments")}
    assert "review_status" not in task_cols, "tasks must NOT have review_status column"
    assert "review_status" not in ta_cols, "task_assignments must NOT have review_status column"
    print("[PASS] Existing tasks and task_assignments tables remain unaltered")

    # Verify indexes & unique constraints
    trs_indexes = {idx["name"] for idx in inspector.get_indexes("task_review_submissions")}
    trs_uniques = {uc["name"] for uc in inspector.get_unique_constraints("task_review_submissions")}
    assert "uq_review_target_attempt" in (trs_indexes | trs_uniques), "Missing uq_review_target_attempt"
    for idx_name in ("ix_review_status_date", "ix_review_admin_status", "ix_review_owner_date"):
        assert idx_name in trs_indexes, f"Missing index {idx_name}"

    trf_indexes = {idx["name"] for idx in inspector.get_indexes("task_review_feedback")}
    assert "ix_review_feedback_reviewer" in trf_indexes, "Missing index ix_review_feedback_reviewer"
    print("[PASS] All required indexes and unique constraints verified")

    # Transactional ORM round-trip test (rolled back so DB data stays clean)
    db = SessionLocal()
    try:
        submitter = User(
            name="Schema Test User",
            email="schema_test_user_t004@example.com",
            password_hash="$2b$10$DUMMYHASH00000000000000000000000000000000000000000",
            role="User",
            is_active=True,
        )
        reviewer = User(
            name="Schema Test Admin",
            email="schema_test_admin_t004@example.com",
            password_hash="$2b$10$DUMMYHASH00000000000000000000000000000000000000000",
            role="Admin",
            is_active=True,
        )
        db.add_all([submitter, reviewer])
        db.flush()

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        sub = TaskReviewSubmission(
            target_type="task",
            target_id=999999,
            submitted_by=submitter.id,
            submitter_name=submitter.name,
            assigned_admin_id=None,
            title="Verify T-004 schema",
            source_snapshot={
                "description": "Test",
                "instructions": None,
                "priority": "High",
                "due_date": "2026-12-04",
                "completed_at": None,
                "task_id": 999999,
                "team_task_id": None,
                "occurrence_date": None,
                "checklist": [],
            },
            completion_notes="Done",
            proof_url=None,
            review_status="pending_review",
            attempt_number=1,
            submitted_at=now_utc,
        )
        db.add(sub)
        db.flush()

        fb = TaskReviewFeedback(
            submission_id=sub.id,
            reviewed_by=reviewer.id,
            reviewer_name=reviewer.name,
            decision="approved",
            comments="Looks good",
            reviewed_at=now_utc,
        )
        sub.review_status = "approved"
        db.add(fb)
        db.flush()

        assert sub.feedback is fb
        assert fb.submission is sub

        # Confirm unique constraint blocks duplicate attempt 1
        dup = TaskReviewSubmission(
            target_type="task",
            target_id=999999,
            submitted_by=submitter.id,
            submitter_name=submitter.name,
            assigned_admin_id=None,
            title="Duplicate attempt",
            source_snapshot=sub.source_snapshot,
            completion_notes="Dup",
            review_status="pending_review",
            attempt_number=1,
            submitted_at=now_utc,
        )
        sp = db.begin_nested()
        try:
            db.add(dup)
            db.flush()
            raise AssertionError("Duplicate attempt_number should have failed unique constraint")
        except IntegrityError:
            sp.rollback()
        print("[PASS] ORM relationships & unique attempt constraint verified (rolled back cleanly)")
    finally:
        db.rollback()
        db.close()

    print("\nT004_SCHEMA_VERIFICATION_PASSED")


if __name__ == "__main__":
    verify_schema()
