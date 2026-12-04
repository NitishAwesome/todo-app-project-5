"""
Automated Test Suite for Planova T-004 — User Review APIs & End-to-End Workflows.

Execution modes:
1. Dedicated Disposable MySQL / MariaDB InnoDB Mode (`RUN_MYSQL_T004_TESTS=1`):
   - Strictly verifies `fastapi-backend/.env.test` targets localhost, non-4000 port,
     `DB_SSL=false`, `T004_DISPOSABLE_TEST_DB=1`, dedicated disposable DB name
     (`planova_t004_*_test`), v9 schema tables, and zero unrelated pre-existing rows.
   - Never silently falls back to SQLite when explicit InnoDB mode is requested.
   - Executes genuine parallel ThreadPoolExecutor + Barrier(2) InnoDB row-locking tests.
2. Isolated Ephemeral SQLite WAL Mode (default when `RUN_MYSQL_T004_TESTS` is unset):
   - Builds an ephemeral SQLite WAL DB inside TemporaryDirectory cleanly for fast offline
     verification while clearly logging mocked/simulated concurrency boundaries.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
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
from app.dependencies.auth import get_current_user  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.notification import Notification  # noqa: E402
from app.models.recurrence import (  # noqa: E402
    TaskOccurrence,
    TaskOccurrenceSubtaskState,
    TaskRecurrenceRule,
)
from app.models.review import TaskReviewFeedback, TaskReviewSubmission  # noqa: E402
from app.models.subtask import Subtask  # noqa: E402
from app.models.task import Task  # noqa: E402
from app.models.team_task import TaskAssignment, TeamTask  # noqa: E402
from app.models.user import User  # noqa: E402
from app.routes.admin_reviews import router as admin_reviews_router  # noqa: E402
from app.routes.user_reviews import router as user_reviews_router  # noqa: E402
from app.services import user_review_service  # noqa: E402
from app.services.auth_service import create_access_token, hash_password  # noqa: E402


@compiles(MYSQL_DATETIME, "sqlite")
def _compile_mysql_datetime_sqlite(element, compiler, **kw) -> str:
    return "DATETIME"


_UTC_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
_DEDICATED_T004_DB_NAME_RE = re.compile(
    r"^(?:planova_t004_[a-z0-9_]*test|todo_app_t004_test)$"
)
_FIXTURE_EMAIL_DOMAIN = "@planova-t004-user.test"
_REQUIRED_T004_TABLES = {
    "users",
    "tasks",
    "subtasks",
    "task_recurrence_rules",
    "task_occurrences",
    "task_occurrence_subtask_states",
    "team_tasks",
    "task_assignments",
    "notifications",
    "task_review_submissions",
    "task_review_feedback",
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
    """Dependency-free ASGI client exercising FastAPI routing, deps, validation, and responses."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: object = None,
    ) -> _ASGIResponse:
        return asyncio.run(
            self._async_request(method, url, headers=headers, payload=json)
        )

    def get(self, url: str, *, headers: dict[str, str] | None = None) -> _ASGIResponse:
        return self.request("GET", url, headers=headers)

    def post(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: object = None,
    ) -> _ASGIResponse:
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


def build_integrated_test_app() -> FastAPI:
    app = FastAPI(title="Planova T-004 Integrated Test App")
    app.include_router(user_reviews_router)
    app.include_router(admin_reviews_router)
    return app


def _make_auth_header(user_id: int, role: str) -> dict[str, str]:
    token = create_access_token({"sub": str(user_id), "role": role})
    return {"Authorization": f"Bearer {token}"}


def _validate_mysql_test_config(
    cfg: dict[str, str | None],
    main_cfg: dict[str, str | None] | None = None,
) -> tuple[str, int, str]:
    if (cfg.get("T004_DISPOSABLE_TEST_DB") or "").strip() != "1":
        raise RuntimeError(
            "BLOCKED_MYSQL_T004: .env.test must set T004_DISPOSABLE_TEST_DB=1."
        )

    host = (cfg.get("DB_HOST") or "").strip().lower()
    if "tidb" in host or host not in ("localhost", "127.0.0.1"):
        raise RuntimeError(
            f"BLOCKED_MYSQL_T004: Refusing non-local database host '{host or '<empty>'}'."
        )

    raw_port = (cfg.get("DB_PORT") or "3306").strip()
    port = int(raw_port)
    if port == 4000:
        raise RuntimeError("BLOCKED_MYSQL_T004: Refusing TiDB Cloud default port 4000.")

    db_ssl = (cfg.get("DB_SSL") or "").strip().lower()
    if db_ssl in ("true", "1", "yes"):
        raise RuntimeError("BLOCKED_MYSQL_T004: Refusing TLS MySQL configuration.")

    db_name = (cfg.get("DB_NAME") or "").strip()
    if not _DEDICATED_T004_DB_NAME_RE.fullmatch(db_name):
        raise RuntimeError(
            f"BLOCKED_MYSQL_T004: Refusing non-dedicated database name '{db_name}'."
        )

    if main_cfg:
        main_name = (main_cfg.get("DB_NAME") or "").strip()
        if main_name and db_name == main_name:
            raise RuntimeError(
                f"BLOCKED_MYSQL_T004: Test DB '{db_name}' matches primary .env DB."
            )

    return host, port, db_name


