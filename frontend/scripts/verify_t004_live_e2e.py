"""
Reproducible Live End-to-End Browser Verification Suite for Planova T-004.

Authored by Nitish Banshilal Gupta (Group 5 Leader) for Phase 3 Release Readiness.
Runs real FastAPI (Uvicorn) + real Vite frontend + real Chromium (Playwright) against
the dedicated disposable local database `planova_t004_test` (MariaDB InnoDB) with
zero mock backend APIs for normal application workflows.

Usage:
  python frontend/scripts/verify_t004_live_e2e.py

Optional environment overrides:
  PLAYWRIGHT_PYTHON   Path to Python interpreter containing `playwright`
  T004_E2E_DB_HOST    Defaults to .env.test DB_HOST (must be localhost / 127.0.0.1)
  T004_E2E_DB_PORT    Defaults to .env.test DB_PORT (must not be 4000)
  T004_E2E_DB_NAME    Defaults to planova_t004_test (must match ^planova_t004_[a-z0-9_]*test$)
  T004_E2E_API_PORT   Defaults to an ephemeral free localhost port (fallback 18000)
  T004_E2E_APP_PORT   Defaults to an ephemeral free localhost port (fallback 15173)
"""

from __future__ import annotations

import argparse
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

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "fastapi-backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
SCREENSHOT_DIR = REPO_ROOT / "docs" / "verification" / "t004-phase3"

_DISPOSABLE_DB_RE = re.compile(r"^planova_t004_[a-z0-9_]*test$")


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


