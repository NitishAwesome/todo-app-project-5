"""Isolated Phase 1 unit tests for Planova T-004 shared schemas, serialization, and notifications."""

from datetime import datetime, timedelta, timezone
import json
import os
import sys
from types import SimpleNamespace

from pydantic import ValidationError

BASE_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_BACKEND not in sys.path:
    sys.path.insert(0, BASE_BACKEND)

from app.models.notification import Notification
from app.schemas.review import (
    ReviewDecision,
    ReviewDecisionRequest,
    ReviewFilters,
    ReviewItem,
    ReviewPage,
    ReviewSnapshot,
    ReviewStats,
    ReviewStatus,
    ReviewStatusLookupRequest,
    ReviewStatuses,
    ReviewSubmitRequest,
    ReviewTarget,
    ReviewTargetType,
)
from app.services.review_notifications import (
    notify_review_decided,
    notify_review_submitted,
)
from app.services.review_serialization import serialize_review


class RecordingSession:
    """Minimal SQLAlchemy-Session stand-in that tracks added objects without committing."""

    def __init__(self) -> None:
        self.added: list[object] = []
        self.commit_calls = 0
        self.rollback_calls = 0

    def add(self, obj: object) -> None:
        self.added.append(obj)

    def commit(self) -> None:
        self.commit_calls += 1
        raise AssertionError("Notification helpers must never commit transactions")

    def rollback(self) -> None:
        self.rollback_calls += 1
        raise AssertionError("Notification helpers must never roll back transactions")


def expect_validation_error(fn, label: str) -> None:
    try:
        fn()
    except ValidationError:
        return
    raise AssertionError(f"Expected ValidationError for case: {label}")


