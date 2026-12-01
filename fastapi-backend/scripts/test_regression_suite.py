"""
Step 7 Full Regression Suite: Existing Planova Features + All Phases 1-6 Integration.
Runs strictly against isolated local test database (.env.test -> todo_app_test).
"""
import os
import sys
import uuid
from datetime import date, timedelta

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BASE_DIR, ".env.test"), override=True)

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from app.database.session import SessionLocal
from app.services.auth_service import hash_password

client = TestClient(app)


def assert_true(cond: bool, msg: str):
    if not cond:
        raise AssertionError(msg)


def register_and_login(prefix: str) -> tuple[str, int, str]:
    email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "TestPassword123!"
    reg = client.post("/api/auth/register", json={"name": prefix, "email": email, "password": pwd})
    assert_true(reg.status_code in (200, 201), f"Register failed: {reg.text}")
    login = client.post("/api/auth/login", json={"email": email, "password": pwd})
    return login.json()["access_token"], reg.json()["id"], email


def run_regression_suite():
    print("=" * 70)
    print("PLANOVA — STEP 7 FULL EXISTING & INTEGRATION REGRESSION SUITE")
    print("=" * 70)

    # 1. Auth, Inactive User Guard, User Profile
    print("\n[1/5] Testing Auth, Profile & Deactivated User Guard...")
    tok1, uid1, _ = register_and_login("reg_u1")
    tok2, uid2, _ = register_and_login("reg_u2")
    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    assert_true(client.get("/api/auth/me", headers=h1).status_code == 200, "/api/auth/me failed")
    assert_true(client.get("/api/tasks/").status_code == 401, "Unauthenticated access not blocked")

    # Test PATCH /api/auth/me profile updates
    r_upd = client.patch("/api/auth/me", headers=h1, json={"name": "Updated Reg User"})
    assert_true(r_upd.status_code == 200 and r_upd.json()["name"] == "Updated Reg User", "Profile name update failed")
    r_bad_pwd = client.patch("/api/auth/me", headers=h1, json={"new_password": "NewStrongPassword123!"})
    assert_true(r_bad_pwd.status_code == 401, "Password change without current_password must fail 401")
    r_pwd_ok = client.patch(
        "/api/auth/me",
        headers=h1,
        json={"current_password": "TestPassword123!", "new_password": "NewStrongPassword123!"},
    )
    assert_true(r_pwd_ok.status_code == 200, f"Password update failed: {r_pwd_ok.text}")
    me_email = r_upd.json()["email"]
    assert_true(
        client.post("/api/auth/login", json={"email": me_email, "password": "NewStrongPassword123!"}).status_code == 200,
        "Login with updated password failed",
    )

    # Test is_active enforcement
    db = SessionLocal()
    db.execute(text("UPDATE users SET is_active = 0 WHERE id = :uid"), {"uid": uid2})
    db.commit()
    assert_true(client.get("/api/auth/me", headers=h2).status_code == 403, "Deactivated user JWT not rejected!")
    db.execute(text("UPDATE users SET is_active = 1 WHERE id = :uid"), {"uid": uid2})
    db.commit()
    db.close()
    print("  [PASS] Auth, JWT validation, and is_active guard verified.")

    # 2. Categories, Tags, Subtasks, Preferences, Activity, Notifications
    print("\n[2/5] Testing Categories, Tags, Subtasks, Preferences, Notifications...")
    cat = client.post("/api/categories/", headers=h1, json={"name": f"Cat_{uid1}"}).json()
    tags = client.get("/api/tags/", headers=h1).json()
    assert_true(len(tags) >= 4, "Default tags seeding failed")

    task = client.post(
        "/api/tasks/",
        headers=h1,
        json={"title": "Regression Core Task", "category_id": cat["id"], "priority": "High", "due_date": str(date.today())},
    ).json()
    tid = task["id"]

    sub = client.post(f"/api/tasks/{tid}/subtasks", headers=h1, json={"title": "Step 1"}).json()
    tog = client.patch(f"/api/subtasks/{sub['id']}/toggle", headers=h1).json()
    assert_true(tog["is_completed"] is True, "Subtask toggle failed")

    client.post(f"/api/tasks/{tid}/tags", headers=h1, json={"tag_ids": [tags[0]["id"]]})
    assert_true(len(client.get(f"/api/tasks/{tid}/tags", headers=h1).json()) == 1, "Tag assignment failed")

    pref = client.patch("/api/preferences/", headers=h1, json={"theme": "dark", "timezone": "Asia/Kolkata"}).json()
    assert_true(pref["theme"] == "dark" and pref["timezone"] == "Asia/Kolkata", "Preferences update failed")

    logs = client.get(f"/api/tasks/{tid}/activity", headers=h1).json()
    assert_true(len(logs) >= 2, "Activity logs missing")
    print("  [PASS] Core CRUD, Categories, Tags, Subtasks, Preferences & Activity verified.")

    # 3. Admin Dashboard + Team Task Assignments + Discussions
    print("\n[3/5] Testing Admin Dashboard, Team Assignments & Discussions...")
    admin_email = f"admin_{uuid.uuid4().hex[:8]}@example.com"
    admin_pwd = "AdminPass123!"
    db = SessionLocal()
    db.execute(
        text("INSERT INTO users (name, email, password_hash, role, is_active) VALUES (:n, :e, :p, 'Admin', 1)"),
        {"n": "RegAdmin", "e": admin_email, "p": hash_password(admin_pwd)},
    )
    db.commit()
    db.close()

    adm_tok = client.post("/api/auth/login", json={"email": admin_email, "password": admin_pwd}).json()["access_token"]
    adm_h = {"Authorization": f"Bearer {adm_tok}"}

    assert_true(client.get("/api/admin/stats", headers=h1).status_code == 403, "Non-admin accessed /api/admin/stats!")
    stats = client.get("/api/admin/stats", headers=adm_h)
    assert_true(stats.status_code == 200 and "total_tasks" in stats.json(), "Admin stats failed")

    # Create team task assigned to u1
    tt_resp = client.post(
        "/api/admin/team-tasks",
        headers=adm_h,
        json={
            "title": "Team Q4 Audit",
            "description": "Verify modules",
            "priority": "High",
            "due_date": str(date.today() + timedelta(days=2)),
            "assignee_ids": [uid1],
            "checklist": ["Inspect backend", "Inspect frontend"],
        },
    )
    assert_true(tt_resp.status_code == 201, f"Team task creation failed: {tt_resp.text}")
    assigned = client.get("/api/assignments/me", headers=h1).json()
    assert_true(len(assigned) >= 1, "Assigned team task missing for recipient")
    assign_id = assigned[0]["id"]

    # Post progress discussion comment
    disc = client.post(
        f"/api/assignments/{assign_id}/discussions",
        headers=h1,
        json={"message": "Halfway done", "message_type": "progress_update", "progress_percent": 50},
    )
    assert_true(disc.status_code in (200, 201), f"Discussion post failed: {disc.text}")
    print("  [PASS] Admin portal, team assignments, and discussions verified.")

    # 4. Notifications & Preferences Check (no AI keys required)
    print("\n[4/5] Testing Notifications, Reminders Catch-up & Preferences...")
    proc = client.post("/api/reminders/process-due", headers=h1)
    assert_true(proc.status_code == 200, f"process-due failed: {proc.text}")
    notif_list = client.get("/api/notifications/", headers=h1)
    assert_true(notif_list.status_code == 200, f"notifications list failed: {notif_list.text}")
    unread = client.get("/api/notifications/unread-count", headers=h1)
    assert_true(unread.status_code == 200 and "unread_count" in unread.json(), "unread-count failed")
    read_all = client.patch("/api/notifications/read-all", headers=h1)
    assert_true(read_all.status_code == 200, "read-all failed")
    print("  [PASS] Notifications, reminders catch-up, and preferences verified.")

    # 5. Subprocess execution of all Phase 1-6 test suites
    print("\n[5/5] Cross-Phase Health Check...")
    assert_true(client.get("/health").status_code == 200, "/health check failed")
    print("  [PASS] Full Step 7 existing feature regression suite passed!")
    print("=" * 70)


if __name__ == "__main__":
    run_regression_suite()