def _setup_mysql_session_factory():
    from dotenv import dotenv_values
    from sqlalchemy import URL

    env_test_path = os.path.join(BASE_BACKEND, ".env.test")
    if not os.path.exists(env_test_path):
        raise RuntimeError("BLOCKED_MYSQL_T004: fastapi-backend/.env.test does not exist.")

    cfg = dotenv_values(env_test_path)
    env_main_path = os.path.join(BASE_BACKEND, ".env")
    main_cfg = dotenv_values(env_main_path) if os.path.exists(env_main_path) else None
    host, port, db_name = _validate_mysql_test_config(cfg, main_cfg)

    url = URL.create(
        drivername="mysql+pymysql",
        username=(cfg.get("DB_USER") or "").strip(),
        password=cfg.get("DB_PASSWORD") or "",
        host=host,
        port=port,
        database=db_name,
    )
    engine = create_engine(url, pool_pre_ping=True, pool_size=8, max_overflow=8)
    with engine.connect() as conn:
        active_db = str(conn.execute(text("SELECT DATABASE()")).scalar() or "").strip()
        if active_db != db_name:
            raise RuntimeError(f"Expected DB '{db_name}', got '{active_db}'.")
        inspector = inspect(conn)
        existing_tables = set(inspector.get_table_names())
        missing = sorted(_REQUIRED_T004_TABLES - existing_tables)
        if missing:
            raise RuntimeError(f"Missing required v9 tables: {missing}")

        for table_name in (
            "users",
            "tasks",
            "task_assignments",
            "task_review_submissions",
            "task_review_feedback",
        ):
            row_count = int(conn.execute(text(f"SELECT COUNT(*) FROM `{table_name}`")).scalar() or 0)
            if row_count > 0:
                raise RuntimeError(
                    f"BLOCKED_MYSQL_T004: Database '{db_name}' is not empty ({table_name} has {row_count} rows)."
                )

    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    return engine, factory, None, "mysql"


def _setup_sqlite_session_factory():
    temp_dir = tempfile.TemporaryDirectory(prefix="planova_t004_user_test_")
    db_path = os.path.join(temp_dir.name, "user_reviews_test.db")
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    return engine, factory, temp_dir, "sqlite"


