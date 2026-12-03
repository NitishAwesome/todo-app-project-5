"""
Automated Test Suite for Planova T-004 — Admin Review APIs & Authorization.

Runs strictly against a temporary FastAPI test application (never mutating main.py)
and isolated test fixtures (never touching TiDB Cloud or existing local user data).

Execution modes:
1. Dedicated Disposable MySQL Mode (`RUN_MYSQL_T004_TESTS=1`):
   - Requires `fastapi-backend/.env.test` explicitly opted into T-004 testing via
     `T004_DISPOSABLE_TEST_DB=1`, localhost-only MySQL (`localhost` / `127.0.0.1`,
     non-4000 port), dedicated DB name (`planova_t004_*_test` or `todo_app_t004_test`),
     distinct from `.env` (never TiDB Cloud, production, dev `todo_app`, or shared DBs),
     v9 tables present, and zero unrelated pre-existing rows.
   - Fails explicitly instead of silently falling back to SQLite when requested
     configuration is invalid, unsafe, or unavailable.
   - Runs real InnoDB multi-connection `SELECT ... FOR UPDATE` row-lock concurrency tests.
2. Isolated Temporary SQLite WAL ORM Mode (default when `RUN_MYSQL_T004_TESTS` unset and
   `app.models.review` is present):
   - Builds an ephemeral SQLite WAL DB strictly from Sarthak's SQLAlchemy models inside a
     temporary directory, testing all API, authorization, history, transaction, rollback,
     fixture-scoped cleanup, and simulated concurrency/retry/error paths while explicitly
     identifying SQLite verification vs blocked live MySQL `SELECT ... FOR UPDATE`.
3. Pre-Merge Contract / Validation Mode (when `app.models.review` is not yet merged
   into `develop/task-004`):
   - Verifies router imports, all 5 OpenAPI routes, DTO/schema compatibility, auth (401),
     422 validations, and database isolation safety guards while cleanly skipping DB-backed
     ORM tests as blocked pending `feature/t004-database`.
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

from fastapi import FastAPI, HTTPException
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


_DEDICATED_T004_DB_NAME_RE = re.compile(r"^(?:planova_t004_[a-z0-9_]*test|todo_app_t004_test)$")
_FIXTURE_EMAIL_DOMAIN = "@planova-t004.test"
_REQUIRED_T004_TABLES = {
    "task_review_submissions",
    "task_review_feedback",
    "users",
    "tasks",
    "team_tasks",
    "task_assignments",
    "notifications",
}


def _validate_mysql_test_config(
    cfg: dict[str, str | None],
    main_cfg: dict[str, str | None] | None = None,
) -> tuple[str, int, str]:
    """Validate that MySQL config targets an explicitly dedicated local disposable T-004 DB."""
    if (cfg.get("T004_DISPOSABLE_TEST_DB") or "").strip() != "1":
        raise RuntimeError(
            "BLOCKED_MYSQL_T004: .env.test must set T004_DISPOSABLE_TEST_DB=1 to confirm an isolated disposable test database."
        )

    host = (cfg.get("DB_HOST") or "").strip().lower()
    if "tidb" in host or host not in ("localhost", "127.0.0.1"):
        raise RuntimeError(
            f"BLOCKED_MYSQL_T004: Refusing non-local or cloud database host '{host or '<empty>'}' (localhost/127.0.0.1 required)."
        )

    raw_port = (cfg.get("DB_PORT") or "3306").strip()
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise RuntimeError(f"BLOCKED_MYSQL_T004: Invalid DB_PORT '{raw_port}'.") from exc
    if port == 4000:
        raise RuntimeError("BLOCKED_MYSQL_T004: Refusing TiDB Cloud default port 4000.")

    db_ssl = (cfg.get("DB_SSL") or "").strip().lower()
    if db_ssl in ("true", "1", "yes"):
        raise RuntimeError("BLOCKED_MYSQL_T004: Refusing TLS cloud-style MySQL configuration in disposable T-004 suite.")

    db_name = (cfg.get("DB_NAME") or "").strip()
    if not _DEDICATED_T004_DB_NAME_RE.fullmatch(db_name):
        raise RuntimeError(
            "BLOCKED_MYSQL_T004: Refusing database name "
            f"'{db_name or '<empty>'}'; expected dedicated 'planova_t004_*test' or 'todo_app_t004_test'."
        )

    if main_cfg:
        main_host = (main_cfg.get("DB_HOST") or "").strip().lower()
        main_db = (main_cfg.get("DB_NAME") or "").strip().lower()
        if main_db and db_name.lower() == main_db and host == main_host:
            raise RuntimeError(
                f"BLOCKED_MYSQL_T004: .env.test targets the active development database '{db_name}' configured in .env."
            )

    return host, port, db_name


def _try_setup_mysql_test_sessionmaker():
    """
    Configure an explicitly dedicated disposable local MySQL test database ONLY when
    RUN_MYSQL_T004_TESTS=1. Raises RuntimeError rather than silently falling back to SQLite
    if MySQL verification was explicitly requested but config is invalid or unavailable.
    """
    raw_flag = os.getenv("RUN_MYSQL_T004_TESTS")
    if raw_flag is None or raw_flag.strip() in ("", "0", "false", "False"):
        return None, "RUN_MYSQL_T004_TESTS=1 not requested (running isolated SQLite WAL ORM mode)"

    if raw_flag.strip() != "1":
        raise RuntimeError(
            f"BLOCKED_MYSQL_T004: Invalid RUN_MYSQL_T004_TESTS={raw_flag!r}; set '1' to enable dedicated MySQL verification."
        )

    env_test_path = os.path.join(BASE_BACKEND, ".env.test")
    if not os.path.exists(env_test_path):
        raise RuntimeError(
            "BLOCKED_MYSQL_T004: RUN_MYSQL_T004_TESTS=1 was explicitly requested, but fastapi-backend/.env.test does not exist."
        )

    from dotenv import dotenv_values
    from sqlalchemy import URL

    cfg = dotenv_values(env_test_path)
    env_main_path = os.path.join(BASE_BACKEND, ".env")
    main_cfg = dotenv_values(env_main_path) if os.path.exists(env_main_path) else None
    host, port, db_name = _validate_mysql_test_config(cfg, main_cfg)

    url = URL.create(
        drivername="mysql+pymysql",
        username=cfg.get("DB_USER"),
        password=cfg.get("DB_PASSWORD"),
        host=host,
        port=port,
        database=db_name,
    )
    eng = create_engine(url, pool_pre_ping=True, pool_size=4, max_overflow=4, pool_timeout=15)
    try:
        insp = inspect(eng)
        existing_tables = set(insp.get_table_names())
        missing = sorted(_REQUIRED_T004_TABLES - existing_tables)
        if missing:
            raise RuntimeError(
                f"BLOCKED_MYSQL_T004: Database '{db_name}' is missing required T-004 tables: {missing}"
            )

        with eng.connect() as conn:
            unrelated_users = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM users WHERE email NOT LIKE :domain"),
                    {"domain": f"%{_FIXTURE_EMAIL_DOMAIN}"},
                ).scalar()
                or 0
            )
            if unrelated_users > 0:
                raise RuntimeError(
                    f"BLOCKED_MYSQL_T004: Refusing cleanup; '{db_name}' contains {unrelated_users} non-T004 user record(s)."
                )
            for table_name in ("tasks", "team_tasks", "task_assignments", "task_review_submissions", "task_review_feedback"):
                row_count = int(conn.execute(text(f"SELECT COUNT(*) FROM {table_name}")).scalar() or 0)
                if row_count > 0:
                    raise RuntimeError(
                        f"BLOCKED_MYSQL_T004: Refusing non-empty table '{table_name}' ({row_count} rows) in '{db_name}'; provision a clean disposable DB."
                    )
    except Exception:
        eng.dispose()
        raise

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


class TestDatabaseIsolationSafeguards(unittest.TestCase):
    """Verify strict safeguards blocking TiDB Cloud, dev DBs, shared _test DBs, and silent fallback."""

    def test_rejects_tidb_cloud_and_dev_databases(self) -> None:
        base_main = {"DB_HOST": "gateway01.prod.aws.tidbcloud.com", "DB_NAME": "todo_app"}

        for unsafe_cfg in (
            {"DB_HOST": "localhost", "DB_PORT": "3306", "DB_NAME": "todo_app_t004_test"},  # missing T004_DISPOSABLE_TEST_DB=1
            {"T004_DISPOSABLE_TEST_DB": "1", "DB_HOST": "gateway01.aws.tidbcloud.com", "DB_PORT": "4000", "DB_NAME": "todo_app_t004_test"},
            {"T004_DISPOSABLE_TEST_DB": "1", "DB_HOST": "localhost", "DB_PORT": "4000", "DB_NAME": "todo_app_t004_test"},
            {"T004_DISPOSABLE_TEST_DB": "1", "DB_HOST": "localhost", "DB_PORT": "3306", "DB_SSL": "true", "DB_NAME": "todo_app_t004_test"},
            {"T004_DISPOSABLE_TEST_DB": "1", "DB_HOST": "localhost", "DB_PORT": "3306", "DB_NAME": "todo_app"},
            {"T004_DISPOSABLE_TEST_DB": "1", "DB_HOST": "localhost", "DB_PORT": "3306", "DB_NAME": "teammate_shared_test"},
        ):
            with self.assertRaises(RuntimeError):
                _validate_mysql_test_config(unsafe_cfg, base_main)

        host, port, name = _validate_mysql_test_config(
            {
                "T004_DISPOSABLE_TEST_DB": "1",
                "DB_HOST": "127.0.0.1",
                "DB_PORT": "3306",
                "DB_NAME": "planova_t004_ci_test",
            },
            base_main,
        )
        self.assertEqual((host, port, name), ("127.0.0.1", 3306, "planova_t004_ci_test"))

    def test_explicit_mysql_request_never_silently_falls_back_to_sqlite(self) -> None:
        with patch.dict(os.environ, {"RUN_MYSQL_T004_TESTS": "1"}):
            with patch("os.path.exists", return_value=False):
                with self.assertRaises(RuntimeError) as ctx:
                    _try_setup_mysql_test_sessionmaker()
                self.assertIn("BLOCKED_MYSQL_T004", str(ctx.exception))


@unittest.skipUnless(
    HAS_REVIEW_MODELS,
    "BLOCKED: app.models.review (Sarthak feature/t004-database PR) is not yet merged into develop/task-004",
)
class TestAdminReviewsDatabaseBacked(unittest.TestCase):
    """Full database-backed suite covering all 46 scenarios against TaskReviewSubmission/TaskReviewFeedback."""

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
        self._fixture_user_ids: list[int] = []
        self._fixture_submission_ids: list[int] = []
        self._fixture_task_ids: list[int] = []
        self._fixture_team_task_ids: list[int] = []
        self._fixture_assignment_ids: list[int] = []

        self.app = build_test_app()

        def override_get_db():
            db = self.SessionTesting()
            try:
                yield db
            finally:
                db.close()

        self.app.dependency_overrides[session_get_db] = override_get_db
        self.client = ASGITestClient(self.app)
        self._clean_stale_t004_fixtures()
        self._seed_fixtures()

    def tearDown(self) -> None:
        self.app.dependency_overrides.clear()
        self._clean_fixtures()

    def _clean_stale_t004_fixtures(self) -> None:
        """Delete only stale records explicitly tagged with @planova-t004.test from interrupted runs."""
        db = self.SessionTesting()
        try:
            stale_user_ids = [
                uid
                for (uid,) in db.query(User.id).filter(User.email.like(f"%{_FIXTURE_EMAIL_DOMAIN}")).all()
            ]
            if not stale_user_ids:
                return
            stale_sub_ids = [
                sid
                for (sid,) in db.query(TaskReviewSubmission.id)
                .filter(TaskReviewSubmission.submitted_by.in_(stale_user_ids))
                .all()
            ]
            db.query(Notification).filter(Notification.user_id.in_(stale_user_ids)).delete(synchronize_session=False)
            if stale_sub_ids:
                db.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id.in_(stale_sub_ids)).delete(
                    synchronize_session=False
                )
                db.query(TaskReviewSubmission).filter(TaskReviewSubmission.id.in_(stale_sub_ids)).delete(
                    synchronize_session=False
                )
            db.query(TaskAssignment).filter(TaskAssignment.user_id.in_(stale_user_ids)).delete(
                synchronize_session=False
            )
            db.query(TeamTask).filter(TeamTask.admin_id.in_(stale_user_ids)).delete(synchronize_session=False)
            db.query(Task).filter(Task.user_id.in_(stale_user_ids)).delete(synchronize_session=False)
            db.query(User).filter(User.id.in_(stale_user_ids)).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def _clean_fixtures(self) -> None:
        """Delete strictly the records created by this test case; never wipe whole tables."""
        db = self.SessionTesting()
        try:
            user_ids = list(self._fixture_user_ids)
            sub_ids = list(self._fixture_submission_ids)
            if user_ids:
                db.query(Notification).filter(Notification.user_id.in_(user_ids)).delete(synchronize_session=False)
            if sub_ids:
                db.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id.in_(sub_ids)).delete(
                    synchronize_session=False
                )
                db.query(TaskReviewSubmission).filter(TaskReviewSubmission.id.in_(sub_ids)).delete(
                    synchronize_session=False
                )
            if self._fixture_assignment_ids:
                db.query(TaskAssignment).filter(TaskAssignment.id.in_(self._fixture_assignment_ids)).delete(
                    synchronize_session=False
                )
            if self._fixture_team_task_ids:
                db.query(TeamTask).filter(TeamTask.id.in_(self._fixture_team_task_ids)).delete(
                    synchronize_session=False
                )
            if self._fixture_task_ids:
                db.query(Task).filter(Task.id.in_(self._fixture_task_ids)).delete(synchronize_session=False)
            if user_ids:
                db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()

    def _seed_fixtures(self) -> None:
        """Create deterministic multi-user/multi-admin fixtures using auto-generated DB keys."""
        db = self.SessionTesting()
        try:
            pwd_hash = hash_password("SecurePass123!")
            self.user_a = User(name="Alice Submit", email=f"alice{_FIXTURE_EMAIL_DOMAIN}", password_hash=pwd_hash, role="User", is_active=True)
            self.user_b = User(name="Bob Submit", email=f"bob{_FIXTURE_EMAIL_DOMAIN}", password_hash=pwd_hash, role="User", is_active=True)
            self.admin_1 = User(name="Primary Admin", email=f"admin1{_FIXTURE_EMAIL_DOMAIN}", password_hash=pwd_hash, role="Admin", is_active=True)
            self.admin_2 = User(name="Secondary Admin", email=f"admin2{_FIXTURE_EMAIL_DOMAIN}", password_hash=pwd_hash, role="Admin", is_active=True)
            self.admin_inactive = User(name="Inactive Admin", email=f"dead{_FIXTURE_EMAIL_DOMAIN}", password_hash=pwd_hash, role="Admin", is_active=False)

            db.add_all([self.user_a, self.user_b, self.admin_1, self.admin_2, self.admin_inactive])
            db.flush()
            self._fixture_user_ids.extend([
                self.user_a.id,
                self.user_b.id,
                self.admin_1.id,
                self.admin_2.id,
                self.admin_inactive.id,
            ])

            # Live source Task and TeamTask/TaskAssignment records (auto-increment PKs, never hardcoded)
            self.source_task = Task(
                user_id=self.user_a.id,
                title="Auth hardening live task",
                priority="High",
                status="Completed",
            )
            self.source_team_task = TeamTask(
                admin_id=self.admin_1.id,
                title="Admin1 Sprint Deliverable",
                priority="High",
            )
            db.add_all([self.source_task, self.source_team_task])
            db.flush()
            self._fixture_task_ids.append(self.source_task.id)
            self._fixture_team_task_ids.append(self.source_team_task.id)

            self.source_assignment = TaskAssignment(
                team_task_id=self.source_team_task.id,
                user_id=self.user_a.id,
                status="Completed",
                progress_percent=100,
            )
            db.add(self.source_assignment)
            db.flush()
            self._fixture_assignment_ids.append(self.source_assignment.id)

            self.task_target_id = self.source_task.id
            self.team_task_id = self.source_team_task.id
            self.assign_target_id = self.source_assignment.id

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
                    snap["task_id"] = self.task_target_id
                    snap["occurrence_date"] = "2026-12-01"
                elif target_type == "assignment":
                    snap["task_id"] = None
                    snap["team_task_id"] = self.team_task_id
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
                self._fixture_submission_ids.append(sub.id)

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

            # Attempt 1 (changes_requested) + Attempt 2 (pending_review) on Alice task
            self.sub_task_a_v1 = add_sub(
                target_type="task",
                target_id=self.task_target_id,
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
                target_id=self.task_target_id,
                owner=self.user_a,
                assigned_admin_id=None,
                title="Auth hardening final",
                review_status="pending_review",
                attempt_number=2,
                offset_min=20,
                notes="Attempt 2 added negative auth tests.",
                proof_url="https://example.com/pr/101",
            )

            # Occurrence on Alice with SAME numeric target_id as Alice's task (cross-type ID overlap isolation!)
            self.sub_occ_a = add_sub(
                target_type="occurrence",
                target_id=self.task_target_id,
                owner=self.user_a,
                assigned_admin_id=None,
                title="Daily recurrence check",
                review_status="pending_review",
                attempt_number=1,
                offset_min=30,
            )

            # Occurrence on Bob with SAME numeric target_id (cross-user isolation!)
            self.sub_occ_b = add_sub(
                target_type="occurrence",
                target_id=self.task_target_id,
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
                target_id=self.assign_target_id,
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
                target_id=self.assign_target_id + 100,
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
                target_id=self.assign_target_id + 200,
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
                target_id=self.task_target_id + 900,
                owner=self.admin_1,
                assigned_admin_id=None,
                title="Admin1 Personal Submission",
                review_status="pending_review",
                attempt_number=1,
                offset_min=55,
            )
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
        self.assertEqual(dp["source_snapshot"]["task_id"], self.task_target_id)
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
                (self.sub_task_a_v2, "review_approved", "task", self.task_target_id),
                (self.sub_occ_a, "review_changes_requested", "occurrence", self.task_target_id),
                (self.sub_assign_admin1, "review_rejected", "assignment", self.assign_target_id),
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
            src_task = db.query(Task).filter(Task.id == self.task_target_id).first()
            src_assign = db.query(TaskAssignment).filter(TaskAssignment.id == self.assign_target_id).first()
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

    def test_41a_genuine_concurrent_decisions_produce_single_winner(self) -> None:
        """
        Genuine parallel decision race using two independent database sessions
        synchronized via threading.Barrier(2) with bounded timeouts.

        - Under MySQL (`backend_mode == 'mysql'`), verifies real InnoDB `SELECT ... FOR UPDATE`.
        - Under SQLite fallback (`backend_mode == 'sqlite'`), verifies SQLite WAL concurrency
          plus unique `submission_id` protection without claiming InnoDB `FOR UPDATE` coverage.
        """
        from app.schemas.review import ReviewDecisionRequest

        barrier = threading.Barrier(2)

        def worker(decision_str: str) -> dict[str, object]:
            db = self.SessionTesting()
            try:
                admin = db.query(User).filter(User.id == self.uid_admin1).first()
                payload = ReviewDecisionRequest(decision=decision_str, comments="Concurrent decision check.")
                barrier.wait(timeout=5)
                admin_review_service.decide_admin_review(db, admin, self.sub_task_a_v2, payload)
                return {"decision": decision_str, "status": 200, "detail": None}
            except HTTPException as exc:
                return {"decision": decision_str, "status": exc.status_code, "detail": str(exc.detail)}
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, "approved")
            f2 = pool.submit(worker, "changes_requested")
            results = [f1.result(timeout=15), f2.result(timeout=15)]

        codes = sorted(int(item["status"]) for item in results)
        self.assertEqual(
            codes,
            [200, 409],
            f"Expected [200, 409] under {self.backend_mode} concurrency, got {results}",
        )

        winner = next(item for item in results if item["status"] == 200)
        winning_decision = str(winner["decision"])

        db = self.SessionTesting()
        try:
            sub = db.query(TaskReviewSubmission).filter(TaskReviewSubmission.id == self.sub_task_a_v2).first()
            self.assertIsNotNone(sub)
            self.assertEqual(sub.review_status, winning_decision)

            fb_rows = db.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id == self.sub_task_a_v2).all()
            self.assertEqual(len(fb_rows), 1)
            self.assertEqual(fb_rows[0].decision, winning_decision)
            self.assertEqual(fb_rows[0].reviewed_by, self.uid_admin1)

            notif_rows = (
                db.query(Notification)
                .filter(Notification.dedup_key == f"review:decision:{self.sub_task_a_v2}:{self.uid_user_a}")
                .all()
            )
            self.assertEqual(len(notif_rows), 1)
            self.assertEqual(notif_rows[0].type, f"review_{winning_decision}")
        finally:
            db.close()

    def test_41b_simulated_integrity_error_mapping_without_self_lock(self) -> None:
        """
        Simulated IntegrityError mapping isolated from real row-lock contention:
        (a) Unexpected IntegrityError on a still-pending row maps to 503 (never blind 409).
        (b) IntegrityError where a concurrent transaction finalizes the row ONLY AFTER the failed
            transaction rolls back (and releases all locks) maps cleanly to 409 without holding
            two simultaneous FOR UPDATE locks on one thread.
        """
        from app.schemas.review import ReviewDecisionRequest

        # (a) Non-finalized row IntegrityError -> 503 and pending state preserved
        db_a = self.SessionTesting()
        try:
            admin = db_a.query(User).filter(User.id == self.uid_admin1).first()
            with patch.object(db_a, "flush", side_effect=IntegrityError("stmt", {}, Exception("Constraint err"))):
                with self.assertRaises(HTTPException) as ctx_503:
                    admin_review_service.decide_admin_review(
                        db_a, admin, self.sub_occ_a, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(ctx_503.exception.status_code, 503)

            occ_row = db_a.query(TaskReviewSubmission).filter(TaskReviewSubmission.id == self.sub_occ_a).first()
            self.assertEqual(occ_row.review_status, "pending_review")
            self.assertEqual(db_a.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id == self.sub_occ_a).count(), 0)
        finally:
            db_a.close()

        # (b) IntegrityError followed by post-rollback finalization check -> 409 without nested FOR UPDATE lock
        db_b = self.SessionTesting()
        try:
            admin = db_b.query(User).filter(User.id == self.uid_admin1).first()
            orig_recheck = admin_review_service._submission_already_finalized_after_rollback

            def _finalize_after_rollback(session, sub_model, fb_model, admin_id, submission_id):
                # Runs ONLY after decide_admin_review executed _safe_rollback(db_b), releasing all locks.
                ext_db = self.SessionTesting()
                try:
                    ext_admin = ext_db.query(User).filter(User.id == self.uid_admin1).first()
                    admin_review_service.decide_admin_review(
                        ext_db, ext_admin, submission_id, ReviewDecisionRequest(decision="approved")
                    )
                finally:
                    ext_db.close()
                return orig_recheck(session, sub_model, fb_model, admin_id, submission_id)

            with patch.object(
                db_b,
                "flush",
                side_effect=IntegrityError("stmt", {}, Exception("Duplicate submission_id")),
            ), patch(
                "app.services.admin_review_service._submission_already_finalized_after_rollback",
                side_effect=_finalize_after_rollback,
            ):
                with self.assertRaises(HTTPException) as ctx_409:
                    admin_review_service.decide_admin_review(
                        db_b, admin, self.sub_assign_admin1, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(ctx_409.exception.status_code, 409)

            self.assertEqual(
                db_b.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id == self.sub_assign_admin1).count(),
                1,
            )
            self.assertEqual(
                db_b.query(Notification)
                .filter(Notification.dedup_key == f"review:decision:{self.sub_assign_admin1}:{self.uid_user_a}")
                .count(),
                1,
            )
        finally:
            db_b.close()

    def test_41c_simulated_deadlock_retry_and_commit_uncertainty(self) -> None:
        """
        Verify transient pre-commit deadlock retry recovery, retry exhaustion -> 503,
        and non-retryable post-commit uncertain outcome handling.
        """
        from app.schemas.review import ReviewDecisionRequest

        deadlock_exc = OperationalError("stmt", {}, Exception(1213, "Deadlock found when trying to get lock"))

        # (a) Exhausted pre-commit deadlock retries -> 503 and pending_review preserved
        db_exhaust = self.SessionTesting()
        try:
            admin = db_exhaust.query(User).filter(User.id == self.uid_admin1).first()
            with patch.object(db_exhaust, "flush", side_effect=deadlock_exc) as mock_flush:
                with self.assertRaises(HTTPException) as ctx_exhaust:
                    admin_review_service.decide_admin_review(
                        db_exhaust, admin, self.sub_occ_a, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(ctx_exhaust.exception.status_code, 503)
                self.assertEqual(mock_flush.call_count, 3)
            occ_row = db_exhaust.query(TaskReviewSubmission).filter(TaskReviewSubmission.id == self.sub_occ_a).first()
            self.assertEqual(occ_row.review_status, "pending_review")
        finally:
            db_exhaust.close()

        # (b) Transient pre-commit deadlock on attempt 1 recovers cleanly on attempt 2 -> 200 with 1 feedback/notif
        db_recover = self.SessionTesting()
        try:
            admin = db_recover.query(User).filter(User.id == self.uid_admin1).first()
            real_flush = db_recover.flush
            flush_calls = 0

            def _deadlock_once_then_flush(*args, **kwargs):
                nonlocal flush_calls
                flush_calls += 1
                if flush_calls == 1:
                    raise deadlock_exc
                return real_flush(*args, **kwargs)

            with patch.object(db_recover, "flush", side_effect=_deadlock_once_then_flush):
                item = admin_review_service.decide_admin_review(
                    db_recover,
                    admin,
                    self.sub_occ_a,
                    ReviewDecisionRequest(decision="approved", comments="Recovered after retry."),
                )
            self.assertEqual(flush_calls, 2)
            self.assertEqual(item.review_status.value, "approved")
            self.assertEqual(
                db_recover.query(TaskReviewFeedback).filter(TaskReviewFeedback.submission_id == self.sub_occ_a).count(),
                1,
            )
            self.assertEqual(
                db_recover.query(Notification)
                .filter(Notification.dedup_key == f"review:decision:{self.sub_occ_a}:{self.uid_user_a}")
                .count(),
                1,
            )
        finally:
            db_recover.close()

        # (c) Error raised on commit() itself must NOT retry and must NOT guarantee "No changes were saved"
        db_commit_err = self.SessionTesting()
        try:
            admin = db_commit_err.query(User).filter(User.id == self.uid_admin1).first()
            with patch.object(
                db_commit_err,
                "commit",
                side_effect=OperationalError("COMMIT", {}, Exception(1205, "Lock wait timeout / connection lost")),
            ) as mock_commit:
                with self.assertRaises(HTTPException) as ctx_uncertain:
                    admin_review_service.decide_admin_review(
                        db_commit_err, admin, self.sub_assign_admin1, ReviewDecisionRequest(decision="approved")
                    )
                self.assertEqual(ctx_uncertain.exception.status_code, 503)
                self.assertEqual(mock_commit.call_count, 1)
                self.assertNotIn("no changes were saved", str(ctx_uncertain.exception.detail).lower())
        finally:
            db_commit_err.close()

    def test_46_read_endpoints_sanitize_database_errors(self) -> None:
        """Read endpoints must convert SQLAlchemy/DB errors into sanitized 503 responses without raw SQL/stack leakage."""
        from app.schemas.review import ReviewFilters

        db_read = self.SessionTesting()
        try:
            admin = db_read.query(User).filter(User.id == self.uid_admin1).first()
            secret_err = OperationalError("SELECT secret_sql FROM users", {}, Exception("raw_internal_error"))
            with patch.object(db_read, "query", side_effect=secret_err):
                for fn in (
                    lambda: admin_review_service.list_admin_reviews(db_read, admin, ReviewFilters()),
                    lambda: admin_review_service.get_admin_review_stats(db_read, admin),
                    lambda: admin_review_service.get_admin_review_detail(db_read, admin, self.sub_task_a_v2),
                    lambda: admin_review_service.get_admin_review_history(db_read, admin, self.sub_task_a_v2, 1, 20),
                ):
                    with self.assertRaises(HTTPException) as ctx:
                        fn()
                    self.assertEqual(ctx.exception.status_code, 503)
                    self.assertNotIn("secret_sql", str(ctx.exception.detail))
                    self.assertNotIn("raw_internal_error", str(ctx.exception.detail))
        finally:
            db_read.close()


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
            print("[INFO] Database target: dedicated disposable MySQL T-004 DB (full InnoDB FOR UPDATE mode)")
        else:
            print(f"[INFO] Database target: isolated temporary SQLite WAL ORM harness ({reason}).")
            print("[INFO] Live MySQL/InnoDB SELECT ... FOR UPDATE verification remains BLOCKED until RUN_MYSQL_T004_TESTS=1 with dedicated T-004 MySQL DB.")

    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
