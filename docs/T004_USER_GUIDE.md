# Planova T-004 — Task Completion Feedback & Admin Review System: User & Administrator Guide

> **Author:** Nitish Banshilal Gupta (Group 5 Leader)  
> *(Note: Scheduled QA documentation was completed independently by the Group 5 Leader because `docs/T004_USER_GUIDE.md` had not yet been submitted by Nilam prior to Phase 4 release packaging.)*

---

## Part 1 — Member / User Guide

### 1. Completing an Eligible Work Item
The review workflow operates strictly on **completed** work across three independent target types:
1. **Personal Tasks (`task`)** — Standard non-recurring, non-trashed tasks in **My Tasks** or **Completed Tasks** marked `Completed`.
2. **Recurring Occurrences (`occurrence`)** — Individual completed occurrences opened via the **History** modal of a recurring task. *(Recurring series parent cards intentionally omit personal review buttons; each occurrence has its own independent review lifecycle.)*
3. **Team Assignments (`assignment`)** — Shared team tasks in **Assigned to Me** updated to status `Completed` with `100%` progress.

*(Habit Tracker items and Trash items are excluded from review submission.)*

### 2. Explicit Submission (Never Automatic)
- Marking a task, occurrence, or assignment `Completed` updates its status badge cleanly without automatically submitting it for review.
- Completing a personal task or active recurring occurrence in **My Tasks** queries the authoritative review status first and displays a 1-click **Submit / Resubmit** shortcut in the completion banner only when eligible (`null` or `changes_requested`); `pending_review`, `approved`, `rejected`, or unknown statuses never show a quick-submit button.
- Unsubmitted completed items show a **Not submitted** badge alongside a **Submit for review** button (Team Assignments also require `100%` progress; updated interactively with **Assignment Checklist** toggles and synced progress controls in **Assigned to Me**).
- Incomplete targets show **Not submitted** without a submission button.
- If review statuses are still loading or failed to load (unknown state), submission remains disabled and displays a **Retry** control.

### 3. Completion Notes & Optional Evidence URL
Clicking **Submit for review** opens the **Submit for review** modal (`ReviewSubmitModal`):
- **Completion Notes (Required):** `1` to `2,000` characters after trimming. Live character counter tracks trimmed and raw length.
- **Evidence URL (Optional):** Valid `http://` or `https://` URL up to `2,048` characters (spaces, control characters, non-HTTP schemes such as `javascript:`, and embedded URL credentials are rejected). Stored URLs are never fetched server-side and render only as safe `rel="noopener noreferrer"` external links.
- **Snapshot Disclosure:** Before submitting, the modal explicitly informs you that an immutable task snapshot and your notes will be shared with eligible administrators and retained even if the original task is later modified or deleted.

### 4. Pending Review Status
- Submitting creates **Attempt #1** with review status **Pending review** (`pending_review`).
- While pending, the task action slot updates to show **Pending review** and **View feedback** (submission controls remain disabled so duplicate attempts cannot be created).

### 5. Viewing Administrator Feedback & Attempt History
- Click **View feedback** on any submitted task card, occurrence row, assignment card, or row in **My Reviews** (`my-reviews` tab) to open **Review history**.
- **My Reviews** lists the latest attempt for every submitted target with debounced title search, review status filter, task type filter, and pagination.
- **Review history** displays attempts in newest-first order (`Attempt #N` down to `Attempt #1`), including submission timestamp, your completion notes, safe evidence link (if provided), reviewer name, decision timestamp, and administrator comments.
- Even if a source task is later edited, reopened, or trashed, previously submitted attempts remain viewable read-only in **My Reviews**.

### 6. Changes Requested & Resubmission
- When an administrator selects **Request Changes** (`changes_requested`):
  - The target displays a **Changes requested** badge and enables **Resubmit for review**.
  - Reopening the source task or updating progress to address feedback never erases prior attempts.
  - Clicking **Resubmit for review** from the task/occurrence/assignment, directly from the **Resubmit** button in **My Reviews**, or inside **Review history** verifies live source eligibility first (if the underlying task/occurrence was reopened, moved to Trash/deleted, or assignment progress dropped below `100%`, clear inline guidance replaces the submit action), then opens the modal pre-populated with previous reviewer comments to create **Attempt #N+1** (`pending_review`).

