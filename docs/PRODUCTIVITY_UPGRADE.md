# Planova — Productivity Upgrade Guide (v2–v8)

This guide documents the **8 Advanced Productivity Improvements** integrated onto the Task 2 **Planova** baseline on branch `feature/productivity-upgrade` (cleanly separated from individual T-003 AI integrations and free of any AI API key requirements).

---

## 1. Included Features

1. **Recurring Tasks** — Configurable repetition (`daily`, `weekdays`, `weekends`, `weekly`, `custom_days`, `monthly`, `yearly`, `custom_interval`) with explicit IANA timezone support (`Asia/Kolkata`, `UTC`, etc.) and 3-scope editing (`this_occurrence`, `this_and_future`, `entire_series`).
2. **Daily Completion History** — Per-occurrence history tracking (`task_occurrences`), independent per-occurrence subtask checklists (`task_occurrence_subtask_states`), completion rate, and current/longest streaks (`TaskHistoryModal.tsx`).
3. **Skip, Pause & Reschedule** — Individual occurrence skipping (`Skipped` is streak-neutral and excluded from the completion-rate denominator), single-occurrence rescheduling, and rule pause/resume without corrupting historical logs.
4. **Trash & Restore** — 30-day soft delete (`deleted_at`, `deleted_by`, `purge_after`) across tasks and individual recurring occurrences, immediate Undo banner, universal `deleted_at IS NULL` query filtering, bulk restore, and authorized permanent purge (`TrashView.tsx`).
5. **Dedicated Habit Tracker** — Separate `habits` and `habit_logs` tables supporting boolean check-ins and quantitative daily targets with immutable `target_value_snapshot` logs, flexible weekly quotas, rest-day-safe streaks, and monthly calendars (`HabitTrackerView.tsx`).
6. **Improved Reminder System** — Multi-reminders per task/habit, deadline presets (`at_time`, `10_min_before`, `30_min_before`, `1_hour_before`, `1_day_before`), snooze (`5m`–`1h`), recurring reminder chaining, canonical UTC normalization, atomic `UPDATE` claim + `dedup_key` concurrency deduplication, quick create-mode preset selector, and synced 15s + focus/visibility polling (`NotificationBell.tsx` + `NotificationToast.tsx`).
7. **Bulk Task Actions** — Multi-select checkboxes (`Select All Visible`, filter-change auto-clear) and floating sticky bulk toolbar supporting up to 50 tasks per call across 10 actions (`complete`, `pending`, `in_progress`, `set_priority`, `set_category`, `add_tags`, `remove_tags`, `reschedule`, `trash`, `restore`) with per-task ownership validation (`POST /api/tasks/bulk`).
8. **Task Dependencies** — Directed prerequisite links (`task_dependencies`) with per-user `WITH FOR UPDATE` lock + BFS cycle detection (`_detect_cycle_bfs`), `Blocked` card badges, HTTP `409 Conflict` completion guard with explicit audited `force_override`, and Trash/Restore link preservation.

**Included Core Fixes & Refinements:**
- **Profile & Password Editing (`PATCH /api/auth/me`):** Authenticated users can update their name, email, and password in **Settings → User Account** (Argon2id current-password check required for email/password changes).
- **Inline Subtask Quick-Toggle:** Clicking the `completed/total` pill on any task card expands its subtasks inline for direct check-off.
- **UI & TypeScript Cleanups:** Replaced emoji characters with consistent monochrome SVG icons (`Icons.tsx`), fixed `AuthView` error banner SVG sizing, added Vite `/api` proxy support (`vite.config.ts`), and resolved `tsc` diagnostics across `tsconfig.app.json`, `tsconfig.node.json`, and components.

---

## 2. Architecture & Data Integrity Policies

