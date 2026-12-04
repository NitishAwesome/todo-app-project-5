"""
Reproducible Live End-to-End Browser Verification Suite for Planova T-004.

Authored by Nitish Banshilal Gupta (Group 5 Leader).
Runs real FastAPI (Uvicorn) + real Vite frontend + real Chromium (Playwright) against
the dedicated disposable local database `planova_t004_test` (MariaDB InnoDB) with
strict multi-layer database safety boundaries.

Usage:
  T004_E2E_ALLOW_DISPOSABLE_DB=1 python frontend/scripts/verify_t004_live_e2e.py
  python frontend/scripts/verify_t004_live_e2e.py --allow-disposable-db

Required safety authorization:
  T004_E2E_ALLOW_DISPOSABLE_DB=1 (or T004_DISPOSABLE_TEST_DB=1, or --allow-disposable-db)

Optional environment overrides:
  PLAYWRIGHT_PYTHON   Path to Python interpreter containing `playwright`
  T004_E2E_DB_HOST    Defaults to .env.test DB_HOST (must be localhost / 127.0.0.1)
  T004_E2E_DB_PORT    Defaults to .env.test DB_PORT (must not be 4000)
  T004_E2E_DB_NAME    Defaults to planova_t004_test (must match ^planova_t004_[a-z0-9_]*test$)
  T004_E2E_DB_SSL     Must remain false / 0 / empty
  T004_E2E_API_PORT   Defaults to an ephemeral free localhost port (fallback 18000)
  T004_E2E_APP_PORT   Defaults to an ephemeral free localhost port (fallback 15173)
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "fastapi-backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
SCREENSHOT_DIR = REPO_ROOT / "docs" / "verification" / "t004-phase3"

_DISPOSABLE_DB_RE = re.compile(r"^planova_t004_[a-z0-9_]*test$")
_RUN_ID_RE = re.compile(r"^[a-f0-9]{8,32}$")
_E2E_EMAIL_RE = re.compile(r"^e2e_([a-f0-9]{8,32})_(user_a|user_b|admin_a|admin_b)@example\.com$")
_FORBIDDEN_BASE_DBS = frozenset(
    {"todo_app", "todo_app_test", "mysql", "information_schema", "performance_schema", "sys"}
)
_REQUIRED_T004_TABLES = frozenset(
    {
        "schema_migrations",
        "users",
        "tasks",
        "task_recurrence_rules",
        "task_occurrences",
        "team_tasks",
        "task_assignments",
        "notifications",
        "task_review_submissions",
        "task_review_feedback",
    }
)


class E2EDatabaseSafetyError(RuntimeError):
    """Raised when target database fails isolation, schema, or ownership validation."""


@dataclass(frozen=True)
class E2EDbTarget:
    host: str
    port: int
    db_name: str
    db_user: str
    db_pass: str
    jwt_secret: str
    run_id: str

    def redacted_secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.db_pass, self.jwt_secret) if s)


def _redact_secrets(text: str, secrets: tuple[str, ...]) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "<REDACTED>")
    return cleaned


def _parse_dotenv_safe(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        from dotenv import dotenv_values
        raw = dotenv_values(str(path))
        return {k: (v or "") for k, v in raw.items()}
    except ImportError:
        parsed: dict[str, str] = {}
        for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            parsed[k.strip()] = v.strip().strip("'\"")
        return parsed


def validate_e2e_db_target(
    *,
    allow_disposable: bool = False,
    run_id: str | None = None,
    require_run_id: bool = False,
) -> E2EDbTarget:
    """
    Centralized strict target database validation used identically across
    orchestrator, --seed, and --cleanup entry points before any DB connection.
    """
    authorized = (
        allow_disposable
        or (os.environ.get("T004_E2E_ALLOW_DISPOSABLE_DB") or "").strip() == "1"
        or (os.environ.get("T004_DISPOSABLE_TEST_DB") or "").strip() == "1"
    )
    if not authorized:
        raise E2EDatabaseSafetyError(
            "BLOCKED_UNSAFE_DB: Explicit disposable DB authorization required "
            "(set T004_E2E_ALLOW_DISPOSABLE_DB=1 or pass --allow-disposable-db)."
        )

    main_cfg = _parse_dotenv_safe(BACKEND_DIR / ".env")
    test_cfg = _parse_dotenv_safe(BACKEND_DIR / ".env.test")

    host = (os.environ.get("T004_E2E_DB_HOST") or test_cfg.get("DB_HOST") or "localhost").strip()
    port_raw = (os.environ.get("T004_E2E_DB_PORT") or test_cfg.get("DB_PORT") or "3306").strip()
    ssl_raw = (os.environ.get("T004_E2E_DB_SSL") or test_cfg.get("DB_SSL") or "false").strip().lower()
    db_name = (os.environ.get("T004_E2E_DB_NAME") or "planova_t004_test").strip()
    db_user = (os.environ.get("T004_E2E_DB_USER") or test_cfg.get("DB_USER") or "").strip()
    db_pass = os.environ.get("T004_E2E_DB_PASSWORD")
    if db_pass is None:
        db_pass = test_cfg.get("DB_PASSWORD") or ""
    jwt_secret = test_cfg.get("SECRET_KEY") or test_cfg.get("JWT_SECRET_KEY") or ""

    if not host or "tidb" in host.lower() or host.lower() not in ("localhost", "127.0.0.1"):
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Refusing non-local or TiDB host '{host or '<empty>'}'."
        )

    try:
        port = int(port_raw)
    except ValueError as exc:
        raise E2EDatabaseSafetyError(f"BLOCKED_UNSAFE_DB: Invalid DB port '{port_raw}'.") from exc
    if port == 4000 or port <= 0 or port > 65535:
        raise E2EDatabaseSafetyError(f"BLOCKED_UNSAFE_DB: Refusing unsafe DB port {port}.")

    if ssl_raw not in ("", "false", "0", "no"):
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Refusing TLS/cloud DB_SSL='{ssl_raw}' for local disposable E2E run."
        )

    forbidden = set(_FORBIDDEN_BASE_DBS)
    main_db = (main_cfg.get("DB_NAME") or "").strip().lower()
    if main_db:
        forbidden.add(main_db)
    test_db = (test_cfg.get("DB_NAME") or "").strip().lower()
    if test_db and (test_cfg.get("T004_DISPOSABLE_TEST_DB") or "").strip() != "1":
        forbidden.add(test_db)

    if db_name.lower() in forbidden:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Database '{db_name}' matches protected development/production/system config."
        )
    if not _DISPOSABLE_DB_RE.match(db_name):
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Database '{db_name}' must be explicitly designated as ^planova_t004_[a-z0-9_]*test$."
        )

    resolved_run_id = (run_id or os.environ.get("T004_E2E_RUN_ID") or "").strip()
    if require_run_id:
        if not _RUN_ID_RE.match(resolved_run_id):
            raise E2EDatabaseSafetyError(
                "BLOCKED_UNSAFE_DB: Valid hex --run-id required for isolated cleanup ownership."
            )
    elif not resolved_run_id:
        resolved_run_id = uuid.uuid4().hex[:12]
    elif not _RUN_ID_RE.match(resolved_run_id):
        raise E2EDatabaseSafetyError("BLOCKED_UNSAFE_DB: Invalid E2E run_id format.")

    return E2EDbTarget(
        host=host,
        port=port,
        db_name=db_name,
        db_user=db_user,
        db_pass=db_pass,
        jwt_secret=jwt_secret,
        run_id=resolved_run_id,
    )


def _connect_validated_db(target: E2EDbTarget):
    import pymysql

    return pymysql.connect(
        host=target.host,
        port=target.port,
        user=target.db_user,
        password=target.db_pass,
        database=target.db_name,
        autocommit=False,
    )


def _verify_connected_disposable_schema(cur, expected_db: str) -> None:
    cur.execute("SELECT DATABASE()")
    actual_row = cur.fetchone()
    actual_db = actual_row[0] if actual_row else None
    if actual_db != expected_db:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Connected database mismatch (expected '{expected_db}', got '{actual_db}')."
        )

    cur.execute("SHOW TABLES")
    tables = {row[0] for row in cur.fetchall()}
    missing = sorted(_REQUIRED_T004_TABLES - tables)
    if missing:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Target '{expected_db}' missing required T-004 schema tables: {missing}"
        )

    cur.execute("SELECT version FROM schema_migrations WHERE version = 'v9_task_review_system'")
    if cur.fetchone() is None:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Target '{expected_db}' does not have migration v9_task_review_system applied."
        )

    cur.execute("SHOW TABLE STATUS WHERE Name = 'task_review_submissions'")
    status_row = cur.fetchone()
    engine = status_row[1] if status_row and len(status_row) > 1 else None
    if engine != "InnoDB":
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNSAFE_DB: Target '{expected_db}' must use InnoDB engine (got '{engine}')."
        )


def _verify_empty_for_seed(cur, expected_db: str) -> None:
    cur.execute("SELECT id, email FROM users LIMIT 10")
    user_rows = cur.fetchall()
    non_e2e = [email for _, email in user_rows if not _E2E_EMAIL_RE.match(email or "")]
    if non_e2e:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNRELATED_DATA: Target '{expected_db}' contains unrelated user data; refusing seed."
        )
    if user_rows:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_CONCURRENT_OR_STALE_DATA: Target '{expected_db}' already has active/stale E2E rows; refusing to overwrite."
        )

    for tbl in ("tasks", "team_tasks", "task_review_submissions", "task_review_feedback"):
        cur.execute(f"SELECT COUNT(*) FROM `{tbl}`")
        cnt = int(cur.fetchone()[0])
        if cnt != 0:
            raise E2EDatabaseSafetyError(
                f"BLOCKED_UNRELATED_DATA: Target '{expected_db}.{tbl}' is non-empty ({cnt} rows); refusing seed."
            )


def _delete_run_owned_fixtures(cur, target: E2EDbTarget) -> int:
    cur.execute("SELECT id, email FROM users")
    all_users = cur.fetchall()
    non_e2e = [email for _, email in all_users if not _E2E_EMAIL_RE.match(email or "")]
    if non_e2e:
        raise E2EDatabaseSafetyError(
            f"BLOCKED_UNRELATED_DATA: Target '{target.db_name}' contains unrelated user rows; refusing cleanup."
        )

    prefix = f"e2e_{target.run_id}_"
    run_user_ids = [int(uid) for uid, email in all_users if (email or "").startswith(prefix)]
    if not run_user_ids:
        return 0

    placeholders = ", ".join(["%s"] * len(run_user_ids))
    cur.execute(
        f"SELECT id FROM task_review_submissions WHERE submitted_by IN ({placeholders}) OR assigned_admin_id IN ({placeholders})",
        run_user_ids + run_user_ids,
    )
    sub_ids = [int(r[0]) for r in cur.fetchall()]
    if sub_ids:
        sub_ph = ", ".join(["%s"] * len(sub_ids))
        cur.execute(f"DELETE FROM task_review_feedback WHERE submission_id IN ({sub_ph})", sub_ids)
        cur.execute(f"DELETE FROM task_review_submissions WHERE id IN ({sub_ph})", sub_ids)
    cur.execute(f"DELETE FROM task_review_feedback WHERE reviewed_by IN ({placeholders})", run_user_ids)

    cur.execute(f"DELETE FROM notifications WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(
        f"DELETE FROM assignment_discussions WHERE sender_id IN ({placeholders}) OR assignment_id IN (SELECT id FROM task_assignments WHERE user_id IN ({placeholders}) OR team_task_id IN (SELECT id FROM team_tasks WHERE admin_id IN ({placeholders})))",
        run_user_ids * 3,
    )
    cur.execute(
        f"DELETE FROM task_occurrence_subtask_states WHERE occurrence_id IN (SELECT id FROM task_occurrences WHERE user_id IN ({placeholders}))",
        run_user_ids,
    )
    cur.execute(
        f"DELETE FROM task_activity_logs WHERE actor_user_id IN ({placeholders}) OR task_id IN (SELECT id FROM tasks WHERE user_id IN ({placeholders}))",
        run_user_ids + run_user_ids,
    )
    cur.execute(
        f"DELETE FROM task_tags WHERE task_id IN (SELECT id FROM tasks WHERE user_id IN ({placeholders}))",
        run_user_ids,
    )
    cur.execute(
        f"DELETE FROM task_dependencies WHERE user_id IN ({placeholders}) OR task_id IN (SELECT id FROM tasks WHERE user_id IN ({placeholders}))",
        run_user_ids + run_user_ids,
    )
    cur.execute(f"DELETE FROM reminders WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM subtasks WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM habit_logs WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM habits WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(
        f"DELETE FROM task_assignments WHERE user_id IN ({placeholders}) OR team_task_id IN (SELECT id FROM team_tasks WHERE admin_id IN ({placeholders}))",
        run_user_ids + run_user_ids,
    )
    cur.execute(f"DELETE FROM team_tasks WHERE admin_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM task_occurrences WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM task_recurrence_rules WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM tasks WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM tags WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM categories WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM user_preferences WHERE user_id IN ({placeholders})", run_user_ids)
    cur.execute(f"DELETE FROM users WHERE id IN ({placeholders})", run_user_ids)
    return len(run_user_ids)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _find_free_port(preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _resolve_backend_python() -> Path:
    win = BACKEND_DIR / "venv" / "Scripts" / "python.exe"
    posix = BACKEND_DIR / "venv" / "bin" / "python"
    if win.exists():
        return win
    if posix.exists():
        return posix
    return Path(sys.executable)


def _resolve_playwright_python() -> str:
    override = os.environ.get("PLAYWRIGHT_PYTHON", "").strip()
    candidates = [override] if override else []
    candidates.extend([sys.executable, "python", str(_resolve_backend_python())])
    for cand in candidates:
        if not cand:
            continue
        probe = subprocess.run(
            [cand, "-c", "import playwright.sync_api"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if probe.returncode == 0:
            return cand
    raise RuntimeError(
        "Playwright Python interpreter not found. Set PLAYWRIGHT_PYTHON or install `playwright`."
    )


def _wait_http(url: str, timeout: float = 45.0, proc: subprocess.Popen[str] | None = None) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.time() + timeout
    last_err: Exception | None = None
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(
                f"Server exited prematurely (code {proc.returncode}) while waiting for {url}"
            )
        try:
            with opener.open(url, timeout=2) as resp:
                if resp.status < 500:
                    return
        except Exception as exc:
            last_err = exc
            time.sleep(0.35)
    raise RuntimeError(f"Timed out after {timeout}s waiting for {url}: {last_err}")


def _terminate_tree(proc: subprocess.Popen[str] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _acquire_db_op_lock(cur, timeout_sec: int = 5) -> None:
    cur.execute("SELECT GET_LOCK('planova_t004_e2e_dbop', %s)", (timeout_sec,))
    row = cur.fetchone()
    if not row or int(row[0] or 0) != 1:
        raise E2EDatabaseSafetyError(
            "BLOCKED_CONCURRENT_RUN: Another E2E database operation is currently active on disposable target."
        )


def _run_seed_command(allow_disposable: bool = False, run_id: str | None = None) -> int:
    """Seed isolated run-owned synthetic fixtures into planova_t004_test atomically."""
    target = validate_e2e_db_target(
        allow_disposable=allow_disposable,
        run_id=run_id,
        require_run_id=True,
    )

    sys.path.insert(0, str(BACKEND_DIR))
    from app.services.auth_service import hash_password

    conn = None
    cur = None
    try:
        conn = _connect_validated_db(target)
        cur = conn.cursor()
        _acquire_db_op_lock(cur, timeout_sec=5)
        _verify_connected_disposable_schema(cur, target.db_name)
        _verify_empty_for_seed(cur, target.db_name)

        pw = "PlanovaE2E!123"
        pw_hash = hash_password(pw)
        today_iso = date.today().isoformat()
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")

        run_emails = {
            role: f"e2e_{target.run_id}_{role}@example.com"
            for role in ("user_a", "user_b", "admin_a", "admin_b")
        }

        users: dict[str, int] = {}
        for key, name, role in [
            ("user_a", "E2E Normal User", "User"),
            ("user_b", "E2E Secondary User", "User"),
            ("admin_a", "E2E Admin Reviewer A", "Admin"),
            ("admin_b", "E2E Admin Reviewer B", "Admin"),
        ]:
            cur.execute(
                "INSERT INTO users (name, email, password_hash, role, is_active) VALUES (%s, %s, %s, %s, 1)",
                (name, run_emails[key], pw_hash, role),
            )
            users[key] = cur.lastrowid

        titles = {
            "incomplete_task_title": "E2E Incomplete Task",
            "personal_task_title": "E2E Personal Workflow Task",
            "reject_task_title": "E2E Rejection Target Task",
            "recurring_parent_title": "E2E Recurring Series Parent",
            "occurrence_title": "E2E Recurring Occ 1",
            "assignment_title": "E2E Team Assignment 100",
            "user_b_task_title": "E2E User B Isolated Task",
        }

        cur.execute(
            "INSERT INTO tasks (user_id, title, description, status, priority, due_date, is_recurring) VALUES (%s, %s, %s, 'Pending', 'Low', %s, 0)",
            (users["user_a"], titles["incomplete_task_title"], "Still pending work", today_iso),
        )
        incomplete_task_id = cur.lastrowid

        cur.execute(
            "INSERT INTO tasks (user_id, title, description, status, priority, due_date, is_recurring) VALUES (%s, %s, %s, 'Pending', 'High', %s, 0)",
            (users["user_a"], titles["personal_task_title"], "Toggle completed then submit", today_iso),
        )
        cur.execute(
            "INSERT INTO tasks (user_id, title, description, status, priority, due_date, is_recurring) VALUES (%s, %s, %s, 'Completed', 'Medium', %s, 0)",
            (users["user_a"], titles["reject_task_title"], "Completed candidate to reject", today_iso),
        )
        cur.execute(
            "INSERT INTO tasks (user_id, title, description, status, priority, due_date, is_recurring) VALUES (%s, %s, %s, 'Pending', 'High', %s, 1)",
            (users["user_a"], titles["recurring_parent_title"], "Recurring daily parent", today_iso),
        )
        rec_parent_id = cur.lastrowid

        cur.execute(
            """INSERT INTO task_recurrence_rules
            (task_id, user_id, frequency, interval_value, interval_unit, start_date, timezone, end_type, generated_count, status)
            VALUES (%s, %s, 'daily', 1, 'day', %s, 'UTC', 'never', 1, 'active')""",
            (rec_parent_id, users["user_a"], today_iso),
        )
        rule_id = cur.lastrowid

        cur.execute(
            """INSERT INTO task_occurrences
            (recurrence_rule_id, task_id, user_id, occurrence_index, original_date, scheduled_date, status, completed_at, is_exception, title_override, description_override, priority_override)
            VALUES (%s, %s, %s, 1, %s, %s, 'Completed', %s, 1, %s, 'Completed single occurrence snapshot', 'High')""",
            (rule_id, rec_parent_id, users["user_a"], today_iso, today_iso, now_naive, titles["occurrence_title"]),
        )

        cur.execute(
            "INSERT INTO team_tasks (admin_id, title, description, instructions, priority, due_date, checklist) VALUES (%s, %s, %s, %s, 'High', %s, %s)",
            (
                users["admin_a"],
                titles["assignment_title"],
                "Shared assignment description",
                "Submit when 100% done",
                today_iso,
                json.dumps([{"id": 1, "text": "Finish implementation", "done": False}]),
            ),
        )
        team_task_id = cur.lastrowid
        cur.execute(
            "INSERT INTO task_assignments (team_task_id, user_id, status, progress_percent, completed_at, checklist_state) VALUES (%s, %s, 'Completed', 100, %s, %s)",
            (team_task_id, users["user_a"], now_naive, json.dumps([{"id": 1, "text": "Finish implementation", "done": True}])),
        )
        assignment_id = cur.lastrowid

        cur.execute(
            "INSERT INTO notifications (user_id, title, message, type, is_read, task_id) VALUES (%s, %s, %s, 'reminder', 0, %s)",
            (users["user_a"], "E2E Task Reminder", "Reminder: check pending E2E Incomplete Task", incomplete_task_id),
        )
        cur.execute(
            "INSERT INTO notifications (user_id, title, message, type, is_read, assignment_id) VALUES (%s, %s, %s, 'team_assignment', 0, %s)",
            (users["user_a"], "E2E Assignment Update", "Assigned team task ready for completion", assignment_id),
        )

        cur.execute(
            "INSERT INTO tasks (user_id, title, description, status, priority, due_date, is_recurring) VALUES (%s, %s, %s, 'Completed', 'Low', %s, 0)",
            (users["user_b"], titles["user_b_task_title"], "Secondary account isolated task", today_iso),
        )

        conn.commit()
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise RuntimeError(_redact_secrets(f"Seed aborted and rolled back: {exc}", target.redacted_secrets())) from None
    finally:
        if cur is not None:
            try:
                cur.execute("SELECT RELEASE_LOCK('planova_t004_e2e_dbop')")
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    payload = {
        "run_id": target.run_id,
        "user_a": {"email": run_emails["user_a"], "password": pw},
        "user_b": {"email": run_emails["user_b"], "password": pw},
        "admin_a": {"email": run_emails["admin_a"], "password": pw},
        "admin_b": {"email": run_emails["admin_b"], "password": pw},
        **titles,
    }
    print(json.dumps(payload))
    return 0


def _run_cleanup_command(allow_disposable: bool = False, run_id: str | None = None) -> int:
    """Safely clean ONLY fixtures owned by the validated E2E run_id."""
    target = validate_e2e_db_target(
        allow_disposable=allow_disposable,
        run_id=run_id,
        require_run_id=True,
    )

    conn = None
    cur = None
    try:
        conn = _connect_validated_db(target)
        cur = conn.cursor()
        _acquire_db_op_lock(cur, timeout_sec=5)
        _verify_connected_disposable_schema(cur, target.db_name)
        _delete_run_owned_fixtures(cur, target)
        conn.commit()
    except Exception as exc:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        raise RuntimeError(_redact_secrets(f"Cleanup aborted: {exc}", target.redacted_secrets())) from None
    finally:
        if cur is not None:
            try:
                cur.execute("SELECT RELEASE_LOCK('planova_t004_e2e_dbop')")
            except Exception:
                pass
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return 0


def _run_browser_worker(fixture_json: str, app_url: str, api_url: str) -> int:
    """Execute full Playwright verification workflow against live servers."""
    from playwright.sync_api import Page, expect, sync_playwright

    fixtures = json.loads(Path(fixture_json).read_text(encoding="utf-8"))
    user_a = fixtures["user_a"]
    user_b = fixtures["user_b"]
    admin_a = fixtures["admin_a"]
    admin_b = fixtures["admin_b"]

    incomplete_title = fixtures["incomplete_task_title"]
    personal_title = fixtures["personal_task_title"]
    reject_title = fixtures["reject_task_title"]
    occurrence_title = fixtures["occurrence_title"]
    assignment_title = fixtures["assignment_title"]
    user_b_task_title = fixtures["user_b_task_title"]

    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    def login_ui(page: Page, account: dict[str, str]) -> None:
        page.goto(f"{app_url}/login", wait_until="networkidle")
        page.locator('input[type="email"]').fill(account["email"])
        page.locator('input[type="password"]').fill(account["password"])
        page.get_by_role("button", name="Sign In", exact=False).click()
        page.wait_for_selector(".sidebar", timeout=15000)

    def logout_ui(page: Page) -> None:
        page.locator(".navbar-btn-logout").click()
        page.wait_for_selector('input[type="email"]', timeout=10000)

    def open_tab(page: Page, label: str) -> None:
        vp = page.viewport_size or {"width": 1440, "height": 900}
        if vp["width"] <= 900:
            toggle = page.locator("button.mobile-toggle-btn")
            if toggle.is_visible():
                toggle.click()
                page.wait_for_timeout(200)
        btn = page.locator(".sidebar-nav button", has_text=label).first
        btn.scroll_into_view_if_needed()
        btn.click()
        page.wait_for_timeout(350)

    def assert_no_full_page_overflow(page: Page, label: str) -> None:
        info = page.evaluate(
            """() => {
                const offenders = [];
                const isIgnored = (el) => {
                    let cur = el.parentElement;
                    while (cur && cur !== document.body && cur !== document.documentElement) {
                        const cs = getComputedStyle(cur);
                        const r = cur.getBoundingClientRect();
                        if (cs.overflow === 'hidden' && r.width <= 2 && r.height <= 2) return true;
                        if (cs.overflowX === 'auto' || cs.overflowX === 'scroll') return true;
                        cur = cur.parentElement;
                    }
                    let selfCur = el;
                    while (selfCur) {
                        const cs = getComputedStyle(selfCur);
                        const r = selfCur.getBoundingClientRect();
                        if (cs.overflow === 'hidden' && r.width <= 2 && r.height <= 2) return true;
                        if (selfCur.classList && selfCur.classList.contains('sidebar') && cs.transform !== 'none') return true;
                        selfCur = selfCur.parentElement;
                    }
                    return false;
                };
                for (const el of document.querySelectorAll('*')) {
                    if (isIgnored(el)) continue;
                    const r = el.getBoundingClientRect();
                    if (r.width === 0 || r.height === 0) continue;
                    if (r.right > window.innerWidth + 1 || r.left < -1) {
                        offenders.push({
                            tag: el.tagName,
                            cls: String(el.className || ''),
                            left: Math.round(r.left),
                            right: Math.round(r.right),
                            width: Math.round(r.width),
                        });
                    }
                }
                return {
                    scrollW: document.documentElement.scrollWidth,
                    innerW: window.innerWidth,
                    offenders: offenders.slice(0, 8),
                };
            }"""
        )
        assert info["scrollW"] <= info["innerW"] + 1 and not info["offenders"], (
            f"Full-page overflow on {label}: {info}"
        )

    def set_theme(page: Page, mode: str) -> None:
        current = page.locator("html").get_attribute("data-theme") or "light"
        if current != mode:
            page.locator("button.navbar-btn-theme").click()
            expect(page.locator("html")).to_have_attribute("data-theme", mode)
            page.wait_for_timeout(150)

    page_errors: list[str] = []
    console_errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text)
            if msg.type == "error"
            else None,
        )

        # ------------------------------------------------------------------
        # USER A: Authz, Unknown Status, Retry Recovery, Legacy Notifications
        # ------------------------------------------------------------------
        login_ui(page, user_a)
        open_tab(page, "My Tasks")
        set_theme(page, "light")
        assert_no_full_page_overflow(page, "user-tasks-1440x900-light")

        # Non-submitted incomplete & recurring card checks
        inc_card = page.locator("li.planova-task-card", has_text=incomplete_title)
        expect(inc_card).to_be_visible()
        expect(inc_card.locator(".t004-review-badge")).to_have_text("Not submitted")
        assert inc_card.get_by_role("button", name="Submit for review").count() == 0

        rec_card = page.locator("li.planova-task-card", has_text=occurrence_title)
        expect(rec_card).to_be_visible()
        assert rec_card.locator(".task-review-actions-slot").count() == 0

        # Normal user cannot see Task Reviews or call /api/admin/reviews
        assert page.locator(".sidebar-nav button", has_text="Task Reviews").count() == 0
        user_token = page.evaluate(
            "() => localStorage.getItem('planova_jwt_token') || localStorage.getItem('taskflow_jwt_token') || ''"
        )
        assert user_token
        resp_403 = page.request.get(
            f"{api_url}/api/admin/reviews",
            headers={"Authorization": f"Bearer {user_token}"},
        )
        assert resp_403.status == 403, f"Expected 403 for normal user admin API, got {resp_403.status}"

        # Legacy reminder & assignment notifications regression check (must not trigger review routes)
        bell_btn = page.locator("button.notif-bell-btn").first
        bell_btn.click()
        assign_notif = page.locator(".notif-item", has_text="E2E Assignment Update").first
        expect(assign_notif).to_be_visible(timeout=10000)
        assign_notif.click()
        # Assignment notification without task_id marks read cleanly and does NOT open any review dialog/tab
        expect(assign_notif).to_have_class(re.compile(r"is-read"), timeout=10000)
        expect(page.locator(".navbar-breadcrumb-active")).to_have_text("My Tasks")
        assert page.locator(".t004-submit-modal, .t004-history-dialog, .t004-admin-modal").count() == 0

        rem_notif = page.locator(".notif-item", has_text="E2E Task Reminder").first
        expect(rem_notif).to_be_visible(timeout=10000)
        rem_notif.click()
        # Legacy reminder opens existing task edit modal rather than T-004 review dialogs
        task_edit_dialog = page.locator(".planova-modal-box, [role='dialog']").first
        expect(task_edit_dialog).to_be_visible(timeout=10000)
        assert page.locator(".t004-submit-modal, .t004-history-dialog, .t004-admin-modal").count() == 0
        task_edit_dialog.locator("button", has_text="Cancel").click()
        expect(task_edit_dialog).to_be_hidden(timeout=5000)

        # Unknown status (latest === undefined) must NEVER enable submission
        def _empty_statuses(route):
            route.fulfill(status=200, content_type="application/json", body='{"items":[]}')

        page.route("**/api/reviews/statuses", _empty_statuses)
        open_tab(page, "Completed")
        rej_card_tmp = page.locator("li.planova-task-card", has_text=reject_title)
        expect(rej_card_tmp).to_be_visible(timeout=10000)
        expect(rej_card_tmp).to_contain_text("Review status unavailable", timeout=10000)
        assert rej_card_tmp.get_by_role("button", name="Submit for review").count() == 0
        page.unroute("**/api/reviews/statuses", _empty_statuses)
        rej_card_tmp.get_by_role("button", name="Retry").click()
        expect(rej_card_tmp.get_by_role("button", name="Submit for review")).to_be_visible(timeout=10000)

        # Failed status request & Retry recovery
        def _abort_statuses(route):
            route.abort("failed")

        page.route("**/api/reviews/statuses", _abort_statuses)
        open_tab(page, "My Tasks")
        retry_btn = page.locator(".task-review-actions-slot button", has_text="Retry").first
        expect(retry_btn).to_be_visible(timeout=10000)
        page.unroute("**/api/reviews/statuses", _abort_statuses)
        retry_btn.click()
        expect(page.locator(".task-review-actions-slot .t004-review-badge").first).to_be_visible(timeout=10000)

        # Logout during active request cleanly cancels without stale error/leak
        def _hold_my_reviews(route):
            time.sleep(0.6)
            route.abort("failed")

        page.route("**/api/reviews/me*", _hold_my_reviews)
        open_tab(page, "My Reviews")
        logout_ui(page)
        page.unroute("**/api/reviews/me*", _hold_my_reviews)
        console_errors.clear()

        # Re-login User A & test Principal Workflows #1, #8, #9 + validation/double-click
        login_ui(page, user_a)
        open_tab(page, "My Tasks")
        personal_card = page.locator("li.planova-task-card", has_text=personal_title)
        expect(personal_card).to_be_visible()
        assert personal_card.get_by_role("button", name="Submit for review").count() == 0
        # Check quick-submit banner appears ONLY after authoritative check for Completed personal task
        personal_card.locator("button.task-checkbox").click()
        expect(personal_card.get_by_role("button", name="Submit for review")).to_be_visible(timeout=10000)
        expect(personal_card.locator(".t004-review-badge")).to_have_text("Not submitted")
        quick_banner_btn = page.locator(".workspace-banner-success button", has_text="Submit for review")
        expect(quick_banner_btn).to_be_visible(timeout=10000)

        # Quick-submit banner on recurring occurrence completion must query authoritative status
        # (never assume latest: null, and block pending_review/approved/rejected/unknown).
        today_str = date.today().isoformat()
        ux_rec_create = page.request.post(
            f"{api_url}/api/tasks/",
            headers={"Authorization": f"Bearer {user_token}"},
            data={
                "title": "E2E Recurring UX Quick Banner",
                "description": "Recurring task for quick-submit authoritative lookup verification",
                "status": "Pending",
                "priority": "Medium",
                "due_date": today_str,
                "recurrence": {
                    "frequency": "daily",
                    "interval_value": 1,
                    "start_date": today_str,
                    "timezone": "UTC",
                    "end_type": "never",
                },
            },
        )
        assert ux_rec_create.status in (200, 201), f"Failed creating UX recurring task: {ux_rec_create.text()}"
        ux_rec_task = ux_rec_create.json()
        page.reload(wait_until="networkidle")
        open_tab(page, "My Tasks")
        ux_rec_card = page.locator("li.planova-task-card", has_text="E2E Recurring UX Quick Banner")
        expect(ux_rec_card).to_be_visible(timeout=10000)
        ux_rec_card.locator("button.task-checkbox").click()
        ux_occ_banner_btn = page.locator(".workspace-banner-success button", has_text="Submit occurrence")
        expect(ux_occ_banner_btn).to_be_visible(timeout=10000)
        ux_occ_banner_btn.click()
        submit_modal = page.locator(".t004-submit-modal")
        expect(submit_modal).to_be_visible(timeout=5000)
        submit_modal.locator("#t004-submit-notes").fill("Recurring occurrence quick-submit attempt 1.")
        submit_modal.get_by_role("button", name="Submit for Review").click()
        expect(submit_modal).to_be_hidden(timeout=10000)

        # Unknown / failed / pending_review / approved / rejected must NEVER enable recurring quick-submit banner
        cors_headers = {
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        }

        def _build_dynamic_occ_mock(mock_status: str | None):
            def _handler(route):
                if route.request.method == "OPTIONS":
                    route.fulfill(status=204, headers=cors_headers)
                    return
                if mock_status == "error":
                    route.fulfill(
                        status=500,
                        headers=cors_headers,
                        content_type="application/json",
                        body='{"detail":"Simulated lookup outage"}',
                    )
                    return
                if mock_status == "unknown":
                    route.fulfill(
                        status=200,
                        headers=cors_headers,
                        content_type="application/json",
                        body='{"items":[]}',
                    )
                    return
                body_json = route.request.post_data_json or {}
                tgt = (body_json.get("targets") or [{}])[0]
                occ_id = tgt.get("target_id", 1)
                latest_obj = {
                    "id": 9990,
                    "target_type": "occurrence",
                    "target_id": occ_id,
                    "submitted_by": 1,
                    "submitter_name": "E2E User",
                    "title": "E2E Recurring UX Quick Banner",
                    "source_snapshot": {
                        "description": None,
                        "instructions": None,
                        "priority": "Medium",
                        "due_date": today_str,
                        "completed_at": None,
                        "task_id": ux_rec_task["id"],
                        "team_task_id": None,
                        "occurrence_date": today_str,
                        "checklist": [],
                    },
                    "completion_notes": "Attempt 1",
                    "proof_url": None,
                    "review_status": mock_status,
                    "attempt_number": 1,
                    "submitted_at": "2026-12-04T00:00:00Z",
                    "feedback": None,
                }
                route.fulfill(
                    status=200,
                    headers=cors_headers,
                    content_type="application/json",
                    body=json.dumps({"items": [{"target_type": "occurrence", "target_id": occ_id, "latest": latest_obj}]}),
                )
            return _handler

        for blocked_status, expected_msg in (
            ("unknown", "Open History to check review status."),
            ("error", "Could not verify review status"),
            ("pending_review", "Review is already pending."),
            ("approved", "Already approved by admin."),
            ("rejected", "Review is finalized (Rejected)."),
        ):
            # Reopen today's occurrence via UI back to Pending first
            ux_rec_card.locator("button.task-checkbox").click()
            ws_banner = page.locator(".planova-task-workspace .workspace-banner-success")
            expect(ws_banner).to_contain_text("Moved", timeout=10000)

            handler = _build_dynamic_occ_mock(blocked_status)
            page.route("**/api/reviews/statuses", handler)
            ux_rec_card.locator("button.task-checkbox").click()
            expect(ws_banner).to_contain_text(expected_msg, timeout=10000)
            assert ws_banner.locator("button", has_text=re.compile("Submit|Resubmit", re.I)).count() == 0
            page.unroute("**/api/reviews/statuses", handler)
            console_errors[:] = [c for c in console_errors if "500" not in c]

        # Changes requested on recurring occurrence -> reopen then complete with mock -> enables "Resubmit occurrence (...)"
        ux_rec_card.locator("button.task-checkbox").click()
        ws_banner = page.locator(".planova-task-workspace .workspace-banner-success")
        expect(ws_banner).to_contain_text("Moved", timeout=10000)
        changes_handler = _build_dynamic_occ_mock("changes_requested")
        page.route("**/api/reviews/statuses", changes_handler)
        ux_rec_card.locator("button.task-checkbox").click()
        expect(ws_banner.locator("button", has_text="Resubmit occurrence")).to_be_visible(timeout=10000)
        page.unroute("**/api/reviews/statuses", changes_handler)
        ws_banner.locator("button", has_text="×").click()
        personal_card = page.locator("li.planova-task-card", has_text=personal_title)

        # Desktop 1440x900 light screenshot
        assert_no_full_page_overflow(page, "user-tasks-1440x900-light-submit-cta")
        page.screenshot(path=str(SCREENSHOT_DIR / "01-user-tasks-desktop-light.png"))

        # Check unsafe URL blocked client-side before valid double-click submission
        personal_card.get_by_role("button", name="Submit for review").click()
        submit_modal = page.locator(".t004-submit-modal")
        expect(submit_modal).to_be_visible()
        assert submit_modal.get_attribute("aria-describedby") == "t004-submit-description"
        submit_modal.locator("#t004-submit-notes").fill("Completed personal workflow task with benchmark verification.")
        submit_modal.locator("#t004-submit-proof").fill("javascript:alert(1)")
        submit_modal.get_by_role("button", name="Submit for Review").click()
        expect(submit_modal.locator(".t004-submit-alert--error")).to_be_visible()

        submit_modal.locator("#t004-submit-proof").fill("https://example.com/e2e/attempt-1")
        submit_modal.get_by_role("button", name="Submit for Review").dblclick()
        expect(submit_modal).to_be_hidden(timeout=10000)
        expect(page.locator(".workspace-banner-success", has_text="Submitted")).to_be_visible()
        expect(personal_card.locator(".t004-review-badge")).to_have_text("Pending review", timeout=10000)

        # Verify HTTP 409 conflict recovery UI before real submission of reject candidate
        def _conflict_once(route):
            route.fulfill(
                status=409,
                content_type="application/json",
                body='{"detail":"Submission conflict detected on server."}',
            )

        reject_card = page.locator("li.planova-task-card", has_text=reject_title)
        reject_card.get_by_role("button", name="Submit for review").click()
        expect(submit_modal).to_be_visible()
        submit_modal.locator("#t004-submit-notes").fill("Candidate task for 409 conflict recovery check.")
        page.route("**/api/reviews/submit", _conflict_once)
        submit_modal.get_by_role("button", name="Submit for Review").click()
        expect(submit_modal.locator(".t004-submit-alert--error")).to_contain_text("Close this dialog")
        conflict_btn = submit_modal.locator("button.t004-submit-conflict-btn")
        expect(conflict_btn).to_be_visible()
        page.unroute("**/api/reviews/submit", _conflict_once)
        conflict_btn.click()
        expect(submit_modal).to_be_hidden(timeout=5000)
        console_errors[:] = [c for c in console_errors if "409" not in c]

        # Real submission of reject candidate + recurring occurrence + assignment
        reject_card.get_by_role("button", name="Submit for review").click()
        expect(submit_modal).to_be_visible()
        submit_modal.locator("#t004-submit-notes").fill("Candidate task for admin rejection verification.")
        submit_modal.get_by_role("button", name="Submit for Review").click()
        expect(submit_modal).to_be_hidden(timeout=10000)

        rec_card.get_by_role("button", name="History", exact=False).click()
        thm_modal = page.locator(".thm-modal")
        expect(thm_modal).to_be_visible(timeout=10000)
        thm_modal.locator(".thm-occ-row", has_text=occurrence_title).first.get_by_role(
            "button", name="Submit for review"
        ).click()
        expect(thm_modal).to_be_hidden(timeout=5000)
        expect(submit_modal).to_be_visible(timeout=5000)
        submit_modal.locator("#t004-submit-notes").fill("Completed recurring occurrence attempt 1.")
        submit_modal.get_by_role("button", name="Submit for Review").click()
        expect(submit_modal).to_be_hidden(timeout=10000)

        open_tab(page, "Assigned to Me")
        assign_card = page.locator(".assigned-card", has_text=assignment_title)
        expect(assign_card).to_be_visible(timeout=10000)

        # Verify assignment checklist persistence & progress sync (<100% disables submit + shows hint)
        assign_card.locator("button", has_text=re.compile("^Update$", re.I)).first.click()
        progress_modal = page.locator(".planova-modal-box", has_text="Update Task Progress")
        expect(progress_modal).to_be_visible(timeout=5000)
        progress_modal.locator("select#progress-status-select").select_option("InProgress")
        assert progress_modal.locator("#progress-slider").input_value() != "100"
        chk_box = progress_modal.locator(".assigned-checklist-item input[type='checkbox']").first
        expect(chk_box).to_be_checked()
        chk_box.uncheck()
        progress_modal.get_by_role("button", name="Save Progress").click()
        expect(progress_modal).to_be_hidden(timeout=10000)
        expect(assign_card).to_contain_text("90%", timeout=10000)
        assert assign_card.get_by_role("button", name="Submit for review").count() == 0

        # Re-open modal -> verify unchecked persisted -> restore checklist + 100% Completed -> submit
        assign_card.locator("button", has_text=re.compile("^Update$", re.I)).first.click()
        expect(progress_modal).to_be_visible(timeout=5000)
        chk_box2 = progress_modal.locator(".assigned-checklist-item input[type='checkbox']").first
        expect(chk_box2).not_to_be_checked()
        chk_box2.check()
        progress_modal.locator("select#progress-status-select").select_option("Completed")
        assert progress_modal.locator("#progress-slider").input_value() == "100"
        progress_modal.get_by_role("button", name="Save Progress").click()
        expect(progress_modal).to_be_hidden(timeout=10000)
        expect(assign_card.get_by_role("button", name="Submit for review")).to_be_visible(timeout=10000)

        assign_card.get_by_role("button", name="Submit for review").click()
        expect(submit_modal).to_be_visible(timeout=5000)
        submit_modal.locator("#t004-submit-notes").fill("Team assignment 100% completed and tested.")
        submit_modal.get_by_role("button", name="Submit for Review").click()
        expect(submit_modal).to_be_hidden(timeout=10000)
        expect(assign_card.locator(".t004-review-badge")).to_have_text("Pending review", timeout=10000)
        logout_ui(page)

        # ------------------------------------------------------------------
        # Account isolation + Empty pagination check via User B
        # ------------------------------------------------------------------
        login_ui(page, user_b)
        open_tab(page, "My Reviews")
        expect(page.locator(".t004-my-reviews-empty")).to_contain_text(
            "Complete a task and submit it for review.", timeout=10000
        )
        assert page.locator(".t004-my-reviews", has_text=personal_title).count() == 0
        # Filtered empty state & out-of-range pagination API graceful empty page
        page.locator(".t004-my-reviews select[aria-label='Filter by task type']").select_option("assignment")
        expect(page.locator(".t004-my-reviews-empty")).to_contain_text("No reviews match your filters.")
        user_b_tok = page.evaluate(
            "() => localStorage.getItem('planova_jwt_token') || localStorage.getItem('taskflow_jwt_token') || ''"
        )
        empty_page_resp = page.request.get(
            f"{api_url}/api/reviews/me?page=99&page_size=20",
            headers={"Authorization": f"Bearer {user_b_tok}"},
        )
        assert empty_page_resp.status == 200
        assert empty_page_resp.json()["items"] == []
        # Verify isolated User B task exists on My Tasks
        open_tab(page, "My Tasks")
        expect(page.locator("li.planova-task-card", has_text=user_b_task_title)).to_be_visible()
        logout_ui(page)

        # ------------------------------------------------------------------
        # Admin B: Assignment-Specific Authorization (#10)
        # ------------------------------------------------------------------
        login_ui(page, admin_b)
        open_tab(page, "Task Reviews")
        expect(page.locator(".t004-admin-table tbody tr", has_text=personal_title)).to_be_visible(timeout=10000)
        assert page.locator(".t004-admin-table tbody tr", has_text=assignment_title).count() == 0, \
            "Admin B must NOT see Admin A's assignment submission!"

        admin_b_token = page.evaluate(
            "() => localStorage.getItem('planova_jwt_token') || localStorage.getItem('taskflow_jwt_token') || ''"
        )
        # Fetch Admin A's assignment submission ID securely via User A token / My Reviews or verify Admin B /stats excludes assignment
        user_a_login = page.request.post(f"{api_url}/api/auth/login", data=user_a)
        user_a_tok = user_a_login.json()["access_token"]
        my_rev_json = page.request.get(
            f"{api_url}/api/reviews/me?target_type=assignment",
            headers={"Authorization": f"Bearer {user_a_tok}"},
        ).json()
        assign_sub_id = my_rev_json["items"][0]["id"]
        unauth_admin_resp = page.request.get(
            f"{api_url}/api/admin/reviews/{assign_sub_id}",
            headers={"Authorization": f"Bearer {admin_b_token}"},
        )
        assert unauth_admin_resp.status in (403, 404), (
            f"Admin B must not access Admin A's assignment review detail; got {unauth_admin_resp.status}"
        )
        logout_ui(page)

        # ------------------------------------------------------------------
        # Admin A: Changes Requested (#2), Reject (#7), 409 Conflict Check, Responsive
        # ------------------------------------------------------------------
        login_ui(page, admin_a)
        page.locator("button.notif-bell-btn").first.click()
        notif_sub = page.locator(".notif-item", has_text=re.compile("submitted", re.I)).first
        expect(notif_sub).to_be_visible(timeout=10000)
        notif_sub.click()

        admin_modal = page.locator(".t004-admin-modal")
        expect(admin_modal).to_be_visible(timeout=10000)
        if personal_title not in admin_modal.locator("#t004-admin-modal-title").inner_text():
            admin_modal.locator(".t004-admin-modal-close").click()
            expect(admin_modal).to_be_hidden(timeout=5000)
            page.locator(".t004-admin-table tbody tr", has_text=personal_title).first.get_by_role(
                "button", name="Review"
            ).click()
            expect(admin_modal).to_be_visible(timeout=10000)

        # Request Changes + verify "Next Pending" transitions cleanly to next pending submission
        admin_modal.locator('input[name="t004-admin-decision"][value="changes_requested"]').check()
        admin_modal.locator("#t004-admin-comments").fill("Please include exact verification benchmark numbers.")
        admin_modal.locator(".t004-admin-modal-footer button.t004-admin-btn--primary").click()
        expect(admin_modal.locator(".t004-admin-banner--success")).to_be_visible(timeout=10000)
        next_pending_btn = admin_modal.locator(".t004-admin-modal-footer button", has_text="Next Pending")
        expect(next_pending_btn).to_be_visible(timeout=10000)
        next_pending_btn.click()
        expect(admin_modal.locator("#t004-admin-modal-title")).not_to_have_text(personal_title, timeout=10000)
        expect(admin_modal.locator("#t004-admin-comments")).to_have_value("")
        admin_modal.locator(".t004-admin-modal-close").click()
        expect(admin_modal).to_be_hidden(timeout=5000)

        # Verify KPI button toggles against real backend queue & stats
        kpi_buttons = page.locator("button.t004-admin-kpi-card")
        expect(kpi_buttons).to_have_count(4, timeout=10000)
        assert kpi_buttons.nth(0).get_attribute("aria-pressed") == "true"
        kpi_buttons.nth(2).click()  # Changes requested
        assert kpi_buttons.nth(2).get_attribute("aria-pressed") == "true"
        expect(page.locator(".t004-admin-table tbody tr", has_text=personal_title)).to_be_visible(timeout=10000)
        kpi_buttons.nth(0).click()  # Back to Pending Review
        assert kpi_buttons.nth(0).get_attribute("aria-pressed") == "true"

        # Reject candidate + confirm inline confirmation
        page.locator(".t004-admin-table tbody tr", has_text=reject_title).first.get_by_role(
            "button", name="Review"
        ).click()
        expect(admin_modal).to_be_visible(timeout=10000)
        admin_modal.locator('input[name="t004-admin-decision"][value="rejected"]').check()
        admin_modal.locator("#t004-admin-comments").fill("Incorrect target artifact submitted; rejected.")
        admin_modal.locator(".t004-admin-modal-footer button.t004-admin-btn--danger").click()
        expect(admin_modal.locator(".t004-admin-confirm-box")).to_be_visible()
        admin_modal.get_by_role("button", name="Confirm Reject").click()
        expect(admin_modal.locator(".t004-admin-banner--success")).to_be_visible(timeout=10000)
        admin_modal.locator(".t004-admin-modal-close").click()
        expect(admin_modal).to_be_hidden(timeout=5000)

        # Dark 1440x900 & 1024x768 & Tablet 768x1024 checks on Admin Review Center
        set_theme(page, "dark")
        assert_no_full_page_overflow(page, "admin-reviews-1440x900-dark")
        page.screenshot(path=str(SCREENSHOT_DIR / "02-admin-reviews-desktop-dark.png"))

        page.set_viewport_size({"width": 1024, "height": 768})
        assert_no_full_page_overflow(page, "admin-reviews-1024x768-dark")

        page.set_viewport_size({"width": 768, "height": 1024})
        set_theme(page, "light")
        assert_no_full_page_overflow(page, "admin-reviews-768x1024-light")
        page.screenshot(path=str(SCREENSHOT_DIR / "04-admin-reviews-tablet-light.png"))

        page.set_viewport_size({"width": 1440, "height": 900})
        logout_ui(page)

        # ------------------------------------------------------------------
        # User A: Feedback Notification (#3), Terminal Lock (#7), Direct Resubmission Eligibility + Resubmission (#4)
        # ------------------------------------------------------------------
        login_ui(page, user_a)
        page.locator("button.notif-bell-btn").first.click()
        change_notif = page.locator(".notif-item", has_text=re.compile("requested changes", re.I)).first
        expect(change_notif).to_be_visible(timeout=10000)
        change_notif.click()
        hist_modal = page.locator(".t004-history-dialog")
        expect(hist_modal).to_be_visible(timeout=10000)
        expect(hist_modal).to_contain_text("Please include exact verification benchmark numbers.")
        hist_modal.locator("button.t004-history-close-icon").click()

        # Reopen personal_title -> verify MyReviews & ReviewHistoryModal block invalid resubmit + show clear guidance
        open_tab(page, "My Tasks")
        personal_card = page.locator("li.planova-task-card", has_text=personal_title)
        personal_card.locator("button.task-checkbox").click()
        expect(page.locator(".workspace-banner-success")).to_be_visible(timeout=10000)

        open_tab(page, "My Reviews")
        personal_rev_row = page.locator(".t004-my-reviews tbody tr", has_text=personal_title).first
        expect(personal_rev_row.locator(".t004-my-reviews-ineligible-note")).to_contain_text("reopened", timeout=10000)
        assert personal_rev_row.locator(".t004-my-reviews-resubmit-btn").count() == 0

        personal_rev_row.get_by_role("button", name="View feedback").click()
        expect(hist_modal).to_be_visible(timeout=10000)
        expect(hist_modal).to_contain_text("Cannot resubmit yet:", timeout=10000)
        assert hist_modal.locator(".t004-history-resubmit-btn").count() == 0
        hist_modal.locator("button.t004-history-close-icon").click()

        # Trash personal_title -> verify deleted/trashed guidance + backend authoritative 409, then restore from Trash
        task_reviews_list = page.request.get(
            f"{api_url}/api/reviews/me?target_type=task",
            headers={"Authorization": f"Bearer {user_a_tok}"},
        ).json()["items"]
        personal_id = next(item["target_id"] for item in task_reviews_list if item["title"] == personal_title)
        trash_resp = page.request.delete(
            f"{api_url}/api/tasks/{personal_id}",
            headers={"Authorization": f"Bearer {user_a_tok}"},
        )
        assert trash_resp.status == 200
        page.locator(".t004-my-reviews-refresh").click()
        expect(personal_rev_row.locator(".t004-my-reviews-ineligible-note")).to_contain_text("Trash", timeout=10000)
        assert personal_rev_row.locator(".t004-my-reviews-resubmit-btn").count() == 0

        trash_submit = page.request.post(
            f"{api_url}/api/reviews/submit",
            headers={"Authorization": f"Bearer {user_a_tok}"},
            data={"target_type": "task", "target_id": personal_id, "completion_notes": "Should fail while in trash"},
        )
        assert trash_submit.status == 409, f"Expected authoritative 409 on trashed task, got {trash_submit.status}"

        restore_resp = page.request.post(
            f"{api_url}/api/trash/{personal_id}/restore",
            headers={"Authorization": f"Bearer {user_a_tok}"},
        )
        assert restore_resp.status == 200

        # Backend must also remain authoritative and reject direct POST while reopened (HTTP 409)
        direct_reopen_submit = page.request.post(
            f"{api_url}/api/reviews/submit",
            headers={"Authorization": f"Bearer {user_a_tok}"},
            data={"target_type": "task", "target_id": personal_id, "completion_notes": "Should fail while reopened"},
        )
        assert direct_reopen_submit.status == 409, f"Expected authoritative 409 on reopened task, got {direct_reopen_submit.status}"

        # Complete personal_title again -> direct resubmit from MyReviews / ReviewHistoryModal becomes available
        open_tab(page, "My Tasks")
        reject_card = page.locator("li.planova-task-card", has_text=reject_title)
        expect(reject_card.locator(".t004-review-badge")).to_have_text("Rejected", timeout=10000)
        assert reject_card.get_by_role("button", name="Submit for review").count() == 0
        assert reject_card.get_by_role("button", name="Resubmit for review").count() == 0

        personal_card = page.locator("li.planova-task-card", has_text=personal_title)
        personal_card.locator("button.task-checkbox").click()
        expect(personal_card.get_by_role("button", name="Resubmit for review")).to_be_visible(timeout=10000)

        open_tab(page, "My Reviews")
        personal_rev_row = page.locator(".t004-my-reviews tbody tr", has_text=personal_title).first
        expect(personal_rev_row.locator(".t004-my-reviews-resubmit-btn")).to_be_visible(timeout=10000)
        personal_rev_row.get_by_role("button", name="View feedback").click()
        expect(hist_modal).to_be_visible(timeout=10000)
        hist_modal.locator(".t004-history-resubmit-btn").click()
        expect(hist_modal).to_be_hidden(timeout=5000)
        expect(submit_modal).to_be_visible(timeout=5000)
        expect(submit_modal.locator(".t004-submit-feedback")).to_contain_text(
            "Please include exact verification benchmark numbers."
        )
        submit_modal.locator("#t004-submit-notes").fill("Updated with benchmark latency 12.4ms across 100 runs.")
        submit_modal.locator("#t004-submit-proof").fill("https://example.com/e2e/attempt-2")
        submit_modal.get_by_role("button", name="Resubmit for Review").click()
        expect(submit_modal).to_be_hidden(timeout=10000)
        open_tab(page, "My Tasks")
        expect(personal_card.locator(".t004-review-badge")).to_have_text("Pending review", timeout=10000)
        logout_ui(page)

        # ------------------------------------------------------------------
        # Admin A: Approve Attempt #2 + Occurrence + Assignment (#5) & Snapshot Checklist
        # ------------------------------------------------------------------
        login_ui(page, admin_a)
        open_tab(page, "Task Reviews")
        for target_row_title in [personal_title, occurrence_title, assignment_title]:
            row = page.locator(".t004-admin-table tbody tr", has_text=target_row_title).first
            expect(row).to_be_visible(timeout=10000)
            row.get_by_role("button", name="Review").click()
            expect(admin_modal).to_be_visible(timeout=10000)
            if target_row_title == assignment_title:
                expect(admin_modal.locator(".t004-admin-checklist-item")).to_contain_text("Finish implementation", timeout=5000)
                expect(admin_modal.locator(".t004-admin-checklist-state--done")).to_have_text("Done", timeout=5000)
            admin_modal.locator('input[name="t004-admin-decision"][value="approved"]').check()
            admin_modal.locator("#t004-admin-comments").fill(f"Verified and approved: {target_row_title}")
            admin_modal.locator(".t004-admin-modal-footer button.t004-admin-btn--primary").click()
            expect(admin_modal.locator(".t004-admin-banner--success")).to_be_visible(timeout=10000)
            admin_modal.locator(".t004-admin-modal-close").click()
            expect(admin_modal).to_be_hidden(timeout=5000)
        logout_ui(page)

        # ------------------------------------------------------------------
        # User A: Approved Badge, Preserved History (#6), Mobile 390x844 Full-Page Polish!
        # ------------------------------------------------------------------
        login_ui(page, user_a)
        open_tab(page, "My Tasks")
        expect(page.locator("li.planova-task-card", has_text=personal_title).locator(".t004-review-badge")).to_have_text(
            "Approved", timeout=10000
        )

        open_tab(page, "My Reviews")
        my_rev_row = page.locator(".t004-my-reviews tbody tr", has_text=personal_title).first
        expect(my_rev_row).to_be_visible(timeout=10000)
        expect(my_rev_row).to_contain_text("#2")
        expect(my_rev_row.locator(".t004-review-badge")).to_have_text("Approved")
        my_rev_row.get_by_role("button", name="View feedback").click()
        expect(hist_modal).to_be_visible(timeout=10000)
        expect(hist_modal).to_contain_text("Attempt #2")
        expect(hist_modal).to_contain_text("Attempt #1")
        expect(hist_modal.locator("a[href='https://example.com/e2e/attempt-2']")).to_be_visible()
        hist_modal.locator("button.t004-history-close-icon").click()

        # Mobile 390x844 Dark Mode: FULL-PAGE overflow check + Notification dropdown bounds!
        page.set_viewport_size({"width": 390, "height": 844})
        set_theme(page, "dark")
        page.wait_for_timeout(250)
        assert_no_full_page_overflow(page, "my-reviews-390x844-dark")
        page.screenshot(path=str(SCREENSHOT_DIR / "03-my-reviews-mobile-dark.png"))

        # Open NotificationBell dropdown on 390x844 mobile and confirm within viewport!
        page.locator("button.notif-bell-btn").first.click()
        expect(page.locator(".notif-dropdown")).to_be_visible(timeout=5000)
        page.wait_for_timeout(250)
        assert_no_full_page_overflow(page, "mobile-390x844-notif-dropdown-open")
        page.screenshot(path=str(SCREENSHOT_DIR / "05-mobile-navbar-notifications-dark.png"))

        browser.close()

    assert not page_errors, f"Uncaught page errors: {page_errors}"
    assert not console_errors, f"Unexpected console errors: {console_errors}"
    print("PHASE3_LIVE_E2E_ALL_GATES_PASSED")
    return 0


class _RunLock:
    """Exclusive cross-process lock preventing concurrent live E2E runs on the same disposable DB."""

    def __init__(self, db_name: str) -> None:
        self.path = Path(tempfile.gettempdir()) / f"planova_t004_e2e_{db_name}.lock"
        self._fp = None

    def __enter__(self):
        self._fp = open(self.path, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._fp.close()
            self._fp = None
            raise E2EDatabaseSafetyError(
                f"BLOCKED_CONCURRENT_RUN: Another live E2E run already holds the lock for '{self.path.name}'."
            ) from exc
        return self

    def __exit__(self, *_args) -> None:
        if self._fp is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                self._fp.seek(0)
                msvcrt.locking(self._fp.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._fp.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fp.close()
            self._fp = None


def _run_orchestrator(allow_disposable: bool = False) -> int:
    target = validate_e2e_db_target(allow_disposable=allow_disposable, require_run_id=False)

    env_main = BACKEND_DIR / ".env"
    env_test = BACKEND_DIR / ".env.test"
    main_sha_before = _sha256(env_main) if env_main.exists() else None
    test_sha_before = _sha256(env_test) if env_test.exists() else None

    backend_py = _resolve_backend_python()
    playwright_py = _resolve_playwright_python()

    api_port = int(os.environ.get("T004_E2E_API_PORT") or _find_free_port(18000))
    app_port = int(os.environ.get("T004_E2E_APP_PORT") or _find_free_port(15173))
    api_url = f"http://127.0.0.1:{api_port}"
    app_url = f"http://localhost:{app_port}"

    with _RunLock(target.db_name):
        child_env = os.environ.copy()
        child_env["T004_E2E_ALLOW_DISPOSABLE_DB"] = "1"
        child_env["T004_E2E_RUN_ID"] = target.run_id
        child_env["T004_E2E_DB_HOST"] = target.host
        child_env["T004_E2E_DB_PORT"] = str(target.port)
        child_env["T004_E2E_DB_NAME"] = target.db_name
        child_env["T004_E2E_DB_SSL"] = "false"

        seed_res = subprocess.run(
            [str(backend_py), __file__, "--seed", "--allow-disposable-db", "--run-id", target.run_id],
            cwd=str(REPO_ROOT),
            env=child_env,
            capture_output=True,
            text=True,
            check=False,
        )
        if seed_res.returncode != 0:
            err_msg = _redact_secrets(
                f"Fixture seed failed:\n{seed_res.stdout}\n{seed_res.stderr}",
                target.redacted_secrets(),
            )
            raise RuntimeError(err_msg)
        fixture_data = json.loads(seed_res.stdout.strip().splitlines()[-1])

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(fixture_data, tf)
            fixture_json = tf.name

        backend_log = Path(tempfile.gettempdir()) / f"t004_e2e_api_{api_port}.log"
        vite_log = Path(tempfile.gettempdir()) / f"t004_e2e_vite_{app_port}.log"
        backend_proc: subprocess.Popen[str] | None = None
        vite_proc: subprocess.Popen[str] | None = None
        prior_error: BaseException | None = None

        with open(backend_log, "w", encoding="utf-8") as bf, open(vite_log, "w", encoding="utf-8") as vf:
            try:
                backend_env = os.environ.copy()
                backend_env.update(
                    {
                        "DB_HOST": target.host,
                        "DB_PORT": str(target.port),
                        "DB_NAME": target.db_name,
                        "DB_SSL": "false",
                        "DB_USER": target.db_user,
                        "DB_PASSWORD": target.db_pass,
                    }
                )
                if target.jwt_secret:
                    backend_env["SECRET_KEY"] = target.jwt_secret
                    backend_env["JWT_SECRET_KEY"] = target.jwt_secret

                backend_proc = subprocess.Popen(
                    [
                        str(backend_py),
                        "-m",
                        "uvicorn",
                        "main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(api_port),
                    ],
                    cwd=str(BACKEND_DIR),
                    env=backend_env,
                    stdout=bf,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                _wait_http(f"{api_url}/health", timeout=45.0, proc=backend_proc)

                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(f"{api_url}/openapi.json", timeout=5) as resp:
                    paths = json.loads(resp.read().decode("utf-8")).get("paths", {})
                rev_routes = sorted(p for p in paths if "/reviews" in p)
                assert len(rev_routes) == 9, f"Expected 9 review routes, got {rev_routes}"
                print(f"LIVE_BACKEND_9_ROUTES_OK ({api_url})")

                npm_cmd = ["cmd", "/c", "npm"] if os.name == "nt" else ["npm"]
                vite_env = os.environ.copy()
                vite_env["VITE_API_URL"] = api_url
                vite_proc = subprocess.Popen(
                    [*npm_cmd, "run", "dev", "--", "--port", str(app_port), "--strictPort"],
                    cwd=str(FRONTEND_DIR),
                    env=vite_env,
                    stdout=vf,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                _wait_http(f"{app_url}/login", timeout=45.0, proc=vite_proc)
                print(f"LIVE_FRONTEND_READY ({app_url})")

                worker_res = subprocess.run(
                    [
                        playwright_py,
                        __file__,
                        "--worker",
                        "--fixture-json",
                        fixture_json,
                        "--app-url",
                        app_url,
                        "--api-url",
                        api_url,
                    ],
                    cwd=str(REPO_ROOT),
                    check=False,
                )
                if worker_res.returncode != 0:
                    raise RuntimeError(f"Browser worker failed with exit code {worker_res.returncode}")
                return 0
            except BaseException as exc:
                prior_error = exc
                bf.flush()
                vf.flush()
                print("=== API SERVER LOG TAIL ===", file=sys.stderr)
                print(
                    _redact_secrets(
                        backend_log.read_text(encoding="utf-8", errors="replace")[-3000:],
                        target.redacted_secrets(),
                    ),
                    file=sys.stderr,
                )
                print("=== VITE SERVER LOG TAIL ===", file=sys.stderr)
                print(
                    _redact_secrets(
                        vite_log.read_text(encoding="utf-8", errors="replace")[-2000:],
                        target.redacted_secrets(),
                    ),
                    file=sys.stderr,
                )
                raise
            finally:
                _terminate_tree(vite_proc)
                _terminate_tree(backend_proc)
                try:
                    os.unlink(fixture_json)
                except OSError:
                    pass
                cleanup_res = subprocess.run(
                    [str(backend_py), __file__, "--cleanup", "--allow-disposable-db", "--run-id", target.run_id],
                    cwd=str(REPO_ROOT),
                    env=child_env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if cleanup_res.returncode != 0:
                    cleanup_err = _redact_secrets(
                        f"Cleanup failed (exit {cleanup_res.returncode}): {cleanup_res.stderr or cleanup_res.stdout}",
                        target.redacted_secrets(),
                    )
                    print(cleanup_err, file=sys.stderr)
                    if prior_error is None:
                        raise RuntimeError(cleanup_err)
                if main_sha_before is not None:
                    assert _sha256(env_main) == main_sha_before, ".env modified!"
                if test_sha_before is not None:
                    assert _sha256(env_test) == test_sha_before, ".env.test modified!"
                if cleanup_res.returncode == 0:
                    print("ENV_AND_DISPOSABLE_DB_CLEANUP_VERIFIED")


def main() -> int:
    parser = argparse.ArgumentParser(description="Planova T-004 Live E2E Verification Suite")
    parser.add_argument(
        "--allow-disposable-db",
        action="store_true",
        help="Explicitly authorize disposable test DB setup and cleanup.",
    )
    parser.add_argument("--seed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--cleanup", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--run-id", default="", help=argparse.SUPPRESS)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--fixture-json", default="", help=argparse.SUPPRESS)
    parser.add_argument("--app-url", default="", help=argparse.SUPPRESS)
    parser.add_argument("--api-url", default="", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.seed:
        return _run_seed_command(allow_disposable=args.allow_disposable_db, run_id=args.run_id)
    if args.cleanup:
        return _run_cleanup_command(allow_disposable=args.allow_disposable_db, run_id=args.run_id)
    if args.worker:
        return _run_browser_worker(args.fixture_json, args.app_url, args.api_url)
    return _run_orchestrator(allow_disposable=args.allow_disposable_db)


if __name__ == "__main__":
    raise SystemExit(main())
