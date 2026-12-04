# Planova T-004 — Test Report & Verification Evidence

> **Author:** Nitish Banshilal Gupta (Group 5 Leader)  
> *(Note: Nilam's assigned QA artifacts — `test_t004_e2e.py`, `docs/T004_TEST_REPORT.md`, and `docs/T004_USER_GUIDE.md` — had not been delivered prior to release packaging. All verification runs and this report were executed and authored independently by Group 5 Leader Nitish Banshilal Gupta.)*

---

## 1. Environment & Isolation Summary
- **Integration Branch Verified:** `feat/t004-final-integration`
- **Verified Local Database Engine:** **MariaDB `10.4.32-MariaDB`** (InnoDB storage engine, `utf8mb4_unicode_ci`)
- **Dedicated Disposable Test Databases:** Local `planova_t004_test` (backend/API suites) and isolated empty `planova_t004_e2e_test` (final manual UX live E2E verification, preserving `planova_t004_test` accounts/data untouched; `22` schema tables verified at migration `v9_task_review_system`)
- **Untouched Databases & Env Checksums:**
  - `todo_app` (`users=26, tasks=29`) — preserved untouched across all runs
  - `todo_app_test` (`users=113, tasks=184`) — preserved untouched across all runs
  - `fastapi-backend/.env` (SHA-256 prefix `3e9ce3845f3c5202`, TiDB Cloud) — preserved untouched
  - `fastapi-backend/.env.test` (SHA-256 prefix `3ea09d360ad69411`) — restored byte-for-byte after temporary MariaDB test runs
- **Cloud / Production Status:** TiDB Cloud, Oracle MySQL 8, Render, and Vercel were **not** tested with `v9` or modified.

---

## 2. Verification Matrix by Execution Mode

### A. Database Safety Guard Unit Tests (Isolated Mocks)
| Suite | Command | Scope & Conditions | Result |
|---|---|---|---|
| E2E Database Safeguards | `python frontend/scripts/test_t004_e2e_safety.py` | Unittest suite mocking `pymysql` / `app.services.auth_service` + OS `_RunLock` | **8/8 OK** (`0.157s`) |

**Verified Cases:** Refusal before `connect()` without `--allow-disposable-db` / `T004_E2E_ALLOW_DISPOSABLE_DB=1`; refusal of TiDB host, non-local host, port `4000`, `DB_SSL=true`, `todo_app`, `todo_app_test`, and non-`planova_t004_*test` names; cleanup refusal without hex `run_id` or on `SELECT DATABASE()` mismatch; seed refusal when unrelated user emails exist; atomic rollback + `<REDACTED>` secret scrubbing on partial seed crash; concurrent run lock (`BLOCKED_CONCURRENT_RUN`); strict `run_id`-scoped `DELETE` cleanup preserving foreign runs.

---

### B. Real MariaDB 10.4.32 InnoDB Backend Suites (`planova_t004_test`)
*(Executed in Phase 3 & Phase 4 with `.env.test` temporarily targeting `planova_t004_test` and `T004_DISPOSABLE_TEST_DB=1`, restored identically afterward; no backend source code changed since Phase 2B.3A.)*

| Suite | Command | Mode / Conditions | Result |
|---|---|---|---|
| Shared Foundation | `python scripts/test_t004_foundation.py` | Unit / Schema + serializer + notification helpers (`RecordingSession`) | **PASS** (`T004_FOUNDATION_BACKEND_TESTS_PASSED`) |
| Schema & ORM | `python scripts/test_t004_schema.py --env .env.test` | Real `MariaDB 10.4.32-MariaDB` InnoDB; rolled-back ORM constraint tests | **PASS** (`22` tables verified, `T004_SCHEMA_VERIFICATION_PASSED`) |
| User Review API & Concurrency | `RUN_MYSQL_T004_TESTS=1 python scripts/test_t004_user_api.py` | Real MariaDB InnoDB (`planova_t004_test`) + `ThreadPoolExecutor` concurrency | **12/12 OK** (`0` failed, `0` skipped) |
| Admin Review API & Concurrency | `RUN_MYSQL_T004_TESTS=1 python scripts/test_t004_admin_api.py` | Real MariaDB InnoDB (`planova_t004_test`) + multi-connection `SELECT ... FOR UPDATE` | **16/16 OK** (`0` failed, `0` skipped) |
| Regression: Recurring Tasks | `python scripts/test_phase1_recurrence.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |
| Regression: Trash & Restore | `python scripts/test_phase2_trash.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |
| Regression: Habit Tracker | `python scripts/test_phase3_habits.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |
| Regression: Reminders | `python scripts/test_phase4_reminders.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |
| Regression: Bulk Actions | `python scripts/test_phase5_bulk.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |
| Regression: Dependencies | `python scripts/test_phase6_dependencies.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |
| Regression: Step 7 Integrated | `python scripts/test_regression_suite.py` | Real MariaDB InnoDB (`planova_t004_test`) via `TestClient` | **PASS** |

---

### C. Genuine Concurrency Results
- **Concurrent Initial Submission (`test_06a_genuine_concurrent_initial_submissions_single_winner`):** Parallel threads under InnoDB Barrier produced exactly one `201 Created` (`attempt_number=1`), one `409 Conflict`, one `task_review_submissions` row, and one deduplicated submission notification.
- **Concurrent Resubmission (`test_06b_genuine_concurrent_resubmissions_single_winner`):** Parallel resubmissions on a `changes_requested` target yielded exactly one `201 Created` (`attempt_number=2`) and one `409 Conflict`.
- **Concurrent Admin Decision (`test_t004_admin_api.py`):** Multi-connection `SELECT ... FOR UPDATE` race against MariaDB InnoDB yielded one `200 OK` and one `409 Conflict` with exactly one `task_review_feedback` row and one decision notification.

---

### D. Live Non-Mocked Browser Workflows (`verify_t004_live_e2e.py`)
- **Command:** `T004_E2E_ALLOW_DISPOSABLE_DB=1 T004_E2E_DB_NAME=planova_t004_e2e_test python frontend/scripts/verify_t004_live_e2e.py --allow-disposable-db`
- **Result:** **PASS** (`PHASE3_LIVE_E2E_ALL_GATES_PASSED`, `LIVE_BACKEND_9_ROUTES_OK`, `LIVE_FRONTEND_READY`, `ENV_AND_DISPOSABLE_DB_CLEANUP_VERIFIED`)
- **Real Stack Covered:** Live Uvicorn API connected strictly to disposable `planova_t004_e2e_test` (MariaDB InnoDB, leaving `planova_t004_test` manual test accounts untouched), live Vite dev server (`VITE_API_URL` configured dynamically), Chromium via Playwright, synthetic `@example.com` accounts (`user_a`, `user_b`, `admin_a`, `admin_b`), and bottom-up FK `run_id`-scoped cleanup.
- **Verified User/Admin Workflows (Real API + DB + Final UX Checks):**
  1. Personal task completion (authoritative `getStatuses` lookup before enabling banner CTA, no auto-submit) -> `Submit for review` (`Attempt #1`, double-click guard) -> `Pending review`.
  2. Recurring occurrence completion banner in `TaskWorkspace` -> authoritative lookup submits unsubmitted occurrence #1, blocks `pending_review`, `approved`, `rejected`, `unknown` (`{"items":[]}`), and network `500` error, and enables `Resubmit occurrence` on `changes_requested`.
  3. Admin notification deep-link -> KPI filter button toggles (`aria-pressed` across 4 cards) -> `Request Changes` with required feedback comments -> **Next Pending** button advances cleanly to the next pending item.
  4. User decision notification deep-link -> `ReviewHistoryModal` & `MyReviews` source eligibility checks: reopening or trashing `personal_title` removes invalid Resubmit actions and renders clear inline guidance (with backend `POST /api/reviews/submit` returning authoritative HTTP `409`), while restoring/re-completing re-enables direct `Resubmit for review` (`Attempt #2`).
  5. Admin approval of `Attempt #2`, recurring occurrence, and completed `100%` team assignment.
  6. Assignment checklist persistence, bidirectional progress synchronization (`90% InProgress` <-> `100% Completed`), `<100%` submission block, and Admin Review Detail snapshot checklist rendering (`Done` / `Finish implementation`).
  7. User `My Tasks` `Approved` badge + `My Reviews` preserved `Attempt #2` & `Attempt #1` history + safe `https://` evidence link.
  8. Rejection candidate inline `Confirm Reject` flow + terminal `Rejected` restriction hiding Submit/Resubmit actions.
  9. Recurring occurrence isolated submission inside `TaskHistoryModal` (filter reset to `all` on open; dialog closes cleanly before centralized submit modal opens).
  10. Normal user `Task Reviews` sidebar exclusion + direct `GET /api/admin/reviews` HTTP `403 Forbidden`; assignment-specific admin authorization hiding Admin A's assignment from Admin B + `403`/`404` on detail API.
  11. Unsafe `javascript:` URL blocked client-side; legacy reminder notification opens task editor and legacy `team_assignment` notification marks read without triggering review navigation; account switching (`user_b`) isolates private reviews; out-of-range `/api/reviews/me?page=99` returns graceful empty page.
- **Targeted Playwright Route Intercepts (Deterministic Fault Injection on Live Stack):**
  - `POST /api/reviews/statuses` returning `{"items":[]}` -> confirmed unknown (`latest === undefined`) renders `"Review status unavailable"` and keeps `Submit for review` disabled; `Retry` restores live statuses.
  - `POST /api/reviews/statuses` network abort -> confirmed `Retry` error recovery.
  - `GET /api/reviews/me*` paused during `.navbar-btn-logout` -> confirmed clean in-flight cancellation without leaked state.
  - `POST /api/reviews/submit` returning HTTP `409` -> confirmed conflict recovery banner + `"Close and refresh status"` CTA.
- **Viewports & Themes Verified in Live E2E (Not Claimed Outside Listed Screens):**
  - `1440x900` Light: `My Tasks` ([`01-user-tasks-desktop-light.png`](verification/t004-phase3/01-user-tasks-desktop-light.png))
  - `1440x900` Dark: `Task Reviews` ([`02-admin-reviews-desktop-dark.png`](verification/t004-phase3/02-admin-reviews-desktop-dark.png))
  - `1024x768` Dark: `Task Reviews`
  - `768x1024` Light: `Task Reviews` ([`04-admin-reviews-tablet-light.png`](verification/t004-phase3/04-admin-reviews-tablet-light.png))
  - `390x844` Dark: `My Reviews` ([`03-my-reviews-mobile-dark.png`](verification/t004-phase3/03-my-reviews-mobile-dark.png)) & open `NotificationBell` dropdown ([`05-mobile-navbar-notifications-dark.png`](verification/t004-phase3/05-mobile-navbar-notifications-dark.png)) with full-page `document.documentElement.scrollWidth <= window.innerWidth + 1` passing.

---

### E. Mocked Frontend, Static TypeScript & Build Gates
| Check | Command | Scope / Conditions | Result |
|---|---|---|---|
| Admin UI Mocked Suite | `node frontend/scripts/verify_t004_admin_ui.mjs` | CDP against Vite harness + mocked admin routes (pagination, filters, stale discard, 409 refresh, Escape/focus trap, light/dark/mobile) | **23/23 PASS** (+6 screenshots) |
| Phase 2A.1 Frontend Suite | `python frontend/scripts/test_t004_phase2a.py <app_url>` | `reviewNavigation` (24 cases), `useReviewStatuses` edge cases, `NotificationBell` & `NotificationToast` isolation | **PASS** (`T004_PHASE2A1_FRONTEND_SUITE_PASSED`) |
| TypeScript App Check | `npx tsc -p tsconfig.app.json --noEmit` | Strict TS compilation of frontend `src/` | **PASS** (exit `0`) |
| TypeScript Node Check | `npx tsc -p tsconfig.node.json --noEmit` | Strict TS compilation of Vite/Node configs | **PASS** (exit `0`) |
| Production Bundle | `npm run build` | `vite v8.3.8` (`181 modules transformed`, `758.05 kB` JS / `196.24 kB` gzip) | **PASS** (exit `0`) |
| Git Hygiene | `git diff --check` | Whitespace & conflict marker check | **PASS** (exit `0`) |

---

## 3. Known Limitations
1. **Pending Teammate QA Files:** `fastapi-backend/tests/test_t004_e2e.py`, `docs/T004_TEST_REPORT.md` (teammate draft), and `docs/T004_USER_GUIDE.md` (teammate draft) were not delivered by Nilam prior to Phase 4 packaging; leader-authored QA suites and docs fill those gates.
2. **Engine Scope:** Automated database & E2E verification used local **MariaDB 10.4.32-MariaDB InnoDB** (`planova_t004_test` and isolated `planova_t004_e2e_test`). Migration `v9` has **not** been executed against TiDB Cloud or Oracle MySQL 8.
3. **Fault-Injection Intercepts:** Transient network failure, missing status map key (`{"items":[]}`), mid-request logout abort, recurring occurrence `pending_review`/`approved`/`rejected`/`changes_requested`/`error`/`unknown` completion-banner states, and submission `409` banner recovery in `verify_t004_live_e2e.py` use targeted Playwright route intercepts alongside the live FastAPI server.
4. **Compact Mobile Icon Targets (`<= 640px`):** `.mobile-toggle-btn`, `.navbar-btn-add`, `.navbar-btn-theme`, and `.navbar-btn-logout` use `40x40px` minimum hit targets with `sr-only` text under `<= 640px` to preserve single-row `390px` fit without wrapping.
5. **Non-Blocking Vite Advisory:** `npm run build` reports the pre-existing bundle size warning (`dist/assets/index-*.js` ~`758.05 kB` > `500 kB` threshold).
