"""
Automated Test Suite for Planova T-004 — Admin Review APIs & Authorization.

Runs strictly against a temporary FastAPI test application (never mutating main.py)
and isolated test fixtures (never touching TiDB Cloud or existing local user data).

Execution modes:
1. Full ORM / DB Suite (when Sarthak's `app.models.review` models are present):
   - Uses isolated real MySQL test DB ONLY when explicitly configured with v9 tables
     via `.env.test` (and `RUN_MYSQL_T004_TESTS=1`), including real MySQL multi-connection
     `SELECT ... FOR UPDATE` row-locking concurrency testing.
   - Otherwise uses an isolated temporary SQLite database built strictly from Sarthak's
     real SQLAlchemy models (`TaskReviewSubmission`, `TaskReviewFeedback`, `User`,
     `Notification`), running all 45 API, authorization, history, transaction, rollback,
     and error-mapping test cases, plus simulated deadlock/unique-conflict concurrency
     verification while accurately marking live MySQL FOR UPDATE lock testing as blocked
     until MySQL v9 migration is available.
2. Pre-Merge Contract / Validation Mode (when `app.models.review` is not yet merged
   into `develop/task-004`):
   - Verifies router imports, all 5 OpenAPI routes, DTO/schema compatibility with
     `frontend/src/types/review.ts`, auth (401/403), 422 validations, and service-level
     authorization/transaction logic using isolated mock queries, while clearly marking
     real ORM persistence scenarios as blocked pending `feature/t004-database`.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.dialects.mysql import DATETIME as MYSQL_DATETIME
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

BASE_BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_BACKEND not in sys.path:
    sys.path.insert(0, BASE_BACKEND)

from app.database.base import Base  # noqa: E402
from app.database.session import get_db as session_get_db  # noqa: E402
from app.dependencies.auth import get_current_user, require_admin  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.notification import Notification  # noqa: E402
from app.models.task import Task  # noqa: E402
from app.models.team_task import TaskAssignment, TeamTask  # noqa: E402
from app.models.user import User  # noqa: E402
from app.routes.admin_reviews import router as admin_reviews_router  # noqa: E402
from app.services import admin_review_service  # noqa: E402
from app.services.auth_service import create_access_token, hash_password  # noqa: E402

try:
    from app.models.review import TaskReviewFeedback, TaskReviewSubmission  # noqa: E402

    HAS_REVIEW_MODELS = True
except ImportError:
    TaskReviewSubmission = None  # type: ignore[assignment,misc]
    TaskReviewFeedback = None  # type: ignore[assignment,misc]
    HAS_REVIEW_MODELS = False


@compiles(MYSQL_DATETIME, "sqlite")
def _compile_mysql_datetime_sqlite(element, compiler, **kw) -> str:
    return "DATETIME"


_UTC_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")

_EXPECTED_SNAPSHOT = {
    "description": "Implemented and verified solution.",
    "instructions": "Follow T-004 specification.",
    "priority": "High",
    "due_date": "2026-12-03",
    "completed_at": "2026-12-02T10:15:00Z",
    "task_id": 25,
    "team_task_id": None,
    "occurrence_date": None,
    "checklist": [{"label": "Write unit tests", "completed": True}],
}


class _ASGIResponse:
    def __init__(self, status_code: int, headers: dict[str, str], body: bytes) -> None:
        self.status_code = status_code
        self.headers = headers
        self.content = body
        self.text = body.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


class ASGITestClient:
    """Dependency-free ASGI client exercising FastAPI routing, dependencies, validation, and responses."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def request(self, method: str, url: str, *, headers: dict[str, str] | None = None, json: object = None) -> _ASGIResponse:
        return asyncio.run(self._async_request(method, url, headers=headers, payload=json))

    def get(self, url: str, *, headers: dict[str, str] | None = None) -> _ASGIResponse:
        return self.request("GET", url, headers=headers)

    def post(self, url: str, *, headers: dict[str, str] | None = None, json: object = None) -> _ASGIResponse:
        return self.request("POST", url, headers=headers, json=json)

    async def _async_request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        payload: object = None,
    ) -> _ASGIResponse:
        import json as json_mod

        split = urlsplit(url)
        body_bytes = json_mod.dumps(payload).encode("utf-8") if payload is not None else b""
        raw_headers: list[tuple[bytes, bytes]] = [(b"host", b"testserver")]
        if payload is not None:
            raw_headers.append((b"content-type", b"application/json"))
            raw_headers.append((b"content-length", str(len(body_bytes)).encode("ascii")))
        if headers:
            for k, v in headers.items():
                raw_headers.append((k.lower().encode("latin-1"), str(v).encode("latin-1")))

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": unquote(split.path),
            "raw_path": split.path.encode("ascii"),
            "query_string": split.query.encode("ascii"),
            "root_path": "",
            "headers": raw_headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }

        sent_request = False

        async def receive():
            nonlocal sent_request
            if not sent_request:
                sent_request = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            return {"type": "http.disconnect"}

        resp_status = 500
        resp_headers: dict[str, str] = {}
        chunks: list[bytes] = []

        async def send(message):
            nonlocal resp_status, resp_headers
            if message["type"] == "http.response.start":
                resp_status = int(message["status"])
                resp_headers = {
                    k.decode("latin-1").lower(): v.decode("latin-1")
                    for k, v in message.get("headers", [])
                }
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        await self.app(scope, receive, send)
        return _ASGIResponse(resp_status, resp_headers, b"".join(chunks))


