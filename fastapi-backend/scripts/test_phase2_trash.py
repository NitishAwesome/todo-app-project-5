"""
Phase 2 Automated Test Suite: Trash and Restore (Soft Delete System).
Runs strictly against isolated local test database (.env.test -> todo_app_test).
"""
import os
import sys
import uuid
from datetime import date, datetime, timedelta

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BASE_DIR, ".env.test"), override=True)

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from app.database.session import SessionLocal
from app.utils.recurrence import utc_now_naive

client = TestClient(app)


def assert_true(cond: bool, msg: str):
    if not cond:
        raise AssertionError(msg)


def register_and_login(prefix: str) -> tuple[str, int]:
    email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "TestPassword123!"
    reg = client.post("/api/auth/register", json={"name": prefix, "email": email, "password": pwd})
    assert_true(reg.status_code in (200, 201), f"Register failed: {reg.text}")
    login = client.post("/api/auth/login", json={"email": email, "password": pwd})
    assert_true(login.status_code == 200, f"Login failed: {login.text}")
    return login.json()["access_token"], reg.json()["id"]


def run_phase2_tests():
    print("=" * 70)
    print("PLANOVA — PHASE 2 VERIFICATION SUITE (TRASH & RESTORE)")
    print("=" * 70)

    t1, u1 = register_and_login("p2_u1")
    t2, u2 = register_and_login("p2_u2")
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    print("\n[1/5] Testing Soft Delete, Query Exclusion & Relationship Preservation...")
    tag_resp = client.post("/api/tags/", headers=h1, json={"name": f"ProtectTag_{u1}", "color": "#10b981"})
    tag_id = tag_resp.json()["id"]

    task_resp = client.post(
        "/api/tasks/",
        headers=h1,
        json={"title": "Important Tax Filing", "priority": "High", "due_date": str(date.today())},
    )
    assert_true(task_resp.status_code == 201, f"Create task failed: {task_resp.text}")
    task_id = task_resp.json()["id"]

    # Attach subtask, tag, and pending reminder
    client.post(f"/api/tasks/{task_id}/subtasks", headers=h1, json={"title": "Collect W2 forms"})
    client.post(f"/api/tasks/{task_id}/tags", headers=h1, json={"tag_ids": [tag_id]})
    client.post("/api/reminders/", headers=h1, json={"task_id": task_id, "remind_at": (utc_now_naive() - timedelta(minutes=5)).isoformat()})

    # Cannot permanently delete active task before moving to Trash
    assert_true(client.delete(f"/api/trash/{task_id}/permanent?confirm=true", headers=h1).status_code == 404, "Should not permanently delete active task")

    # Soft delete -> moves to Trash
    del_resp = client.delete(f"/api/tasks/{task_id}", headers=h1)
    assert_true(del_resp.status_code == 200 and del_resp.json()["deleted_scope"] == "series", f"Soft delete failed: {del_resp.text}")

    # Excluded from all normal queries
    assert_true(all(t["id"] != task_id for t in client.get("/api/tasks/", headers=h1).json()), "Trashed task still in /api/tasks/")
    assert_true(client.get(f"/api/tasks/{task_id}", headers=h1).status_code == 404, "Trashed task accessible via /api/tasks/{id}")
    assert_true(client.get(f"/api/tasks/{task_id}/subtasks", headers=h1).status_code == 404, "Trashed subtasks leaked")
    assert_true(client.get(f"/api/tasks/{task_id}/activity", headers=h1).status_code == 404, "Trashed activity leaked")
    assert_true(client.post("/api/reminders/process-due", headers=h1).json()["triggered_count"] == 0, "Trashed task triggered reminder!")

    # Visible in /api/trash/ with 30-day retention & relation counts
    trash = client.get("/api/trash/?q=Tax", headers=h1).json()
    assert_true(len(trash["tasks"]) == 1 and trash["tasks"][0]["subtask_count"] == 1 and trash["tasks"][0]["tag_count"] == 1, f"Trash listing mismatch: {trash}")
    assert_true(trash["tasks"][0]["days_remaining"] >= 29, "Retention days wrong")
    print("  [PASS] Soft delete exclusion and relationship preservation verified.")

    print("\n[2/5] Testing Cross-User Security & Restore...")
    assert_true(client.post(f"/api/trash/{task_id}/restore", headers=h2).status_code == 404, "Cross-user restore allowed!")
    assert_true(client.delete(f"/api/trash/{task_id}/permanent?confirm=true", headers=h2).status_code == 404, "Cross-user permanent delete allowed!")

    restored = client.post(f"/api/trash/{task_id}/restore", headers=h1)
    assert_true(restored.status_code == 200 and len(restored.json()["subtasks"]) == 1 and len(restored.json()["tags"]) == 1, f"Restore failed or lost relations: {restored.text}")
    assert_true(any(t["id"] == task_id for t in client.get("/api/tasks/", headers=h1).json()), "Restored task missing from active list")
    print("  [PASS] Security boundaries and full relation restore verified.")

    print("\n[3/5] Testing Recurring Single-Occurrence Trash vs Series Trash...")
    rec_resp = client.post(
        "/api/tasks/",
        headers=h1,
        json={
            "title": "Daily Meditation",
            "recurrence": {"frequency": "daily", "start_date": str(date.today()), "timezone": "UTC", "end_type": "never"},
        },
    ).json()
    rec_id = rec_resp["id"]
    occ_id = rec_resp["active_occurrence"]["id"]

    # Delete ONLY single occurrence
    occ_del = client.delete(f"/api/tasks/{rec_id}?scope=occurrence&occurrence_id={occ_id}", headers=h1)
    assert_true(occ_del.status_code == 200 and occ_del.json()["deleted_scope"] == "occurrence", "Single occurrence delete failed")
    assert_true(client.get(f"/api/tasks/{rec_id}", headers=h1).status_code == 200, "Deleting single occurrence deleted entire series!")
    trash_occ = client.get("/api/trash/", headers=h1).json()["occurrences"]
    assert_true(any(o["id"] == occ_id for o in trash_occ), "Deleted occurrence missing in Trash")

    # Restore occurrence
    assert_true(client.post(f"/api/trash/occurrences/{occ_id}/restore", headers=h1).status_code == 200, "Occurrence restore failed")

    # Delete entire recurring series -> pauses rule, then restoring resumes rule cleanly
    assert_true(client.delete(f"/api/tasks/{rec_id}?scope=series", headers=h1).status_code == 200, "Series soft delete failed")
    assert_true(client.get(f"/api/tasks/{rec_id}", headers=h1).status_code == 404, "Series still visible after soft delete")
    res_rec = client.post(f"/api/trash/{rec_id}/restore", headers=h1)
    assert_true(res_rec.status_code == 200 and res_rec.json()["recurrence_rule"]["status"] == "active", "Restored recurring series did not resume active status")
    print("  [PASS] Recurring single-occurrence and whole-series Trash & Restore verified.")

    print("\n[4/5] Testing Permanent Delete Confirmation, Bulk Trash Ops & 30-Day Expiration Cleanup...")
    b1 = client.post("/api/tasks/", headers=h1, json={"title": "Bulk Trash 1"}).json()["id"]
    b2 = client.post("/api/tasks/", headers=h1, json={"title": "Bulk Trash 2"}).json()["id"]
    b3 = client.post("/api/tasks/", headers=h1, json={"title": "Expired Task"}).json()["id"]
    client.delete(f"/api/tasks/{b1}", headers=h1)
    client.delete(f"/api/tasks/{b2}", headers=h1)
    client.delete(f"/api/tasks/{b3}", headers=h1)

    # Confirmation guard
    assert_true(client.delete(f"/api/trash/{b1}/permanent", headers=h1).status_code == 400, "Permanent delete allowed without confirm=true")
    assert_true(client.request("DELETE", "/api/trash/empty", headers=h1, json={"confirm": False}).status_code == 400, "Empty trash allowed without confirm")

    # Bulk restore b1, b2
    br = client.post("/api/trash/bulk-restore", headers=h1, json={"task_ids": [b1, b2]})
    assert_true(br.status_code == 200 and br.json()["restored_count"] == 2, "Bulk restore failed")

    # Simulate 31 days elapsed on b3 and run cleanup-expired
    db = SessionLocal()
    db.execute(text("UPDATE tasks SET purge_after = :past WHERE id = :tid"), {"past": utc_now_naive() - timedelta(days=1), "tid": b3})
    db.commit()
    db.close()

    clean = client.post("/api/trash/cleanup-expired", headers=h1)
    assert_true(clean.status_code == 200 and clean.json()["purged_count"] >= 1, f"Cleanup expired failed: {clean.text}")

    # Permanent delete b1 after moving to trash, then Empty remaining Trash
    client.delete(f"/api/tasks/{b1}", headers=h1)
    assert_true(client.delete(f"/api/trash/{b1}/permanent?confirm=true", headers=h1).status_code == 200, "Permanent delete failed")
    client.delete(f"/api/tasks/{b2}", headers=h1)
    emp = client.request("DELETE", "/api/trash/empty", headers=h1, json={"confirm": True})
    assert_true(emp.status_code == 200 and emp.json()["deleted_tasks"] >= 1, "Empty trash failed")
    assert_true(len(client.get("/api/trash/", headers=h1).json()["tasks"]) == 0, "Trash not empty after Empty Trash")
    print("  [PASS] Permanent delete, confirmation checks, bulk operations & 30-day purge verified.")

    print("\n[5/5] Phase 2 Complete!")
    print("=" * 70)


if __name__ == "__main__":
    run_phase2_tests()
