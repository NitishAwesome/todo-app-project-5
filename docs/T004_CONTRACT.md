# Planova T-004 — Common Technical Requirements (v1.0)

Group 5 • Task Completion Feedback & Admin Review System

Repository: https://github.com/NitishAwesome/todo-app-project-5  
Shared branch: `develop/task-004`  
Baseline: `26cb4a3` (PR #7)  
Deadline: 4 December 2026

## Purpose and agreement
This document specifies **what the team must deliver and how the modules must connect**, not how to write the implementation. Each member researches, develops, explains and tests their own work. Use official documentation and seek help when blocked. The technical requirements below preserve the previously proposed common contract; confirm the scope together before beginning. Any change to a shared field, endpoint, interface or rule needs agreement and a new contract revision.

The manager's guide asks for completed-task submission, admin review, decisions/comments, user feedback/history and secure admin access. This design also proposes resubmission, statistics, optional proof links and notifications, supporting three task types on the upgraded non-AI baseline. The mentor approved Task 2 as the starting point, not explicitly these extra scope choices. Keep existing functionality and separate T-003 AI projects intact. No AI integration, file uploads, new auth system or cloud deployment in this task.

## Collaboration requirements
- Work on your assigned feature branch from the latest common `develop/task-004`, preserving personal T-003 work and credentials. PRs target `develop/task-004` only; leader coordinates review and final main PR.
- Foundation (Nitish) and database (Sarthak) first; API and UI work can proceed in parallel against agreed interfaces. Integrate DB, APIs, UI, navigation/notifications, then independent QA. Do not duplicate a teammate's module to unblock yourself.
- Use isolated local development/test databases; back up existing data; never touch shared/cloud DBs, discard local work or commit secrets. Apply v9 only to verified local databases. No direct shared-branch pushes or destructive resets.
- Deliver your own code, explanation of decisions, changed files, branch/commit, PR, test evidence and blockers. Frontend roles additionally provide actual desktop/mobile screenshots in both themes. No fabricated tests or production mock data.

## 3. Review target identity, rules and state machine
A target is `{ "target_type": "task" | "occurrence" | "assignment", "target_id": positive integer }`. IDs can overlap across types. NEVER use the recurring parent id or shared team_task id as the review identity for an occurrence or assignment. The authenticated user's ID is the owner, never supplied by client. All three target types are supported in the initial release. No habit reviews.
- `task`: `Task.id`, `Task.user_id` matches authenticated user, `is_recurring` false, `deleted_at` null, status `Completed`.
- `occurrence`: `TaskOccurrence.id`, occurrence and parent task owner match authenticated user; parent and occurrence not deleted; status `Completed`. Snapshot occurrence overrides if not null, otherwise parent title/description/priority, occurrence scheduled date and occurrence-specific subtask states by subtask ID (missing state -> false; do not reuse parent completion flags). Parent task is not the review target. Do not create/generate occurrences in the review API.
- `assignment`: `TaskAssignment.id`, its `user_id` matches authenticated user; joined `TeamTask` exists, status `Completed`, progress_percent 100; use the shared task's title/description/instructions/priority/due date and THIS assignment's checklist_state. Never use another assignee's checklist or team aggregate progress. Capture `TeamTask.admin_id` at submission. The inspected `team_task_service.py` creates checklist entries `{id, text, done}`. Normalize template label `text` to `label` and this assignment’s matching ID `done` to `completed` (strict boolean, missing -> false); do not use another assignee or template completion as evidence. Verify existing shape at runtime.
- Submission is explicit, never automatic on completing or bulk completing. Notes required after trim (1–2000 chars); proof link optional (null or absolute http/https URL max 2048 chars, no credentials/control chars; never fetch it on the server; UI renders escaped external link with rel="noopener noreferrer"). No file upload. User is told notes and task snapshot are shared with eligible admins.
- Review statuses (exact lowercase enum): `pending_review`, `approved`, `changes_requested`, `rejected`. `not_submitted` is NOT stored; a null latest submission displays “Not submitted”. Review status NEVER alters the existing task, occurrence or assignment status; users can use existing edit/reopen/complete functionality to correct work. Only an eligible completed target may submit/resubmit. Existing dependency guards, completion rules, trash, reminders and bulk actions remain intact.
- First submission creates attempt 1 in `pending_review`. Only `pending_review` -> `approved`, `changes_requested`, `rejected` is legal. A finalized attempt is immutable. `changes_requested` allows a NEW attempt (N+1) using the same submit endpoint, with a new snapshot and new notes. Approved and rejected are terminal for that target in v1; a new occurrence is a new target. No cancel, withdraw, undo, reopen-review or review-edit endpoint in v1. Approval means acceptance of the submitted snapshot, NOT a certification that any later edit is approved. No automatic task status change. Corrections are user-driven; server cannot verify external work actually changed.
- Submissions are snapshots: later source edits, trash, recurrence regeneration or assignment revocation do not rewrite historical work. Previously submitted reviews remain accessible and reviewable even if original source is gone; no new submission to missing/deleted source. This intentionally retains explicitly submitted review records until the submitting account is deleted. No source FK cascade. Disclose retention in submit dialog; align with team privacy requirements before implementation. Use stable DB-generated IDs, never reuse source IDs manually. Historical review approval refers to snapshot, never current deleted source. Account deletion cascades owner submissions; reviewer/admin ID may be nulled, name snapshot remains. No admin reassignment feature in v1; if the assigning admin later loses access, the pending assignment review requires future admin-management resolution, not silent broadening.

## 4. Access and transaction policy (mandatory)
Reuse `get_current_user` and `require_admin` in `app/dependencies/auth.py` (JWT + active account). All review endpoints authenticate. User endpoints scope to the authenticated owner's ID. Admin role alone is insufficient: personal task/occurrence submissions are visible to active admins except the submitter; assignment submissions are visible ONLY to the captured assigning admin, never to another admin or the submitter. If no eligible active reviewer exists at submit time, return 409, no row. An admin may submit their own personal work for review by another eligible admin, never self-approve. The same predicate MUST be applied to admin list, stats, detail, history, decision and notification recipients. A null assigned_admin_id on an assignment never means all admins. Never expose emails, credentials, raw ORM objects, other users' notes or unrelated private task data. Explicit response models.

- Submission and decision writes, feedback, and notifications must be atomic; database-backed concurrency controls must prevent races, with a consistent lock order across both API modules. Roll back all writes on failure. Mohan and Rehan must agree on the locking strategy with the database owner and leader before implementing. No independent commits from notification helpers.
- Concurrent double submit: one 201, one 409; concurrent decisions: one 200, one 409; unique feedback per submission. Reject stale/double decision even if identical. No write on validation/auth failures. No external network requests inside transaction.
- Standard errors: 401 absent/invalid auth; 403 role violation/deactivated account; 404 missing or out-of-scope object (avoid existence leaks); 409 not completed, trashed, already pending/terminal, no eligible reviewer, stale decision or unsupported recurring parent; 422 bad enum/body/URL/length/page/filter; 503 transient DB failure if retry exhausted. Return FastAPI `{"detail":"human-readable message"}` for business errors; support FastAPI validation detail arrays in client. No raw exception/SQL/credentials. On success use specified status code and shape.

## 5. Database schema — exactly TWO new tables, one v9 migration
Baseline initializer expects 20 tables including `schema_migrations`; expected clean upgraded baseline = 22 tables (allow unrelated extras). No new columns on existing task, assignment, notification or user tables. Do not edit historical v1–v8 migrations. Use InnoDB, utf8mb4, compatible SQLAlchemy and SQL column types. IDs match existing signed INT users IDs. UTC date-times: store explicit UTC as naive DATETIME(6) (or matching MySQL DATETIME precision in model); API must emit UTC ISO 8601 with Z. No local timezone assumptions. Use `Base` from `app.database.base`. Required indexes/constraints are below.

### Table A: `task_review_submissions` (ORM class `TaskReviewSubmission`)
| Column | SQL definition | Meaning |
|---|---|---|
| id | INT AUTO_INCREMENT PRIMARY KEY | submission/attempt identity |
| target_type | ENUM('task','occurrence','assignment') NOT NULL | discriminator |
| target_id | INT NOT NULL | corresponding existing source ID; logical reference, no source FK |
| submitted_by | INT NOT NULL FK users.id ON DELETE CASCADE | owner |
| submitter_name | VARCHAR(100) NOT NULL | name at submission |
| assigned_admin_id | INT NULL FK users.id ON DELETE SET NULL | captured assigned admin; null for personal/occurrence |
| title | VARCHAR(255) NOT NULL | immutable title snapshot |
| source_snapshot | JSON NOT NULL | exact object shape below |
| completion_notes | TEXT NOT NULL | trimmed 1–2000 chars, API validates |
| proof_url | VARCHAR(2048) NULL | optional URL |
| review_status | ENUM('pending_review','approved','changes_requested','rejected') NOT NULL DEFAULT 'pending_review' | latest status of this attempt |
| attempt_number | INT NOT NULL | starts 1 |
| submitted_at | DATETIME(6) NOT NULL | UTC |
Constraints/indexes: UNIQUE `uq_review_target_attempt (submitted_by,target_type,target_id,attempt_number)`; index `ix_review_status_date (review_status,submitted_at,id)`; index `ix_review_admin_status (assigned_admin_id,review_status,submitted_at)`; index `ix_review_owner_date (submitted_by,submitted_at,id)`. Positive target/attempt validation in API and CHECK if verified supported. `feedback` relationship one-to-one (`uselist=False`, back_populates, cascade delete-orphan from submission), no implicit live source relationship. Use explicit `foreign_keys` if mapping user relationships; not required to expose any user ORM relationship.

### Table B: `task_review_feedback` (ORM class `TaskReviewFeedback`)
| Column | SQL definition | Meaning |
|---|---|---|
| id | INT AUTO_INCREMENT PRIMARY KEY | decision identity |
| submission_id | INT NOT NULL UNIQUE FK task_review_submissions.id ON DELETE CASCADE | exactly one decision per attempt |
| reviewed_by | INT NULL FK users.id ON DELETE SET NULL | reviewer ID |
| reviewer_name | VARCHAR(100) NOT NULL | reviewer name snapshot |
| decision | ENUM('approved','changes_requested','rejected') NOT NULL | terminal decision |
| comments | TEXT NULL | optional approval comment; required for other decisions, max 2000 |
| reviewed_at | DATETIME(6) NOT NULL | UTC |
Index `ix_review_feedback_reviewer (reviewed_by,reviewed_at)`. ORM relationship `submission` back_populates `feedback`. Do not introduce a third reviews/history table. History is attempts + decisions, not overwritten rows.

`source_snapshot` exact shape (all keys always present, nullable values explicit):
```json
{
  "description": "Write and test a Java program",
  "instructions": null,
  "priority": "High",
  "due_date": "2026-12-02",
  "completed_at": null,
  "task_id": 25,
  "team_task_id": null,
  "occurrence_date": null,
  "checklist": [{"label":"Write code","completed":true}]
}
```
`description`/`instructions`: string|null; `priority`: Low|Medium|High; `due_date` and `occurrence_date`: YYYY-MM-DD|null; `completed_at`: ISO UTC string|null (ordinary Task lacks actual completion timestamp; do NOT invent it from updated_at); `task_id`: source task or occurrence parent ID, null for assignment; `team_task_id`: assignment's parent team task ID, null otherwise; checklist array of `{label:string,completed:boolean}`, empty when none. Always take server-verified values. Do not include private credentials, other assignees, raw discussion threads, or unrelated details.

Migration ownership: Sarthak owns v9 SQL, rollback, review ORM models, model registration and migration-runner updates. Existing v1–v8 stay untouched. Fresh install, existing v8 upgrade and repeat run must preserve data, verify schema and constraints, and report actual results. Rollback is destructive to review history; only test on disposable data. The initializer must require a verified local environment; its default may select `.env.tidb`.


## 6. API contract — EXACTLY nine new endpoints
All JSON keys use snake_case. Response models in shared `app/schemas/review.py`; use Pydantic consistent with installed version, reject unexpected write fields. Frontend client and TS models use exact same names. Every response field below is required unless marked nullable, even when null. Positive integer IDs, page >=1, page_size 1–50 default 20, q trimmed <=100 (blank ignored); list sort `submitted_at DESC, id DESC`, history sort `attempt_number DESC`. No trailing-slash dependence.

| Owner | Method | Path | Request / result |
|---|---|---|---|
| Mohan | POST | `/api/reviews/submit` | ReviewSubmitRequest -> ReviewItem, 201 (submit or resubmit) |
| Mohan | GET | `/api/reviews/me` | ReviewFilters -> ReviewPage, 200; latest attempt per owned target, THEN filter |
| Mohan | GET | `/api/reviews/history/{target_type}/{target_id}` | page/page_size -> ReviewPage, 200, all owned attempts for target; 404 if neither owned source nor owned history |
| Mohan | POST | `/api/reviews/statuses` | `{targets: ReviewTarget[]}` (1–50 distinct targets) -> ReviewStatuses, 200; batch lookup, no writes |
| Rehan | GET | `/api/admin/reviews` | ReviewFilters -> ReviewPage, 200; all visible attempts (default no status filter, UI explicitly requests pending) |
| Rehan | GET | `/api/admin/reviews/stats` | no filters -> ReviewStats, 200; visible attempt counts, all time |
| Rehan | GET | `/api/admin/reviews/{submission_id}` | ReviewItem, 200; visible submission only |
| Rehan | GET | `/api/admin/reviews/{submission_id}/history` | page/page_size -> ReviewPage, 200; all visible attempts for same owner+target |
| Rehan | POST | `/api/admin/reviews/{submission_id}/decision` | ReviewDecisionRequest -> ReviewItem, 200 |
Declare static `/stats` before `/{submission_id}` in admin router. Use explicit request/response models, FastAPI dependencies, and scope DB queries before pagination/counts; no in-memory global data filtering for authorization. Use SQL search across submission title and submitter_name; user and admin list optional filters `q`, `review_status`, `target_type`, `page`, `page_size`. User list chooses highest attempt per owned target before filtering to avoid showing an obsolete state. Admin counts/history include attempts, not unique tasks; labels must say submissions/attempts, not falsely claim unique tasks. Unknown status/type fails 422.

### Exact shared types and examples
```ts
export type ReviewTargetType = "task" | "occurrence" | "assignment";
export type ReviewStatus = "pending_review" | "approved" | "changes_requested" | "rejected";
export type ReviewDecision = Exclude<ReviewStatus, "pending_review">;
export interface ReviewTarget { target_type: ReviewTargetType; target_id: number; }
export interface ReviewSnapshot {
  description: string | null; instructions: string | null;
  priority: "Low" | "Medium" | "High"; due_date: string | null;
  completed_at: string | null; task_id: number | null; team_task_id: number | null;
  occurrence_date: string | null; checklist: { label: string; completed: boolean }[];
}
export interface ReviewFeedback {
  reviewed_by: number | null; reviewer_name: string; decision: ReviewDecision;
  comments: string | null; reviewed_at: string;
}
export interface ReviewItem extends ReviewTarget {
  id: number; submitted_by: number; submitter_name: string;
  title: string; source_snapshot: ReviewSnapshot;
  completion_notes: string; proof_url: string | null;
  review_status: ReviewStatus; attempt_number: number; submitted_at: string;
  feedback: ReviewFeedback | null;
}
export interface ReviewSubmitRequest extends ReviewTarget { completion_notes: string; proof_url?: string | null; }
export interface ReviewDecisionRequest { decision: ReviewDecision; comments?: string | null; }
export interface ReviewPage { items: ReviewItem[]; total: number; page: number; page_size: number; total_pages: number; }
export interface ReviewFilters { q?: string; review_status?: ReviewStatus; target_type?: ReviewTargetType; page?: number; page_size?: number; }
export interface ReviewStatuses { items: (ReviewTarget & { latest: ReviewItem | null })[]; }
export interface ReviewStats { total: number; pending_review: number; approved: number; changes_requested: number; rejected: number; }
```
`total_pages = max(1, ceil(total/page_size))`; page beyond end returns empty items, not a fabricated page. Status lookup returns one entry per authorized distinct requested target (latest or null); omit unknown/out-of-scope targets entirely, no leakage. Existing owned non-completed target may return null (UI separately checks completion); previously owned history remains visible when source removed. No query per card; batch in chunks of 50. `assigned_admin_id` is server internal, not included in public DTO. `feedback` null while pending; terminal feedback decision MUST match review_status. ReviewItem title stored at submission. `reviewed_at` and `submitted_at` always UTC Z, `reviewed_by` can be null only after account deletion. `comments` trim, whitespace -> null on approval; required 1–2000 for reject/changes_requested, 422 if invalid. Examples:
```json
{"target_type":"occurrence","target_id":41,"completion_notes":"Completed and tested today's exercise.","proof_url":null}
```
```json
{"id":101,"target_type":"occurrence","target_id":41,"submitted_by":7,"submitter_name":"Demo User","title":"Daily Java practice","source_snapshot":{"description":"Write and test a Java program","instructions":null,"priority":"High","due_date":"2026-12-02","completed_at":"2026-12-02T04:30:00Z","task_id":25,"team_task_id":null,"occurrence_date":"2026-12-02","checklist":[{"label":"Write code","completed":true}]},"completion_notes":"Completed and tested today's exercise.","proof_url":null,"review_status":"pending_review","attempt_number":1,"submitted_at":"2026-12-02T04:35:00Z","feedback":null}
```
```json
{"decision":"changes_requested","comments":"Add exception handling and document the test results."}
```
Decision returns same ReviewItem with `review_status: "changes_requested"`, `feedback: {"reviewed_by":2,"reviewer_name":"Demo Admin","decision":"changes_requested","comments":"Add exception handling and document the test results.","reviewed_at":"2026-12-02T05:00:00Z"}`; never new attempt on decision. No arbitrary frontend status writes. No default mock/demo responses on network failure.

## 7. Frontend design system — DO NOT redesign Planova
Use React + TypeScript + existing plain CSS, same `Layout`, `Sidebar`, `Navbar`, `Icons.tsx`, existing API token helper `getStoredToken()` from `authAPI.ts`, same `VITE_API_URL` fallback. No new UI library, framework, fonts, CDN, emojis, Tailwind, gradients, heavy shadows, inline hard-coded color themes or global styles. Inspect `frontend/src/styles/global.css`, `layout.css`, `AdminTaskOverview.css`, `AdminTaskAssignments.css`, `TaskDisplay.css`, `TaskFormModal.css`, `TaskHistoryModal.css` and baseline screenshots. Use existing tokens `--primary`, `--primary-hover`, `--primary-light`, `--bg`, `--surface`, `--surface-subtle`, `--text`, `--text-secondary`, `--muted`, `--border`, `--border-focus`, `--shadow-sm`, `--radius`, `--radius-lg`, `--success-light`, `--success-text`, `--warning-light`, `--warning-text`, `--danger-light`, `--danger-text`. Base font already Plus Jakarta Sans/Inter. Keep CSS scoped `.t004-*` with component-specific suffix, do not edit global.css or existing global classes. Use consistent grid of 4/8/12/16/24/32px spacing, 24px section padding desktop/16px mobile, 20–24px heading, 14px body, 12–13px metadata, 10–14px radius from tokens, 40–44px controls, visible focus rings. Desktop content follows current shell width; avoid full-screen new shell. Dark mode uses same variables, never fixed white backgrounds/black text; check contrast and avoid color-only meaning. Shared `ReviewStatusBadge` uses text labels: Not submitted (muted), Pending review (primary), Approved (success), Changes requested (warning), Rejected (danger); status icon optional and accessible. Existing task status badge remains separate. Type labels: Personal task, Recurring occurrence, Team assignment. Use existing SVG icons or scoped inline SVG consistent stroke if no existing icon. Avoid duplicating icon library.

### Admin screen (Sanskruti) — tab `admin-reviews`, label “Task Reviews”
```
Task Reviews                        [Refresh]
Review submitted work and provide feedback.
[Pending review] [Approved] [Changes requested] [Rejected]
[Search title or submitter...] [Status v] [Task type v]
| Task + type/date | Submitted by | Attempt | Submitted | Status | Review/View |
| Java assignment  | Demo User    | #1      | Dec 2     | Pending| Review      |
...                                 [Previous] Page 1 of N [Next]
```
Four KPI cards on desktop, 2x2 tablet/mobile if space; counts are attempts (not unique tasks). Default pending_review filter; “All statuses” option. Desktop at >=1024px table; below ~768px compact cards with same information, no horizontal page overflow. Table rows aligned; title truncated only where full name still accessible. Long notes wrap. Pending row CTA “Review”, finalized “View”. Clicking opens one modal (max-width ~760px, max-height 85vh, internal scroll). Layout: title/type/status/attempt, submitter and timestamps; task snapshot description/instructions/checklist (read-only), completion notes, optional evidence link, history disclosure; decision radio/segmented choices, labeled comment textarea 2000 counter, required for reject/change; neutral Cancel and single selected decision CTA (danger style only for Reject). Confirmation for rejecting; disable actions while request in flight, success toast/live message, refresh list/stats, modal renders final state or closes with focus restoration. No edit/delete of submissions, no approvals directly from row without details. For finalized item read-only, show reviewer/time/comment. History within modal as inline expandable section, not nested modal. Provide skeleton/loading, empty queue, no results, error+Retry, stale conflict refresh, pagination and filters. Abort/discard stale requests on filter changes/unmount. No fake numbers/data in production.

### User screen (Ishwari) — tab `my-reviews`, label “My Reviews”
```
My Reviews                           [Refresh]
Track your submissions and admin feedback.
[Search task...] [Status v] [Task type v]
| Task & type | Latest attempt | Submitted | Review status | Feedback |
| Java practice | #2 | Dec 3 | Approved | View feedback |
```
Show latest attempt per target, filters, pagination, friendly empty state (“Complete a task and submit it for review.”), error/retry, loading. Responsive cards below 768px. History modal max-width ~680px, show latest result first, previous attempts newest-first, date, notes, optional proof, decision, reviewer, time, full comments, pending explanation and changes-requested guidance. Label immutable snapshot and attempt number. No edit of reviews, no decision controls. Use status text and avoid mixing with TaskStatus. If source gone, review history still viewable; resubmit only from an eligible completed source. History modal not nested under other dialogs.

### Submission UI (Sanyukta) — entry points on existing task screens
```
[Existing task title] [Completed]  [Review status]
[Submit for review / Resubmit] [View feedback when history exists]
```
Modal max-width ~540px, title “Submit for review” or “Resubmit for review”, task title/type + attempt hint, explanatory text that a snapshot and notes are shared with eligible admin(s), latest requested-change comments (when resubmitting), completion notes 1–2000 characters with label/counter, optional evidence URL (http/https), help text “Previous submissions are retained even if the task is deleted.” Footer Cancel + Submit (or Resubmit), inline validation, no network call until submit, disable duplicate requests, display errors without losing input, success message and refresh. Use no automatic submit. Only completed targets with no submission or changes_requested may submit. Pending/approved/rejected have no submit button; all existing histories expose View feedback even if task reopened. Unknown status/loading/error must not be treated as not submitted; show retry/error and disable submit until fetched. Never show whole recurring parent as eligible. No action on habits or trash. Only leader integrates into baseline screens.

### Shared accessibility / visual acceptance
At 1440x900, 1024x768, 768x1024 and 390x844, light AND dark: no clipped content, overlap, off-screen buttons, hard-coded white cards in dark mode, or horizontal viewport scrolling. Verify long task titles, 2000-character comments, empty/error states and loading. Native buttons/labels, keyboard-visible focus, accessible dialog name, role=dialog/aria-modal or native dialog, trap focus, Escape closes when not busy, restore invoking focus, internal scroll; don't rely on backdrop/hover. Keep mobile touch targets comfortable. Status changes use text/live region. Use React text rendering, never dangerouslySetInnerHTML. No nested dialogs (close history before opening submission; leader coordinates host). Capture actual desktop and mobile screenshots in both themes (at least 4 per frontend developer), with representative states; include PR links/screenshots, not only claims. Use isolated fake test data; never show real users/passwords in screenshots.

## 8. Shared foundation and file ownership (STRICT)
Only Nitish creates the shared contract/foundation files in the initial PR:
- `docs/T004_CONTRACT.md`: this exact approved contract.
- `fastapi-backend/app/schemas/review.py`: Pydantic `ReviewTarget`, `ReviewSnapshot`, `ReviewFeedback`, `ReviewItem`, `ReviewSubmitRequest`, `ReviewDecisionRequest`, `ReviewPage`, `ReviewStatuses`, `ReviewStats`, matching all shapes above; shared enums `ReviewTargetType`, `ReviewStatus`, `ReviewDecision` with specified string values; validators for URL/notes/comments/IDs/batch. Expose `ReviewStatusLookupRequest` with `targets` field. UTC serialization. No competing schema files.
- `fastapi-backend/app/services/review_serialization.py`: `serialize_review(submission) -> ReviewItem` reads model attributes and `.feedback`, no commits/queries of unrelated data; can avoid model import at foundation using TYPE_CHECKING or structural typing.
- `fastapi-backend/app/services/review_notifications.py`: `notify_review_submitted(db, submission, recipients)` and `notify_review_decided(db, submission, feedback)`. Defined before other API modules. Reuse `Notification` model; add rows to same transaction, no commit/rollback. See section 9.
- `frontend/src/types/review.ts`: exact TS types above. `frontend/src/reviewAPI.ts`: shared `reviewApi` with below methods; use getStoredToken, existing fetch error convention, AbortSignal optional for reads, no duplicate API base or Axios dependency. Export `ReviewApiError` with `status: number` and readable `message` so clients handle 409. Parse FastAPI detail string/array; no fallback fake data.
- `frontend/src/components/ReviewStatusBadge.tsx` default export props `{ status: ReviewStatus | null }`; `frontend/src/components/ReviewStatusBadge.css` shared badge styles.

Exact frontend API methods (optional final AbortSignal on reads):
```ts
reviewApi.submit(payload: ReviewSubmitRequest): Promise<ReviewItem>
reviewApi.getMine(filters?: ReviewFilters, signal?: AbortSignal): Promise<ReviewPage>
reviewApi.getHistory(target: ReviewTarget, page?: number, page_size?: number, signal?: AbortSignal): Promise<ReviewPage>
reviewApi.getStatuses(targets: ReviewTarget[], signal?: AbortSignal): Promise<ReviewStatuses>
reviewApi.getAdminList(filters?: ReviewFilters, signal?: AbortSignal): Promise<ReviewPage>
reviewApi.getAdminStats(signal?: AbortSignal): Promise<ReviewStats>
reviewApi.getAdminDetail(submission_id: number, signal?: AbortSignal): Promise<ReviewItem>
reviewApi.getAdminHistory(submission_id: number, page?: number, page_size?: number, signal?: AbortSignal): Promise<ReviewPage>
reviewApi.decide(submission_id: number, payload: ReviewDecisionRequest): Promise<ReviewItem>
```

Independent module files and exact component contracts:
| Member | Owned files | Import/export contract |
|---|---|---|
| Sarthak | migration/model files in section 5, `scripts/test_t004_schema.py` | `TaskReviewSubmission`, `TaskReviewFeedback` from `app.models.review`; `.feedback`/`.submission` |
| Mohan | `app/routes/user_reviews.py`, `app/services/user_review_service.py`, `scripts/test_t004_user_api.py` | export `router` with prefix `/api/reviews`; shared schema/serialization/notifications |
| Rehan | `app/routes/admin_reviews.py`, `app/services/admin_review_service.py`, `scripts/test_t004_admin_api.py` | export `router` with prefix `/api/admin/reviews`; shared schema/serialization/notifications |
| Sanskruti | `frontend/src/components/AdminReviewCenter.tsx`, `AdminReviewDetailModal.tsx`, `AdminReviewCenter.css` | default `AdminReviewCenter` props `{initialReviewId?: number, onClearInitialReviewId?: () => void}`; own detail modal internal |
| Sanyukta | `frontend/src/components/ReviewSubmitModal.tsx`, `ReviewTargetActions.tsx`, `ReviewSubmit.css` | default exports, props below |
| Ishwari | `frontend/src/components/MyReviews.tsx`, `ReviewHistoryModal.tsx`, `MyReviews.css` | default `MyReviews` props `{initialTarget?: ReviewTarget, onClearInitialTarget?: () => void}`; default `ReviewHistoryModal` props below |
| Nilam | `fastapi-backend/scripts/test_t004_e2e.py`, `docs/T004_TEST_REPORT.md`, `docs/T004_USER_GUIDE.md` (optional browser harness `scripts/test_t004_browser.py` only with documented test deps) | real integrated tests, no production changes |
| Nitish | foundation files; ONLY leader edits `fastapi-backend/main.py`, `frontend/src/App.jsx`, `components/Sidebar.tsx`, `Layout.tsx`, `Navbar.tsx`, `NotificationBell.tsx`, `NotificationToast.tsx` (if needed), `TaskCard.tsx`, `TaskWorkspace.tsx`, `UserAssignedTasks.tsx`, `TaskHistoryModal.tsx`, shared `frontend/src/hooks/useReviewStatuses.ts`, `README.md` for final integration | register routers, route tabs, wire action slots, status batching, notification routing; coordinate any extra file with owner |
Paths beginning `app/` or `scripts/` in backend rows are under `fastapi-backend/`; all frontend component paths in leader row are under `frontend/src/`. Do not edit others' files, existing task/status types, global styles, auth dependency, existing task routes/services, migrations or configs without leader approval. Do not register own router in main.py: standalone backend tests can instantiate a temporary FastAPI app including your router or local uncommitted test harness; leader registers both routers when ready. Don't commit temporary harness that modifies main. Frontend modules compile independently against foundation exports; leader connects them to baseline views later.

Exact submission component props:
```ts
interface ReviewSubmitModalProps {
  target: ReviewTarget; title: string; latest: ReviewItem | null;
  onClose: () => void; onSubmitted: (item: ReviewItem) => void;
}
interface ReviewTargetActionsProps {
  target: ReviewTarget; title: string; completed: boolean;
  latest: ReviewItem | null | undefined; // undefined = not yet fetched / unavailable
  loading: boolean; error?: string;
  onRefresh: () => void;
  onSubmit: (target: ReviewTarget, title: string, latest: ReviewItem | null) => void;
  onViewFeedback: (target: ReviewTarget) => void;
}
interface ReviewHistoryModalProps { target: ReviewTarget; onClose: () => void; }
```
`ReviewTargetActions` is presentational; modal is hosted by leader, not by each card. It calls onSubmit with latest only when eligible. `ReviewSubmitModal` calls reviewApi.submit, reports item via onSubmitted after success; leader closes modal and refreshes batches/views. `ReviewHistoryModal` loads own history with pagination. Leader may add optional `reviewActions?: React.ReactNode` to TaskCard (does not change original behavior if absent). In `TaskWorkspace` wire My Tasks and Completed Tasks, `UserAssignedTasks` for individual assignments, `TaskHistoryModal` for occurrences (close first before opening another dialog). Do NOT add review action to Kanban/calendar/trash/habit views for v1; preserve them. `useReviewStatuses(targets)` batches visible relevant IDs, stable key, abort stale requests, exposes per-target map/loading/error/refresh, no request per card and no effect loop. User review route available to authenticated users (including admin's own workspace); admin review route admin-only. Parent determines `completed` using real source status, including assignment 100%; server rechecks.

## 9. Notifications (reuse existing table)
On submit, notify eligible active reviewer(s): personal/occurrence all active admins excluding submitting user; assignment captured assigning admin only if eligible. On decision, notify submission owner. Notification types exactly `review_submitted`, `review_approved`, `review_changes_requested`, `review_rejected`. Use existing `Notification.user_id`, `type`, `title`, `message`, `action_url`, `actor_name`, `dedup_key`, `is_read`; no new notification table/columns, no emails/push. Use `task_id`/`assignment_id` null for review notifications so deletion of a source does not erase or redirect review history. `dedup_key` = `review:submit:{submission_id}:{recipient_id}` or `review:decision:{submission_id}:{recipient_id}`, unique, <=120. Title max 150, message generic/no proof link or full private notes. Example “Task submitted for review” / “Review decision available”. Action URLs exact relative patterns: admin `/app?tab=admin-reviews&review_id=101`; user `/app?tab=my-reviews&target_type=occurrence&target_id=41`. Add within same transaction with submission/decision, no commits in helper; duplicate or deadlock roll back/retry cleanly. Reuse current bell/toast polling; no second polling subsystem. Leader extends click handling safely through Bell -> Navbar/Layout -> App; parse only allowlisted relative review URLs, validate positive IDs and type, enforce role, use activeTab and initialReviewId/initialTarget, never navigate to arbitrary external URL, clear selected IDs appropriately. Preserve all existing reminder/assignment click behavior and mark-read logic. If reviewed record no longer exists, show safe empty/error, not crash. Browser notification delivery follows existing app limits (no background guarantee).

## 10. Integration checkpoints and definition of done
- Gate 0: contract approved by all 8, exact file ownership confirmed, foundation PR merged; Sarthak migration/model PR reviewed, run v9 only locally. Everyone syncs latest develop before dependent tests. No private branch overwritten.
- Gate 1: database 22 expected tables (20 baseline+2), v8 data preserved, fresh and repeat migrations succeed. Four user and five admin endpoints available in `/docs` AFTER leader registers routers, no duplicate paths, correct auth/state/transactions. Schema and frontend DTO match examples. Test normal task, occurrence isolation, assignment assignee isolation, changes-requested and resubmit, approval, rejection.
- Gate 2: Admin Review Center and My Reviews match existing theme, all states and breakpoints, submit modals on correct sources. Frontend `npm run build` and both `npx tsc -p tsconfig.app.json --noEmit`, `npx tsc -p tsconfig.node.json --noEmit`; no unresolved imports, no fake data. Actual browser screenshots and keyboard checks. Notifications link correct screen and no duplicates.
- Gate 3: Nilam runs independent integrated security/concurrency, migrations, E2E and existing regression suites against a disposable test DB, browser paths in both themes. Verify existing registration, profile, personal CRUD, recurring history/skip/pause/reschedule, trash/restore, habits, reminders, bulk operations, dependencies, Kanban/calendar, team assignment/discussion, auth. Do not run tests against live data. Document actual pass/fail/blocked, assign issues to file owners. No critical/high blocker before release. Leader opens final reviewed PR to main; never merge before tests or bypass required approval.
- Schedule: Dec 2 morning/first block: agree contract + foundation + DB; Dec 2 remainder: parallel API and UI work, QA prepares tests; Dec 3: merge APIs/UI and wire integration, independent testing and fixes; Dec 4: regression, demo, docs, final review/merge/submission. If time short, first cut optional stats/proof URL/notifications only through leader-approved contract revision; do not weaken authorization, history, migration safety or break existing features. User may choose smaller scope before development; this v1 spec deliberately includes all 3 types and 9 routes.
