"""
Focused Safety Guard Tests for `frontend/scripts/verify_t004_live_e2e.py`.

Authored by Nitish Banshilal Gupta (Group 5 Leader).
Proves that unsafe hosts, ports, TLS flags, non-disposable databases, missing
authorization flags, unrelated rows, database name mismatches, concurrent lock
contention, partial seed failures, and cleanup errors are rejected before any
destructive SQL executes.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import verify_t004_live_e2e as e2e  # noqa: E402


class TestVerifyT004LiveE2EDbSafeguards(unittest.TestCase):
    def _env(self, **overrides: str) -> dict[str, str]:
        base = {
            "T004_E2E_ALLOW_DISPOSABLE_DB": "1",
            "T004_E2E_DB_HOST": "localhost",
            "T004_E2E_DB_PORT": "3306",
            "T004_E2E_DB_NAME": "planova_t004_test",
            "T004_E2E_DB_SSL": "false",
            "T004_E2E_DB_USER": "test_user",
            "T004_E2E_DB_PASSWORD": "SuperSecretPassword!99",
            "T004_E2E_RUN_ID": "abcdef123456",
        }
        base.update(overrides)
        return base

    def test_requires_explicit_disposable_authorization_across_all_entrypoints(self) -> None:
        env = self._env()
        env.pop("T004_E2E_ALLOW_DISPOSABLE_DB", None)
        fake_pymysql = types.SimpleNamespace(connect=MagicMock())
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, {"pymysql": fake_pymysql}):
            with self.assertRaises(e2e.E2EDatabaseSafetyError):
                e2e._run_orchestrator(allow_disposable=False)
            with self.assertRaises(e2e.E2EDatabaseSafetyError):
                e2e._run_seed_command(allow_disposable=False, run_id="abcdef123456")
            with self.assertRaises(e2e.E2EDatabaseSafetyError):
                e2e._run_cleanup_command(allow_disposable=False, run_id="abcdef123456")
        fake_pymysql.connect.assert_not_called()

    def test_rejects_tidb_cloud_port_4000_ssl_and_dev_prod_dbs_before_connect(self) -> None:
        bad_cases = [
            {"T004_E2E_DB_HOST": "gateway01.ap-northeast-1.prod.aws.tidbcloud.com"},
            {"T004_E2E_DB_HOST": "10.0.0.5"},
            {"T004_E2E_DB_PORT": "4000"},
            {"T004_E2E_DB_SSL": "true"},
            {"T004_E2E_DB_NAME": "todo_app"},
            {"T004_E2E_DB_NAME": "todo_app_test"},
            {"T004_E2E_DB_NAME": "custom_non_disposable_db"},
        ]
        fake_pymysql = types.SimpleNamespace(connect=MagicMock())
        for overrides in bad_cases:
            env = self._env(**overrides)
            with self.subTest(overrides=overrides), patch.dict(os.environ, env, clear=True), patch.dict(
                sys.modules, {"pymysql": fake_pymysql}
            ):
                with self.assertRaises(e2e.E2EDatabaseSafetyError):
                    e2e._run_orchestrator(allow_disposable=True)
                with self.assertRaises(e2e.E2EDatabaseSafetyError):
                    e2e._run_seed_command(allow_disposable=True, run_id="abcdef123456")
                with self.assertRaises(e2e.E2EDatabaseSafetyError):
                    e2e._run_cleanup_command(allow_disposable=True, run_id="abcdef123456")
        fake_pymysql.connect.assert_not_called()

    def test_cleanup_requires_valid_run_id_before_connect(self) -> None:
        env = self._env(T004_E2E_RUN_ID="")
        fake_pymysql = types.SimpleNamespace(connect=MagicMock())
        with patch.dict(os.environ, env, clear=True), patch.dict(sys.modules, {"pymysql": fake_pymysql}):
            with self.assertRaises(e2e.E2EDatabaseSafetyError):
                e2e._run_cleanup_command(allow_disposable=True, run_id="")
            with self.assertRaises(e2e.E2EDatabaseSafetyError):
                e2e._run_cleanup_command(allow_disposable=True, run_id="bad-run")
        fake_pymysql.connect.assert_not_called()

    def test_seed_refuses_unrelated_users_and_executes_zero_destructive_sql(self) -> None:
        executed: list[str] = []

        class FakeCursor:
            def __init__(self) -> None:
                self._next = None

            def execute(self, sql: str, params=None) -> None:
                executed.append(sql)
                if "GET_LOCK" in sql:
                    self._next = [(1,)]
                elif sql == "SELECT DATABASE()":
                    self._next = [("planova_t004_test",)]
                elif sql == "SHOW TABLES":
                    self._next = [(t,) for t in e2e._REQUIRED_T004_TABLES]
                elif "schema_migrations" in sql:
                    self._next = [("v9_task_review_system",)]
                elif "SHOW TABLE STATUS" in sql:
                    self._next = [("task_review_submissions", "InnoDB")]
                elif "FROM users" in sql:
                    self._next = [(1, "real.student@college.edu")]
                else:
                    self._next = [(0,)]

            def fetchone(self):
                return self._next[0] if self._next else None

            def fetchall(self):
                return self._next or []

        fake_conn = MagicMock()
        fake_conn.cursor.return_value = FakeCursor()
        fake_pymysql = types.SimpleNamespace(connect=MagicMock(return_value=fake_conn))
        fake_auth = types.SimpleNamespace(hash_password=lambda pw: "hashed")

        with patch.dict(os.environ, self._env(), clear=True), patch.dict(
            sys.modules, {"pymysql": fake_pymysql, "app.services.auth_service": fake_auth}
        ):
            with self.assertRaises(RuntimeError) as ctx:
                e2e._run_seed_command(allow_disposable=True, run_id="abcdef123456")

        self.assertIn("BLOCKED_UNRELATED_DATA", str(ctx.exception))
        self.assertNotIn("SuperSecretPassword!99", str(ctx.exception))
        self.assertFalse(any("DELETE" in q or "TRUNCATE" in q or "INSERT" in q for q in executed))
        fake_conn.commit.assert_not_called()

    def test_cleanup_refuses_database_mismatch_before_delete(self) -> None:
        executed: list[str] = []

        class FakeCursor:
            def execute(self, sql: str, params=None) -> None:
                executed.append(sql)

            def fetchone(self):
                if executed[-1].startswith("SELECT GET_LOCK"):
                    return (1,)
                if executed[-1] == "SELECT DATABASE()":
                    return ("todo_app",)
                return (1,)

            def fetchall(self):
                return []

        fake_conn = MagicMock()
        fake_conn.cursor.return_value = FakeCursor()
        fake_pymysql = types.SimpleNamespace(connect=MagicMock(return_value=fake_conn))

        with patch.dict(os.environ, self._env(), clear=True), patch.dict(sys.modules, {"pymysql": fake_pymysql}):
            with self.assertRaises(RuntimeError) as ctx:
                e2e._run_cleanup_command(allow_disposable=True, run_id="abcdef123456")

        self.assertIn("Connected database mismatch", str(ctx.exception))
        self.assertFalse(any("DELETE" in q or "TRUNCATE" in q for q in executed))
        fake_conn.commit.assert_not_called()

    def test_partial_seed_failure_rolls_back_and_redacts_secrets(self) -> None:
        class FailingSeedCursor:
            def __init__(self) -> None:
                self._last = ""
                self.row_id = 0

            def execute(self, sql: str, params=None) -> None:
                self._last = sql
                if "INSERT INTO task_occurrences" in sql:
                    raise RuntimeError("Simulated crash with secret SuperSecretPassword!99")
                if "INSERT INTO" in sql:
                    self.row_id += 1

            @property
            def lastrowid(self) -> int:
                return self.row_id

            def fetchone(self):
                if "GET_LOCK" in self._last:
                    return (1,)
                if self._last == "SELECT DATABASE()":
                    return ("planova_t004_test",)
                if "schema_migrations" in self._last:
                    return ("v9_task_review_system",)
                if "SHOW TABLE STATUS" in self._last:
                    return ("task_review_submissions", "InnoDB")
                return (0,)

            def fetchall(self):
                if self._last == "SHOW TABLES":
                    return [(t,) for t in e2e._REQUIRED_T004_TABLES]
                if "FROM users" in self._last:
                    return []
                return []

        fake_conn = MagicMock()
        fake_conn.cursor.return_value = FailingSeedCursor()
        fake_pymysql = types.SimpleNamespace(connect=MagicMock(return_value=fake_conn))
        fake_auth = types.SimpleNamespace(hash_password=lambda pw: "hashed")

        with patch.dict(os.environ, self._env(), clear=True), patch.dict(
            sys.modules, {"pymysql": fake_pymysql, "app.services.auth_service": fake_auth}
        ):
            with self.assertRaises(RuntimeError) as ctx:
                e2e._run_seed_command(allow_disposable=True, run_id="abcdef123456")

        fake_conn.rollback.assert_called_once()
        fake_conn.commit.assert_not_called()
        self.assertIn("<REDACTED>", str(ctx.exception))
        self.assertNotIn("SuperSecretPassword!99", str(ctx.exception))

    def test_concurrent_run_lock_conflict_refuses_execution(self) -> None:
        with e2e._RunLock("planova_t004_unit_lock_test"):
            with self.assertRaises(e2e.E2EDatabaseSafetyError) as ctx:
                with e2e._RunLock("planova_t004_unit_lock_test"):
                    pass
            self.assertIn("BLOCKED_CONCURRENT_RUN", str(ctx.exception))

    def test_cleanup_ignores_other_run_rows_and_only_deletes_matching_run_id(self) -> None:
        deleted_params: list[tuple[str, object]] = []

        class MultiRunCursor:
            def __init__(self) -> None:
                self._last = ""

            def execute(self, sql: str, params=None) -> None:
                self._last = sql
                if sql.startswith("DELETE"):
                    deleted_params.append((sql, params))

            def fetchone(self):
                if "GET_LOCK" in self._last:
                    return (1,)
                if self._last == "SELECT DATABASE()":
                    return ("planova_t004_test",)
                if "schema_migrations" in self._last:
                    return ("v9_task_review_system",)
                if "SHOW TABLE STATUS" in self._last:
                    return ("task_review_submissions", "InnoDB")
                return (0,)

            def fetchall(self):
                if self._last == "SHOW TABLES":
                    return [(t,) for t in e2e._REQUIRED_T004_TABLES]
                if "FROM users" in self._last:
                    return [
                        (101, "e2e_abcdef123456_user_a@example.com"),
                        (202, "e2e_999999999999_user_a@example.com"),
                    ]
                if "FROM task_review_submissions" in self._last:
                    return [(77,)]
                return []

        fake_conn = MagicMock()
        fake_conn.cursor.return_value = MultiRunCursor()
        fake_pymysql = types.SimpleNamespace(connect=MagicMock(return_value=fake_conn))

        with patch.dict(os.environ, self._env(), clear=True), patch.dict(sys.modules, {"pymysql": fake_pymysql}):
            rc = e2e._run_cleanup_command(allow_disposable=True, run_id="abcdef123456")

        self.assertEqual(rc, 0)
        fake_conn.commit.assert_called_once()
        users_delete = [p for sql, p in deleted_params if sql.startswith("DELETE FROM users")]
        self.assertEqual(users_delete, [[101]])
        self.assertFalse(any("TRUNCATE" in sql for sql, _ in deleted_params))


if __name__ == "__main__":
    unittest.main(verbosity=2)