def _run_seed_command() -> int:
    """Seed isolated synthetic fixtures into planova_t004_test (executed under backend python)."""
    from dotenv import dotenv_values
    import pymysql

    sys.path.insert(0, str(BACKEND_DIR))
    from app.services.auth_service import hash_password

    env_test = BACKEND_DIR / ".env.test"
    cfg = dotenv_values(str(env_test)) if env_test.exists() else {}
    host = (os.environ.get("T004_E2E_DB_HOST") or cfg.get("DB_HOST") or "localhost").strip()
    port = int((os.environ.get("T004_E2E_DB_PORT") or cfg.get("DB_PORT") or "3306").strip())
    db_name = (os.environ.get("T004_E2E_DB_NAME") or "planova_t004_test").strip()
    db_user = (os.environ.get("T004_E2E_DB_USER") or cfg.get("DB_USER") or "").strip()
    db_pass = os.environ.get("T004_E2E_DB_PASSWORD")
    if db_pass is None:
        db_pass = cfg.get("DB_PASSWORD") or ""

    if "tidb" in host.lower() or host.lower() not in ("localhost", "127.0.0.1") or port == 4000:
        raise RuntimeError(f"Refusing unsafe non-local database target {host}:{port}")
    if not _DISPOSABLE_DB_RE.match(db_name):
        raise RuntimeError(f"Refusing non-disposable database name '{db_name}'")

    conn = pymysql.connect(host=host, port=port, user=db_user, password=db_pass, database=db_name)
    cur = conn.cursor()
    cur.execute("SELECT DATABASE()")
    assert cur.fetchone()[0] == db_name

    cur.execute("SET FOREIGN_KEY_CHECKS=0")
    cur.execute("SHOW TABLES")
    for (tbl,) in cur.fetchall():
        if tbl != "schema_migrations":
            cur.execute(f"TRUNCATE TABLE `{tbl}`")
    cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()

    pw = "PlanovaE2E!123"
    pw_hash = hash_password(pw)
    today_iso = date.today().isoformat()
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")

    users: dict[str, int] = {}
    for key, name, email, role in [
        ("user_a", "E2E Normal User", "e2e_user_a@example.com", "User"),
        ("user_b", "E2E Secondary User", "e2e_user_b@example.com", "User"),
        ("admin_a", "E2E Admin Reviewer A", "e2e_admin_a@example.com", "Admin"),
        ("admin_b", "E2E Admin Reviewer B", "e2e_admin_b@example.com", "Admin"),
    ]:
        cur.execute(
            "INSERT INTO users (name, email, password_hash, role, is_active) VALUES (%s, %s, %s, %s, 1)",
            (name, email, pw_hash, role),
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

    # Legacy reminder & team_assignment notifications for regression verification
    cur.execute(
        "INSERT INTO notifications (user_id, title, message, type, is_read, task_id) VALUES (%s, %s, %s, 'reminder', 0, %s)",
        (users["user_a"], "E2E Task Reminder", "Reminder: check pending E2E Incomplete Task", incomplete_task_id),
    )
    cur.execute(
        "INSERT INTO notifications (user_id, title, message, type, is_read, assignment_id) VALUES (%s, %s, %s, 'team_assignment', 0, %s)",
        (users["user_a"], "E2E Assignment Update", "Assigned team task ready for completion", assignment_id),
    )

    # User B private isolated task
    cur.execute(
        "INSERT INTO tasks (user_id, title, description, status, priority, due_date, is_recurring) VALUES (%s, %s, %s, 'Completed', 'Low', %s, 0)",
        (users["user_b"], titles["user_b_task_title"], "Secondary account isolated task", today_iso),
    )

    conn.commit()
    conn.close()

    payload = {
        "user_a": {"email": "e2e_user_a@example.com", "password": pw},
        "user_b": {"email": "e2e_user_b@example.com", "password": pw},
        "admin_a": {"email": "e2e_admin_a@example.com", "password": pw},
        "admin_b": {"email": "e2e_admin_b@example.com", "password": pw},
        **titles,
    }
    print(json.dumps(payload))
    return 0


def _run_cleanup_command() -> int:
    from dotenv import dotenv_values
    import pymysql

    env_test = BACKEND_DIR / ".env.test"
    cfg = dotenv_values(str(env_test)) if env_test.exists() else {}
    host = (os.environ.get("T004_E2E_DB_HOST") or cfg.get("DB_HOST") or "localhost").strip()
    port = int((os.environ.get("T004_E2E_DB_PORT") or cfg.get("DB_PORT") or "3306").strip())
    db_name = (os.environ.get("T004_E2E_DB_NAME") or "planova_t004_test").strip()
    db_user = (os.environ.get("T004_E2E_DB_USER") or cfg.get("DB_USER") or "").strip()
    db_pass = os.environ.get("T004_E2E_DB_PASSWORD")
    if db_pass is None:
        db_pass = cfg.get("DB_PASSWORD") or ""

    if not _DISPOSABLE_DB_RE.match(db_name):
        raise RuntimeError(f"Refusing non-disposable cleanup target '{db_name}'")
    conn = pymysql.connect(host=host, port=port, user=db_user, password=db_pass, database=db_name)
    cur = conn.cursor()
    cur.execute("SET FOREIGN_KEY_CHECKS=0")
    cur.execute("SHOW TABLES")
    for (tbl,) in cur.fetchall():
        if tbl != "schema_migrations":
            cur.execute(f"TRUNCATE TABLE `{tbl}`")
    cur.execute("SET FOREIGN_KEY_CHECKS=1")
    conn.commit()
    conn.close()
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
        personal_card.locator("button.task-checkbox").click()
        expect(personal_card.get_by_role("button", name="Submit for review")).to_be_visible(timeout=10000)
        expect(personal_card.locator(".t004-review-badge")).to_have_text("Not submitted")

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

        # Request Changes
        admin_modal.locator('input[name="t004-admin-decision"][value="changes_requested"]').check()
        admin_modal.locator("#t004-admin-comments").fill("Please include exact verification benchmark numbers.")
        admin_modal.locator(".t004-admin-modal-footer button.t004-admin-btn--primary").click()
        expect(admin_modal.locator(".t004-admin-banner--success")).to_be_visible(timeout=10000)
        admin_modal.locator(".t004-admin-modal-close").click()
        expect(admin_modal).to_be_hidden(timeout=5000)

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
        # User A: Feedback Notification (#3), Terminal Lock (#7), Resubmission (#4)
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

        open_tab(page, "My Tasks")
        reject_card = page.locator("li.planova-task-card", has_text=reject_title)
        expect(reject_card.locator(".t004-review-badge")).to_have_text("Rejected", timeout=10000)
        assert reject_card.get_by_role("button", name="Submit for review").count() == 0
        assert reject_card.get_by_role("button", name="Resubmit for review").count() == 0

        personal_card = page.locator("li.planova-task-card", has_text=personal_title)
        personal_card.get_by_role("button", name="Resubmit for review").click()
        expect(submit_modal).to_be_visible(timeout=5000)
        expect(submit_modal.locator(".t004-submit-feedback")).to_contain_text(
            "Please include exact verification benchmark numbers."
        )
        submit_modal.locator("#t004-submit-notes").fill("Updated with benchmark latency 12.4ms across 100 runs.")
        submit_modal.locator("#t004-submit-proof").fill("https://example.com/e2e/attempt-2")
        submit_modal.get_by_role("button", name="Resubmit for Review").click()
        expect(submit_modal).to_be_hidden(timeout=10000)
        expect(personal_card.locator(".t004-review-badge")).to_have_text("Pending review", timeout=10000)
        logout_ui(page)

        # ------------------------------------------------------------------
        # Admin A: Approve Attempt #2 + Occurrence + Assignment (#5)
        # ------------------------------------------------------------------
        login_ui(page, admin_a)
        open_tab(page, "Task Reviews")
        for target_row_title in [personal_title, occurrence_title, assignment_title]:
            row = page.locator(".t004-admin-table tbody tr", has_text=target_row_title).first
            expect(row).to_be_visible(timeout=10000)
            row.get_by_role("button", name="Review").click()
            expect(admin_modal).to_be_visible(timeout=10000)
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


def _run_orchestrator() -> int:
    from dotenv import dotenv_values

    env_main = BACKEND_DIR / ".env"
    env_test = BACKEND_DIR / ".env.test"
    main_sha_before = _sha256(env_main) if env_main.exists() else None
    test_sha_before = _sha256(env_test) if env_test.exists() else None

    backend_py = _resolve_backend_python()
    playwright_py = _resolve_playwright_python()

    cfg = dotenv_values(str(env_test)) if env_test.exists() else {}
    host = (os.environ.get("T004_E2E_DB_HOST") or cfg.get("DB_HOST") or "localhost").strip()
    port = (os.environ.get("T004_E2E_DB_PORT") or cfg.get("DB_PORT") or "3306").strip()
    db_name = (os.environ.get("T004_E2E_DB_NAME") or "planova_t004_test").strip()
    db_user = (os.environ.get("T004_E2E_DB_USER") or cfg.get("DB_USER") or "").strip()
    db_pass = os.environ.get("T004_E2E_DB_PASSWORD")
    if db_pass is None:
        db_pass = cfg.get("DB_PASSWORD") or ""
    jwt_secret = cfg.get("SECRET_KEY") or cfg.get("JWT_SECRET_KEY") or ""

    if not _DISPOSABLE_DB_RE.match(db_name):
        raise RuntimeError(f"Refusing non-disposable DB target '{db_name}'")

    api_port = int(os.environ.get("T004_E2E_API_PORT") or _find_free_port(18000))
    app_port = int(os.environ.get("T004_E2E_APP_PORT") or _find_free_port(15173))
    api_url = f"http://127.0.0.1:{api_port}"
    app_url = f"http://localhost:{app_port}"

    seed_res = subprocess.run(
        [str(backend_py), __file__, "--seed"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if seed_res.returncode != 0:
        raise RuntimeError(f"Fixture seed failed:\n{seed_res.stdout}\n{seed_res.stderr}")
    fixture_data = json.loads(seed_res.stdout.strip().splitlines()[-1])

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
        json.dump(fixture_data, tf)
        fixture_json = tf.name

    backend_log = Path(tempfile.gettempdir()) / f"t004_e2e_api_{api_port}.log"
    vite_log = Path(tempfile.gettempdir()) / f"t004_e2e_vite_{app_port}.log"
    backend_proc: subprocess.Popen[str] | None = None
    vite_proc: subprocess.Popen[str] | None = None

    with open(backend_log, "w", encoding="utf-8") as bf, open(vite_log, "w", encoding="utf-8") as vf:
        try:
            backend_env = os.environ.copy()
            backend_env.update(
                {
                    "DB_HOST": host,
                    "DB_PORT": port,
                    "DB_NAME": db_name,
                    "DB_SSL": "false",
                    "DB_USER": db_user,
                    "DB_PASSWORD": db_pass,
                }
            )
            if jwt_secret:
                backend_env["SECRET_KEY"] = jwt_secret
                backend_env["JWT_SECRET_KEY"] = jwt_secret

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
        except Exception:
            bf.flush()
            vf.flush()
            print("=== API SERVER LOG TAIL ===", file=sys.stderr)
            print(backend_log.read_text(encoding="utf-8", errors="replace")[-3000:], file=sys.stderr)
            print("=== VITE SERVER LOG TAIL ===", file=sys.stderr)
            print(vite_log.read_text(encoding="utf-8", errors="replace")[-2000:], file=sys.stderr)
            raise
        finally:
            _terminate_tree(vite_proc)
            _terminate_tree(backend_proc)
            try:
                os.unlink(fixture_json)
            except OSError:
                pass
            subprocess.run([str(backend_py), __file__, "--cleanup"], cwd=str(REPO_ROOT), check=True)
            if main_sha_before is not None:
                assert _sha256(env_main) == main_sha_before, ".env modified!"
            if test_sha_before is not None:
                assert _sha256(env_test) == test_sha_before, ".env.test modified!"
            print("ENV_AND_DISPOSABLE_DB_CLEANUP_VERIFIED")


def main() -> int:
    parser = argparse.ArgumentParser(description="Planova T-004 Live E2E Verification Suite")
    parser.add_argument("--seed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--cleanup", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--fixture-json", default="", help=argparse.SUPPRESS)
    parser.add_argument("--app-url", default="", help=argparse.SUPPRESS)
    parser.add_argument("--api-url", default="", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.seed:
        return _run_seed_command()
    if args.cleanup:
        return _run_cleanup_command()
    if args.worker:
        return _run_browser_worker(args.fixture_json, args.app_url, args.api_url)
    return _run_orchestrator()


if __name__ == "__main__":
    raise SystemExit(main())
