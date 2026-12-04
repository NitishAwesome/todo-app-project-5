# Planova — Smart Task Management

> **Organize Smarter. Achieve More.**  
> Full-Stack Task & Productivity Platform — Group 5

Planova is a full-stack task management and smart productivity web application built with **React, TypeScript, Vite, FastAPI, SQLAlchemy, and MySQL / MariaDB / TiDB Cloud**. It features user authentication with profile editing, role-based access control (User and Admin portals), personal and team collaboration workflows, a **Task Completion Feedback & Admin Review System (`T-004`)**, interactive Kanban boards, schedule calendars, recurring tasks with daily completion history and skip/pause/reschedule controls, a 30-day Trash & Restore bin, a dedicated Habit Tracker, preset/snooze/recurring reminders, bulk task actions, cycle-safe task dependencies, subtask checklists with inline quick-toggle, custom tags, audit activity histories, and customizable user preferences with dark mode support.

For upgrade history (`v4`–`v8`), see [docs/PRODUCTIVITY_UPGRADE.md](docs/PRODUCTIVITY_UPGRADE.md). For Task 4 contract, guides, test report, and release notes, see:
- [docs/T004_CONTRACT.md](docs/T004_CONTRACT.md) — Approved T-004 technical specification
- [docs/T004_USER_GUIDE.md](docs/T004_USER_GUIDE.md) — User & Administrator review workflow guide
- [docs/T004_TEST_REPORT.md](docs/T004_TEST_REPORT.md) — Complete QA, InnoDB concurrency, and browser test evidence
- [docs/T004_RELEASE_NOTES.md](docs/T004_RELEASE_NOTES.md) — Release summary, contributors, and deployment boundaries

---

## Architecture & Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, TypeScript, Vite, Lucide Icons, Modern CSS Design System (Custom properties, CSS Grid, Fluid Responsive) |
| **Backend** | Python 3.10+, FastAPI, Pydantic v2, SQLAlchemy ORM, PyMySQL, PyJWT, Argon2id (`pwdlib[argon2]`) |
| **Database** | MySQL 8.0+ / MariaDB (`utf8mb4_unicode_ci`), Foreign key cascades, ACID transactional operations |
| **Security** | Argon2id password hashing, HMAC-SHA256 JWT sessions, Role-Based Access Control (RBAC), multi-tenant data boundaries, CORS hardening |

---

## Project Structure

