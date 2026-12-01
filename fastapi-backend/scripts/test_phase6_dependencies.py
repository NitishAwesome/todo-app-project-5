"""
Phase 6 Automated Test Suite: Task Dependencies.
Runs strictly against isolated local test database (.env.test -> todo_app_test).
"""
import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(BASE_DIR, ".env.test"), override=True)

from fastapi.testclient import TestClient
from main import app
from app.database.session import SessionLocal
from app.services import dependency_service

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


def run_phase6_tests():
    print("=" * 70)
    print("PLANOVA — PHASE 6 VERIFICATION SUITE (TASK DEPENDENCIES)")
    print("=" * 70)

    t1, u1 = register_and_login("p6_u1")
    t2, u2 = register_and_login("p6_u2")
    h1 = {"Authorization": f"Bearer {t1}"}
    h2 = {"Authorization": f"Bearer {t2}"}

    a = client.post("/api/tasks/", headers=h1, json={"title": "A: Design Frontend"}).json()["id"]
    b = client.post("/api/tasks/", headers=h1, json={"title": "B: Implement Frontend"}).json()["id"]
    c = client.post("/api/tasks/", headers=h1, json={"title": "C: Connect Backend"}).json()["id"]
    d = client.post("/api/tasks/", headers=h1, json={"title": "D: Test App"}).json()["id"]
    other_task = client.post("/api/tasks/", headers=h2, json={"title": "User 2 Private Task"}).json()["id"]

    print("\n[1/5] Testing Multiple Prerequisites, Self & Cycle Prevention...")
    # B depends on A; C depends on A; D depends on B and C
    assert_true(client.post(f"/api/tasks/{b}/dependencies", headers=h1, json={"depends_on_task_id": a}).status_code == 201, "B->A failed")
    assert_true(client.post(f"/api/tasks/{c}/dependencies", headers=h1, json={"depends_on_task_id": a}).status_code == 201, "C->A failed")
    assert_true(client.post(f"/api/tasks/{d}/dependencies", headers=h1, json={"depends_on_task_id": b}).status_code == 201, "D->B failed")
    assert_true(client.post(f"/api/tasks/{d}/dependencies", headers=h1, json={"depends_on_task_id": c}).status_code == 201, "D->C failed")

    # Self-dependency
    assert_true(client.post(f"/api/tasks/{a}/dependencies", headers=h1, json={"depends_on_task_id": a}).status_code == 400, "Self-dependency allowed!")
    # Duplicate edge
    assert_true(client.post(f"/api/tasks/{b}/dependencies", headers=h1, json={"depends_on_task_id": a}).status_code == 400, "Duplicate edge allowed!")
    # Direct cycle: A -> B
    assert_true(client.post(f"/api/tasks/{a}/dependencies", headers=h1, json={"depends_on_task_id": b}).status_code == 400, "Direct cycle allowed!")
    # Indirect cycle: A -> D (A <- B <- D)
    assert_true(client.post(f"/api/tasks/{a}/dependencies", headers=h1, json={"depends_on_task_id": d}).status_code == 400, "Indirect cycle allowed!")
    # Cross-user dependency
    assert_true(client.post(f"/api/tasks/{a}/dependencies", headers=h1, json={"depends_on_task_id": other_task}).status_code == 404, "Cross-user dependency allowed!")
    assert_true(client.get(f"/api/tasks/{d}/dependencies", headers=h2).status_code == 404, "Cross-user read leaked!")
    print("  [PASS] Multi-prereqs, self/duplicate/direct/indirect cycle & cross-user guards verified.")

    print("\n[2/5] Testing Blocked States, 409 Completion Guard, Bulk Skip & Override...")
    d_info = client.get(f"/api/tasks/{d}", headers=h1).json()
    assert_true(d_info["is_blocked"] is True and len(d_info["depends_on"]) == 2, f"D should be blocked: {d_info}")

    # Trying to complete blocked task B -> 409 Conflict!
    block_resp = client.patch(f"/api/tasks/{b}", headers=h1, json={"status": "Completed"})
    assert_true(block_resp.status_code == 409, f"Expected 409 blocked completion, got {block_resp.status_code}")

    # Bulk complete mixing unblocked A and blocked D -> completes A, skips D!
    bulk_res = client.post("/api/tasks/bulk", headers=h1, json={"task_ids": [a, d], "action": "complete"}).json()
    assert_true(bulk_res["updated_count"] == 1 and bulk_res["skipped_count"] == 1 and bulk_res["skipped_items"][0]["task_id"] == d, f"Bulk dependency guard failed: {bulk_res}")

    # Now A is Completed -> B and C are automatically UNBLOCKED!
    assert_true(client.get(f"/api/tasks/{b}", headers=h1).json()["is_blocked"] is False, "B should be unblocked after A completed")
    assert_true(client.get(f"/api/tasks/{c}", headers=h1).json()["is_blocked"] is False, "C should be unblocked after A completed")

    # Complete B, keep C pending -> D is still blocked by C; explicit override completes D!
    client.patch(f"/api/tasks/{b}", headers=h1, json={"status": "Completed"})
    assert_true(client.get(f"/api/tasks/{d}", headers=h1).json()["is_blocked"] is True, "D should still be blocked by C")
    ov_resp = client.patch(f"/api/tasks/{d}", headers=h1, json={"status": "Completed", "force_override": True})
    assert_true(ov_resp.status_code == 200 and ov_resp.json()["status"] == "Completed", "Override failed")
    print("  [PASS] Blocked auto-unblock, 409 guard, bulk skip & override verified.")

    print("\n[3/5] Testing Prerequisite Reopened & Trash/Restore Dependency Semantics...")
    # Reopen A -> B (reopened below) / C immediately reflect blocked!
    client.patch(f"/api/tasks/{b}", headers=h1, json={"status": "Pending"})
    client.patch(f"/api/tasks/{a}", headers=h1, json={"status": "Pending"})
    assert_true(client.get(f"/api/tasks/{b}", headers=h1).json()["is_blocked"] is True, "Reopening A did not re-block B!")

    # Move A to Trash -> link preserved with in_trash=True warning; restore A -> B is blocked again!
    client.delete(f"/api/tasks/{a}", headers=h1)
    b_during_trash = client.get(f"/api/tasks/{b}/dependencies", headers=h1).json()
    assert_true(len(b_during_trash["depends_on"]) == 1 and b_during_trash["depends_on"][0]["in_trash"] is True, f"Trashed prereq handling mismatch: {b_during_trash}")
    client.post(f"/api/trash/{a}/restore", headers=h1)
    assert_true(client.get(f"/api/tasks/{b}", headers=h1).json()["is_blocked"] is True, "Restoring A did not reactivate block on B!")
    print("  [PASS] Prerequisite reopen and Trash/Restore link preservation verified.")

    print("\n[4/5] Testing Concurrent Opposite-Edge Cycle Race Safety...")
    x = client.post("/api/tasks/", headers=h1, json={"title": "Race X"}).json()["id"]
    y = client.post("/api/tasks/", headers=h1, json={"title": "Race Y"}).json()["id"]

    def try_link(src, dst):
        db_w = SessionLocal()
        try:
            dependency_service.add_dependency(db_w, src, dst, u1)
            return "ok"
        except Exception:
            db_w.rollback()
            return "rejected"
        finally:
            db_w.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda pair: try_link(*pair), [(x, y), (y, x)]))

    assert_true(outcomes.count("ok") == 1 and outcomes.count("rejected") == 1, f"Concurrent cycle race created 2-node cycle! {outcomes}")
    print("  [PASS] Concurrent opposite-edge cycle prevention verified.")

    print("\n[5/5] Testing Remove Dependency...")
    assert_true(client.delete(f"/api/tasks/{b}/dependencies/{a}", headers=h1).status_code == 200, "Remove dependency failed")
    assert_true(client.get(f"/api/tasks/{b}", headers=h1).json()["is_blocked"] is False, "B stayed blocked after removing A")
    print("  [PASS] Dependency removal verified.")
    print("=" * 70)


if __name__ == "__main__":
    run_phase6_tests()