def test_schema_validations() -> None:
    # 1. Valid submission with trimming and blank proof_url -> None
    sub = ReviewSubmitRequest(
        target_type="occurrence",
        target_id=41,
        completion_notes="   Completed and tested today's exercise.   ",
        proof_url="   ",
    )
    assert sub.target_type == ReviewTargetType.occurrence
    assert sub.target_id == 41
    assert sub.completion_notes == "Completed and tested today's exercise."
    assert sub.proof_url is None

    # Valid submission with https proof URL
    sub_with_url = ReviewSubmitRequest(
        target_type="task",
        target_id=7,
        completion_notes="Implemented feature and tests.",
        proof_url=" https://github.com/NitishAwesome/todo-app-project-5/pull/7 ",
    )
    assert sub_with_url.proof_url == "https://github.com/NitishAwesome/todo-app-project-5/pull/7"

    # 2. Valid admin decisions
    approve_blank = ReviewDecisionRequest(decision="approved", comments="   ")
    assert approve_blank.decision == ReviewDecision.approved
    assert approve_blank.comments is None

    approve_note = ReviewDecisionRequest(decision="approved", comments=" Looks clean! ")
    assert approve_note.comments == "Looks clean!"

    changes = ReviewDecisionRequest(
        decision="changes_requested",
        comments="  Add exception handling and document the test results.  ",
    )
    assert changes.decision == ReviewDecision.changes_requested
    assert changes.comments == "Add exception handling and document the test results."

    rejected = ReviewDecisionRequest(
        decision="rejected",
        comments="Incorrect task submitted.",
    )
    assert rejected.decision == ReviewDecision.rejected

    # 3. Invalid target type
    expect_validation_error(
        lambda: ReviewSubmitRequest(
            target_type="habit",  # type: ignore[arg-type]
            target_id=1,
            completion_notes="Done",
        ),
        "invalid target_type",
    )

    # 4. Invalid IDs (0, negative, bool, string, float)
    for bad_id in (0, -3, True, "12", 2.5):
        expect_validation_error(
            lambda v=bad_id: ReviewTarget(target_type="task", target_id=v),  # type: ignore[arg-type]
            f"invalid target_id={bad_id!r}",
        )

    # 5. Empty / whitespace-only completion notes
    for blank in ("", "   \n\t  "):
        expect_validation_error(
            lambda c=blank: ReviewSubmitRequest(
                target_type="task",
                target_id=1,
                completion_notes=c,
            ),
            "empty completion_notes",
        )

    # 6. Notes exceeding 2000 characters
    expect_validation_error(
        lambda: ReviewSubmitRequest(
            target_type="task",
            target_id=1,
            completion_notes="a" * 2001,
        ),
        "completion_notes > 2000",
    )
    max_notes = ReviewSubmitRequest(
        target_type="task",
        target_id=1,
        completion_notes="a" * 2000,
    )
    assert len(max_notes.completion_notes) == 2000

    # 7. Invalid proof URLs (non-http/s, credentials, control chars, >2048, whitespace)
    bad_urls = [
        "ftp://example.com/file.pdf",
        "javascript:alert(1)",
        "/relative/path",
        "https://user:pass@example.com/proof",
        "https://user@example.com/proof",
        "https://example.com/proof\ninjection",
        "https://example.com/proof\x00null",
        "https://example.com/" + ("x" * 2040),
        "https://example.com/has space",
        "https://",
    ]
    for bad_url in bad_urls:
        expect_validation_error(
            lambda u=bad_url: ReviewSubmitRequest(
                target_type="task",
                target_id=1,
                completion_notes="Valid note",
                proof_url=u,
            ),
            f"invalid proof_url={bad_url!r}",
        )

    # 8. Missing rejection reason
    for missing in (None, "", "   "):
        expect_validation_error(
            lambda c=missing: ReviewDecisionRequest(decision="rejected", comments=c),
            "missing rejection comments",
        )

    # 9. Missing changes-requested feedback
    for missing in (None, "", "   "):
        expect_validation_error(
            lambda c=missing: ReviewDecisionRequest(decision="changes_requested", comments=c),
            "missing changes_requested comments",
        )

    # Comment exceeding 2000 characters
    expect_validation_error(
        lambda: ReviewDecisionRequest(decision="approved", comments="x" * 2001),
        "decision comments > 2000",
    )

    # 10. Duplicate batch targets & distinct targets across types
    expect_validation_error(
        lambda: ReviewStatusLookupRequest(
            targets=[
                ReviewTarget(target_type="task", target_id=5),
                ReviewTarget(target_type="task", target_id=5),
            ]
        ),
        "duplicate batch targets",
    )
    distinct_cross_type = ReviewStatusLookupRequest(
        targets=[
            ReviewTarget(target_type="task", target_id=5),
            ReviewTarget(target_type="occurrence", target_id=5),
            ReviewTarget(target_type="assignment", target_id=5),
        ]
    )
    assert len(distinct_cross_type.targets) == 3

    # 11. Empty batch & batch exceeding 50 targets
    expect_validation_error(
        lambda: ReviewStatusLookupRequest(targets=[]),
        "empty batch",
    )
    expect_validation_error(
        lambda: ReviewStatusLookupRequest(
            targets=[ReviewTarget(target_type="task", target_id=i) for i in range(1, 52)]
        ),
        "batch > 50 targets",
    )
    exact_50 = ReviewStatusLookupRequest(
        targets=[ReviewTarget(target_type="task", target_id=i) for i in range(1, 51)]
    )
    assert len(exact_50.targets) == 50

    # 12. Unexpected request properties rejected (extra='forbid')
    expect_validation_error(
        lambda: ReviewSubmitRequest.model_validate(
            {
                "target_type": "task",
                "target_id": 1,
                "completion_notes": "Done",
                "submitted_by": 999,
            }
        ),
        "unexpected field on ReviewSubmitRequest",
    )
    expect_validation_error(
        lambda: ReviewDecisionRequest.model_validate(
            {
                "decision": "approved",
                "comments": "Ok",
                "reviewed_by": 1,
            }
        ),
        "unexpected field on ReviewDecisionRequest",
    )
    expect_validation_error(
        lambda: ReviewStatusLookupRequest.model_validate(
            {"targets": [{"target_type": "task", "target_id": 1}], "extra_flag": True}
        ),
        "unexpected field on ReviewStatusLookupRequest",
    )
    expect_validation_error(
        lambda: ReviewFilters.model_validate({"q": "test", "unexpected": 1}),
        "unexpected field on ReviewFilters",
    )

    # Filters q normalization
    f_blank = ReviewFilters(q="   ")
    assert f_blank.q is None
    expect_validation_error(lambda: ReviewFilters(q="a" * 101), "q > 100")


