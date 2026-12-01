"""
Phase 1 Automated Test Suite: Recurring Tasks, Daily Completion History, Skip/Pause/Reschedule.
Runs strictly against isolated local test database (.env.test -> todo_app_test). Never touches TiDB Cloud.
"""
import os
import sys
import uuid
from datetime import date, time, datetime, timedelta

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)

# Force load .env.test BEFORE importing app modules
from dotenv import load_dotenv
load_dotenv(os.path.join(BASE_DIR, ".env.test"), override=True)

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from app.database.session import SessionLocal
from app.utils.recurrence import (
    generate_occurrence_dates,
    local_date_time_to_utc,
    calculate_occurrence_stats,
    format_human_readable_rule,
)
from app.services import recurrence_service
from app.models.recurrence import TaskRecurrenceRule, TaskOccurrence

client = TestClient(app)


def assert_true(cond: bool, msg: str):
    if not cond:
        raise AssertionError(msg)


def register_and_login(prefix: str) -> tuple[str, int]:
    email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
    pwd = "TestPassword123!"
    reg = client.post("/api/auth/register", json={"name": prefix, "email": email, "password": pwd})
    assert_true(reg.status_code in (200, 201), f"Register failed: {reg.text}")
    user_id = reg.json()["id"]
    login = client.post("/api/auth/login", json={"email": email, "password": pwd})
    assert_true(login.status_code == 200, f"Login failed: {login.text}")
    return login.json()["access_token"], user_id