- **No AI Dependency:** All 8 features, backend routers, tests, and frontend builds operate without `GEMINI_API_KEY`, `GROQ_API_KEY`, or `requests`.
- **Database Compatibility (`MySQL 8.0+`, `MariaDB 10.4+`, `TiDB Cloud`):**
  - Migrations `v4`–`v8` avoid MySQL-unsupported `ADD COLUMN IF NOT EXISTS` syntax.
  - Both `fastapi-backend/scripts/init_cloud_db.py` and `fastapi-backend/scripts/run_migrations.py` execute SQL statements idempotently (safely skipping duplicate columns/keys/tables) and record completed stages in `schema_migrations`.
  - Existing `users`, `categories`, `tasks`, `subtasks`, `tags`, `team_tasks`, `task_assignments`, `assignment_discussions`, `reminders`, `notifications`, `task_activity_logs`, and `user_preferences` rows are preserved untouched.
- **Timezone Safety:** Backend installs `tzdata>=2024.1` so Python `zoneinfo` resolves all IANA timezones reliably on Windows as well as Linux.

---

## 3. Database Migrations (`v4`–`v8`) & Rollbacks

| Stage | Migration Script | Changes Applied | Rollback Script |
|---|---|---|---|
| `v2` | `database/migrations/v2_step7_smart_productivity.sql` | Subtasks, tags, reminders, notifications, activity logs, preferences | — |
| `v3` | `database/migrations/v3_team_collaboration.sql` | Team tasks, team assignments, assignment discussions | — |
| `v4` | `database/migrations/v4_phase1_recurring_tasks.sql` | `task_recurrence_rules`, `task_occurrences`, `task_occurrence_subtask_states`, recurring task columns | `database/rollbacks/v4_rollback_recurring_tasks.sql` |
| `v5` | `database/migrations/v5_phase2_trash_restore.sql` | `deleted_at`, `deleted_by`, `purge_after` on `tasks` and `task_occurrences` | `database/rollbacks/v5_rollback_trash_restore.sql` |
| `v6` | `database/migrations/v6_phase3_habit_tracker.sql` | `habits` and `habit_logs` tables | `database/rollbacks/v6_rollback_habit_tracker.sql` |
| `v7` | `database/migrations/v7_phase4_improved_reminders.sql` | Multi-reminder presets, snooze fields, habit/occurrence links, `notifications.dedup_key` | `database/rollbacks/v7_rollback_improved_reminders.sql` |
| `v8` | `database/migrations/v8_phase6_task_dependencies.sql` | `task_dependencies` edge table & indexes | `database/rollbacks/v8_rollback_task_dependencies.sql` |

### Applying Migrations Safely

> **Important:** Do **not** drop or reset existing databases. Back up any shared/cloud database and test against an isolated local database first before migrating production/TiDB Cloud.

```powershell
cd fastapi-backend
.\venv\Scripts\Activate.ps1
python scripts/init_cloud_db.py --env .env
```

Or using `run_migrations.py` directly against `fastapi-backend/.env`:

```powershell
cd fastapi-backend
.\venv\Scripts\python.exe scripts/run_migrations.py
```

---

## 4. Known Limitations

1. **Free-Tier Reminder Delivery:** Reminder catch-up runs when the user has Planova open (15s poll, `focus`, and `visibilitychange`). True closed-browser push delivery requires Web Push (Service Worker + VAPID keys) and an always-on scheduler worker.
2. **UI E2E Scope:** Automated verification covers backend API/unit/concurrency integration suites (`test_phase1_recurrence.py`–`test_phase6_dependencies.py`, `test_regression_suite.py`), `tsc --noEmit`, and `vite build`; interactive UI flows should be spot-checked in a browser after upgrading.

---

## 5. Teammate Upgrade & Setup Guide (Windows PowerShell)

Use the scenario below that matches your current local repository state after `feature/productivity-upgrade` is merged into `main`.

### Scenario A — Existing Local Repository with Clean Working Tree