```text
todo-app-project-5/
├── frontend/               # React 19 + TypeScript client (Vite)
│   ├── public/             # Static assets, branding, and icons
│   ├── src/
│   │   ├── components/     # UI components (LandingPage, AuthView, DashboardOverview,
│   │   │                   # TaskWorkspace, KanbanBoard, TaskCalendar, TaskFormModal,
│   │   │                   # TaskHistoryModal, HabitTrackerView, TrashView, Icons,
│   │   │                   # AdminDashboard, AdminUserManagement, AdminTaskOverview,
│   │   │                   # AdminTaskAssignments, AdminReviewCenter, AdminReviewDetailModal,
│   │   │                   # UserAssignedTasks, MyReviews, ReviewHistoryModal,
│   │   │                   # ReviewSubmitModal, ReviewTargetActions, ReviewStatusBadge,
│   │   │                   # SettingsView, NotificationBell, NotificationToast)
│   │   ├── hooks/          # Custom hooks (including batched useReviewStatuses)
│   │   ├── utils/          # Allowlisted review notification deep-link parser
│   │   ├── context/        # Auth and theme context providers
│   │   ├── styles/         # Global typography, color variables, and responsive layouts
│   │   ├── types/          # TypeScript contracts (including review.ts DTOs)
│   │   └── *API.ts         # Type-safe API client services (including reviewAPI.ts)
│   ├── scripts/            # Browser & safety QA suites (verify_t004_live_e2e.py, etc.)
│   ├── .env.example        # Frontend environment template
│   └── package.json        # Frontend dependencies and scripts
│
├── fastapi-backend/        # FastAPI REST API service
│   ├── app/
│   │   ├── database/       # SQLAlchemy engine and session factory
│   │   ├── dependencies/   # Auth and DB dependency injection
│   │   ├── models/         # SQLAlchemy ORM models (including TaskReviewSubmission,
│   │   │                   # TaskReviewFeedback for T-004)
│   │   ├── routes/         # API controllers (auth, tasks, recurrences, trash, habits,
│   │   │                   # reminders, notifications, bulk, dependencies, team_tasks,
│   │   │                   # admin, user_reviews, admin_reviews)
│   │   ├── schemas/        # Pydantic v2 validation contracts (including review.py)
│   │   ├── services/       # Business logic, InnoDB locking, review serialization & notifications
│   │   └── utils/          # Recurrence schedule & streak calculators
│   ├── scripts/            # DB init/migrations, admin CLI, and T-004 / regression suites
│   ├── .env.example        # Backend environment template
│   ├── requirements.txt    # Python dependencies
│   └── main.py             # FastAPI application entrypoint
│
├── database/               # Database schemas, versioned migrations, and rollbacks
│   ├── schema.sql          # Initial database schema (users, categories, tasks)
│   ├── migrations/         # Incremental migrations (v2 through v9)
│   └── rollbacks/          # Phase rollback scripts (v4 through v9)
│
├── docs/                   # Technical contract, guides, QA evidence & release notes
│   ├── PRODUCTIVITY_UPGRADE.md
│   ├── T004_CONTRACT.md
│   ├── T004_USER_GUIDE.md
│   ├── T004_TEST_REPORT.md
│   └── T004_RELEASE_NOTES.md
│
├── .gitignore              # Git ignore rules
└── README.md               # Project documentation and setup guide
```

---

## Prerequisites

Ensure you have the following installed on your machine:
- **Node.js** v18.0.0 or higher
- **npm** v9.0.0 or higher
- **Python** 3.10, 3.11, or 3.12
- **MySQL Server** 8.0+ or **MariaDB** 10.4+

---

## Setup Instructions

### 1. Database Setup

1. Start your local MySQL service (e.g., via MySQL Workbench, Command Line, or XAMPP).
2. Connect to MySQL as an administrative user:
   ```bash
   mysql -u root -p
   ```
3. Initialize the base schema and apply all incremental migrations (`v2`–`v9`) without losing existing data using the idempotent initializer after creating `fastapi-backend/.env` (**test on a verified local database such as `planova_t004_test` first**; T-004 `v9` has been verified on **MariaDB 10.4.32 InnoDB**, and has not yet been applied to Oracle MySQL 8 or TiDB Cloud):
   ```bash
   cd fastapi-backend
   python scripts/init_cloud_db.py --env .env
   ```
   Or apply SQL files directly with `python scripts/run_migrations.py`.

All **22 application and migration-tracking tables** (`users`, `categories`, `tasks`, `subtasks`, `tags`, `task_tags`, `reminders`, `notifications`, `task_activity_logs`, `user_preferences`, `team_tasks`, `task_assignments`, `assignment_discussions`, `task_recurrence_rules`, `task_occurrences`, `task_occurrence_subtask_states`, `habits`, `habit_logs`, `task_dependencies`, `task_review_submissions`, `task_review_feedback`, `schema_migrations`) will be created and verified.

#### Rolling Back T-004 (`v9`) Safely (Disposable Databases Only)
> **Warning:** Rolling back `v9` drops `task_review_feedback` and `task_review_submissions` destructively. Test rollbacks **only** against an isolated disposable local database:
```bash
mysql -u <user> -p planova_t004_test < ../database/rollbacks/v9_rollback_task_review.sql
```