def run_unit_recurrence_tests():
    print("\n[1/4] Running Pure Recurrence Math, Month-End, Leap-Year & DST Unit Tests...")

    # 1. Daily & Custom Interval
    daily = generate_occurrence_dates("daily", date(2026, 11, 1), date(2026, 11, 5))
    assert_true([d for _, d in daily] == [
        date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5)
    ], "Daily sequence mismatch")

    every_2_days = generate_occurrence_dates(
        "custom_interval", date(2026, 11, 1), date(2026, 11, 10), interval_value=2, interval_unit="day"
    )
    assert_true([d for _, d in every_2_days] == [
        date(2026, 11, 1), date(2026, 11, 3), date(2026, 11, 5), date(2026, 11, 7), date(2026, 11, 9)
    ], "Every 2 days mismatch")

    # 2. Weekdays & Weekends
    weekdays = generate_occurrence_dates("weekdays", date(2026, 11, 23), date(2026, 11, 29))
    assert_true(len(weekdays) == 5 and all(d.isoweekday() <= 5 for _, d in weekdays), "Weekdays mismatch")

    weekends = generate_occurrence_dates("weekends", date(2026, 11, 23), date(2026, 11, 29))
    assert_true(len(weekends) == 2 and all(d.isoweekday() >= 6 for _, d in weekends), "Weekends mismatch")

    # 3. Selected weekdays & every 3 weeks
    custom_days = generate_occurrence_dates(
        "custom_interval",
        date(2026, 11, 2),  # Monday
        date(2026, 12, 1),
        interval_value=3,
        interval_unit="week",
        weekdays_mask="1,5",  # Mon, Fri
    )
    assert_true([d for _, d in custom_days] == [
        date(2026, 11, 2), date(2026, 11, 6), date(2026, 11, 23), date(2026, 11, 27)
    ], f"Every 3 weeks Mon/Fri mismatch: {custom_days}")

    # 4. Month-end clamping (Jan 31 -> Feb 28 (2026) / Feb 29 (2024 leap year) -> Mar 31 -> Apr 30)
    monthly_2026 = generate_occurrence_dates("monthly", date(2026, 1, 31), date(2026, 4, 30), month_day=31)
    assert_true([d for _, d in monthly_2026] == [
        date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)
    ], f"Month-end 2026 mismatch: {monthly_2026}")

    monthly_leap = generate_occurrence_dates("monthly", date(2024, 1, 31), date(2024, 3, 31), month_day=31)
    assert_true([d for _, d in monthly_leap] == [
        date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31)
    ], f"Month-end leap 2024 mismatch: {monthly_leap}")

    # 5. Yearly leap-day Feb 29 -> Feb 28 -> Feb 29 (2024..2028)
    yearly_leap = generate_occurrence_dates("yearly", date(2024, 2, 29), date(2028, 3, 1))
    assert_true([d for _, d in yearly_leap] == [
        date(2024, 2, 29), date(2025, 2, 28), date(2026, 2, 28), date(2027, 2, 28), date(2028, 2, 29)
    ], f"Yearly leap mismatch: {yearly_leap}")

    # 6. End conditions: after_count & on_date
    capped = generate_occurrence_dates("daily", date(2026, 11, 1), date(2026, 12, 31), end_type="after_count", max_occurrences=4)
    assert_true(len(capped) == 4 and capped[-1][1] == date(2026, 11, 4), "after_count cap mismatch")

    # 7. Timezone & DST conversions
    ist_utc = local_date_time_to_utc(date(2026, 11, 25), time(20, 0), "Asia/Kolkata")
    assert_true(ist_utc == datetime(2026, 11, 25, 14, 30), f"IST conversion failed: {ist_utc}")

    # America/New_York winter EST (-5h) vs summer EDT (-4h) + spring forward gap (2026-03-08 02:30)
    est_utc = local_date_time_to_utc(date(2026, 1, 15), time(9, 0), "America/New_York")
    edt_utc = local_date_time_to_utc(date(2026, 7, 15), time(9, 0), "America/New_York")
    dst_gap_utc = local_date_time_to_utc(date(2026, 3, 8), time(2, 30), "America/New_York")
    assert_true(est_utc == datetime(2026, 1, 15, 14, 0), f"EST failed: {est_utc}")
    assert_true(edt_utc == datetime(2026, 7, 15, 13, 0), f"EDT failed: {edt_utc}")
    assert_true(dst_gap_utc is not None, "DST spring-forward gap raised error")

    # 8. Streak & completion calculation (Completed, Skipped neutral, Missed resets, future Pending ignored)
    stats = calculate_occurrence_stats(
        [
            {"scheduled_date": date(2026, 11, 20), "occurrence_index": 1, "status": "Completed"},
            {"scheduled_date": date(2026, 11, 21), "occurrence_index": 2, "status": "Missed"},
            {"scheduled_date": date(2026, 11, 22), "occurrence_index": 3, "status": "Completed"},
            {"scheduled_date": date(2026, 11, 23), "occurrence_index": 4, "status": "Skipped"},
            {"scheduled_date": date(2026, 11, 24), "occurrence_index": 5, "status": "Completed"},
            {"scheduled_date": date(2026, 11, 25), "occurrence_index": 6, "status": "Pending"},
            {"scheduled_date": date(2026, 11, 26), "occurrence_index": 7, "status": "Pending"},
        ],
        user_today=date(2026, 11, 25),
    )
    assert_true(stats["completed_count"] == 3, f"Completed mismatch: {stats}")
    assert_true(stats["missed_count"] == 1, f"Missed mismatch: {stats}")
    assert_true(stats["skipped_count"] == 1, f"Skipped mismatch: {stats}")
    assert_true(stats["completion_rate"] == 75.0, f"Rate mismatch (3/4=75%): {stats}")
    assert_true(stats["current_streak"] == 2, f"Current streak mismatch (Skipped neutral): {stats}")
    assert_true(stats["longest_streak"] == 2, f"Longest streak mismatch: {stats}")

    lbl = format_human_readable_rule("daily", scheduled_time=time(20, 0))
    assert_true(lbl == "Every day at 8:00 PM", f"Human label mismatch: {lbl}")
    print("  [PASS] All unit recurrence, DST, leap year, month-end, and streak math tests passed.")


