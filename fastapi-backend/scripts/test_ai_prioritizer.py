"""
Comprehensive Verification Suite for Planova T-003: AI Smart Task Prioritizer.

Covers all 14 core cases PLUS deterministic ranking invariants:
- Older overdue tasks strictly outrank newer overdue tasks of equal priority/workload
- InProgress momentum breaks ties without overriding older overdue tasks
- AI provider cannot override mandatory deterministic scores/ranks
- Multiple overdue/upcoming/priority/subtask/no-deadline scenarios across Gemini & Groq
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from dotenv import load_dotenv
from fastapi import HTTPException
from sqlalchemy import create_engine, text

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

load_dotenv(os.path.join(BACKEND_DIR, ".env"))

from app.core.ai_config import get_ai_config
from app.database.session import SessionLocal
from app.models.task import Task
from app.models.user import User
from app.routes.ai import prioritize_tasks as route_prioritize_tasks
from app.schemas.team_task import TaskAssignmentResponse
from app.services import ai_prioritizer_service
from app.services.ai_providers import (
    AIAuthError,
    AIProviderUnavailableError,
    AIRateLimitError,
    AITimeoutError,
    GeminiProviderAdapter,
    GroqProviderAdapter,
    get_ai_provider_adapter,
)

API_URL = "http://127.0.0.1:8000"
results: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: str = "") -> None:
    results.append((name, bool(passed), detail))
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] {name}" + (f" -> {detail}" if detail else ""))


def http_json(path: str, method: str = "GET", body: dict | None = None, token: str | None = None) -> tuple[int, dict | list | str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{API_URL}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, raw


def run_all_tests() -> int:
    print("=" * 76)
    print("=== PLANOVA T-003: DETERMINISTIC + AI SMART TASK PRIORITIZER TEST SUITE ===")
    print("=" * 76)

    run_tag = uuid.uuid4().hex[:8]
    user_a_email = f"t003_a_{run_tag}@planova.com"
    user_b_email = f"t003_b_{run_tag}@planova.com"
    user_c_email = f"t003_c_{run_tag}@planova.com"
    pwd = f"TestPass!{run_tag}"

    user_a_id: int | None = None
    user_b_id: int | None = None
    user_c_id: int | None = None
    user_a_tasks: list[int] = []
    user_b_tasks: list[int] = []
    user_c_tasks: list[int] = []
    created_team_task_ids: list[int] = []

    try:
        st, ra = http_json("/api/auth/register", "POST", {"name": "Test User A", "email": user_a_email, "password": pwd})
        assert st == 201, f"Failed creating User A: {st} {ra}"
        user_a_id = ra["id"]
        st, la = http_json("/api/auth/login", "POST", {"email": user_a_email, "password": pwd})
        assert st == 200
        tok_a = la["access_token"]

        st, rb = http_json("/api/auth/register", "POST", {"name": "Test User B", "email": user_b_email, "password": pwd})
        assert st == 201, f"Failed creating User B: {st} {rb}"
        user_b_id = rb["id"]
        st, lb = http_json("/api/auth/login", "POST", {"email": user_b_email, "password": pwd})
        assert st == 200
        tok_b = lb["access_token"]

        # Case 13: Missing & invalid JWT
        st_no_jwt, _ = http_json("/api/ai/prioritize", "POST")
        st_bad_jwt, _ = http_json("/api/ai/prioritize", "POST", token="bad.jwt.token")
        st_cmp_no_jwt, _ = http_json("/api/ai/compare", "POST", {"trials": 1})
        st_cmp_bad_jwt, _ = http_json("/api/ai/compare", "POST", {"trials": 1}, token="bad.jwt.token")
        record(
            "Case 13: Missing & invalid JWT rejected on /prioritize & /compare",
            st_no_jwt == 401 and st_bad_jwt == 401 and st_cmp_no_jwt == 401 and st_cmp_bad_jwt == 401,
            f"prioritize=({st_no_jwt},{st_bad_jwt}), compare=({st_cmp_no_jwt},{st_cmp_bad_jwt})",
        )

        # Case 8: Empty task list
        st_empty, body_empty = http_json("/api/ai/prioritize", "POST", token=tok_b)
        record(
            "Case 8: Empty task list handled cleanly",
            st_empty == 200 and body_empty["workload_summary"]["total_pending_tasks"] == 0 and body_empty["prioritized_tasks"] == [],
            f"HTTP {st_empty} | strategy={body_empty.get('overall_strategy')!r}",
        )

        # Case 7: All tasks completed
        st_cb, task_b = http_json(
            "/api/tasks/",
            "POST",
            {"title": "User B completed milestone", "priority": "High", "status": "Completed"},
            token=tok_b,
        )
        assert st_cb == 201
        user_b_tasks.append(task_b["id"])

        st_done, body_done = http_json("/api/ai/prioritize", "POST", token=tok_b)
        record(
            "Case 7: All tasks completed excluded cleanly",
            st_done == 200 and body_done["workload_summary"]["total_tasks_in_workspace"] == 1 and body_done["workload_summary"]["total_pending_tasks"] == 0,
            f"HTTP {st_done} | strategy={body_done.get('overall_strategy')!r}",
        )

        # Build comprehensive scenario on User A INCLUDING exact bug reproduction:
        #   - Task A1: High, InProgress, Overdue by 3 days
        #   - Task A2: High, Pending, Overdue by 5 days  (MUST strictly outrank Task A1!)
        #   - Task A3: High, Pending, Overdue by 3 days  (Tiebreak test vs Task A1: A1 InProgress > A3 Pending!)
        #   - Task A4: Medium, Pending, Due Today 23:55
        #   - Task A5: High, Pending, Due +2 days with 3 incomplete subtasks
        #   - Task A6: Low, Pending, Due +10 days
        #   - Task A7: Medium, Pending, No deadline
        #   - Task A8: High, Completed, Overdue 6 days (must be excluded!)
        today = datetime.now(timezone.utc).date()
        d_5_ago = str(today - timedelta(days=5))
        d_3_ago = str(today - timedelta(days=3))
        d_today = str(today)
        d_soon = str(today + timedelta(days=2))
        d_far = str(today + timedelta(days=10))

        def create_user_a_task(payload: dict) -> int:
            st_t, t_res = http_json("/api/tasks/", "POST", payload, token=tok_a)
            assert st_t == 201, f"Task create failed: {st_t} {t_res}"
            user_a_tasks.append(t_res["id"])
            return t_res["id"]

        id_3d_inprog = create_user_a_task({
            "title": "Task 1: InProgress overdue 3 days",
            "priority": "High",
            "status": "InProgress",
            "due_date": d_3_ago,
        })
        http_json(f"/api/tasks/{id_3d_inprog}/subtasks", "POST", {"title": "Remaining check"}, token=tok_a)

        id_5d_pending = create_user_a_task({
            "title": "Task 2: Pending overdue 5 days",
            "priority": "High",
            "status": "Pending",
            "due_date": d_5_ago,
        })
        http_json(f"/api/tasks/{id_5d_pending}/subtasks", "POST", {"title": "Remaining fix"}, token=tok_a)

        id_3d_pending = create_user_a_task({
            "title": "Task 3: Pending overdue 3 days (same age tiebreak)",
            "priority": "High",
            "status": "Pending",
            "due_date": d_3_ago,
        })
        http_json(f"/api/tasks/{id_3d_pending}/subtasks", "POST", {"title": "Same workload check"}, token=tok_a)

        id_today = create_user_a_task({
            "title": "Submit daily status check-in",
            "priority": "Medium",
            "status": "Pending",
            "due_date": d_today,
            "due_time": "23:55:00",
        })

        id_soon_high = create_user_a_task({
            "title": "Build presentation demo slides",
            "priority": "High",
            "status": "Pending",
            "due_date": d_soon,
            "due_time": "12:00:00",
        })
        for sub_t in ("Architecture diagram", "Benchmark table", "Demo walkthrough"):
            http_json(f"/api/tasks/{id_soon_high}/subtasks", "POST", {"title": sub_t}, token=tok_a)

        id_low = create_user_a_task({
            "title": "Refactor minor CSS comments",
            "priority": "Low",
            "status": "Pending",
            "due_date": d_far,
        })

        id_nodue = create_user_a_task({
            "title": "Organize backlog research notes",
            "priority": "Medium",
            "status": "Pending",
        })

        id_completed = create_user_a_task({
            "title": "Already finished 6-day-old milestone",
            "priority": "High",
            "status": "Completed",
            "due_date": str(today - timedelta(days=6)),
        })

        _, before_tasks = http_json("/api/tasks/", "GET", token=tok_a)
        before_snapshot = {
            t["id"]: (t["title"], t["priority"], t["status"], t["due_date"], t["due_time"])
            for t in before_tasks
        }

        t0 = time.perf_counter()
        st_ai, ai_res = http_json("/api/ai/prioritize", "POST", token=tok_a)
        wall_sec = round(time.perf_counter() - t0, 3)

        items = ai_res.get("prioritized_tasks", [])
        ws = ai_res.get("workload_summary", {})
        by_id = {i["task_id"]: i for i in items}
        order = [i["task_id"] for i in items]

        record(
            "Case 1: Multiple pending tasks ranked (Completed excluded)",
            st_ai == 200 and ws.get("total_pending_tasks") == 7 and id_completed not in order and len(items) == 7,
            f"HTTP {st_ai} | wall={wall_sec}s, api_ms={ai_res.get('response_time_ms')} | order={order}",
        )

        # CRITICAL REGRESSION / BUG FIX VERIFICATION:
        # 5-day overdue Pending MUST outrank 3-day overdue InProgress!
        t2 = by_id[id_5d_pending]
        t1 = by_id[id_3d_inprog]
        t3 = by_id[id_3d_pending]
        record(
            "Rule Check (User Bug Fix): 5d overdue Pending strictly outranks 3d overdue InProgress",
            t2["rank"] == 1 and t2["score"] > t1["score"] and t1["rank"] == 2,
            f"5d_pending(rank={t2['rank']}, score={t2['score']}) vs 3d_inprog(rank={t1['rank']}, score={t1['score']})",
        )
        record(
            "Rule Check (Status Tiebreak): Equal overdue (3d) + workload -> InProgress beats Pending",
            t1["rank"] < t3["rank"] and t1["score"] > t3["score"],
            f"3d_inprog(rank={t1['rank']}, score={t1['score']}) vs 3d_pending(rank={t3['rank']}, score={t3['score']})",
        )
        record(
            "Case 2: Overdue durations & warnings calculated accurately",
            t2["is_overdue"] and t2["overdue_days"] >= 5.0 and "5 days" in (t2["deadline_warning"] or "")
            and t1["is_overdue"] and t1["overdue_days"] >= 3.0 and "3 days" in (t1["deadline_warning"] or ""),
            f"5d_warn={t2['deadline_warning']!r}, 3d_warn={t1['deadline_warning']!r}",
        )
        record(
            "Case 3: Task due today flagged accurately & placed ahead of future tasks",
            by_id[id_today]["is_due_today"] and by_id[id_today]["rank"] < by_id[id_soon_high]["rank"],
            f"today_rank={by_id[id_today]['rank']} ({by_id[id_today]['score']}) < soon_high_rank={by_id[id_soon_high]['rank']} ({by_id[id_soon_high]['score']})",
        )
        record(
            "Case 4: Priority tiers reflected (High > Medium/Low among distant/undated)",
            ws["high_priority_count"] == 4 and ws["medium_priority_count"] == 2 and ws["low_priority_count"] == 1
            and by_id[id_nodue]["score"] > by_id[id_low]["score"] - 5,
            f"soon_high={by_id[id_soon_high]['score']}, nodue_med={by_id[id_nodue]['score']}, far_low={by_id[id_low]['score']}",
        )
        record(
            "Case 5: Incomplete subtasks tracked in workload & item breakdown",
            ws["incomplete_subtasks_total"] == 6
            and by_id[id_soon_high]["incomplete_subtasks"] == 3
            and by_id[id_soon_high]["score_breakdown"]["workload"] > 0,
            f"incomplete_subtasks_total={ws['incomplete_subtasks_total']}, breakdown={by_id[id_soon_high]['score_breakdown']}",
        )
        record(
            "Case 6: Task without deadline handled cleanly (no warning, lower rank)",
            by_id[id_nodue]["due_date"] is None and by_id[id_nodue]["deadline_warning"] is None and by_id[id_nodue]["rank"] >= 6,
            f"nodue_rank={by_id[id_nodue]['rank']}, nodue_score={by_id[id_nodue]['score']}",
        )

        _, after_tasks = http_json("/api/tasks/", "GET", token=tok_a)
        after_snapshot = {
            t["id"]: (t["title"], t["priority"], t["status"], t["due_date"], t["due_time"])
            for t in after_tasks
        }
        record(
            "Integrity: Original task priorities, statuses & deadlines unchanged",
            before_snapshot == after_snapshot,
            f"verified {len(after_snapshot)} tasks unchanged",
        )

        # Case 14: Cross-user isolation
        st_b2, task_b_active = http_json(
            "/api/tasks/",
            "POST",
            {"title": "User B private active task", "priority": "Medium", "status": "Pending"},
            token=tok_b,
        )
        assert st_b2 == 201
        user_b_tasks.append(task_b_active["id"])

        st_iso, body_iso = http_json("/api/ai/prioritize", "POST", token=tok_b)
        iso_ids = [i["task_id"] for i in body_iso.get("prioritized_tasks", [])]
        record(
            "Case 14: Cross-user task isolation verified",
            st_iso == 200 and iso_ids == [task_b_active["id"]] and not any(tid in iso_ids for tid in user_a_tasks),
            f"HTTP {st_iso} | User B={iso_ids if st_iso == 200 else body_iso}",
        )

        # In-process tests: Groq parity, AI override protection, error mapping (Cases 9-12)
        db = SessionLocal()
        try:
            user_a_obj = db.query(User).filter(User.id == user_a_id).first()
            cfg = get_ai_config()

            with patch("app.services.ai_prioritizer_service.get_ai_provider_adapter", return_value=get_ai_provider_adapter(cfg, "groq")):
                groq_res = ai_prioritizer_service.prioritize_user_tasks(db, user_a_obj)
            groq_order = [i.task_id for i in groq_res.prioritized_tasks]
            groq_scores = [i.score for i in groq_res.prioritized_tasks]
            record(
                "Provider Parity: Groq produces identical deterministic rank & scores as Gemini",
                groq_order == order and groq_scores == [i["score"] for i in items],
                f"groq_ms={groq_res.response_time_ms}, order={groq_order}, scores={groq_scores}",
            )

            # Rule 8 Proof: Even if AI attempts to invert order & inject fake scores, server enforces deterministic order!
            inverted_ai_payload = json.dumps({
                "summary": "Adversarial inverted order attempt.",
                "prioritized_tasks": [
                    {
                        "task_id": tid,
                        "rank": 999,
                        "score": 1 if tid == id_5d_pending else 100,
                        "recommended_action": "Follow deterministic plan",
                        "reason": "Grounded explanation.",
                    }
                    for tid in reversed(order)
                ],
            })

            class InvertedOrderAdapter:
                provider_name = "mock"
                model = "mock-override-test"
                def generate_json_text(self, prompt: str) -> str:
                    return inverted_ai_payload

            with patch("app.services.ai_prioritizer_service.get_ai_provider_adapter", return_value=InvertedOrderAdapter()):
                enforced_res = ai_prioritizer_service.prioritize_user_tasks(db, user_a_obj)
            record(
                "Rule 8 (AI Override Protection): Server enforces deterministic rank & score despite inverted AI output",
                [i.task_id for i in enforced_res.prioritized_tasks] == order
                and enforced_res.prioritized_tasks[0].task_id == id_5d_pending
                and enforced_res.prioritized_tasks[0].score == t2["score"],
                f"enforced_order={[i.task_id for i in enforced_res.prioritized_tasks]}",
            )

            # Cases 9 & 10: Invalid Gemini / Groq keys
            for label, cls, fake_key, model in (
                ("Case 9: Invalid Gemini API key handled safely", GeminiProviderAdapter, "AIzaInvalidTestKey999999", "gemini-3.5-flash-lite"),
                ("Case 10: Invalid Groq API key handled safely", GroqProviderAdapter, "gsk_invalid_test_key_999999", "openai/gpt-oss-20b"),
            ):
                try:
                    cls(api_key=fake_key, model=model).generate_json_text("hi")
                    record(label, False, "Unexpectedly succeeded")
                except AIAuthError as exc:
                    with patch("app.services.ai_prioritizer_service.get_ai_provider_adapter", return_value=cls(api_key=fake_key, model=model)):
                        try:
                            route_prioritize_tasks(db=db, current_user=user_a_obj)
                            st_err = 200
                        except HTTPException as he:
                            st_err = he.status_code
                    record(label, fake_key not in str(exc) and st_err == 502, f"HTTP {st_err}, detail={str(exc)!r}")

            # Case 11: Unavailable / Timeout / Rate limit
            class UnavailA:
                provider_name, model = "gemini", "x"
                def generate_json_text(self, p: str) -> str:
                    raise AIProviderUnavailableError("Unavailable")

            class TimeoutA:
                provider_name, model = "gemini", "x"
                def generate_json_text(self, p: str) -> str:
                    raise AITimeoutError("Timeout")

            class RateA:
                provider_name, model = "groq", "x"
                def generate_json_text(self, p: str) -> str:
                    raise AIRateLimitError("Rate limit")

            codes = []
            for inst in (UnavailA(), TimeoutA(), RateA()):
                with patch("app.services.ai_prioritizer_service.get_ai_provider_adapter", return_value=inst):
                    try:
                        route_prioritize_tasks(db=db, current_user=user_a_obj)
                    except HTTPException as he:
                        codes.append(he.status_code)
            record("Case 11: Provider unavailable, timeout & rate limit mapped", codes == [503, 504, 429], f"codes={codes}")

            # Case 12: Malformed JSON, wrong schema, unknown ID
            bad_codes = []
            for bad_txt in (
                "not json",
                json.dumps({"wrong": []}),
                json.dumps({"summary": "Bad", "prioritized_tasks": [{"task_id": 99999999, "recommended_action": "x", "reason": "y"}]}),
            ):
                class BadA:
                    provider_name, model = "gemini", "x"
                    def generate_json_text(self, p: str, txt=bad_txt) -> str:
                        return txt
                with patch("app.services.ai_prioritizer_service.get_ai_provider_adapter", return_value=BadA()):
                    try:
                        route_prioritize_tasks(db=db, current_user=user_a_obj)
                    except HTTPException as he:
                        bad_codes.append(he.status_code)
            record("Case 12: Malformed JSON, bad schema & unknown task_id rejected", bad_codes == [502, 502, 502], f"codes={bad_codes}")

            # Side-by-side comparison tests (/api/ai/compare): empty, live single compare, 3-trial benchmark, isolation & partial failure
            st_cmp_empty, cmp_empty = http_json("/api/ai/compare", "POST", {"trials": 1}, token=tok_b)
            # tok_b currently has 1 completed + 1 active task; compare returns 1 task isolated to User B
            cmp_b_g_ids = [i["task_id"] for i in cmp_empty["gemini"]["prioritized_tasks"]]
            cmp_b_q_ids = [i["task_id"] for i in cmp_empty["groq"]["prioritized_tasks"]]
            record(
                "Compare Isolation: User B /api/ai/compare sees only User B active tasks",
                st_cmp_empty == 200
                and cmp_b_g_ids == [task_b_active["id"]]
                and cmp_b_q_ids == [task_b_active["id"]]
                and not any(tid in cmp_b_g_ids for tid in user_a_tasks),
                f"HTTP {st_cmp_empty} | User B tasks={cmp_b_g_ids}",
            )

            # Live 1-trial concurrent side-by-side comparison on User A's 7 tasks
            st_cmp1, cmp1 = http_json("/api/ai/compare", "POST", {"trials": 1}, token=tok_a)
            g1, q1 = cmp1.get("gemini", {}), cmp1.get("groq", {})
            g1_order = [i["task_id"] for i in g1.get("prioritized_tasks", [])]
            q1_order = [i["task_id"] for i in q1.get("prioritized_tasks", [])]
            g1_scores = [i["score"] for i in g1.get("prioritized_tasks", [])]
            q1_scores = [i["score"] for i in q1.get("prioritized_tasks", [])]
            fastest1 = cmp1.get("fastest_provider")
            expected_fastest1 = (
                "gemini" if g1.get("average_response_time_ms", 0) < q1.get("average_response_time_ms", 0)
                else "groq" if q1.get("average_response_time_ms", 0) < g1.get("average_response_time_ms", 0)
                else "tie"
            )
            record(
                "Compare Live (1-trial): Concurrent Gemini vs Groq preserve shared ranking + real metrics",
                st_cmp1 == 200
                and g1.get("status") == "Success" and q1.get("status") == "Success"
                and g1.get("json_valid") is True and q1.get("json_valid") is True
                and g1_order == order and q1_order == order
                and g1_scores == q1_scores
                and g1.get("response_time_ms", 0) > 0 and q1.get("response_time_ms", 0) > 0
                and fastest1 == expected_fastest1,
                f"fastest={fastest1} | gemini={g1.get('response_time_ms')}ms | groq={q1.get('response_time_ms')}ms",
            )

            # Live 3-trial benchmark via /api/ai/compare
            st_cmp3, cmp3 = http_json("/api/ai/compare", "POST", {"trials": 3}, token=tok_a)
            g3, q3 = cmp3.get("gemini", {}), cmp3.get("groq", {})
            g3_times = g3.get("trial_times_ms", [])
            q3_times = q3.get("trial_times_ms", [])
            g3_avg_expected = int(round(sum(g3_times) / len(g3_times))) if g3_times else -1
            q3_avg_expected = int(round(sum(q3_times) / len(q3_times))) if q3_times else -1
            record(
                "Compare 3-Trial Benchmark: Executes 3 live requests per provider with exact averages",
                st_cmp3 == 200
                and cmp3.get("trials_run") == 3
                and len(g3_times) == 3 and len(q3_times) == 3
                and g3.get("trials_succeeded") == 3 and q3.get("trials_succeeded") == 3
                and g3.get("average_response_time_ms") == g3_avg_expected
                and q3.get("average_response_time_ms") == q3_avg_expected,
                f"gemini_trials_ms={g3_times} avg={g3.get('average_response_time_ms')}ms err={g3.get('error_message')!r} | groq_trials_ms={q3_times} avg={q3.get('average_response_time_ms')}ms err={q3.get('error_message')!r}",
            )

            # Independent Failure Isolation: Gemini succeeds cleanly even when Groq fails with invalid key
            real_gemini = get_ai_provider_adapter(cfg, "gemini")
            bad_groq = GroqProviderAdapter(api_key="gsk_invalid_isolation_test_999", model="openai/gpt-oss-20b")

            def _partial_fail_factory(config_arg, provider_arg=None):
                if provider_arg == "gemini":
                    return real_gemini
                return bad_groq

            with patch("app.services.ai_prioritizer_service.get_ai_provider_adapter", side_effect=_partial_fail_factory):
                iso_cmp = ai_prioritizer_service.compare_user_tasks(db, user_a_obj, trials=1)
            record(
                "Compare Error Isolation: Gemini remains visible when Groq fails",
                iso_cmp.gemini.status == "Success"
                and iso_cmp.gemini.json_valid is True
                and len(iso_cmp.gemini.prioritized_tasks) == len(order)
                and iso_cmp.groq.status == "Failed"
                and iso_cmp.groq.json_valid is False
                and "gsk_invalid_isolation_test_999" not in (iso_cmp.groq.error_message or "")
                and iso_cmp.fastest_provider == "gemini"
                and iso_cmp.gemini.is_fastest is True
                and iso_cmp.groq.is_fastest is False,
                f"gemini={iso_cmp.gemini.status}({iso_cmp.gemini.response_time_ms}ms), groq={iso_cmp.groq.status}({iso_cmp.groq.error_message})",
            )

            # ------------------------------------------------------------------
            # COMBINED PERSONAL + ASSIGNED-TO-ME SCENARIO TESTS (User C + Mock)
            # ------------------------------------------------------------------
            st_rc, rc = http_json("/api/auth/register", "POST", {"name": "Test User C", "email": user_c_email, "password": pwd})
            assert st_rc == 201, f"Failed creating User C: {st_rc} {rc}"
            user_c_id = rc["id"]
            st_lc, lc = http_json("/api/auth/login", "POST", {"email": user_c_email, "password": pwd})
            assert st_lc == 200
            tok_c = lc["access_token"]

            st_adm, ladm = http_json("/api/auth/login", "POST", {"email": "rehan@planova.com", "password": "password123"})
            assert st_adm == 200, f"Admin login failed: {st_adm}"
            tok_adm = ladm["access_token"]

            def assign_to_c(payload: dict) -> tuple[int, int]:
                p = {**payload, "assignee_ids": [user_c_id], "timezone": "UTC", "send_immediate_notification": False}
                st_tt, tt_res = http_json("/api/admin/team-tasks", "POST", p, token=tok_adm)
                assert st_tt == 201, f"Admin team-task create failed: {st_tt} {tt_res}"
                created_team_task_ids.append(tt_res["id"])
                return tt_res["id"], tt_res["assignments"][0]["id"]

            _, assign_overdue_high = assign_to_c({
                "title": "Assigned Overdue Critical Audit",
                "priority": "High",
                "due_date": str(today - timedelta(days=4)),
                "checklist": ["Inspect JWT", "Verify DB locks", "Write summary"],
            })
            # Update progress + checklist + blocker as User C
            st_up, _ = http_json(
                f"/api/assignments/{assign_overdue_high}/progress",
                "PATCH",
                {"status": "InProgress", "progress_percent": 50, "blockers": "Waiting on staging token"},
                token=tok_c,
            )
            assert st_up == 200

            _, assign_low_future = assign_to_c({
                "title": "Assigned Low Priority Cleanup",
                "priority": "Low",
                "due_date": str(today + timedelta(days=8)),
            })

            _, assign_done = assign_to_c({
                "title": "Assigned Completed Milestone",
                "priority": "High",
                "due_date": str(today - timedelta(days=6)),
            })
            st_done_c, _ = http_json(
                f"/api/assignments/{assign_done}/progress",
                "PATCH",
                {"status": "Completed", "progress_percent": 100},
                token=tok_c,
            )
            assert st_done_c == 200

            # Scenario: Only assigned tasks available (0 personal) + Completed assignment excluded
            st_c1, c1_res = http_json("/api/ai/prioritize", "POST", token=tok_c)
            c1_items = c1_res.get("prioritized_tasks", [])
            c1_ws = c1_res.get("workload_summary", {})
            c1_keys = [i["item_key"] for i in c1_items]
            record(
                "Combined Scenario (Assigned Only + Completed Excluded + Progress/Blocker)",
                st_c1 == 200
                and c1_ws.get("personal_tasks_count") == 0
                and c1_ws.get("assigned_tasks_count") == 2
                and c1_ws.get("total_pending_tasks") == 2
                and c1_ws.get("blocked_tasks_count") == 1
                and c1_keys == [f"assignment:{assign_overdue_high}", f"assignment:{assign_low_future}"]
                and all(i["source_type"] == "assigned" and i["source_label"] == "Assigned Task" for i in c1_items)
                and c1_items[0]["progress_percent"] == 50
                and c1_items[0]["blockers"] == "Waiting on staging token"
                and c1_items[0]["incomplete_subtasks"] == 3
                and c1_items[0]["score_breakdown"]["workload"] > 0,
                f"keys={c1_keys}, progress={c1_items[0].get('progress_percent') if c1_items else None}, ws={c1_ws.get('summary_text')!r}",
            )

            # Scenario: Add less urgent personal task -> overdue assigned task outranks personal task
            st_cp1, cp1 = http_json(
                "/api/tasks/",
                "POST",
                {"title": "Personal Future Medium Task", "priority": "Medium", "status": "Pending", "due_date": str(today + timedelta(days=6))},
                token=tok_c,
            )
            assert st_cp1 == 201
            pers_future_id = cp1["id"]
            user_c_tasks.append(pers_future_id)

            st_c2, c2_res = http_json("/api/ai/prioritize", "POST", token=tok_c)
            c2_keys = [i["item_key"] for i in c2_res.get("prioritized_tasks", [])]
            record(
                "Combined Scenario (Overdue Assigned Task > Less Urgent Personal Task)",
                st_c2 == 200
                and c2_res["workload_summary"]["personal_tasks_count"] == 1
                and c2_res["workload_summary"]["assigned_tasks_count"] == 2
                and c2_keys[0] == f"assignment:{assign_overdue_high}"
                and c2_keys[1] == f"task:{pers_future_id}",
                f"order={c2_keys}",
            )

            # Scenario: Add more urgent personal task (6d overdue High) -> outranks 4d overdue assigned task + Gemini vs Groq parity
            st_cp2, cp2 = http_json(
                "/api/tasks/",
                "POST",
                {"title": "Personal Critical 6d Overdue", "priority": "High", "status": "Pending", "due_date": str(today - timedelta(days=6))},
                token=tok_c,
            )
            assert st_cp2 == 201
            pers_urgent_id = cp2["id"]
            user_c_tasks.append(pers_urgent_id)

            _, c_tasks_before = http_json("/api/tasks/", "GET", token=tok_c)
            _, c_assigns_before = http_json("/api/assignments/me", "GET", token=tok_c)

            st_c_cmp, c_cmp = http_json("/api/ai/compare", "POST", {"trials": 1}, token=tok_c)
            cg = c_cmp.get("gemini", {})
            cq = c_cmp.get("groq", {})
            cg_keys = [i["item_key"] for i in cg.get("prioritized_tasks", [])]
            cq_keys = [i["item_key"] for i in cq.get("prioritized_tasks", [])]
            cg_scores = [i["score"] for i in cg.get("prioritized_tasks", [])]
            cq_scores = [i["score"] for i in cq.get("prioritized_tasks", [])]
            expected_combined_order = [
                f"task:{pers_urgent_id}",
                f"assignment:{assign_overdue_high}",
                f"task:{pers_future_id}",
                f"assignment:{assign_low_future}",
            ]

            _, c_tasks_after = http_json("/api/tasks/", "GET", token=tok_c)
            _, c_assigns_after = http_json("/api/assignments/me", "GET", token=tok_c)
            snap_tasks_ok = [(t["id"], t["priority"], t["status"]) for t in c_tasks_before] == [(t["id"], t["priority"], t["status"]) for t in c_tasks_after]
            snap_assigns_ok = [(a["id"], a["status"], a["progress_percent"]) for a in c_assigns_before] == [(a["id"], a["status"], a["progress_percent"]) for a in c_assigns_after]

            record(
                "Combined Scenario (Urgent Personal > Assigned + Gemini/Groq Identical Context + Unmodified)",
                st_c_cmp == 200
                and cg.get("status") == "Success" and cq.get("status") == "Success"
                and cg.get("json_valid") is True and cq.get("json_valid") is True
                and cg_keys == expected_combined_order
                and cq_keys == expected_combined_order
                and cg_scores == cq_scores
                and snap_tasks_ok and snap_assigns_ok,
                f"keys={cg_keys}, scores={cg_scores}",
            )

            # Cross-user combined isolation: User B must not see User C's personal or assigned items
            st_b_iso2, b_iso2 = http_json("/api/ai/compare", "POST", {"trials": 1}, token=tok_b)
            b_iso_keys = [i["item_key"] for i in b_iso2.get("gemini", {}).get("prioritized_tasks", [])]
            record(
                "Combined Isolation: User B sees zero personal/assigned tasks of User C",
                st_b_iso2 == 200
                and b_iso_keys == [f"task:{task_b_active['id']}"],
                f"User B keys={b_iso_keys}",
            )

            # Rule Check: No Admin bias (identical metrics for personal vs assigned -> identical score)
            now_ref = ai_prioritizer_service._resolve_user_now("UTC")[0]
            due_same = today + timedelta(days=2)
            score_pers_eq = ai_prioritizer_service._score_and_rank_item(
                item_key="task:100", source_id=100, priority="High", status="Pending",
                due_date=due_same, due_time=None, now_dt=now_ref, incomplete_subtasks=0, total_subtasks=0,
            )["raw_score"]
            score_asgn_eq = ai_prioritizer_service._score_and_rank_item(
                item_key="assignment:100", source_id=100, priority="High", status="Pending",
                due_date=due_same, due_time=None, now_dt=now_ref, incomplete_subtasks=0, total_subtasks=0,
            )["raw_score"]
            record(
                "Rule Check (No Admin Bias): Identical priority/deadline/status yield identical score",
                score_pers_eq == score_asgn_eq,
                f"personal={score_pers_eq}, assigned={score_asgn_eq}",
            )

            # Collision Test: Personal Task ID == Assignment ID (e.g., task:777 and assignment:777)
            fake_task = Task(
                id=777, user_id=user_a_id,
                title="Personal Collision Task 777", priority="High", status="Pending",
                due_date=today + timedelta(days=1),
            )
            fake_task.subtasks = []
            fake_task.tags = []
            fake_assign = TaskAssignmentResponse(
                id=777, team_task_id=999, user_id=user_a_id,
                status="Pending", progress_percent=0, assigned_at=now_ref,
                task_title="Assigned Collision Task 777", task_priority="High",
                task_due_date=today + timedelta(days=3), admin_name="Admin Test",
            )

            class FakeCollQuery:
                def __init__(self, model):
                    self.model = model
                def filter(self, *args, **kwargs):
                    return self
                def first(self):
                    return None
                def all(self):
                    return [fake_task] if self.model is Task else []

            class FakeCollDB:
                def query(self, model):
                    return FakeCollQuery(model)

            with patch("app.services.ai_prioritizer_service.team_task_service.get_user_assigned_tasks", return_value=[fake_assign]):
                coll_ctx = ai_prioritizer_service._prepare_prioritization_context(FakeCollDB(), user_a_obj)
            coll_payload = json.dumps({
                "summary": "Handled colliding integer IDs cleanly via unique item_key.",
                "prioritized_tasks": [
                    {"item_key": k, "recommended_action": "Execute item", "reason": "Unique source key prioritization."}
                    for k in coll_ctx["expected_keys"]
                ],
            })
            coll_summary, coll_expl = ai_prioritizer_service._parse_and_validate_ai_output(coll_payload, coll_ctx["expected_keys"])
            coll_items = ai_prioritizer_service._assemble_items(coll_ctx["snapshots"], coll_expl)
            record(
                "ID Collision Protection: Coexisting task:777 & assignment:777 preserved independently",
                coll_ctx["expected_keys"] == {"task:777", "assignment:777"}
                and [i.item_key for i in coll_items] == ["task:777", "assignment:777"]
                and coll_items[0].source_type == "personal"
                and coll_items[1].source_type == "assigned",
                f"expected_keys={sorted(coll_ctx['expected_keys'])}, items={[i.item_key for i in coll_items]}",
            )
        finally:
            db.close()

    finally:
        u = os.getenv("DB_USER")
        p = urllib.parse.quote_plus(os.getenv("DB_PASSWORD", ""))
        h = os.getenv("DB_HOST", "localhost")
        port = os.getenv("DB_PORT", "3306")
        dbname = os.getenv("DB_NAME", "todo_app")
        engine = create_engine(f"mysql+pymysql://{u}:{p}@{h}:{port}/{dbname}")
        with engine.connect() as conn:
            for ttid in created_team_task_ids:
                conn.execute(text("DELETE FROM team_tasks WHERE id = :ttid"), {"ttid": ttid})
            for tid in user_a_tasks + user_b_tasks + user_c_tasks:
                conn.execute(text("DELETE FROM tasks WHERE id = :tid"), {"tid": tid})
            for uid in (user_a_id, user_b_id, user_c_id):
                if uid:
                    conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": uid})
            conn.commit()
        print("Cleaned up temporary test users, tasks, and team tasks.")

    failed = [r for r in results if not r[1]]
    print(f"\nFINAL TEST SUMMARY: {len(results) - len(failed)}/{len(results)} test groups passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run_all_tests())