#### Dedicated T-004 Disposable Test Database Setup
Create a dedicated local schema (`planova_t004_test`) and initialize `v1`–`v9`:
```sql
CREATE DATABASE IF NOT EXISTS planova_t004_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```
Point a separate local `.env.test` configuration at it (never commit real passwords or point disposable test suites at `todo_app` or TiDB Cloud):
```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=your_local_test_user
DB_PASSWORD=your_local_test_password
DB_NAME=planova_t004_test
DB_SSL=false
T004_DISPOSABLE_TEST_DB=1
```

---

### 2. Backend Setup (FastAPI)

1. Navigate to the backend directory:
   ```bash
   cd fastapi-backend
   ```
2. Create and activate a Python virtual environment:
   - **Windows (PowerShell):**
     ```powershell
     python -m venv venv
     .\venv\Scripts\Activate.ps1
     ```
   - **macOS / Linux:**
     ```bash
     python3 -m venv venv
     source venv/bin/activate
     ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Configure environment variables:
   Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
   Update `.env` with your MySQL / TiDB Cloud credentials, TLS settings, CORS origins, and a secure random JWT secret (at least 32 characters):
   ```env
   DB_HOST=localhost
   DB_PORT=3306
   DB_USER=todo_backend
   DB_PASSWORD=your_database_password_here
   DB_NAME=todo_app
   DB_SSL=false
   CORS_ORIGINS=http://localhost:5173

   JWT_SECRET_KEY=generate_a_random_secret_minimum_32_characters_here
   JWT_ALGORITHM=HS256
   ACCESS_TOKEN_EXPIRE_MINUTES=60
   ```

---

### 3. Secure Administrator Provisioning

To create or promote an administrative account without exposing plaintext credentials in scripts or logs, run the interactive masked CLI utility:

```bash
python scripts/promote_admin.py
```
Follow the prompts to enter the admin email and a secure password (passwords are masked in the terminal and hashed with Argon2id).

---

### 4. Running the Backend Server

Start the FastAPI application with Uvicorn:

```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

- API Base URL: `http://localhost:8000`
- Interactive Swagger Documentation: `http://localhost:8000/docs`
- ReDoc Documentation: `http://localhost:8000/redoc`

---

### 5. Frontend Setup (React + Vite)

1. Open a new terminal and navigate to the frontend directory:
   ```bash
   cd frontend
   ```
2. Install frontend dependencies:
   ```bash
   npm install
   ```
3. Configure environment variables (optional, defaults to `http://localhost:8000`):
   ```bash
   cp .env.example .env
   ```
4. Start the development server:
   ```bash
   npm run dev
   ```

- Web Application URL: `http://localhost:5173`

---

## Running Verification & Automated Test Suites

### Backend Productivity Upgrade & Regression Suites
Validates Recurring Tasks, Daily History, Skip/Pause/Reschedule, Trash & Restore, Habit Tracker, Improved Reminders, Bulk Actions, Task Dependencies, Profile Editing, and core/team workflows against an isolated test database (`.env.test`):

```bash
cd fastapi-backend
python scripts/test_phase1_recurrence.py
python scripts/test_phase2_trash.py
python scripts/test_phase3_habits.py
python scripts/test_phase4_reminders.py
python scripts/test_phase5_bulk.py
python scripts/test_phase6_dependencies.py
python scripts/test_regression_suite.py
```

### Legacy Backend Security & End-to-End Suite (56 Tests)
Validates public routing, Argon2id security, JWT signing/expiry, RBAC, tenant isolation, and task workflows:

```bash
cd fastapi-backend
python scripts/test_step9_security_and_e2e.py
```

### Frontend TypeScript Verification & Production Build
```bash
cd frontend
npx tsc -p tsconfig.app.json --noEmit
npx tsc -p tsconfig.node.json --noEmit
npm run build
```

