"""
Phase 3 Automated Test Suite: Dedicated Habit Tracker.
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


def run_phase3_tests():
    print("=" * 70)
    print("PLANOVA — PHASE 3 VERIFICATION SUITE (HABIT TRACKER)")
    print("=" * 70)

    t1, _ = register_and_login("p3_u1")
    t2, _ = register_and_login("p3_u2")
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    print("\n[1/4] Testing Quantitative Habit, Duplicate Log Prevention & Historical Target Snapshot...")
    yesterday = date.today() - timedelta(days=1)
    two_days_ago = date.today() - timedelta(days=2)

    q_habit = client.post(
        "/api/habits/",
        headers=h1,
        json={
            "name": "Drink 8 glasses of water",
            "habit_type": "quantitative",
            "target_value": 8,
            "target_unit": "glasses",
            "frequency_type": "daily",
            "start_date": str(two_days_ago),
            "timezone": "UTC",
        },
    ).json()
    qh_id = q_habit["id"]

    # Log yesterday 8/8 -> Completed
    l1 = client.post(f"/api/habits/{qh_id}/log", headers=h1, json={"log_date": str(yesterday), "logged_value": 8})
    assert_true(l1.status_code == 200 and l1.json()["status"] == "Completed", f"Log failed: {l1.text}")

    # Re-log yesterday (idempotent upsert, no duplicate row)
    l1_upd = client.post(f"/api/habits/{qh_id}/log", headers=h1, json={"log_date": str(yesterday), "logged_value": 8})
    assert_true(l1_upd.json()["id"] == l1.json()["id"], "Duplicate log created for same date!")

    # Change target to 12 glasses -> yesterday's target_value_snapshot MUST stay 8 and stay Completed!
    client.patch(f"/api/habits/{qh_id}", headers=h1, json={"target_value": 12})
    cal = client.get(f"/api/habits/{qh_id}/calendar?year={yesterday.year}&month={yesterday.month}", headers=h1).json()
    yest_cell = [d for d in cal["days"] if d["date"] == str(yesterday)][0]
    assert_true(yest_cell["status"] == "Completed" and yest_cell["target_value_snapshot"] == 8, f"Target edit rewrote history: {yest_cell}")

    # Log today partial (4/12) -> Partial
    lt = client.post(f"/api/habits/{qh_id}/log", headers=h1, json={"log_date": str(date.today()), "logged_value": 4}).json()
    assert_true(lt["status"] == "Partial", f"Expected Partial: {lt}")
    print("  [PASS] Quantitative progress, duplicate prevention, and snapshot immutability verified.")

    print("\n[2/4] Testing Weekday Scheduled Streak Calculation (Rest days don't break streaks)...")
    # Pick 5 consecutive weekdays starting 14 days ago -> Monday..Wednesday weekdays habit
    anchor_mon = date.today() - timedelta(days=(date.today().isoweekday() - 1) + 7)  # Monday of last week
    wd_habit = client.post(
        "/api/habits/",
        headers=h1,
        json={
            "name": "Practice Coding Weekdays",
            "habit_type": "boolean",
            "frequency_type": "weekdays",
            "start_date": str(anchor_mon),
            "timezone": "UTC",
        },
    ).json()
    wd_id = wd_habit["id"]

    # Complete all 5 weekdays of last week (Mon..Fri); leave Sat/Sun unlogged (rest days!)
    for offset in range(5):
        d = anchor_mon + timedelta(days=offset)
        client.post(f"/api/habits/{wd_id}/log", headers=h1, json={"log_date": str(d), "status": "Completed"})

    # Skip any weekdays earlier in THIS week up to yesterday so streak stays preserved cleanly
    this_mon = anchor_mon + timedelta(days=7)
    d_cur = this_mon
    while d_cur < date.today():
        if d_cur.isoweekday() <= 5:
            client.post(f"/api/habits/{wd_id}/log", headers=h1, json={"log_date": str(d_cur), "status": "Skipped"})
        d_cur += timedelta(days=1)

    dash = client.get("/api/habits/dashboard", headers=h1).json()
    wd_item = [i for i in dash["habits"] if i["id"] == wd_id][0]
    assert_true(wd_item["stats"]["current_streak"] == 5, f"Weekday streak broke on weekend or skip: {wd_item['stats']}")
    assert_true(wd_item["stats"]["missed_count"] == 0, f"Weekends wrongly counted as missed: {wd_item['stats']}")
    print("  [PASS] Scheduled-day streak & skipped neutrality verified.")

    print("\n[3/4] Testing Flexible Weekly Quota ('5 days per week') & Pause/Resume...")
    wk_habit = client.post(
        "/api/habits/",
        headers=h1,
        json={
            "name": "Exercise 5 days per week",
            "habit_type": "boolean",
            "frequency_type": "weekly",
            "target_days_per_week": 5,
            "start_date": str(anchor_mon),
            "timezone": "UTC",
        },
    ).json()
    wk_id = wk_habit["id"]
    for offset in [0, 1, 3, 4, 6]:  # 5 non-consecutive days last week
        client.post(f"/api/habits/{wk_id}/log", headers=h1, json={"log_date": str(anchor_mon + timedelta(days=offset)), "status": "Completed"})

    dash2 = client.get("/api/habits/dashboard", headers=h1).json()
    wk_item = [i for i in dash2["habits"] if i["id"] == wk_id][0]
    assert_true(wk_item["stats"]["current_streak"] >= 1, f"Flexible weekly streak failed: {wk_item['stats']}")

    # Pause and resume
    paused = client.patch(f"/api/habits/{wk_id}", headers=h1, json={"is_paused": True}).json()
    assert_true(paused["is_paused"] is True, "Pause failed")
    resumed = client.patch(f"/api/habits/{wk_id}", headers=h1, json={"is_paused": False}).json()
    assert_true(resumed["is_paused"] is False, "Resume failed")
    print("  [PASS] Weekly quota habit and pause/resume verified.")

    print("\n[4/4] Testing Ownership Isolation & Soft Delete...")
    assert_true(client.post(f"/api/habits/{qh_id}/log", headers=h2, json={"logged_value": 1}).status_code == 404, "Cross-user log leak!")
    assert_true(client.patch(f"/api/habits/{qh_id}", headers=h2, json={"name": "Hacked"}).status_code == 404, "Cross-user patch leak!")
    assert_true(client.delete(f"/api/habits/{qh_id}", headers=h2).status_code == 404, "Cross-user delete leak!")
    assert_true(client.delete(f"/api/habits/{qh_id}", headers=h1).status_code == 200, "Owner delete failed")
    assert_true(all(h["id"] != qh_id for h in client.get("/api/habits/", headers=h1).json()), "Deleted habit still visible")
    print("  [PASS] Habit ownership boundaries and soft delete verified.")
    print("=" * 70)


if __name__ == "__main__":
    run_phase3_tests()