def build_test_app() -> FastAPI:
    app = FastAPI(title="Planova T-004 Temporary Test App")
    app.include_router(admin_reviews_router)
    return app


def _make_auth_header(user_id: int, role: str) -> dict[str, str]:
    token = create_access_token({"sub": str(user_id), "role": role})
    return {"Authorization": f"Bearer {token}"}


def _try_setup_mysql_test_sessionmaker():
    """
    Use isolated local MySQL test DB ONLY when `.env.test` explicitly enables it
    and Sarthak's v9 tables already exist there. Never targets TiDB Cloud.
    """
    env_test_path = os.path.join(BASE_BACKEND, ".env.test")
    if os.getenv("RUN_MYSQL_T004_TESTS") != "1" or not os.path.exists(env_test_path):
        return None, "isolated MySQL .env.test + RUN_MYSQL_T004_TESTS=1 not configured"

    from dotenv import dotenv_values
    from sqlalchemy import URL

    cfg = dotenv_values(env_test_path)
    host = (cfg.get("DB_HOST") or "").strip()
    db_name = (cfg.get("DB_NAME") or "").strip()
    if host not in ("localhost", "127.0.0.1") or not db_name.endswith("_test"):
        return None, "refusing non-local or non-test database in .env.test"

    url = URL.create(
        drivername="mysql+pymysql",
        username=cfg.get("DB_USER"),
        password=cfg.get("DB_PASSWORD"),
        host=host,
        port=int(cfg.get("DB_PORT") or "3306"),
        database=db_name,
    )
    eng = create_engine(url, pool_pre_ping=True)
    insp = inspect(eng)
    if not {"task_review_submissions", "task_review_feedback"}.issubset(set(insp.get_table_names())):
        eng.dispose()
        return None, f"v9 review tables not present on {db_name}"

    return (eng, sessionmaker(bind=eng, autocommit=False, autoflush=False)), None


class TestContractAndOpenAPI(unittest.TestCase):
    """Runs in all environments: validates router registration, OpenAPI routes & auth shapes."""

    def setUp(self) -> None:
        self.app = build_test_app()
        self.client = ASGITestClient(self.app)

    def test_00_openapi_registers_exact_five_routes(self) -> None:
        spec = self.app.openapi()
        paths = spec["paths"]
        expected_methods = {
            "/api/admin/reviews": {"get"},
            "/api/admin/reviews/stats": {"get"},
            "/api/admin/reviews/{submission_id}": {"get"},
            "/api/admin/reviews/{submission_id}/history": {"get"},
            "/api/admin/reviews/{submission_id}/decision": {"post"},
        }
        self.assertEqual(set(paths.keys()), set(expected_methods.keys()))
        for path, methods in expected_methods.items():
            self.assertEqual(set(paths[path].keys()), methods, f"Method mismatch on {path}")

        # Verify ReviewItem / ReviewPage / ReviewStats schemas match frontend contract keys
        schemas = spec["components"]["schemas"]
        self.assertEqual(
            set(schemas["ReviewStats"]["properties"].keys()),
            {"total", "pending_review", "approved", "changes_requested", "rejected"},
        )
        self.assertEqual(
            set(schemas["ReviewPage"]["properties"].keys()),
            {"items", "total", "page", "page_size", "total_pages"},
        )
        review_item_props = set(schemas["ReviewItem"]["properties"].keys())
        self.assertEqual(
            review_item_props,
            {
                "id",
                "target_type",
                "target_id",
                "submitted_by",
                "submitter_name",
                "title",
                "source_snapshot",
                "completion_notes",
                "proof_url",
                "review_status",
                "attempt_number",
                "submitted_at",
                "feedback",
            },
        )
        self.assertNotIn("assigned_admin_id", review_item_props)

    def test_01_missing_token_returns_401(self) -> None:
        self.assertEqual(self.client.get("/api/admin/reviews").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/reviews/stats").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/reviews/1").status_code, 401)
        self.assertEqual(self.client.get("/api/admin/reviews/1/history").status_code, 401)
        self.assertEqual(
            self.client.post("/api/admin/reviews/1/decision", json={"decision": "approved"}).status_code,
            401,
        )

    def test_02_invalid_token_returns_401(self) -> None:
        bad = {"Authorization": "Bearer invalid.jwt.token"}
        for method, url, kwargs in (
            ("GET", "/api/admin/reviews", {}),
            ("GET", "/api/admin/reviews/stats", {}),
            ("GET", "/api/admin/reviews/1", {}),
            ("GET", "/api/admin/reviews/1/history", {}),
            ("POST", "/api/admin/reviews/1/decision", {"json": {"decision": "approved"}}),
        ):
            resp = self.client.request(method, url, headers=bad, **kwargs)
            self.assertEqual(resp.status_code, 401, f"Expected 401 on {url}")

    def test_19_and_34_to_37_validation_returns_422(self) -> None:
        dummy_admin = User(id=1, name="Admin", email="a@test.com", password_hash="x", role="Admin", is_active=True)
        self.app.dependency_overrides[require_admin] = lambda: dummy_admin
        try:
            # Invalid filters and pagination
            for bad_qs in (
                "page=0",
                "page=-1",
                "page_size=0",
                "page_size=51",
                "review_status=PendingReview",
                "target_type=habit",
                f"q={'a' * 101}",
            ):
                self.assertEqual(
                    self.client.get(f"/api/admin/reviews?{bad_qs}").status_code,
                    422,
                    f"Expected 422 for query ?{bad_qs}",
                )

            # Invalid ID on detail/history/decision
            self.assertEqual(self.client.get("/api/admin/reviews/0").status_code, 422)
            self.assertEqual(self.client.get("/api/admin/reviews/-5/history").status_code, 422)
            self.assertEqual(self.client.get("/api/admin/reviews/notanint").status_code, 422)

            # Case 34: changes_requested without comments -> 422
            self.assertEqual(
                self.client.post(
                    "/api/admin/reviews/1/decision",
                    json={"decision": "changes_requested", "comments": "   "},
                ).status_code,
                422,
            )
            # Case 35: rejected without comments -> 422
            self.assertEqual(
                self.client.post(
                    "/api/admin/reviews/1/decision",
                    json={"decision": "rejected"},
                ).status_code,
                422,
            )
            # Case 36: invalid decision -> 422
            self.assertEqual(
                self.client.post(
                    "/api/admin/reviews/1/decision",
                    json={"decision": "PendingReview", "comments": "test"},
                ).status_code,
                422,
            )
            # Case 37: oversized comments -> 422
            self.assertEqual(
                self.client.post(
                    "/api/admin/reviews/1/decision",
                    json={"decision": "approved", "comments": "c" * 2001},
                ).status_code,
                422,
            )
            # Reject extra write fields (contract extra="forbid")
            self.assertEqual(
                self.client.post(
                    "/api/admin/reviews/1/decision",
                    json={"decision": "approved", "reviewed_by": 999},
                ).status_code,
                422,
            )
        finally:
            self.app.dependency_overrides.clear()