def test_utc_serialization_and_serializer() -> None:
    naive_submitted = datetime(2026, 12, 2, 4, 35, 0)
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    aware_reviewed = datetime(2026, 12, 2, 10, 30, 0, tzinfo=ist_tz)  # == 05:00:00Z

    pending_orm = SimpleNamespace(
        id=101,
        target_type="occurrence",
        target_id=41,
        submitted_by=7,
        submitter_name="Demo User",
        assigned_admin_id=2,  # internal field must NOT leak into DTO
        title="Daily Java practice",
        source_snapshot={
            "description": "Write and test a Java program",
            "instructions": None,
            "priority": "High",
            "due_date": "2026-12-02",
            "completed_at": "2026-12-02T04:30:00+00:00",
            "task_id": 25,
            "team_task_id": None,
            "occurrence_date": "2026-12-02",
            "checklist": [{"label": "Write code", "completed": True}],
        },
        completion_notes="Completed and tested today's exercise.",
        proof_url=None,
        review_status="pending_review",
        attempt_number=1,
        submitted_at=naive_submitted,
        feedback=SimpleNamespace(  # even if non-None, pending must yield feedback=None
            reviewed_by=2,
            reviewer_name="Admin",
            decision="approved",
            comments="stale",
            reviewed_at=aware_reviewed,
        ),
    )

    pending_item = serialize_review(pending_orm)
    assert isinstance(pending_item, ReviewItem)
    assert pending_item.feedback is None
    pending_json = json.loads(pending_item.model_dump_json())
    assert "assigned_admin_id" not in pending_json
    assert pending_json["submitted_at"] == "2026-12-02T04:35:00Z"
    assert pending_json["source_snapshot"]["completed_at"] == "2026-12-02T04:30:00Z"

    decided_orm = SimpleNamespace(
        id=102,
        target_type="assignment",
        target_id=19,
        submitted_by=8,
        submitter_name="Teammate",
        assigned_admin_id=2,
        title="Team Sprint Task",
        source_snapshot={
            "description": "Team deliverables",
            "instructions": "Verify all edge cases",
            "priority": "Medium",
            "due_date": "2026-12-03",
            "completed_at": None,
            "task_id": None,
            "team_task_id": 5,
            "occurrence_date": None,
            "checklist": [{"label": "Unit tests", "completed": True}],
        },
        completion_notes="Finished assigned checklist.",
        proof_url="https://example.com/pr/12",
        review_status=ReviewStatus.changes_requested,
        attempt_number=2,
        submitted_at=naive_submitted,
        feedback=SimpleNamespace(
            reviewed_by=None,  # deleted reviewer account allowed
            reviewer_name="Demo Admin",
            decision=ReviewDecision.changes_requested,
            comments="Add error state screenshots.",
            reviewed_at=aware_reviewed,
        ),
    )

    decided_item = serialize_review(decided_orm)
    decided_json = json.loads(decided_item.model_dump_json())
    assert decided_json["feedback"] == {
        "reviewed_by": None,
        "reviewer_name": "Demo Admin",
        "decision": "changes_requested",
        "comments": "Add error state screenshots.",
        "reviewed_at": "2026-12-02T05:00:00Z",
    }

    # Verify container schemas
    page = ReviewPage(items=[decided_item], total=1, page=1, page_size=20, total_pages=1)
    statuses = ReviewStatuses(
        items=[{"target_type": "task", "target_id": 1, "latest": None}]
    )
    stats = ReviewStats(total=1, pending_review=0, approved=0, changes_requested=1, rejected=0)
    assert page.total_pages == 1
    assert statuses.items[0].latest is None
    assert stats.changes_requested == 1