### 7. Approval & Rejection Outcomes
- **Approved (`approved`):** Terminal acceptance of the submitted attempt snapshot; no further submissions are required or permitted for that target.
- **Rejected (`rejected`):** Terminal decision for that target; both **Submit for review** and **Resubmit for review** are disabled on that target.
- A task's underlying Planova workflow `status` (`Pending`, `InProgress`, `Completed`) is never overwritten by a review decision.

### 8. Review Notifications & Deep Links
- Clicking a review decision notification (`review_approved`, `review_changes_requested`, `review_rejected`) in the navbar **NotificationBell** or toast marks the notification read and routes directly to **My Reviews** with the corresponding **Review history** modal open.
- Existing task reminder and team assignment notifications continue opening the task workspace/editor as before.

---

## Part 2 — Administrator Guide

### 1. Accessing Task Reviews
- Users with active `Admin` role access **Task Reviews** (`admin-reviews`) from the **Administration** section of the left sidebar.
- Standard users cannot see **Task Reviews** in navigation and receive HTTP `403 Forbidden` if requesting `/api/admin/reviews*` directly.

### 2. Queue KPIs, Search, Filters & Pagination
- **Clickable KPI Summary Cards:** Displays counts across visible **submission attempts** (`Pending Review`, `Approved`, `Changes Requested`, `Rejected`). Each KPI card toggles the queue status filter (`aria-pressed`) cleanly.
- **Toolbar:** Supports debounced search by task title or submitter name, filter by review status (defaults to `Pending review`, with `All statuses` option), and filter by task type (`Personal task`, `Recurring occurrence`, `Team assignment`).
- Desktop viewports render an aligned data table (`>= 900px`); tablet/mobile viewports (`<= 899px`) render responsive stacked cards with full-width **Review** / **View** actions.
- After recording a decision inside **Admin Review Detail**, a **Next Pending** action appears when another `pending_review` item is present in the queue so admins can triage back-to-back without reopening the table.

### 3. Inspecting Submission Snapshots & Inline History
- Clicking **Review** (on `pending_review`) or **View** (on finalized attempts) opens the **Admin Review Detail Modal**.
- The detail modal presents:
  - Target title, target type badge, attempt number (`#N`), current review status, submitter name, and UTC submission timestamp.
  - Immutable **Source Snapshot**: description, instructions (for assignments), priority, due date / occurrence date, completion timestamp, and normalized checklist items (`completed` / `pending`).
  - Submitter's **Completion Notes** and clickable safe **Evidence Link** (if submitted).
  - Expandable inline **Attempt History** disclosure listing prior/subsequent attempts for the same owner + target without nested modal overlays.

### 4. Recording Decisions (`Approve`, `Request Changes`, `Reject`)
1. Choose one decision radio option:
   - **Approve (`approved`)**: Comments optional (`0–2,000` chars).
   - **Request Changes (`changes_requested`)**: Comments **required** (`1–2,000` chars after trim).
   - **Reject (`rejected`)**: Comments **required** (`1–2,000` chars after trim) plus an inline two-step **Confirm Reject** guard before submission.
2. Submitting persists one immutable `task_review_feedback` record, updates `review_status` on the attempt, and atomically writes a decision notification for the submitter inside the same database transaction.
3. Finalized submissions transition cleanly to read-only audit mode showing reviewer name, timestamp, decision, and comments.

### 5. Authorization Restrictions
- **No Self-Review:** Administrators cannot view or decide their own submissions; another active administrator must review personal tasks or occurrences submitted by an admin.
- **Assignment Ownership Isolation:** Team assignment submissions (`target_type = "assignment"`) are visible and actionable **only** to the captured assigning administrator (`assigned_admin_id`). Other administrators cannot list, inspect, or decide another admin's team assignment submissions.

### 6. Concurrent Decision Conflict Handling (`HTTP 409`)
- Admin decisions lock the target row inside InnoDB (`SELECT ... FOR UPDATE`). If two administrators open and decide the same `pending_review` attempt concurrently, only the first request succeeds (`200 OK`).
- The second request fails cleanly with `409 Conflict`, and the modal prompts the administrator to refresh the detail/queue state so finalized decisions are never overwritten.
