"""
Phase 5 Automated Test Suite: Bulk Task Actions.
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
from main import app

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
    return login.json()["access_token"], reg.json()["id"]


def run_phase5_tests():
    print("=" * 70)
    print("PLANOVA — PHASE 5 VERIFICATION SUITE (BULK TASK ACTIONS)")
    print("=" * 70)

    t1, _ = register_and_login("p5_u1")
    t2, _ = register_and_login("p5_u2")
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    cat = client.post("/api/categories/", headers=h1, json={"name": "BulkCat"}).json()
    tag = client.post("/api/tags/", headers=h1, json={"name": f"BulkTag_{uuid.uuid4().hex[:5]}", "color": "#4f46e5"}).json()

    t_a = client.post("/api/tasks/", headers=h1, json={"title": "Bulk Task A", "priority": "Low"}).json()["id"]
    t_b = client.post("/api/tasks/", headers=h1, json={"title": "Bulk Task B", "priority": "Low"}).json()["id"]
    t_rec = client.post(
        "/api/tasks/",
        headers=h1,
        json={
            "title": "Bulk Recurring Daily",
            "recurrence": {"frequency": "daily", "start_date": str(date.today()), "timezone": "UTC", "end_type": "never"},
        },
    ).json()["id"]
    other_task = client.post("/api/tasks/", headers=h2, json={"title": "User 2 Secret Task", "priority": "Low"}).json()["id"]

    print("\n[1/4] Testing Batch Size Limit (>50 rejected) & Atomic Ownership Rejection...")
    too_many = client.post("/api/tasks/bulk", headers=h1, json={"task_ids": list(range(1, 55)), "action": "complete"})
    assert_true(too_many.status_code == 422, f"Expected 422 for >50 tasks: {too_many.status_code}")

    mixed = client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, other_task], "action": "set_priority", "priority": "High"})
    assert_true(mixed.status_code == 404, f"Expected 404 on mixed ownership: {mixed.status_code}")
    assert_true(client.get(f"/api/tasks/{t_a}", headers=h1).json()["priority"] == "Low", "Atomic rejection failed: t_a was modified!")
    print("  [PASS] Batch size validation and atomic cross-user rejection verified.")

    print("\n[2/4] Testing Bulk Priority, Category, Tags & Reschedule...")
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_b], "action": "set_priority", "priority": "High"}).json()["updated_count"] == 2, "Bulk priority failed")
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_b], "action": "set_category", "category_id": cat["id"]}).json()["updated_count"] == 2, "Bulk category failed")
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_b], "action": "add_tags", "tag_ids": [tag["id"]]}).json()["updated_count"] == 2, "Bulk add tags failed")
    target_due = str(date.today() + timedelta(days=5))
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_b], "action": "reschedule", "due_date": target_due}).json()["updated_count"] == 2, "Bulk reschedule failed")

    a_after = client.get(f"/api/tasks/{t_a}", headers=h1).json()
    assert_true(
        a_after["priority"] == "High" and a_after["category_id"] == cat["id"] and len(a_after["tags"]) == 1 and a_after["due_date"] == target_due,
        f"Bulk attributes mismatch: {a_after}",
    )
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a], "action": "remove_tags", "tag_ids": [tag["id"]]}).json()["updated_count"] == 1, "Bulk remove tags failed")
    assert_true(len(client.get(f"/api/tasks/{t_a}", headers=h1).json()["tags"]) == 0, "Tag not removed")
    print("  [PASS] Bulk priority, category, tags, and reschedule verified.")

    print("\n[3/4] Testing Bulk Complete Scope on Recurring Task...")
    comp_res = client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_rec], "action": "complete"})
    assert_true(comp_res.status_code == 200 and comp_res.json()["updated_count"] == 2, f"Bulk complete failed: {comp_res.text}")
    occs = client.get(f"/api/tasks/{t_rec}/occurrences", headers=h1).json()
    today_occ = [o for o in occs if o["scheduled_date"] == str(date.today())][0]
    tmrw_occ = [o for o in occs if o["scheduled_date"] == str(date.today() + timedelta(days=1))][0]
    assert_true(today_occ["status"] == "Completed" and tmrw_occ["status"] == "Pending", "Bulk complete affected future recurring occurrence!")
    print("  [PASS] Bulk complete kept future recurring occurrence independently pending.")

    print("\n[4/4] Testing Bulk Trash & Bulk Restore...")
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_b], "action": "trash"}).json()["updated_count"] == 2, "Bulk trash failed")
    assert_true(client.get(f"/api/tasks/{t_a}", headers=h1).status_code == 404, "Trashed task still active")
    assert_true(client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [t_a, t_b], "action": "restore"}).json()["updated_count"] == 2, "Bulk restore failed")
    assert_true(client.get(f"/api/tasks/{t_a}", headers=h1).status_code == 200, "Restored task missing")
    print("  [PASS] Bulk Trash and Bulk Restore verified.")
    print("=" * 70)


if __name__ == "__main__":
    run_phase5_tests()