def test_notification_helpers() -> None:
    admin1 = SimpleNamespace(id=1, name="Admin One", role="Admin", is_active=True)
    admin2 = SimpleNamespace(id=2, name="Admin Two", role="Admin", is_active=True)
    inactive_admin = SimpleNamespace(id=3, name="Old Admin", role="Admin", is_active=False)
    regular_user = SimpleNamespace(id=4, name="Normal User", role="User", is_active=True)
    submitter_admin = SimpleNamespace(id=5, name="Self Admin", role="Admin", is_active=True)

    # Personal / occurrence submission notifies active admins excluding submitter & inactive & non-admins
    db = RecordingSession()
    occurrence_sub = SimpleNamespace(
        id=101,
        target_type="occurrence",
        target_id=41,
        submitted_by=5,
        submitter_name="Self Admin",
        assigned_admin_id=None,
        title="Daily Java practice",
        completion_notes="SECRET_NOTES_SHOULD_NOT_LEAK",
        proof_url="https://secret.example.com/private-proof",
    )
    created = notify_review_submitted(
        db,
        occurrence_sub,
        [admin1, admin1, admin2, inactive_admin, regular_user, submitter_admin],
    )
    assert len(created) == 2
    assert len(db.added) == 2
    assert db.commit_calls == 0 and db.rollback_calls == 0
    assert [n.user_id for n in created] == [1, 2]
    for n in created:
        assert isinstance(n, Notification)
        assert n.type == "review_submitted"
        assert n.task_id is None
        assert n.assignment_id is None
        assert n.habit_id is None
        assert n.reminder_id is None
        assert n.action_url == "/app?tab=admin-reviews&review_id=101"
        assert n.dedup_key == f"review:submit:101:{n.user_id}"
        assert n.is_read is False
        assert "SECRET_NOTES_SHOULD_NOT_LEAK" not in n.message
        assert "private-proof" not in n.message

    # Assignment submission notifies ONLY captured assigning admin if eligible
    db_assign = RecordingSession()
    assign_sub = SimpleNamespace(
        id=202,
        target_type="assignment",
        target_id=19,
        submitted_by=4,
        submitter_name="Normal User",
        assigned_admin_id=2,
        title="Team Work",
        completion_notes="PRIVATE_ASSIGNMENT_NOTES",
        proof_url="https://example.com/hidden",
    )
    created_assign = notify_review_submitted(
        db_assign,
        assign_sub,
        [admin1, admin2, inactive_admin, regular_user],
    )
    assert [n.user_id for n in created_assign] == [2]
    assert created_assign[0].dedup_key == "review:submit:202:2"
    assert created_assign[0].action_url == "/app?tab=admin-reviews&review_id=202"

    # Assignment where assigned_admin_id is None notifies nobody
    db_null_assign = RecordingSession()
    null_assign_sub = SimpleNamespace(
        id=203,
        target_type="assignment",
        target_id=20,
        submitted_by=4,
        submitter_name="Normal User",
        assigned_admin_id=None,
    )
    assert notify_review_submitted(db_null_assign, null_assign_sub, [admin1, admin2]) == []

    # Decision notifications go only to submission owner
    expected_types = {
        "approved": "review_approved",
        "changes_requested": "review_changes_requested",
        "rejected": "review_rejected",
    }
    for dec, expected_type in expected_types.items():
        db_dec = RecordingSession()
        fb = SimpleNamespace(
            reviewed_by=2,
            reviewer_name="Demo Admin",
            decision=dec,
            comments="PRIVATE_FEEDBACK_COMMENTS_DO_NOT_EXPOSE",
        )
        notif = notify_review_decided(db_dec, occurrence_sub, fb)
        assert len(db_dec.added) == 1
        assert notif.user_id == 5
        assert notif.type == expected_type
        assert notif.task_id is None
        assert notif.assignment_id is None
        assert notif.action_url == "/app?tab=my-reviews&target_type=occurrence&target_id=41"
        assert notif.dedup_key == "review:decision:101:5"
        assert "PRIVATE_FEEDBACK_COMMENTS_DO_NOT_EXPOSE" not in notif.message
        assert "SECRET_NOTES_SHOULD_NOT_LEAK" not in notif.message


if __name__ == "__main__":
    test_schema_validations()
    print("[PASS] test_schema_validations")
    test_utc_serialization_and_serializer()
    print("[PASS] test_utc_serialization_and_serializer")
    test_notification_helpers()
    print("[PASS] test_notification_helpers")
    print("T004_FOUNDATION_BACKEND_TESTS_PASSED")