```powershell
# 1. Inspect current status and remotes
cd <your-planova-folder>
git status
git branch
git remote -v

# 2. Fetch latest common repository changes and switch to main
git fetch origin
git checkout main
git pull origin main

# 3. Install updated backend Python dependencies (adds tzdata & httpx)
cd fastapi-backend
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 4. Verify your local fastapi-backend\.env still has DB_* and JWT_SECRET_KEY (never overwrite your .env)
# Compare keys with .env.example if needed

# 5. Apply incremental migrations v4-v8 (preserves existing data)
python scripts/init_cloud_db.py --env .env

# 6. Install frontend dependencies
cd ..\frontend
npm install

# 7. Start backend (Terminal 1) and frontend (Terminal 2)
# Terminal 1 (from fastapi-backend with venv active):
# uvicorn main:app --reload --host 127.0.0.1 --port 8000
# Terminal 2 (from frontend):
# npm run dev
```

### Scenario B — Existing Local Repository with Uncommitted Changes (e.g., Individual T-003 AI Work)

Never run `git reset --hard` or discard your T-003 work. Preserve it first on a dedicated branch or stash:

```powershell
cd <your-planova-folder>
git status

# Option 1 (Recommended): Save your current uncommitted work on a safe local branch
git checkout -b backup/my-task3-ai-work
git add -A
git commit -m "wip: preserve local T-003 work before syncing productivity main"

# Now switch to main and pull the upgraded baseline cleanly
git checkout main
git fetch origin
git pull origin main

# Install backend dependencies & run migrations v4-v8
cd fastapi-backend
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/init_cloud_db.py --env .env
cd ..\frontend
npm install
```

*(Option 2 if you prefer `git stash`: run `git stash push -u -m "my-t003-work"`, then pull `main`, and keep your stash safely archived via `git stash list`.)*

### Scenario C — Fresh Installation

```powershell
# Prerequisites: Git, Node.js 18+, npm 9+, Python 3.10+, MySQL 8.0+ / MariaDB 10.4+

# 1. Clone common Group 5 repository
git clone https://github.com/NitishAwesome/todo-app-project-5.git
cd todo-app-project-5

# 2. Create MySQL database (preserving UTF-8)
# Run in MySQL client:
# CREATE DATABASE IF NOT EXISTS todo_app CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

# 3. Configure backend virtual environment & dependencies
cd fastapi-backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 4. Create backend .env from template and fill DB_USER, DB_PASSWORD, DB_NAME, JWT_SECRET_KEY (32+ chars)
Copy-Item .env.example .env
notepad .env

# 5. Initialize all 20 tables (schema.sql + v2-v8)
python scripts/init_cloud_db.py --env .env

# 6. Install frontend dependencies & configure frontend .env
cd ..\frontend
npm install
Copy-Item .env.example .env

# 7. Start Backend (Terminal 1 from fastapi-backend):
# .\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
# 8. Start Frontend (Terminal 2 from frontend):
# npm run dev
```

Open `http://localhost:5173`, register a test account, and verify: Recurring Tasks, History modal, Skip/Pause/Reschedule, Trash & Restore, Habits, Reminders/Notifications, Bulk Actions, Dependencies, and Settings Profile Edit.

### Scenario D — Teammates Working from Individual Forks

```powershell
cd <your-fork-folder>

# 1. Save any local AI work on its own branch first
git status
# (commit or stash any local changes on your AI branch before switching)

# 2. Add original Group 5 repository as 'upstream' (if not already present)
git remote -v
git remote add upstream https://github.com/NitishAwesome/todo-app-project-5.git

# 3. Sync your fork's main branch with Group 5 upstream main
git fetch upstream
git checkout main
git merge upstream/main
git push origin main

# 4. Update dependencies and migrate local database
cd fastapi-backend
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/init_cloud_db.py --env .env
cd ..\frontend
npm install
```

---

## 6. Preparing for Task 4 (`T-004`)

Once `feature/productivity-upgrade` is reviewed, approved, and merged into `main`:
1. Pull the updated `main` and verify the baseline commit hash.
2. Create the shared Task 4 integration branch (`develop/task-004`) from `main`.
3. Each member creates their individual Task 4 module branch from `develop/task-004`, e.g.:
   ```powershell
   git checkout develop/task-004
   git pull origin develop/task-004
   git checkout -b feat/t004-<your-module-name>
   ```