def _cleanup_test_rows(db, user_ids: list[int]) -> None:
    """Delete strictly fixture-created rows from test DB in FK-safe order."""
    if not user_ids:
        return
    try:
        db.rollback()
    except Exception:
        pass

    sub_ids = [
        row[0]
        for row in db.query(TaskReviewSubmission.id)
        .filter(TaskReviewSubmission.submitted_by.in_(user_ids))
        .all()
    ]
    if sub_ids:
        db.query(TaskReviewFeedback).filter(
            TaskReviewFeedback.submission_id.in_(sub_ids)
        ).delete(synchronize_session=False)
        db.query(TaskReviewSubmission).filter(
            TaskReviewSubmission.id.in_(sub_ids)
        ).delete(synchronize_session=False)

    db.query(Notification).filter(Notification.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )

    occ_ids = [
        row[0]
        for row in db.query(TaskOccurrence.id)
        .filter(TaskOccurrence.user_id.in_(user_ids))
        .all()
    ]
    if occ_ids:
        db.query(TaskOccurrenceSubtaskState).filter(
            TaskOccurrenceSubtaskState.occurrence_id.in_(occ_ids)
        ).delete(synchronize_session=False)
        db.query(TaskOccurrence).filter(TaskOccurrence.id.in_(occ_ids)).delete(
            synchronize_session=False
        )

    db.query(TaskRecurrenceRule).filter(
        TaskRecurrenceRule.user_id.in_(user_ids)
    ).delete(synchronize_session=False)
    db.query(Subtask).filter(Subtask.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(TaskAssignment).filter(TaskAssignment.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(TeamTask).filter(TeamTask.admin_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(Task).filter(Task.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.query(User).filter(User.id.in_(user_ids)).delete(synchronize_session=False)
    db.commit()


class TestUserReviewsContractAndOpenAPI(unittest.TestCase):
    """Contract, auth (401), validation (422), and DB isolation guard checks."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = build_integrated_test_app()
        cls.client = ASGITestClient(cls.app)

    def test_00_openapi_registers_all_nine_contract_routes(self) -> None:
        schema = self.app.openapi()
        paths = schema.get("paths", {})
        expected = {
            "/api/reviews/submit": {"post"},
            "/api/reviews/me": {"get"},
            "/api/reviews/history/{target_type}/{target_id}": {"get"},
            "/api/reviews/statuses": {"post"},
            "/api/admin/reviews": {"get"},
            "/api/admin/reviews/stats": {"get"},
            "/api/admin/reviews/{submission_id}": {"get"},
            "/api/admin/reviews/{submission_id}/history": {"get"},
            "/api/admin/reviews/{submission_id}/decision": {"post"},
        }
        for route_path, methods in expected.items():
            self.assertIn(route_path, paths, f"Missing OpenAPI route {route_path}")
            self.assertTrue(
                methods.issubset(set(paths[route_path].keys())),
                f"Missing methods {methods} for {route_path}",
            )

    def test_01_missing_and_invalid_auth_return_401(self) -> None:
        bad_headers = {"Authorization": "Bearer invalid.jwt.token"}
        endpoints = [
            ("POST", "/api/reviews/submit", {"target_type": "task", "target_id": 1, "completion_notes": "Done"}),
            ("GET", "/api/reviews/me", None),
            ("GET", "/api/reviews/history/task/1", None),
            ("POST", "/api/reviews/statuses", {"targets": [{"target_type": "task", "target_id": 1}]}),
        ]
        for method, url, body in endpoints:
            res_unauth = self.client.request(method, url, json=body)
            self.assertEqual(res_unauth.status_code, 401, f"{method} {url} missing auth")
            res_bad = self.client.request(method, url, headers=bad_headers, json=body)
            self.assertEqual(res_bad.status_code, 401, f"{method} {url} invalid auth")

    def test_02_validation_errors_return_422(self) -> None:
        headers = _make_auth_header(999999, "User")
        self.app.dependency_overrides[get_current_user] = lambda: User(
            id=999999,
            name="Mock User",
            email="mock@planova-t004-user.test",
            password_hash="x",
            role="User",
            is_active=True,
        )
        self.app.dependency_overrides[session_get_db] = lambda: None
        try:
            invalid_submits = [
                {"target_type": "task", "target_id": 1, "completion_notes": "   "},
                {"target_type": "task", "target_id": 1, "completion_notes": "x" * 2001},
                {"target_type": "task", "target_id": 0, "completion_notes": "Done"},
                {"target_type": "task", "target_id": -5, "completion_notes": "Done"},
                {"target_type": "habit", "target_id": 1, "completion_notes": "Done"},
                {"target_type": "task", "target_id": 1, "completion_notes": "Done", "proof_url": "ftp://example.com/a"},
                {"target_type": "task", "target_id": 1, "completion_notes": "Done", "proof_url": "https://user:pass@example.com"},
                {"target_type": "task", "target_id": 1, "completion_notes": "Done", "proof_url": "https://example.com/\x07bad"},
                {"target_type": "task", "target_id": 1, "completion_notes": "Done", "proof_url": "https://example.com/" + ("a" * 2040)},
                {"target_type": "task", "target_id": 1, "completion_notes": "Done", "extra_field": "unexpected"},
            ]
            for payload in invalid_submits:
                res = self.client.post("/api/reviews/submit", headers=headers, json=payload)
                self.assertEqual(res.status_code, 422, f"Expected 422 for {payload}, got {res.status_code}")

            # Duplicate batch targets and >50 batch targets
            dup_res = self.client.post(
                "/api/reviews/statuses",
                headers=headers,
                json={"targets": [{"target_type": "task", "target_id": 1}, {"target_type": "task", "target_id": 1}]},
            )
            self.assertEqual(dup_res.status_code, 422)

            too_many = [{"target_type": "task", "target_id": i} for i in range(1, 52)]
            many_res = self.client.post("/api/reviews/statuses", headers=headers, json={"targets": too_many})
            self.assertEqual(many_res.status_code, 422)

            # Invalid history target / ID / filters
            self.assertEqual(self.client.get("/api/reviews/history/habit/1", headers=headers).status_code, 422)
            self.assertEqual(self.client.get("/api/reviews/history/task/0", headers=headers).status_code, 422)
            self.assertEqual(self.client.get("/api/reviews/me?review_status=invalid", headers=headers).status_code, 422)
            self.assertEqual(self.client.get("/api/reviews/me?page_size=51", headers=headers).status_code, 422)
        finally:
            self.app.dependency_overrides.clear()

    def test_03_rejects_tidb_cloud_and_dev_databases(self) -> None:
        with self.assertRaises(RuntimeError):
            _validate_mysql_test_config({"DB_HOST": "gateway01.tidbcloud.com", "DB_PORT": "4000", "DB_NAME": "test", "DB_SSL": "true", "T004_DISPOSABLE_TEST_DB": "1"})
        with self.assertRaises(RuntimeError):
            _validate_mysql_test_config({"DB_HOST": "localhost", "DB_PORT": "3306", "DB_NAME": "todo_app", "DB_SSL": "false", "T004_DISPOSABLE_TEST_DB": "1"})
        with self.assertRaises(RuntimeError):
            _validate_mysql_test_config({"DB_HOST": "localhost", "DB_PORT": "3306", "DB_NAME": "todo_app_test", "DB_SSL": "false", "T004_DISPOSABLE_TEST_DB": "1"})
        host, port, db_name = _validate_mysql_test_config({"DB_HOST": "localhost", "DB_PORT": "3306", "DB_NAME": "planova_t004_test", "DB_SSL": "false", "T004_DISPOSABLE_TEST_DB": "1"})
        self.assertEqual((host, port, db_name), ("localhost", 3306, "planova_t004_test"))


class TestUserReviewsDatabaseBacked(unittest.TestCase):
    """Comprehensive InnoDB/SQLite DB-backed functional, notification, concurrency & E2E tests."""

    engine = None
    SessionFactory = None
    temp_dir = None
    db_mode = "sqlite"

    @classmethod
    def setUpClass(cls) -> None:
        if os.getenv("RUN_MYSQL_T004_TESTS") == "1":
            cls.engine, cls.SessionFactory, cls.temp_dir, cls.db_mode = _setup_mysql_session_factory()
        else:
            cls.engine, cls.SessionFactory, cls.temp_dir, cls.db_mode = _setup_sqlite_session_factory()

        cls.app = build_integrated_test_app()

        def _override_get_db():
            db = cls.SessionFactory()
            try:
                yield db
            finally:
                db.close()

        cls.app.dependency_overrides[session_get_db] = _override_get_db
        cls.client = ASGITestClient(cls.app)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.app.dependency_overrides.clear()
        if cls.engine is not None:
            cls.engine.dispose()
        if cls.temp_dir is not None:
            cls.temp_dir.cleanup()

    def setUp(self) -> None:
        self._created_user_ids: list[int] = []
        self.db = self.SessionFactory()
        pw_hash = hash_password("TestPass123!")

        self.admin_a = User(
            name="Admin Alpha",
            email=f"admin_a_{id(self)}{_FIXTURE_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            role="Admin",
            is_active=True,
        )
        self.admin_b = User(
            name="Admin Beta",
            email=f"admin_b_{id(self)}{_FIXTURE_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            role="Admin",
            is_active=True,
        )
        self.inactive_admin = User(
            name="Admin Inactive",
            email=f"admin_off_{id(self)}{_FIXTURE_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            role="Admin",
            is_active=False,
        )
        self.user_a = User(
            name="Alice User",
            email=f"user_a_{id(self)}{_FIXTURE_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            role="User",
            is_active=True,
        )
        self.user_b = User(
            name="Bob User",
            email=f"user_b_{id(self)}{_FIXTURE_EMAIL_DOMAIN}",
            password_hash=pw_hash,
            role="User",
            is_active=True,
        )
        self.db.add_all([self.admin_a, self.admin_b, self.inactive_admin, self.user_a, self.user_b])
        self.db.flush()
        self._created_user_ids = [
            self.admin_a.id,
            self.admin_b.id,
            self.inactive_admin.id,
            self.user_a.id,
            self.user_b.id,
        ]
        self.db.commit()

        self.h_user_a = _make_auth_header(self.user_a.id, "User")
        self.h_user_b = _make_auth_header(self.user_b.id, "User")
        self.h_admin_a = _make_auth_header(self.admin_a.id, "Admin")
        self.h_admin_b = _make_auth_header(self.admin_b.id, "Admin")

    def tearDown(self) -> None:
        try:
            self.db.close()
        finally:
            clean_db = self.SessionFactory()
            try:
                _cleanup_test_rows(clean_db, self._created_user_ids)
            finally:
                clean_db.close()

    def _create_personal_task(
        self,
        owner_id: int,
        *,
        title: str = "Personal Completed Task",
        status_val: str = "Completed",
        is_recurring: bool = False,
        deleted_at: datetime | None = None,
        with_subtasks: bool = True,
    ) -> Task:
        t = Task(
            user_id=owner_id,
            title=title,
            description="Write tests carefully",
            status=status_val,
            priority="High",
            due_date=date(2026, 12, 4),
            is_recurring=is_recurring,
            deleted_at=deleted_at,
        )
        self.db.add(t)
        self.db.flush()
        if with_subtasks:
            self.db.add_all([
                Subtask(task_id=t.id, user_id=owner_id, title="Draft outline", is_completed=True, sort_order=1),
                Subtask(task_id=t.id, user_id=owner_id, title="Verify output", is_completed=False, sort_order=2),
            ])
        self.db.commit()
        return t

    def _create_occurrence(
        self,
        owner_id: int,
        *,
        occ_status: str = "Completed",
        occ_deleted: datetime | None = None,
        parent_deleted: datetime | None = None,
        title_override: str | None = "Daily Java Occurrence Override",
        occ_completed_at: datetime | None = datetime(2026, 12, 4, 8, 30, 0),
    ) -> tuple[Task, TaskOccurrence]:
        parent = Task(
            user_id=owner_id,
            title="Daily Java Parent",
            description="Parent description",
            status="Pending",
            priority="Medium",
            is_recurring=True,
            deleted_at=parent_deleted,
        )
        self.db.add(parent)
        self.db.flush()

        s1 = Subtask(task_id=parent.id, user_id=owner_id, title="Write code", is_completed=False, sort_order=1)
        s2 = Subtask(task_id=parent.id, user_id=owner_id, title="Run tests", is_completed=True, sort_order=2)
        self.db.add_all([s1, s2])
        self.db.flush()

        rule = TaskRecurrenceRule(
            task_id=parent.id,
            user_id=owner_id,
            frequency="daily",
            interval_value=1,
            interval_unit="day",
            start_date=date(2026, 12, 1),
            end_type="never",
        )
        self.db.add(rule)
        self.db.flush()

        occ = TaskOccurrence(
            recurrence_rule_id=rule.id,
            task_id=parent.id,
            user_id=owner_id,
            occurrence_index=1,
            original_date=date(2026, 12, 4),
            scheduled_date=date(2026, 12, 4),
            status=occ_status,
            completed_at=occ_completed_at,
            title_override=title_override,
            description_override="Occurrence specific instructions",
            priority_override="High",
            deleted_at=occ_deleted,
        )
        self.db.add(occ)
        self.db.flush()

        # Deliberately invert parent subtask completion states (s1=True in occ, s2 missing -> False!)
        self.db.add(
            TaskOccurrenceSubtaskState(
                occurrence_id=occ.id,
                subtask_id=s1.id,
                is_completed=True,
            )
        )
        self.db.commit()
        return parent, occ

    def _create_assignment(
        self,
        admin_id: int,
        assignee_id: int,
        *,
        status_val: str = "Completed",
        progress_percent: int = 100,
    ) -> tuple[TeamTask, TaskAssignment]:
        team_task = TeamTask(
            admin_id=admin_id,
            title="Release Review Checklist",
            description="Prepare release notes",
            instructions="Attach verification link",
            priority="High",
            due_date=date(2026, 12, 4),
            checklist=[
                {"id": 1, "text": "Build passes", "done": False},
                {"id": 2, "text": "Docs updated", "done": True},
            ],
        )
        self.db.add(team_task)
        self.db.flush()

        assignment = TaskAssignment(
            team_task_id=team_task.id,
            user_id=assignee_id,
            status=status_val,
            progress_percent=progress_percent,
            completed_at=datetime(2026, 12, 4, 9, 0, 0) if status_val == "Completed" else None,
            checklist_state=[
                {"id": 1, "text": "Build passes", "done": True},
                # id=2 missing in assignee state -> must map to False, NOT template's done=True!
            ],
        )
        self.db.add(assignment)
        self.db.commit()
        return team_task, assignment

    def test_01_personal_task_eligibility_snapshot_and_notifications(self) -> None:
        task_ok = self._create_personal_task(self.user_a.id, title="Personal Eligible")
        task_pending = self._create_personal_task(self.user_a.id, status_val="Pending")
        task_trashed = self._create_personal_task(self.user_a.id, deleted_at=datetime(2026, 12, 4, 1, 0, 0))
        task_rec_parent = self._create_personal_task(self.user_a.id, is_recurring=True)
        task_other = self._create_personal_task(self.user_b.id)

        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": task_pending.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": task_trashed.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": task_rec_parent.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": task_other.id, "completion_notes": "Try"}).status_code,
            404,
        )

        res = self.client.post(
            "/api/reviews/submit",
            headers=self.h_user_a,
            json={
                "target_type": "task",
                "target_id": task_ok.id,
                "completion_notes": "  Finished cleanly.  ",
                "proof_url": "https://example.com/proof",
            },
        )
        self.assertEqual(res.status_code, 201, res.text)
        body = res.json()
        self.assertEqual(body["review_status"], "pending_review")
        self.assertEqual(body["attempt_number"], 1)
        self.assertEqual(body["completion_notes"], "Finished cleanly.")
        self.assertEqual(body["proof_url"], "https://example.com/proof")
        self.assertIsNone(body["feedback"])
        self.assertNotIn("assigned_admin_id", body)
        self.assertRegex(body["submitted_at"], _UTC_Z_RE)
        self.assertEqual(
            body["source_snapshot"],
            {
                "description": "Write tests carefully",
                "instructions": None,
                "priority": "High",
                "due_date": "2026-12-04",
                "completed_at": None,
                "task_id": task_ok.id,
                "team_task_id": None,
                "occurrence_date": None,
                "checklist": [
                    {"label": "Draft outline", "completed": True},
                    {"label": "Verify output", "completed": False},
                ],
            },
        )

        # Duplicate pending submission fails 409
        dup = self.client.post(
            "/api/reviews/submit",
            headers=self.h_user_a,
            json={"target_type": "task", "target_id": task_ok.id, "completion_notes": "Again"},
        )
        self.assertEqual(dup.status_code, 409)

        # Deactivate user_a -> 403
        self.user_a.is_active = False
        self.db.commit()
        deactivated_res = self.client.get("/api/reviews/me", headers=self.h_user_a)
        self.assertEqual(deactivated_res.status_code, 403)
        self.user_a.is_active = True
        self.db.commit()

        # Verify active admins (not inactive_admin, not user_a) received review_submitted notifications
        self.db.rollback()
        notifs = (
            self.db.query(Notification)
            .filter(Notification.type == "review_submitted")
            .order_by(Notification.user_id.asc())
            .all()
        )
        recipient_ids = [n.user_id for n in notifs]
        self.assertEqual(sorted(recipient_ids), sorted([self.admin_a.id, self.admin_b.id]))
        for n in notifs:
            self.assertEqual(n.action_url, f"/app?tab=admin-reviews&review_id={body['id']}")
            self.assertEqual(n.dedup_key, f"review:submit:{body['id']}:{n.user_id}")
            self.assertIsNone(n.task_id)
            self.assertIsNone(n.assignment_id)
            self.assertNotIn("Finished cleanly", n.message)
            self.assertNotIn("example.com/proof", n.message)

    def test_02_occurrence_eligibility_overrides_subtask_isolation(self) -> None:
        parent, occ = self._create_occurrence(self.user_a.id)
        _, occ_pending = self._create_occurrence(self.user_a.id, occ_status="Pending")
        _, occ_trashed = self._create_occurrence(self.user_a.id, occ_deleted=datetime(2026, 12, 4, 2, 0, 0))
        _, occ_parent_trashed = self._create_occurrence(self.user_a.id, parent_deleted=datetime(2026, 12, 4, 2, 0, 0))
        _, occ_other = self._create_occurrence(self.user_b.id)

        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "occurrence", "target_id": occ_pending.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "occurrence", "target_id": occ_trashed.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "occurrence", "target_id": occ_parent_trashed.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "occurrence", "target_id": occ_other.id, "completion_notes": "Try"}).status_code,
            404,
        )

        res = self.client.post(
            "/api/reviews/submit",
            headers=self.h_user_a,
            json={"target_type": "occurrence", "target_id": occ.id, "completion_notes": "Occurrence completed"},
        )
        self.assertEqual(res.status_code, 201, res.text)
        body = res.json()
        self.assertEqual(body["title"], "Daily Java Occurrence Override")
        self.assertEqual(
            body["source_snapshot"],
            {
                "description": "Occurrence specific instructions",
                "instructions": None,
                "priority": "High",
                "due_date": "2026-12-04",
                "completed_at": "2026-12-04T08:30:00Z",
                "task_id": parent.id,
                "team_task_id": None,
                "occurrence_date": "2026-12-04",
                "checklist": [
                    {"label": "Write code", "completed": True},
                    {"label": "Run tests", "completed": False},
                ],
            },
        )

    def test_03_assignment_progress_snapshot_and_admin_scoping(self) -> None:
        team_ok, assign_ok = self._create_assignment(self.admin_a.id, self.user_a.id, status_val="Completed", progress_percent=100)
        _, assign_partial = self._create_assignment(self.admin_a.id, self.user_a.id, status_val="Completed", progress_percent=80)
        _, assign_other = self._create_assignment(self.admin_a.id, self.user_b.id)
        _, assign_inactive_admin = self._create_assignment(self.inactive_admin.id, self.user_a.id)

        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "assignment", "target_id": assign_partial.id, "completion_notes": "Try"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "assignment", "target_id": assign_other.id, "completion_notes": "Try"}).status_code,
            404,
        )
        # Assigning admin is inactive -> no eligible reviewer -> 409, zero rows
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "assignment", "target_id": assign_inactive_admin.id, "completion_notes": "Try"}).status_code,
            409,
        )

        res = self.client.post(
            "/api/reviews/submit",
            headers=self.h_user_a,
            json={"target_type": "assignment", "target_id": assign_ok.id, "completion_notes": "Assignment finished"},
        )
        self.assertEqual(res.status_code, 201, res.text)
        body = res.json()
        self.assertEqual(
            body["source_snapshot"],
            {
                "description": "Prepare release notes",
                "instructions": "Attach verification link",
                "priority": "High",
                "due_date": "2026-12-04",
                "completed_at": "2026-12-04T09:00:00Z",
                "task_id": None,
                "team_task_id": team_ok.id,
                "occurrence_date": None,
                "checklist": [
                    {"label": "Build passes", "completed": True},
                    {"label": "Docs updated", "completed": False},
                ],
            },
        )

        # ONLY assigning admin_a receives notification & can view in admin endpoints
        self.db.rollback()
        notifs = self.db.query(Notification).filter(Notification.type == "review_submitted").all()
        self.assertEqual([n.user_id for n in notifs], [self.admin_a.id])
        self.assertEqual(self.client.get(f"/api/admin/reviews/{body['id']}", headers=self.h_admin_a).status_code, 200)
        self.assertEqual(self.client.get(f"/api/admin/reviews/{body['id']}", headers=self.h_admin_b).status_code, 404)

    def test_04_self_review_exclusion_and_no_eligible_reviewer_conflict(self) -> None:
        # Admin A submits their own personal task -> Admin A NOT notified; Admin B IS notified.
        admin_task = self._create_personal_task(self.admin_a.id, title="Admin Self Task")
        res = self.client.post(
            "/api/reviews/submit",
            headers=self.h_admin_a,
            json={"target_type": "task", "target_id": admin_task.id, "completion_notes": "Self review check"},
        )
        self.assertEqual(res.status_code, 201)
        sub_id = res.json()["id"]

        self.db.rollback()
        notif_uids = [n.user_id for n in self.db.query(Notification).filter(Notification.type == "review_submitted").all()]
        self.assertEqual(notif_uids, [self.admin_b.id])
        self.assertEqual(self.client.get(f"/api/admin/reviews/{sub_id}", headers=self.h_admin_a).status_code, 404)
        self.assertEqual(self.client.get(f"/api/admin/reviews/{sub_id}", headers=self.h_admin_b).status_code, 200)

        # Deactivate admin_b -> admin_a has NO eligible reviewers left -> submit fails 409 with zero rows written!
        self.admin_b.is_active = False
        self.db.commit()
        admin_task_2 = self._create_personal_task(self.admin_a.id, title="No Reviewer Left")
        res2 = self.client.post(
            "/api/reviews/submit",
            headers=self.h_admin_a,
            json={"target_type": "task", "target_id": admin_task_2.id, "completion_notes": "Should fail"},
        )
        self.assertEqual(res2.status_code, 409)
        self.db.rollback()
        self.assertIsNone(
            self.db.query(TaskReviewSubmission)
            .filter(TaskReviewSubmission.target_id == admin_task_2.id)
            .first()
        )

    def test_05_integrated_workflows_resubmit_me_history_statuses_and_deletion_preservation(self) -> None:
        # Workflow A: Submit personal task -> pending -> Admin changes_requested -> User resubmits -> Admin approves
        t1 = self._create_personal_task(self.user_a.id, title="Workflow Alpha Task")
        s1 = self.client.post(
            "/api/reviews/submit",
            headers=self.h_user_a,
            json={"target_type": "task", "target_id": t1.id, "completion_notes": "Attempt 1 notes"},
        )
        self.assertEqual(s1.status_code, 201)
        sub1 = s1.json()

        d1 = self.client.post(
            f"/api/admin/reviews/{sub1['id']}/decision",
            headers=self.h_admin_a,
            json={"decision": "changes_requested", "comments": "Add more edge case notes."},
        )
        self.assertEqual(d1.status_code, 200)
        self.assertEqual(d1.json()["review_status"], "changes_requested")

        # Verify user received changes_requested notification
        self.db.rollback()
        user_notifs = (
            self.db.query(Notification)
            .filter(Notification.user_id == self.user_a.id, Notification.type == "review_changes_requested")
            .all()
        )
        self.assertEqual(len(user_notifs), 1)
        self.assertEqual(user_notifs[0].action_url, f"/app?tab=my-reviews&target_type=task&target_id={t1.id}")

        # Edit task title AFTER attempt 1 & reopen -> submit must fail 409 while reopened
        t1_row = self.db.query(Task).filter(Task.id == t1.id).first()
        t1_row.title = "Workflow Alpha Updated"
        t1_row.status = "Pending"
        self.db.commit()
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": t1.id, "completion_notes": "Too early"}).status_code,
            409,
        )

        # Complete again -> Resubmit attempt 2 -> Approve
        t1_row.status = "Completed"
        self.db.commit()
        s2 = self.client.post(
            "/api/reviews/submit",
            headers=self.h_user_a,
            json={"target_type": "task", "target_id": t1.id, "completion_notes": "Attempt 2 updated"},
        )
        self.assertEqual(s2.status_code, 201)
        sub2 = s2.json()
        self.assertEqual(sub2["attempt_number"], 2)
        self.assertEqual(sub2["title"], "Workflow Alpha Updated")
        self.assertEqual(sub2["review_status"], "pending_review")

        d2 = self.client.post(
            f"/api/admin/reviews/{sub2['id']}/decision",
            headers=self.h_admin_b,
            json={"decision": "approved", "comments": "Looks good!"},
        )
        self.assertEqual(d2.status_code, 200)
        self.assertEqual(d2.json()["review_status"], "approved")

        # Terminal approved blocks attempt 3
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": t1.id, "completion_notes": "Attempt 3"}).status_code,
            409,
        )

        # Latest-attempt-before-filtering on GET /api/reviews/me:
        # Filtering by changes_requested MUST NOT match t1 because t1's latest attempt (#2) is approved!
        me_changes = self.client.get("/api/reviews/me?review_status=changes_requested", headers=self.h_user_a).json()
        self.assertEqual(me_changes["total"], 0)
        self.assertEqual(me_changes["items"], [])

        me_approved = self.client.get("/api/reviews/me?review_status=approved&q=Updated", headers=self.h_user_a).json()
        self.assertEqual(me_approved["total"], 1)
        self.assertEqual(me_approved["items"][0]["id"], sub2["id"])

        # History returns newest-first [attempt 2, attempt 1], preserving attempt 1 snapshot immutably
        hist = self.client.get(f"/api/reviews/history/task/{t1.id}?page=1&page_size=2", headers=self.h_user_a).json()
        self.assertEqual([item["attempt_number"] for item in hist["items"]], [2, 1])
        self.assertEqual(hist["items"][1]["title"], "Workflow Alpha Task")
        self.assertEqual(hist["items"][1]["feedback"]["comments"], "Add more edge case notes.")

        # Workflow B: Reject blocks resubmission
        t_rej = self._create_personal_task(self.user_a.id, title="Workflow Beta Reject")
        r1 = self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": t_rej.id, "completion_notes": "Submit beta"}).json()
        dr = self.client.post(f"/api/admin/reviews/{r1['id']}/decision", headers=self.h_admin_a, json={"decision": "rejected", "comments": "Wrong task submitted."})
        self.assertEqual(dr.status_code, 200)
        self.assertEqual(
            self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": t_rej.id, "completion_notes": "Retry rejected"}).status_code,
            409,
        )

        # Soft-delete t1 AFTER submissions: history & statuses STILL preserve review history; /statuses checks batch null vs omitted!
        t_unsubmitted = self._create_personal_task(self.user_a.id, title="Unsubmitted Task")
        t1_row.deleted_at = datetime(2026, 12, 4, 12, 0, 0)
        t_other = self._create_personal_task(self.user_b.id, title="Bob Secret Task")
        self.db.commit()

        hist_after_delete = self.client.get(f"/api/reviews/history/task/{t1.id}", headers=self.h_user_a)
        self.assertEqual(hist_after_delete.status_code, 200)
        self.assertEqual(hist_after_delete.json()["total"], 2)
        self.assertEqual(self.client.get(f"/api/reviews/history/task/{t_other.id}", headers=self.h_user_a).status_code, 404)

        statuses_res = self.client.post(
            "/api/reviews/statuses",
            headers=self.h_user_a,
            json={
                "targets": [
                    {"target_type": "task", "target_id": t1.id},
                    {"target_type": "task", "target_id": t_unsubmitted.id},
                    {"target_type": "task", "target_id": t_other.id},
                    {"target_type": "assignment", "target_id": 9999999},
                ]
            },
        )
        self.assertEqual(statuses_res.status_code, 200)
        entries = statuses_res.json()["items"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["target_id"], t1.id)
        self.assertEqual(entries[0]["latest"]["id"], sub2["id"])
        self.assertEqual(entries[1]["target_id"], t_unsubmitted.id)
        self.assertIsNone(entries[1]["latest"])

        # Confirm occurrence history & approval + assignment admin workflow + admin stats
        parent_c, occ_c = self._create_occurrence(self.user_a.id, title_override="Workflow C Occ")
        sc = self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "occurrence", "target_id": occ_c.id, "completion_notes": "Workflow C done"})
        self.assertEqual(sc.status_code, 201)
        sub_c = sc.json()
        dc = self.client.post(f"/api/admin/reviews/{sub_c['id']}/decision", headers=self.h_admin_a, json={"decision": "approved"})
        self.assertEqual(dc.status_code, 200)
        self.assertEqual(dc.json()["review_status"], "approved")
        self.assertEqual(self.client.get(f"/api/reviews/history/occurrence/{occ_c.id}", headers=self.h_user_a).json()["total"], 1)

        _, assign_d = self._create_assignment(self.admin_a.id, self.user_a.id)
        sd = self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "assignment", "target_id": assign_d.id, "completion_notes": "Workflow D done"})
        self.assertEqual(sd.status_code, 201)
        sub_d = sd.json()
        self.assertEqual(self.client.get(f"/api/admin/reviews/{sub_d['id']}", headers=self.h_admin_b).status_code, 404)
        self.assertEqual(self.client.post(f"/api/admin/reviews/{sub_d['id']}/decision", headers=self.h_admin_b, json={"decision": "approved"}).status_code, 404)
        dd = self.client.post(f"/api/admin/reviews/{sub_d['id']}/decision", headers=self.h_admin_a, json={"decision": "approved"})
        self.assertEqual(dd.status_code, 200)

        # Verify beyond-end pagination on /me and /history returns empty items cleanly
        beyond = self.client.get("/api/reviews/me?page=99&page_size=2", headers=self.h_user_a).json()
        self.assertEqual(beyond["items"], [])

        # Confirm admin stats endpoint tracks attempts cleanly across all workflows
        stats = self.client.get("/api/admin/reviews/stats", headers=self.h_admin_a).json()
        self.assertEqual(stats, {"total": 5, "pending_review": 0, "approved": 3, "changes_requested": 1, "rejected": 1})

    def test_06a_genuine_concurrent_initial_submissions_single_winner(self) -> None:
        if self.db_mode != "mysql":
            self.skipTest("Genuine InnoDB FOR UPDATE race requires RUN_MYSQL_T004_TESTS=1.")

        task = self._create_personal_task(self.user_a.id, title="Race Initial Submit")
        from app.schemas.review import ReviewSubmitRequest

        barrier = threading.Barrier(2)

        def _worker(idx: int) -> tuple[int, int | None]:
            sess = self.SessionFactory()
            try:
                user_obj = sess.query(User).filter(User.id == self.user_a.id).first()
                req = ReviewSubmitRequest(
                    target_type="task",
                    target_id=task.id,
                    completion_notes=f"Concurrent worker {idx}",
                    proof_url=None,
                )
                barrier.wait(timeout=5)
                item = user_review_service.submit_user_review(sess, user_obj, req)
                return 201, item.id
            except HTTPException as exc:
                return exc.status_code, None
            finally:
                sess.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_worker, [1, 2]))

        codes = sorted(r[0] for r in results)
        self.assertEqual(codes, [201, 409], f"Expected [201, 409], got {results}")

        self.db.rollback()
        subs = (
            self.db.query(TaskReviewSubmission)
            .filter(TaskReviewSubmission.target_type == "task", TaskReviewSubmission.target_id == task.id)
            .all()
        )
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0].attempt_number, 1)

        notifs = (
            self.db.query(Notification)
            .filter(Notification.type == "review_submitted", Notification.action_url == f"/app?tab=admin-reviews&review_id={subs[0].id}")
            .all()
        )
        self.assertEqual(len(notifs), 2)

    def test_06b_genuine_concurrent_resubmissions_single_winner(self) -> None:
        if self.db_mode != "mysql":
            self.skipTest("Genuine InnoDB FOR UPDATE race requires RUN_MYSQL_T004_TESTS=1.")

        task = self._create_personal_task(self.user_a.id, title="Race Resubmit")
        s1 = self.client.post("/api/reviews/submit", headers=self.h_user_a, json={"target_type": "task", "target_id": task.id, "completion_notes": "Initial"}).json()
        self.client.post(f"/api/admin/reviews/{s1['id']}/decision", headers=self.h_admin_a, json={"decision": "changes_requested", "comments": "Revise"})

        from app.schemas.review import ReviewSubmitRequest

        barrier = threading.Barrier(2)

        def _worker(idx: int) -> int:
            sess = self.SessionFactory()
            try:
                user_obj = sess.query(User).filter(User.id == self.user_a.id).first()
                req = ReviewSubmitRequest(
                    target_type="task",
                    target_id=task.id,
                    completion_notes=f"Resubmit worker {idx}",
                    proof_url=None,
                )
                barrier.wait(timeout=5)
                user_review_service.submit_user_review(sess, user_obj, req)
                return 201
            except HTTPException as exc:
                return exc.status_code
            finally:
                sess.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = sorted(pool.map(_worker, [1, 2]))

        self.assertEqual(codes, [201, 409])
        self.db.rollback()
        subs = (
            self.db.query(TaskReviewSubmission)
            .filter(TaskReviewSubmission.target_type == "task", TaskReviewSubmission.target_id == task.id)
            .order_by(TaskReviewSubmission.attempt_number.asc())
            .all()
        )
        self.assertEqual([s.attempt_number for s in subs], [1, 2])
        notifs_2 = (
            self.db.query(Notification)
            .filter(Notification.action_url == f"/app?tab=admin-reviews&review_id={subs[1].id}")
            .all()
        )
        self.assertEqual(len(notifs_2), 2)

    def test_07_rollback_deadlock_retry_and_integrity_error_safety(self) -> None:
        task = self._create_personal_task(self.user_a.id, title="Rollback Safety Task")

        # 1. Atomic rollback if notification insertion fails mid-transaction
        with patch("app.services.user_review_service.notify_review_submitted", side_effect=RuntimeError("boom")):
            res = self.client.post(
                "/api/reviews/submit",
                headers=self.h_user_a,
                json={"target_type": "task", "target_id": task.id, "completion_notes": "Should rollback"},
            )
            self.assertEqual(res.status_code, 503)
            self.assertNotIn("boom", res.text)
            self.assertNotIn("SELECT", res.text)

        self.db.rollback()
        self.assertIsNone(
            self.db.query(TaskReviewSubmission).filter(TaskReviewSubmission.target_id == task.id).first()
        )
        self.assertEqual(self.db.query(Notification).count(), 0)

        # 2. Pre-commit deadlock OperationalError retries transparently and succeeds
        from app.schemas.review import ReviewSubmitRequest

        real_commit = self.db.commit
        call_state = {"count": 0}

        def _flaky_notify(db_arg, sub_arg, recipients_arg):
            call_state["count"] += 1
            if call_state["count"] == 1:
                raise OperationalError("deadlock", {}, Exception("1213 Deadlock found"))
            from app.services.review_notifications import notify_review_submitted as real_notify
            return real_notify(db_arg, sub_arg, recipients_arg)

        with patch("app.services.user_review_service.notify_review_submitted", side_effect=_flaky_notify):
            item = user_review_service.submit_user_review(
                self.db,
                self.user_a,
                ReviewSubmitRequest(target_type="task", target_id=task.id, completion_notes="Recovered after deadlock"),
            )
        self.assertEqual(call_state["count"], 2)
        self.assertEqual(item.attempt_number, 1)

        # 3. Simulated IntegrityError on concurrent conflict maps cleanly to 409
        t2 = self._create_personal_task(self.user_a.id, title="Integrity Error Task")
        with (
            patch.object(self.db, "flush", side_effect=IntegrityError("dup", {}, Exception("Duplicate entry"))),
            patch("app.services.user_review_service._submission_conflict_after_rollback", return_value=True),
        ):
            with self.assertRaises(Exception) as ctx:
                user_review_service.submit_user_review(
                    self.db,
                    self.user_a,
                    ReviewSubmitRequest(target_type="task", target_id=t2.id, completion_notes="Trigger 409"),
                )
            self.assertEqual(getattr(ctx.exception, "status_code", None), 409)

        # 4. Post-commit OperationalError (commit_attempted=True) must NOT retry and returns sanitized 503
        t3 = self._create_personal_task(self.user_a.id, title="Commit Uncertainty Task")
        commit_calls = {"n": 0}
        real_commit_fn = self.db.commit

        def _ambiguous_commit():
            commit_calls["n"] += 1
            if commit_calls["n"] == 1:
                raise OperationalError("deadlock", {}, Exception("1213 Lost connection during commit"))
            return real_commit_fn()

        with patch.object(self.db, "commit", side_effect=_ambiguous_commit):
            with self.assertRaises(Exception) as ctx2:
                user_review_service.submit_user_review(
                    self.db,
                    self.user_a,
                    ReviewSubmitRequest(target_type="task", target_id=t3.id, completion_notes="Commit error"),
                )
            self.assertEqual(getattr(ctx2.exception, "status_code", None), 503)
            self.assertIn("Unable to verify whether your submission was saved", getattr(ctx2.exception, "detail", ""))
        self.assertEqual(commit_calls["n"], 1)


def main() -> int:
    mode_label = (
        "dedicated disposable MySQL/MariaDB InnoDB (RUN_MYSQL_T004_TESTS=1)"
        if os.getenv("RUN_MYSQL_T004_TESTS") == "1"
        else "isolated ephemeral SQLite WAL ORM"
    )
    print("=" * 74)
    print("PLANOVA T-004 — USER REVIEW APIs & END-TO-END WORKFLOW VERIFICATION")
    print("=" * 74)
    print(f"[INFO] Database target: {mode_label}")
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