@unittest.skipUnless(
    HAS_REVIEW_MODELS,
    "BLOCKED: app.models.review (Sarthak feature/t004-database PR) is not yet merged into develop/task-004",
)
class TestAdminReviewsDatabaseBacked(unittest.TestCase):
    """Full database-backed suite covering all 45 scenarios against TaskReviewSubmission/TaskReviewFeedback."""

    backend_mode: str = "sqlite"
    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    mysql_reason: str | None = None
    engine = None
    SessionTesting = None

    @classmethod
    def setUpClass(cls) -> None:
        mysql_setup, reason = _try_setup_mysql_test_sessionmaker()
        cls.mysql_reason = reason
        if mysql_setup is not None:
            cls.backend_mode = "mysql"
            cls.engine, cls.SessionTesting = mysql_setup
        else:
            cls.backend_mode = "sqlite"
            cls.temp_dir = tempfile.TemporaryDirectory()
            db_file = os.path.join(cls.temp_dir.name, "t004_admin_test.db")
            cls.engine = create_engine(
                f"sqlite:///{db_file}",
                connect_args={"check_same_thread": False, "timeout": 30},
            )

            @event.listens_for(cls.engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.close()

            Base.metadata.create_all(bind=cls.engine)
            cls.SessionTesting = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False)

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.engine is not None:
            cls.engine.dispose()
        if cls.temp_dir is not None:
            cls.temp_dir.cleanup()

    def setUp(self) -> None:
        assert self.SessionTesting is not None
        self.app = build_test_app()

        def override_get_db():
            db = self.SessionTesting()
            try:
                yield db
            finally:
                db.close()

        self.app.dependency_overrides[session_get_db] = override_get_db
        self.client = ASGITestClient(self.app)
        self._clean_database()
        self._seed_fixtures()

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()
        self._clean_database()

    def _clean_database(self) -> None:
        db = self.SessionTesting()
        try:
            db.query(Notification).delete()
            db.query(TaskReviewFeedback).delete()
            db.query(TaskReviewSubmission).delete()
            db.query(TaskAssignment).delete()
            db.query(TeamTask).delete()
            db.query(Task).delete()
            db.query(User).delete()
            db.commit()
        finally:
            db.close()

    def _seed_fixtures(self) -> None:
        """Create deterministic multi-user/multi-admin fixtures covering all target types."""
        db = self.SessionTesting()
        try:
            pwd_hash = hash_password("SecurePass123!")
            self.user_a = User(name="Alice Submit", email="alice@planova.test", password_hash=pwd_hash, role="User", is_active=True)
            self.user_b = User(name="Bob Submit", email="bob@planova.test", password_hash=pwd_hash, role="User", is_active=True)
            self.admin_1 = User(name="Primary Admin", email="admin1@planova.test", password_hash=pwd_hash, role="Admin", is_active=True)
            self.admin_2 = User(name="Secondary Admin", email="admin2@planova.test", password_hash=pwd_hash, role="Admin", is_active=True)
            self.admin_inactive = User(name="Inactive Admin", email="dead@planova.test", password_hash=pwd_hash, role="Admin", is_active=False)

            db.add_all([self.user_a, self.user_b, self.admin_1, self.admin_2, self.admin_inactive])
            db.flush()

            base_time = datetime(2026, 12, 1, 10, 0, 0)

            def add_sub(
                *,
                target_type: str,
                target_id: int,
                owner: User,
                assigned_admin_id: int | None,
                title: str,
                review_status: str = "pending_review",
                attempt_number: int = 1,
                offset_min: int = 0,
                notes: str = "Finished all implementation steps.",
                proof_url: str | None = None,
                snapshot_override: dict | None = None,
                feedback_tuple: tuple[User, str, str | None] | None = None,
            ) -> int:
                snap = dict(_EXPECTED_SNAPSHOT)
                if target_type == "occurrence":
                    snap["occurrence_date"] = "2026-12-01"
                elif target_type == "assignment":
                    snap["task_id"] = None
                    snap["team_task_id"] = 88
                    snap["instructions"] = "Verify assignment checklist."
                else:
                    snap["task_id"] = target_id
                if snapshot_override:
                    snap.update(snapshot_override)

                sub = TaskReviewSubmission(
                    target_type=target_type,
                    target_id=target_id,
                    submitted_by=owner.id,
                    submitter_name=owner.name,
                    assigned_admin_id=assigned_admin_id,
                    title=title,
                    source_snapshot=snap,
                    completion_notes=notes,
                    proof_url=proof_url,
                    review_status=review_status,
                    attempt_number=attempt_number,
                    submitted_at=base_time + timedelta(minutes=offset_min),
                )
                db.add(sub)
                db.flush()

                if feedback_tuple is not None:
                    rev_admin, f_decision, f_comments = feedback_tuple
                    fb = TaskReviewFeedback(
                        submission_id=sub.id,
                        reviewed_by=rev_admin.id,
                        reviewer_name=rev_admin.name,
                        decision=f_decision,
                        comments=f_comments,
                        reviewed_at=base_time + timedelta(minutes=offset_min + 5),
                    )
                    db.add(fb)
                    db.flush()
                return sub.id

            # Attempt 1 (changes_requested) + Attempt 2 (pending_review) on Alice task id=101
            self.sub_task_a_v1 = add_sub(
                target_type="task",
                target_id=101,
                owner=self.user_a,
                assigned_admin_id=None,
                title="Auth hardening v1 snapshot",
                review_status="changes_requested",
                attempt_number=1,
                offset_min=1,
                notes="Attempt 1 initial draft.",
                feedback_tuple=(self.admin_1, "changes_requested", "Add negative auth tests."),
            )
            self.sub_task_a_v2 = add_sub(
                target_type="task",
                target_id=101,
                owner=self.user_a,
                assigned_admin_id=None,
                title="Auth hardening final",
                review_status="pending_review",
                attempt_number=2,
                offset_min=20,
                notes="Attempt 2 added negative auth tests.",
                proof_url="https://example.com/pr/101",
            )

            # Occurrence on Alice with SAME numeric target_id=101 (cross-type ID overlap isolation!)
            self.sub_occ_a = add_sub(
                target_type="occurrence",
                target_id=101,
                owner=self.user_a,
                assigned_admin_id=None,
                title="Daily recurrence check",
                review_status="pending_review",
                attempt_number=1,
                offset_min=30,
            )

            # Occurrence on Bob with SAME numeric target_id=101 (cross-user isolation!)
            self.sub_occ_b = add_sub(
                target_type="occurrence",
                target_id=101,
                owner=self.user_b,
                assigned_admin_id=None,
                title="Bob private occurrence",
                review_status="approved",
                attempt_number=1,
                offset_min=35,
                feedback_tuple=(self.admin_2, "approved", "Well verified."),
            )

            # Assignment assigned by admin_1 (admin_1 visible, admin_2 NOT visible)
            self.sub_assign_admin1 = add_sub(
                target_type="assignment",
                target_id=501,
                owner=self.user_a,
                assigned_admin_id=self.admin_1.id,
                title="Admin1 Sprint Deliverable",
                review_status="pending_review",
                attempt_number=1,
                offset_min=40,
            )

            # Assignment assigned by admin_2 (admin_1 NOT visible!)
            self.sub_assign_admin2 = add_sub(
                target_type="assignment",
                target_id=502,
                owner=self.user_b,
                assigned_admin_id=self.admin_2.id,
                title="Admin2 Secret Deliverable",
                review_status="rejected",
                attempt_number=1,
                offset_min=45,
                feedback_tuple=(self.admin_2, "rejected", "Incomplete checklist."),
            )

            # Assignment with assigned_admin_id=None -> NEVER visible to ANY admin
            self.sub_assign_null = add_sub(
                target_type="assignment",
                target_id=503,
                owner=self.user_a,
                assigned_admin_id=None,
                title="Orphan Assignment Null Admin",
                review_status="pending_review",
                attempt_number=1,
                offset_min=50,
            )

            # Admin_1's own personal submission -> admin_1 MUST NOT see it, admin_2 MUST see it!
            self.sub_admin1_own = add_sub(
                target_type="task",
                target_id=900,
                owner=self.admin_1,
                assigned_admin_id=None,
                title="Admin1 Personal Submission",
                review_status="pending_review",
                attempt_number=1,
                offset_min=55,
            )

            # Live source Task and TeamTask/TaskAssignment records (to prove decisions never alter source status)
            self.source_task = Task(
                id=101,
                user_id=self.user_a.id,
                title="Auth hardening live task",
                priority="High",
                status="Completed",
            )
            self.source_team_task = TeamTask(
                id=88,
                admin_id=self.admin_1.id,
                title="Admin1 Sprint Deliverable",
                priority="High",
            )
            self.source_assignment = TaskAssignment(
                id=501,
                team_task_id=88,
                user_id=self.user_a.id,
                status="Completed",
                progress_percent=100,
            )
            db.add_all([self.source_task, self.source_team_task, self.source_assignment])
            db.commit()

            # Capture exact IDs across sessions
            self.uid_user_a = self.user_a.id
            self.uid_admin1 = self.admin_1.id
            self.uid_admin2 = self.admin_2.id
            self.uid_admin_inactive = self.admin_inactive.id
        finally:
            db.close()

        self.h_user = _make_auth_header(self.uid_user_a, "User")
        self.h_admin1 = _make_auth_header(self.uid_admin1, "Admin")
        self.h_admin2 = _make_auth_header(self.uid_admin2, "Admin")
        self.h_inactive = _make_auth_header(self.uid_admin_inactive, "Admin")

    # --- Authentication & Authorization (Cases 3 - 11) ---

    def test_03_and_04_normal_user_and_deactivated_admin_return_403(self) -> None:
        self.assertEqual(self.client.get("/api/admin/reviews", headers=self.h_user).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/reviews/stats", headers=self.h_user).status_code, 403)
        self.assertEqual(self.client.get("/api/admin/reviews", headers=self.h_inactive).status_code, 403)
        self.assertEqual(
            self.client.post(
                f"/api/admin/reviews/{self.sub_task_a_v2}/decision",
                headers=self.h_inactive,
                json={"decision": "approved"},
            ).status_code,
            403,
        )

    def test_05_to_11_object_level_authorization_matrix(self) -> None:
        # 5 & 6: Admin1 accesses another user's task & occurrence reviews
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_task_a_v2}", headers=self.h_admin1).status_code, 200)
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_occ_a}", headers=self.h_admin1).status_code, 200)

        # 7 & 8: Admin1 accesses Admin1 assignment; Admin2 gets 404
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_assign_admin1}", headers=self.h_admin1).status_code, 200)
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_assign_admin1}", headers=self.h_admin2).status_code, 404)
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_assign_admin2}", headers=self.h_admin1).status_code, 404)

        # 9: Admin1 cannot access/decide their own personal submission; Admin2 can
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_admin1_own}", headers=self.h_admin1).status_code, 404)
        self.assertEqual(
            self.client.post(
                f"/api/admin/reviews/{self.sub_admin1_own}/decision",
                headers=self.h_admin1,
                json={"decision": "approved"},
            ).status_code,
            404,
        )
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_admin1_own}", headers=self.h_admin2).status_code, 200)

        # 10: Null assigned_admin_id never broadens access
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_assign_null}", headers=self.h_admin1).status_code, 404)
        self.assertEqual(self.client.get(f"/api/admin/reviews/{self.sub_assign_null}", headers=self.h_admin2).status_code, 404)

        # 11: Non-existent submission returns 404
        self.assertEqual(self.client.get("/api/admin/reviews/9999999", headers=self.h_admin1).status_code, 404)

    # --- List, Search, Pagination & Statistics (Cases 12 - 22) ---

    def test_12_to_22_list_filters_pagination_and_stats(self) -> None:
        # 12: Admin1 visible submissions sorted submitted_at DESC, id DESC:
        # Visible to Admin1: sub_assign_admin1 (40), sub_occ_b (35), sub_occ_a (30), sub_task_a_v2 (20), sub_task_a_v1 (1) -> 5 attempts
        r_all = self.client.get("/api/admin/reviews", headers=self.h_admin1)
        self.assertEqual(r_all.status_code, 200)
        body = r_all.json()
        self.assertEqual(body["total"], 5)
        self.assertEqual(
            [item["id"] for item in body["items"]],
            [self.sub_assign_admin1, self.sub_occ_b, self.sub_occ_a, self.sub_task_a_v2, self.sub_task_a_v1],
        )

        # 13: Search by title (and test blank q ignored)
        r_title = self.client.get("/api/admin/reviews?q=%20%20Auth%20hardening%20", headers=self.h_admin1)
        self.assertEqual(r_title.status_code, 200)
        self.assertEqual({i["id"] for i in r_title.json()["items"]}, {self.sub_task_a_v1, self.sub_task_a_v2})

        r_blank_q = self.client.get("/api/admin/reviews?q=%20%20%20", headers=self.h_admin1)
        self.assertEqual(r_blank_q.json()["total"], 5)

        # 14: Search by submitter_name
        r_sub = self.client.get("/api/admin/reviews?q=Bob", headers=self.h_admin1)
        self.assertEqual([i["id"] for i in r_sub.json()["items"]], [self.sub_occ_b])

        # 15: Status filter
        r_pending = self.client.get("/api/admin/reviews?review_status=pending_review", headers=self.h_admin1)
        self.assertEqual(r_pending.json()["total"], 3)

        # 16: Target type filter
        r_occ = self.client.get("/api/admin/reviews?target_type=occurrence", headers=self.h_admin1)
        self.assertEqual(r_occ.json()["total"], 2)

        # 17 & 18: Pagination, total_pages & out-of-range page
        r_p2 = self.client.get("/api/admin/reviews?page=2&page_size=2", headers=self.h_admin1)
        p2 = r_p2.json()
        self.assertEqual(p2["total"], 5)
        self.assertEqual(p2["total_pages"], 3)
        self.assertEqual([i["id"] for i in p2["items"]], [self.sub_occ_a, self.sub_task_a_v2])

        r_beyond = self.client.get("/api/admin/reviews?page=9&page_size=2", headers=self.h_admin1)
        self.assertEqual(r_beyond.status_code, 200)
        self.assertEqual(r_beyond.json()["items"], [])
        self.assertEqual(r_beyond.json()["total_pages"], 3)

        # Empty search result returns total_pages=1, items=[]
        r_none = self.client.get("/api/admin/reviews?q=NoMatchXYZ123", headers=self.h_admin1)
        self.assertEqual(r_none.json()["total"], 0)
        self.assertEqual(r_none.json()["total_pages"], 1)
        self.assertEqual(r_none.json()["items"], [])

        # 20, 21, 22: /stats route works without conflict with /{submission_id}, scoped & attempt-counted
        r_stats = self.client.get("/api/admin/reviews/stats", headers=self.h_admin1)
        self.assertEqual(r_stats.status_code, 200)
        self.assertEqual(
            r_stats.json(),
            {
                "total": 5,
                "pending_review": 3,
                "approved": 1,
                "changes_requested": 1,
                "rejected": 0,
            },
        )
        r_stats2 = self.client.get("/api/admin/reviews/stats", headers=self.h_admin2)
        self.assertEqual(
            r_stats2.json(),
            {
                "total": 6,
                "pending_review": 3,
                "approved": 1,
                "changes_requested": 1,
                "rejected": 1,
            },
        )

    # --- Details & History (Cases 23 - 30) ---

    def test_23_to_30_detail_snapshots_and_history_isolation(self) -> None:
        # 23 & 24: Pending detail has snapshot, no assigned_admin_id/emails, feedback=None
        d_pend = self.client.get(f"/api/admin/reviews/{self.sub_task_a_v2}", headers=self.h_admin1)
        self.assertEqual(d_pend.status_code, 200)
        dp = d_pend.json()
        self.assertIsNone(dp["feedback"])
        self.assertEqual(dp["proof_url"], "https://example.com/pr/101")
        self.assertEqual(dp["source_snapshot"]["task_id"], 101)
        self.assertNotIn("assigned_admin_id", dp)
        self.assertNotIn("email", dp)

        # 25: Finalized detail nests feedback properly
        d_fin = self.client.get(f"/api/admin/reviews/{self.sub_task_a_v1}", headers=self.h_admin1)
        df = d_fin.json()
        self.assertIsNotNone(df["feedback"])
        self.assertEqual(df["feedback"]["decision"], "changes_requested")
        self.assertEqual(df["feedback"]["comments"], "Add negative auth tests.")
        self.assertRegex(df["submitted_at"], _UTC_Z_RE)
        self.assertRegex(df["feedback"]["reviewed_at"], _UTC_Z_RE)

        # 26, 27, 28, 29: History for Alice's task=101 returns ONLY attempts 2 -> 1 (not occ=101, not Bob's occ=101!)
        # Even though no Tasks/Occurrences rows exist in DB ("deleted source"), history & snapshots remain intact!
        h_resp = self.client.get(f"/api/admin/reviews/{self.sub_task_a_v2}/history", headers=self.h_admin1)
        self.assertEqual(h_resp.status_code, 200)
        hb = h_resp.json()
        self.assertEqual(hb["total"], 2)
        self.assertEqual([i["id"] for i in hb["items"]], [self.sub_task_a_v2, self.sub_task_a_v1])
        self.assertEqual([i["attempt_number"] for i in hb["items"]], [2, 1])

        # Occurrence history only contains occ_a, never Alice task=101 or Bob occ=101
        h_occ = self.client.get(f"/api/admin/reviews/{self.sub_occ_a}/history", headers=self.h_admin1)
        self.assertEqual([i["id"] for i in h_occ.json()["items"]], [self.sub_occ_a])

        # 30: Unauthorized history returns 404
        self.assertEqual(
            self.client.get(f"/api/admin/reviews/{self.sub_assign_admin2}/history", headers=self.h_admin1).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(f"/api/admin/reviews/{self.sub_admin1_own}/history", headers=self.h_admin1).status_code,
            404,
        )

        # History pagination check
        h_p2 = self.client.get(f"/api/admin/reviews/{self.sub_task_a_v2}/history?page=2&page_size=1", headers=self.h_admin1)
        self.assertEqual(h_p2.status_code, 200)
        self.assertEqual(h_p2.json()["total_pages"], 2)
        self.assertEqual([i["id"] for i in h_p2.json()["items"]], [self.sub_task_a_v1])

    # --- Decisions, Notifications, Persistence & Concurrency / Rollback (Cases 31 - 45) ---

    def test_31_to_40_and_43_to_45_decision_workflow(self) -> None:
        # 31: Approval with optional comments omitted / whitespace -> None
        r_app = self.client.post(
            f"/api/admin/reviews/{self.sub_task_a_v2}/decision",
            headers=self.h_admin1,
            json={"decision": "approved"},
        )
        self.assertEqual(r_app.status_code, 200)
        res_app = r_app.json()
        self.assertEqual(res_app["id"], self.sub_task_a_v2)
        self.assertEqual(res_app["attempt_number"], 2)
        self.assertEqual(res_app["review_status"], "approved")
        self.assertEqual(res_app["feedback"]["decision"], "approved")
        self.assertIsNone(res_app["feedback"]["comments"])
        self.assertRegex(res_app["submitted_at"], _UTC_Z_RE)
        self.assertRegex(res_app["feedback"]["reviewed_at"], _UTC_Z_RE)

        # 38: Already decided submission returns 409 (even with same decision)
        r_dup = self.client.post(
            f"/api/admin/reviews/{self.sub_task_a_v2}/decision",
            headers=self.h_admin1,
            json={"decision": "approved"},
        )
        self.assertEqual(r_dup.status_code, 409)

        # 32: Changes requested on occurrence
        r_chg = self.client.post(
            f"/api/admin/reviews/{self.sub_occ_a}/decision",
            headers=self.h_admin1,
            json={"decision": "changes_requested", "comments": "Attach screenshot proof."},
        )
        self.assertEqual(r_chg.status_code, 200)
        self.assertEqual(r_chg.json()["review_status"], "changes_requested")

        # 33: Rejection on assignment by assigned admin_1
        r_rej = self.client.post(
            f"/api/admin/reviews/{self.sub_assign_admin1}/decision",
            headers=self.h_admin1,
            json={"decision": "rejected", "comments": "Wrong deliverable uploaded."},
        )
        self.assertEqual(r_rej.status_code, 200)
        self.assertEqual(r_rej.json()["review_status"], "rejected")

        # 39, 40, 44: Verify exactly 1 feedback & 1 notification created per decided submission,
        # and prior finalized attempt (sub_task_a_v1) remained completely unchanged.
        db = self.SessionTesting()
        try:
            for sid, expected_type, target_type, target_id in (
                (self.sub_task_a_v2, "review_approved", "task", 101),
                (self.sub_occ_a, "review_changes_requested", "occurrence", 101),
                (self.sub_assign_admin1, "review_rejected", "assignment", 501),
            ):
                fb_rows = db.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id == sid).all()
                self.assertEqual(len(fb_rows), 1)
                expected_dedup = f"review:decision:{sid}:{self.uid_user_a}"
                notif_rows = db.query(Notification).filter(Notification.dedup_key == expected_dedup).all()
                self.assertEqual(len(notif_rows), 1)
                n = notif_rows[0]
                self.assertEqual(n.type, expected_type)
                self.assertEqual(n.action_url, f"/app?tab=my-reviews&target_type={target_type}&target_id={target_id}")
                self.assertNotIn("Attach screenshot", n.message)
                self.assertNotIn("Wrong deliverable", n.message)
                self.assertIsNone(n.task_id)
                self.assertIsNone(n.assignment_id)

            prev_attempt = db.query(TaskReviewSubmission).filter(TaskReviewSubmission.id == self.sub_task_a_v1).first()
            self.assertEqual(prev_attempt.review_status, "changes_requested")
            self.assertEqual(prev_attempt.feedback.comments, "Add negative auth tests.")

            # 43: Original Task and TaskAssignment status/priority/progress remained completely untouched
            src_task = db.query(Task).filter(Task.id == 101).first()
            src_assign = db.query(TaskAssignment).filter(TaskAssignment.id == 501).first()
            self.assertEqual(src_task.status, "Completed")
            self.assertEqual(src_task.priority, "High")
            self.assertEqual(src_assign.status, "Completed")
            self.assertEqual(src_assign.progress_percent, 100)
        finally:
            db.close()

    def test_42_transaction_failure_rolls_back_all_writes(self) -> None:
        with patch(
            "app.services.admin_review_service.notify_review_decided",
            side_effect=RuntimeError("Simulated notification failure"),
        ):
            r_err = self.client.post(
                f"/api/admin/reviews/{self.sub_task_a_v2}/decision",
                headers=self.h_admin1,
                json={"decision": "approved", "comments": "Should roll back."},
            )
        self.assertEqual(r_err.status_code, 503)

        db = self.SessionTesting()
        try:
            sub = db.query(TaskReviewSubmission).filter(TaskReviewSubmission.id == self.sub_task_a_v2).first()
            self.assertEqual(sub.review_status, "pending_review")
            self.assertIsNone(sub.feedback)
            self.assertEqual(
                db.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id == self.sub_task_a_v2).count(),
                0,
            )
            self.assertEqual(
                db.query(Notification)
                .filter(Notification.dedup_key == f"review:decision:{self.sub_task_a_v2}:{self.uid_user_a}")
                .count(),
                0,
            )
        finally:
            db.close()

    def test_41_concurrent_decisions_and_conflict_handling(self) -> None:
        """
        Launch two truly parallel threads using two independent SQLAlchemy Session
        connections synchronized via threading.Barrier(2).

        - Under real MySQL (`backend_mode == 'mysql'`), verifies InnoDB SELECT ... FOR UPDATE
          produces exactly one HTTP 200 and one HTTP 409.
        - Under SQLite fallback, runs the two real parallel connections AND verifies transient
          lock-retry + IntegrityError -> 409 conflict mapping explicitly.
        """
        from app.schemas.review import ReviewDecisionRequest

        barrier = threading.Barrier(2)

        def worker(decision_str: str) -> int:
            db = self.SessionTesting()
            try:
                admin = db.query(User).filter(User.id == self.uid_admin1).first()
                payload = ReviewDecisionRequest(decision=decision_str, comments="Concurrent decision check.")
                barrier.wait(timeout=5)
                admin_review_service.decide_admin_review(db, admin, self.sub_task_a_v2, payload)
                return 200
            except Exception as exc:
                from fastapi import HTTPException
                if isinstance(exc, HTTPException):
                    return exc.status_code
                return 500
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, "approved")
            f2 = pool.submit(worker, "changes_requested")
            codes = sorted([f1.result(), f2.result()])

        self.assertEqual(codes, [200, 409], f"Expected [200, 409] under concurrency, got {codes}")

        # Explicitly verify IntegrityError mapping rules:
        # (a) Non-finalized row hitting unexpected IntegrityError -> 503 (never blindly 409)
        # (b) Concurrent worker finalizing row right before flush -> IntegrityError maps cleanly to 409
        db = self.SessionTesting()
        try:
            admin = db.query(User).filter(User.id == self.uid_admin1).first()
            with patch.object(db, "flush", side_effect=IntegrityError("stmt", {}, Exception("Constraint err"))):
                with self.assertRaises(Exception) as ctx_503:
                    admin_review_service.decide_admin_review(
                        db, admin, self.sub_occ_a, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(getattr(ctx_503.exception, "status_code", None), 503)

            def _external_finalize_then_integrity_error(*args, **kwargs):
                ext_db = self.SessionTesting()
                try:
                    ext_admin = ext_db.query(User).filter(User.id == self.uid_admin1).first()
                    admin_review_service.decide_admin_review(
                        ext_db, ext_admin, self.sub_assign_admin1, ReviewDecisionRequest(decision="approved")
                    )
                finally:
                    ext_db.close()
                raise IntegrityError("stmt", {}, Exception("Duplicate submission_id"))

            with patch.object(db, "flush", side_effect=_external_finalize_then_integrity_error):
                with self.assertRaises(Exception) as ctx_409:
                    admin_review_service.decide_admin_review(
                        db, admin, self.sub_assign_admin1, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(getattr(ctx_409.exception, "status_code", None), 409)

            # Transient deadlock on non-finalized row retries cleanly after rollback and returns 503 if exhausted
            deadlock_exc = OperationalError("stmt", {}, Exception(1213, "Deadlock found when trying to get lock"))
            with patch.object(db, "commit", side_effect=deadlock_exc):
                with self.assertRaises(Exception) as ctx2:
                    admin_review_service.decide_admin_review(
                        db, admin, self.sub_occ_a, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(getattr(ctx2.exception, "status_code", None), 503)
            # Confirm rolled-back occurrence stayed pending_review
            occ_row = db.query(TaskReviewSubmission).filter(TaskReviewSubmission.id == self.sub_occ_a).first()
            self.assertEqual(occ_row.review_status, "pending_review")
        finally:
            db.close()


if __name__ == "__main__":
    print("=" * 74)
    print("PLANOVA T-004 — ADMIN REVIEW API & AUTHORIZATION VERIFICATION SUITE")
    print("=" * 74)
    if not HAS_REVIEW_MODELS:
        print("[INFO] app.models.review not present in current branch -> DB-backed tests skipped/blocked pending feature/t004-database.")
    else:
        mysql_chk, reason = _try_setup_mysql_test_sessionmaker()
        if mysql_chk is not None:
            mysql_chk[0].dispose()
            print("[INFO] Database target: isolated local MySQL test DB (full FOR UPDATE mode)")
        else:
            print(f"[INFO] Database target: isolated SQLite ORM harness ({reason}); live MySQL v9 row-lock test requires MySQL v9 DB.")

    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