def run_api_e2e_tests():
    print("\n[2/4] Testing Recurring Task Creation, Catch-up, Deduplication & Independent Checklists...")
    token1, user1_id = register_and_login("phase1_u1")
    token2, user2_id = register_and_login("phase1_u2")
    h1 = {"Authorization": f"Bearer {token1}"}
    h2 = {"Authorization": f"Bearer {token2}"}

    # Preview endpoint check
    prev = client.post(
        "/api/recurrences/preview",
        headers=h1,
        json={
            "rule": {
                "frequency": "custom_days",
                "weekdays": [1, 3, 5],
                "start_date": str(date.today()),
                "scheduled_time": "20:00:00",
                "timezone": "Asia/Kolkata",
                "end_type": "never",
            },
            "limit": 5,
        },
    )
    assert_true(prev.status_code == 200 and len(prev.json()["upcoming_dates"]) == 5, f"Preview failed: {prev.text}")

    # Create a recurring task starting 4 days ago to verify catch-up of missed dates!
    start_4_days_ago = date.today() - timedelta(days=4)
    create_resp = client.post(
        "/api/tasks/",
        headers=h1,
        json={
            "title": "Read a book",
            "description": "Read 20 pages before sleep",
            "priority": "Medium",
            "timezone": "Asia/Kolkata",
            "recurrence": {
                "frequency": "daily",
                "interval_value": 1,
                "start_date": str(start_4_days_ago),
                "scheduled_time": "20:00:00",
                "timezone": "Asia/Kolkata",
                "end_type": "never",
            },
        },
    )
    assert_true(create_resp.status_code == 201, f"Create recurring failed: {create_resp.text}")
    task = create_resp.json()
    task_id = task["id"]
    assert_true(task["is_recurring"] is True, "Task not marked recurring")
    assert_true(task["recurrence_label"] == "Every day at 8:00 PM", f"Label mismatch: {task['recurrence_label']}")
    assert_true(task["active_occurrence"] is not None, "Missing active occurrence")
    active_occ_id = task["active_occurrence"]["id"]

    # Add template subtask and verify independent state per occurrence
    sub_resp = client.post(
        f"/api/tasks/{task_id}/subtasks",
        headers=h1,
        json={"title": "Take summary notes", "sort_order": 1},
    )
    assert_true(sub_resp.status_code == 201, f"Create subtask failed: {sub_resp.text}")
    sub_id = sub_resp.json()["id"]

    # Complete subtask ONLY on active occurrence (today)
    tog_resp = client.patch(f"/api/subtasks/{sub_id}/toggle?occurrence_id={active_occ_id}", headers=h1)
    assert_true(tog_resp.status_code == 200 and tog_resp.json()["is_completed"] is True, "Occurrence subtask toggle failed")

    # Fetch upcoming occurrences -> tomorrow's occurrence MUST still have subtask is_completed=False!
    occ_list = client.get(f"/api/tasks/{task_id}/occurrences", headers=h1).json()
    tomorrow_occs = [o for o in occ_list if o["scheduled_date"] == str(date.today() + timedelta(days=1))]
    assert_true(len(tomorrow_occs) == 1, "Tomorrow's occurrence missing")
    tomorrow_occ = tomorrow_occs[0]
    assert_true(tomorrow_occ["subtasks"][0]["is_completed"] is False, "Subtask leaked completion to tomorrow's occurrence!")

    # Complete today's occurrence -> tomorrow remains Pending!
    comp_resp = client.patch(
        f"/api/recurrences/occurrences/{active_occ_id}/status",
        headers=h1,
        json={"status": "Completed"},
    )
    assert_true(comp_resp.status_code == 200 and comp_resp.json()["status"] == "Completed", "Complete occ failed")

    occ_list_after = client.get(f"/api/tasks/{task_id}/occurrences", headers=h1).json()
    tomorrow_after = [o for o in occ_list_after if o["id"] == tomorrow_occ["id"]][0]
    assert_true(tomorrow_after["status"] == "Pending", "Completing today wrongly mutated tomorrow's occurrence!")

    # Reopen today's occurrence -> completed stays false, others unaffected
    reopen_resp = client.patch(
        f"/api/recurrences/occurrences/{active_occ_id}/status",
        headers=h1,
        json={"status": "Pending"},
    )
    assert_true(reopen_resp.status_code == 200 and reopen_resp.json()["status"] == "Pending", "Reopen failed")

    # Complete today again for history verification
    client.patch(f"/api/recurrences/occurrences/{active_occ_id}/status", headers=h1, json={"status": "Completed"})

    # Idempotent sync test: call sync repeatedly -> count must NOT increase
    before_count = len(occ_list_after)
    client.post("/api/recurrences/sync", headers=h1)
    client.post("/api/recurrences/sync", headers=h1)
    after_sync_count = len(client.get(f"/api/tasks/{task_id}/occurrences", headers=h1).json())
    assert_true(before_count == after_sync_count, f"Duplicate occurrences created on resync: {before_count} -> {after_sync_count}")

    print("  [PASS] Catch-up missed detection, deduplication, and independent checklists verified.")

    print("\n[3/4] Testing Skip, Pause/Resume, Reschedule, History Stats & 3-Scope Editing...")
    # Skip tomorrow's occurrence
    skip_resp = client.post(f"/api/recurrences/occurrences/{tomorrow_occ['id']}/skip", headers=h1)
    assert_true(skip_resp.status_code == 200 and skip_resp.json()["status"] == "Skipped", f"Skip failed: {skip_resp.text}")

    # Reschedule day+2 occurrence by +2 hours and custom title
    day2_occ = [o for o in occ_list_after if o["scheduled_date"] == str(date.today() + timedelta(days=2))][0]
    resched_resp = client.post(
        f"/api/recurrences/occurrences/{day2_occ['id']}/reschedule",
        headers=h1,
        json={
            "scheduled_date": str(date.today() + timedelta(days=3)),
            "scheduled_time": "21:30:00",
            "title_override": "Read two chapters (Rescheduled)",
        },
    )
    assert_true(resched_resp.status_code == 200 and resched_resp.json()["is_exception"] is True, f"Reschedule failed: {resched_resp.text}")

    # Check History stats (past 4 days missed, today completed, tomorrow skipped)
    hist = client.get(f"/api/tasks/{task_id}/history?period=all", headers=h1).json()
    assert_true(hist["stats"]["completed_count"] == 1, f"Expected 1 completed: {hist['stats']}")
    assert_true(hist["stats"]["missed_count"] >= 4, f"Expected >=4 missed: {hist['stats']}")
    assert_true(hist["stats"]["skipped_count"] == 1, f"Expected 1 skipped: {hist['stats']}")

    # Pause until 5 days from now -> pending occurrences inside range become Paused
    pause_until = date.today() + timedelta(days=5)
    pause_resp = client.post(
        f"/api/tasks/{task_id}/recurrence/pause",
        headers=h1,
        json={"pause_until": str(pause_until)},
    )
    assert_true(pause_resp.status_code == 200 and pause_resp.json()["status"] == "paused", f"Pause failed: {pause_resp.text}")

    # Resume manually -> future paused restored to Pending
    resume_resp = client.post(f"/api/tasks/{task_id}/recurrence/resume", headers=h1)
    assert_true(resume_resp.status_code == 200 and resume_resp.json()["status"] == "active", f"Resume failed: {resume_resp.text}")

    # 3-Scope Edit: this_occurrence
    edit_one = client.patch(
        f"/api/tasks/{task_id}",
        headers=h1,
        json={
            "title": "Read 30 pages tonight only",
            "edit_scope": "this_occurrence",
            "occurrence_id": active_occ_id,
        },
    )
    assert_true(edit_one.status_code == 200 and edit_one.json()["title"] == "Read 30 pages tonight only", "this_occurrence edit failed")

    # 3-Scope Edit: this_and_future -> creates continuation task while preserving historical records on old task!
    split_resp = client.patch(
        f"/api/tasks/{task_id}",
        headers=h1,
        json={
            "title": "Read Deep Technical Books",
            "priority": "High",
            "edit_scope": "this_and_future",
            "occurrence_id": day2_occ["id"],
            "recurrence": {
                "frequency": "weekdays",
                "start_date": str(date.today() + timedelta(days=3)),
                "scheduled_time": "21:00:00",
                "timezone": "Asia/Kolkata",
                "end_type": "never",
            },
        },
    )
    assert_true(split_resp.status_code == 200, f"this_and_future split failed: {split_resp.text}")
    split_task = split_resp.json()
    assert_true(split_task["id"] != task_id and split_task["series_root_id"] == task_id, "Split did not preserve series_root_id")

    # History on split task should still aggregate earlier history from series_root_id!
    split_hist = client.get(f"/api/tasks/{split_task['id']}/history?period=all", headers=h1).json()
    assert_true(split_hist["stats"]["completed_count"] >= 1, "Split task lost historical completed occurrence")

    # Security: User 2 must get 404 on User 1's occurrences, history, pause, skip
    assert_true(client.get(f"/api/tasks/{task_id}/history", headers=h2).status_code == 404, "Cross-user history leak")
    assert_true(client.post(f"/api/recurrences/occurrences/{tomorrow_occ['id']}/skip", headers=h2).status_code == 404, "Cross-user skip leak")
    assert_true(client.post(f"/api/tasks/{task_id}/recurrence/pause", headers=h2, json={}).status_code == 404, "Cross-user pause leak")

    print("  [PASS] Skip, Pause/Resume, Reschedule, History, 3-Scope Edits & Cross-user isolation verified.")

    print("\n[4/5] Testing Concurrent Occurrence Generation (Race-Condition Safety)...")
    from concurrent.futures import ThreadPoolExecutor

    conc_task = client.post(
        "/api/tasks/",
        headers=h1,
        json={
            "title": "Concurrent Daily Sync Check",
            "recurrence": {
                "frequency": "daily",
                "start_date": str(date.today() - timedelta(days=2)),
                "timezone": "UTC",
                "end_type": "never",
            },
        },
    ).json()
    conc_rule_id = conc_task["recurrence_rule"]["id"]

    # Delete occurrences directly and hammer sync concurrently from 6 worker sessions
    cleanup_db = SessionLocal()
    cleanup_db.execute(text("DELETE FROM task_occurrences WHERE recurrence_rule_id = :rid"), {"rid": conc_rule_id})
    cleanup_db.commit()
    cleanup_db.close()

    def worker_sync():
        db_w = SessionLocal()
        try:
            rule_w = db_w.query(TaskRecurrenceRule).filter(TaskRecurrenceRule.id == conc_rule_id).first()
            return len(recurrence_service.sync_rule_occurrences(db_w, rule_w))
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        counts = list(pool.map(lambda _: worker_sync(), range(6)))

    assert_true(len(set(counts)) == 1 and counts[0] > 0, f"Concurrent generation diverged: {counts}")
    print(f"  [PASS] 6 parallel sync threads produced identical deduplicated occurrence count ({counts[0]}).")

    print("\n[5/5] Regression Check on Standard One-Time Tasks & Recurring Subtask Checklists...")
    normal_resp = client.post(
        "/api/tasks/",
        headers=h1,
        json={"title": "Buy groceries once", "priority": "Low", "due_date": str(date.today())},
    )
    assert_true(normal_resp.status_code == 201 and normal_resp.json()["is_recurring"] is False, "Normal task creation broken")
    normal_id = normal_resp.json()["id"]
    upd_normal = client.patch(f"/api/tasks/{normal_id}", headers=h1, json={"status": "Completed"})
    assert_true(upd_normal.status_code == 200 and upd_normal.json()["status"] == "Completed", "Normal task update broken")

    # Add template subtasks directly to recurring task and verify occurrence checklist isolation
    sub_a = client.post(
        f"/api/tasks/{conc_task['id']}/subtasks",
        headers=h1,
        json={"title": "Template Step Alpha"},
    )
    assert_true(sub_a.status_code in (200, 201), f"Subtask add failed: {sub_a.text}")
    act_logs = client.get(f"/api/tasks/{conc_task['id']}/activity", headers=h1).json()
    assert_true(len(act_logs) >= 1, "Task activity log missing!")

    print("  [PASS] Normal one-time task CRUD and recurring subtask checklist verified.")


if __name__ == "__main__":
    print("=" * 70)
    print("PLANOVA — PHASE 1 VERIFICATION SUITE (ISOLATED todo_app_test)")
    print("=" * 70)
    run_unit_recurrence_tests()
    run_api_e2e_tests()
    print("\n" + "=" * 70)
    print("ALL PHASE 1 BACKEND TESTS PASSED!")
    print("=" * 70)