### Task 4 (`T-004`) Review System Suites & Live End-to-End QA
With `.env.test` pointing exclusively at your local disposable `planova_t004_test` (MariaDB InnoDB) with `T004_DISPOSABLE_TEST_DB=1`:
```bash
cd fastapi-backend
python scripts/test_t004_foundation.py
python scripts/test_t004_schema.py --env .env.test
RUN_MYSQL_T004_TESTS=1 python scripts/test_t004_user_api.py
RUN_MYSQL_T004_TESTS=1 python scripts/test_t004_admin_api.py
```
From the repository root, run the frontend/admin verification suites and the hardened live Playwright stack (requiring explicit disposable authorization):
```bash
python frontend/scripts/test_t004_e2e_safety.py
python frontend/scripts/verify_t004_live_e2e.py --allow-disposable-db
node frontend/scripts/verify_t004_admin_ui.mjs
python frontend/scripts/test_t004_phase2a.py http://localhost:5173/login
```

---

## Task 4 Technical Architecture (`T-004`)

- **Review Target Identities:** `{ "target_type": "task" | "occurrence" | "assignment", "target_id": number }`. Recurring parent IDs and shared `team_task_id` values are never used as submission targets for occurrences or assignments.
- **Lifecycle & Snapshots:** Unsubmitted (`null`) -> `pending_review` -> `approved` | `rejected` (terminal) or `changes_requested` -> new attempt `N+1`. Every submission captures an immutable `source_snapshot` JSON object (`task_review_submissions`) paired 1:1 with `task_review_feedback`.
- **9 Review Endpoints:**
  - User routes (`/api/reviews`): `POST /submit`, `GET /me`, `GET /history/{target_type}/{target_id}`, `POST /statuses`
  - Admin routes (`/api/admin/reviews`): `GET /`, `GET /stats`, `GET /{submission_id}`, `GET /{submission_id}/history`, `POST /{submission_id}/decision`
- **Authorization & Concurrency:** Self-review is blocked; assignment reviews are restricted strictly to captured `assigned_admin_id`. Submissions, decisions, feedback, and `Notification` inserts share single InnoDB transactions with `SELECT ... FOR UPDATE` row locking and unique constraint `uq_review_target_attempt` (preventing duplicate submissions and returning `409 Conflict` on concurrent races).

---

## Authors & Contributions (Group 5)

- **Nitish Banshilal Gupta (`NitishAwesome`, Group 5 Leader)** — Full-stack architecture, T-004 shared contract & foundation, notification deep-linking, batched `useReviewStatuses` hook, user API compatibility fixes, full application wiring, responsive shell/navbar polish, safety guard suite, live E2E Playwright QA, and release documentation.
- **Sarthak Santosh Kene (`sarthak-kene-2007`)** — Database architecture, SQL schemas, migrations `v1`–`v9`, rollbacks, ORM models (`TaskReviewSubmission`, `TaskReviewFeedback`), and `test_t004_schema.py`.
- **Mohan** — Initial task/admin APIs and initial T-004 user submission backend (`PR #13`), later updated for contract compatibility and InnoDB locking by Nitish.
- **Md Rehan (`MdRehan76`)** — T-004 admin review backend APIs, object-level reviewer authorization, and InnoDB concurrency verification (`PR #12`).
- **Sanskruti (`sanskruti1404`)** — Navigation, layout shell, `AdminReviewCenter`, and `AdminReviewDetailModal`.
- **Sanyukta Ugale** — Task form modal, submission UI components (`ReviewSubmitModal`, `ReviewTargetActions`, `ReviewSubmit.css`), and feedback updates (`PR #11`).
- **Ishwari (`Ishwari25beit-25`)** — Workspace UI, dashboard views, `MyReviews`, and `ReviewHistoryModal` (`PR #10`).
- **Nilam** — Assigned QA verification & user docs role; standalone QA artifacts (`test_t004_e2e.py`, `docs/T004_TEST_REPORT.md`, `docs/T004_USER_GUIDE.md`) remained undelivered at release freeze and were completed by Nitish.
