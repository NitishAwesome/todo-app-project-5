"""
Phase 4 Automated Test Suite: Improved Reminder System.
Runs strictly against isolated local test database (.env.test -> todo_app_test).
"""
import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BASE_DIR, ".env.test"), override=True)

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from app.database.session import SessionLocal
from app.services import reminder_service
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
    return login.json()["access_token"], reg.json()["id"]


def run_phase4_tests():
    print("=" * 70)
    print("PLANOVA — PHASE 4 VERIFICATION SUITE (IMPROVED REMINDERS)")
    print("=" * 70)

    t1, u1 = register_and_login("p4_u1")
    h1 = {"Authorization": f"Bearer {t1}"}

    print("\n[1/5] Testing Multiple Reminders, Presets & IANA Timezone -> UTC Conversion...")
    target_d = date.today() + timedelta(days=5)
    prev_d = target_d - timedelta(days=1)
    task = client.post(
        "/api/tasks/",
        headers=h1,
        json={
            "title": "Submit Architecture Report",
            "due_date": str(target_d),
            "due_time": "14:00:00",
            "timezone": "Asia/Kolkata",
        },
    ).json()
    tid = task["id"]

    # 14:00 IST == 08:30 UTC; 10_min_before == 08:20 UTC; 1_day_before == prev_d 08:30 UTC
    r1 = client.post("/api/reminders/", headers=h1, json={"task_id": tid, "preset_type": "10_min_before", "timezone": "Asia/Kolkata"}).json()
    r2 = client.post("/api/reminders/", headers=h1, json={"task_id": tid, "preset_type": "1_day_before", "timezone": "Asia/Kolkata"}).json()
    r3 = client.post("/api/reminders/", headers=h1, json={"task_id": tid, "preset_type": "custom", "remind_at": f"{target_d}T13:00:00", "timezone": "Asia/Kolkata"}).json()
    assert_true(r1["remind_at"].startswith(f"{target_d}T08:20"), f"IST 10m preset UTC mismatch: {r1}")
    assert_true(r2["remind_at"].startswith(f"{prev_d}T08:30"), f"IST 1d preset UTC mismatch: {r2}")
    assert_true(r3["remind_at"].startswith(f"{target_d}T07:30"), f"IST custom UTC mismatch: {r3}")
    assert_true(len(client.get(f"/api/reminders/?task_id={tid}", headers=h1).json()) == 3, "Multiple reminders per task failed")
    print("  [PASS] Multi-reminders, presets, and IST -> UTC conversions verified.")

    print("\n[2/5] Testing Concurrent Catch-up Deduplication & Snooze...")
    due_task = client.post("/api/tasks/", headers=h1, json={"title": "Urgent Call"}).json()
    due_rem = client.post(
        "/api/reminders/",
        headers=h1,
        json={"task_id": due_task["id"], "preset_type": "custom", "remind_at": (utc_now_naive() - timedelta(minutes=10)).isoformat(), "timezone": "UTC"},
    ).json()

    # Hammer process_due_reminders concurrently from 6 workers -> ONLY 1 notification may be created!
    def worker_proc():
        db_w = SessionLocal()
        try:
            return reminder_service.process_due_reminders(db_w, u1)["triggered_count"]
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        counts = list(pool.map(lambda _: worker_proc(), range(6)))

    assert_true(sum(counts) == 1, f"Concurrent deduplication failed! Triggered counts: {counts}")

    # Snooze triggered reminder for 15 mins -> reverts to Pending with snooze_count=1
    snz = client.post(f"/api/reminders/{due_rem['id']}/snooze", headers=h1, json={"minutes": 15}).json()
    assert_true(snz["status"] == "Pending" and snz["snooze_count"] == 1, f"Snooze failed: {snz}")
    print("  [PASS] Concurrent catch-up deduplication and Snooze verified.")

    print("\n[3/5] Testing Recurring Reminders Auto-Scheduling...")
    rec_t = client.post(
        "/api/tasks/",
        headers=h1,
        json={
            "title": "Standup Sync",
            "recurrence": {"frequency": "daily", "start_date": str(date.today()), "scheduled_time": "09:00:00", "timezone": "UTC", "end_type": "never"},
        },
    ).json()
    occ_today_id = rec_t["active_occurrence"]["id"]
    rec_rem = client.post(
        "/api/reminders/",
        headers=h1,
        json={
            "task_id": rec_t["id"],
            "occurrence_id": occ_today_id,
            "preset_type": "custom",
            "remind_at": (utc_now_naive() - timedelta(minutes=2)).isoformat(),
            "recurrence_enabled": True,
            "timezone": "UTC",
        },
    ).json()
    client.post("/api/reminders/process-due", headers=h1)
    rems_after = client.get(f"/api/reminders/?task_id={rec_t['id']}", headers=h1).json()
    pending_next = [r for r in rems_after if r["status"] == "Pending" and r["occurrence_id"] != occ_today_id]
    assert_true(len(pending_next) == 1, f"Recurring reminder did not schedule next occurrence: {rems_after}")
    print("  [PASS] Recurring reminder auto-chained to next pending occurrence.")

    print("\n[4/5] Testing Guards (Completed, Skipped, Paused, Trashed never notify)...")
    done_t = client.post("/api/tasks/", headers=h1, json={"title": "Already Finished", "status": "Completed"}).json()
    client.post(
        "/api/reminders/",
        headers=h1,
        json={"task_id": done_t["id"], "preset_type": "custom", "remind_at": (utc_now_naive() - timedelta(minutes=1)).isoformat(), "timezone": "UTC"},
    )
    # Pause rec_t so its newly chained next reminder becomes ineligible if matured
    client.post(f"/api/tasks/{rec_t['id']}/recurrence/pause", headers=h1, json={})
    # Trash a task with overdue reminder
    trash_t = client.post("/api/tasks/", headers=h1, json={"title": "Trashed Task Reminder"}).json()
    client.post(
        "/api/reminders/",
        headers=h1,
        json={"task_id": trash_t["id"], "preset_type": "custom", "remind_at": (utc_now_naive() - timedelta(minutes=1)).isoformat(), "timezone": "UTC"},
    )
    client.delete(f"/api/tasks/{trash_t['id']}", headers=h1)

    res_guards = client.post("/api/reminders/process-due", headers=h1).json()
    assert_true(res_guards["triggered_count"] == 0, f"Completed/trashed/paused reminder leaked notification: {res_guards}")
    print("  [PASS] Completed, paused, and trashed reminder guards verified.")

    print("\n[5/5] Phase 4 Complete!")
    print("=" * 70)


if __name__ == "__main__":
    run_phase4_tests()
