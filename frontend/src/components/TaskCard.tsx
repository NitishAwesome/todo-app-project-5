import { useState, type ReactNode } from "react";
import type { Task, TaskStatus } from "../types/task";
import {
  ChartBarIcon,
  ForwardIcon,
  LockClosedIcon,
  PauseIcon,
  RepeatIcon,
} from "./Icons";

const STATUS_LABELS: Record<TaskStatus, string> = {
  Pending: "Pending",
  InProgress: "In Progress",
  Completed: "Completed",
};

const STATUS_OPTIONS = Object.keys(STATUS_LABELS) as TaskStatus[];

interface TaskCardProps {
  task: Task;
  categoriesMap?: Record<number, string>;
  onStatusChange: (task: Task, status: TaskStatus) => void;
  onDelete: (task: Task) => void;
  onEdit: (task: Task) => void;
  onViewHistory?: (task: Task) => void;
  onSkipOccurrence?: (task: Task) => void;
  onToggleSubtask?: (task: Task, subtaskId: number) => void;
  selected?: boolean;
  onToggleSelect?: (taskId: number) => void;
  reviewActions?: ReactNode;
}

export default function TaskCard({
  task,
  categoriesMap = {},
  onStatusChange,
  onDelete,
  onEdit,
  onViewHistory,
  onSkipOccurrence,
  onToggleSubtask,
  selected = false,
  onToggleSelect,
  reviewActions,
}: TaskCardProps) {
  const [subtasksExpanded, setSubtasksExpanded] = useState(false);
  const isDone = task.status === "Completed";
  const categoryName = task.category_id ? categoriesMap[task.category_id] : null;

  // Calculate due date status (overdue, due today, due soon)
  const getDueStatus = () => {
    if (!task.due_date) return null;
    const timeSuffix = task.due_time ? ` at ${String(task.due_time).slice(0, 5)}` : "";
    if (isDone) return { type: "done", label: `${task.due_date.slice(0, 10)}${timeSuffix}` };

    const today = new Date();
    today.setHours(0, 0, 0, 0);

    const [year, month, day] = task.due_date.slice(0, 10).split("-").map(Number);
    const due = new Date(year, month - 1, day);
    due.setHours(0, 0, 0, 0);

    const diffMs = due.getTime() - today.getTime();
    const diffDays = Math.round(diffMs / (1000 * 60 * 60 * 24));

    if (diffDays < 0) {
      return {
        type: "overdue",
        label: `Overdue by ${Math.abs(diffDays)} ${Math.abs(diffDays) === 1 ? "day" : "days"}${timeSuffix}`,
      };
    } else if (diffDays === 0) {
      return { type: "today", label: `Due Today${timeSuffix}` };
    } else if (diffDays === 1) {
      return { type: "soon", label: `Due Tomorrow${timeSuffix}` };
    }
    return { type: "future", label: `${task.due_date.slice(0, 10)}${timeSuffix}` };
  };

  const dueStatus = getDueStatus();

  // Subtasks progress calculations
  const subtasks = task.subtasks || [];
  const totalSubtasks = subtasks.length;
  const completedSubtasks = subtasks.filter((s) => s.is_completed).length;
  const subtasksPercent = totalSubtasks > 0 ? Math.round((completedSubtasks / totalSubtasks) * 100) : 0;

  // Custom tags
  const tags = task.tags || [];

  const handleToggleComplete = () => {
    const nextStatus: TaskStatus = isDone ? "Pending" : "Completed";
    onStatusChange(task, nextStatus);
  };

  return (
    <li className={`planova-task-card ${isDone ? "is-completed" : ""} ${selected ? "is-selected" : ""}`}>
      {/* Phase 5: Bulk Selection Checkbox */}
      {onToggleSelect && (
        <input
          type="checkbox"
          className="bulk-select-checkbox"
          checked={selected}
          onChange={() => onToggleSelect(task.id)}
          aria-label={`Select ${task.title}`}
          title="Select for bulk action"
        />
      )}

      {/* Complete toggle checkbox button */}
      <button
        type="button"
        className={`task-checkbox ${isDone ? "checked" : ""}`}
        onClick={handleToggleComplete}
        title={isDone ? "Mark as Pending (Reopen)" : "Mark as Completed"}
        aria-label={isDone ? `Reopen ${task.title}` : `Complete ${task.title}`}
      >
        {isDone ? (
          <svg fill="none" viewBox="0 0 24 24" strokeWidth="3" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.75l6 6 9-13.5" />
          </svg>
        ) : (
          <span className="checkbox-dot" />
        )}
      </button>

      {/* Main Task Information */}
      <div className="task-body">
        <div className="task-header-line">
          <h3 className="task-title" title={task.title} onClick={() => onEdit(task)}>
            {task.title}
          </h3>

          <div className="task-badges-row">
            {/* Phase 6: Blocked Dependency Indicator */}
            {task.is_blocked && (
              <span
                className="badge-pill"
                style={{
                  background: "rgba(239, 68, 68, 0.14)",
                  color: "#dc2626",
                  fontWeight: 700,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "4px",
                }}
                title={task.blocked_reason || "Blocked by incomplete prerequisite tasks"}
              >
                <LockClosedIcon size={12} />
                <span>Blocked</span>
              </span>
            )}

            {/* Recurrence badge */}
            {task.is_recurring && (
              <span
                className="badge-pill"
                style={{
                  background:
                    task.recurrence_rule?.status === "paused"
                      ? "rgba(245, 158, 11, 0.14)"
                      : "rgba(79, 70, 229, 0.12)",
                  color:
                    task.recurrence_rule?.status === "paused" ? "#d97706" : "var(--primary, #4f46e5)",
                  fontWeight: 700,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "4px",
                }}
                title={task.recurrence_label || "Recurring task"}
              >
                {task.recurrence_rule?.status === "paused" ? (
                  <>
                    <PauseIcon size={12} />
                    <span>Paused</span>
                  </>
                ) : (
                  <>
                    <RepeatIcon size={12} />
                    <span>{task.recurrence_label || "Recurring"}</span>
                  </>
                )}
              </span>
            )}

            {/* Category badge */}
            {categoryName && (
              <span className="badge-pill badge-category" title={`Category: ${categoryName}`}>
                {categoryName}
              </span>
            )}

            {/* Priority badge */}
            <span
              className={`badge-pill badge-priority badge-priority-${task.priority.toLowerCase()}`}
            >
              {task.priority}
            </span>

            {/* Status badge */}
            <span className={`badge-pill badge-status badge-${task.status.toLowerCase()}`}>
              {STATUS_LABELS[task.status]}
            </span>
          </div>
        </div>

        {/* Optional Description */}
        {task.description && <p className="task-description">{task.description}</p>}

        {/* Tags Row */}
        {tags.length > 0 && (
          <div className="task-tags-row">
            {tags.map((tag) => (
              <span
                key={tag.id}
                className="task-tag-chip"
                style={{
                  backgroundColor: `${tag.color}15`,
                  color: tag.color,
                  borderColor: `${tag.color}35`,
                }}
              >
                #{tag.name}
              </span>
            ))}
          </div>
        )}

        {/* Meta Line: Subtasks progress, due date, timestamps */}
        <div className="task-meta-line">
          {/* Subtasks Progress (clickable to preview & complete steps) */}
          {totalSubtasks > 0 && (
            <button
              type="button"
              className={`task-subtasks-indicator clickable ${completedSubtasks === totalSubtasks ? "all-done" : ""} ${subtasksExpanded ? "expanded" : ""}`}
              onClick={() => setSubtasksExpanded((prev) => !prev)}
              aria-expanded={subtasksExpanded}
              title={`${completedSubtasks} of ${totalSubtasks} subtasks completed (${subtasksPercent}%). Click to ${subtasksExpanded ? "hide" : "view & complete"} subtasks.`}
            >
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2.5" stroke="currentColor" className="subtask-check-icon">
                <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              <span className="subtasks-count">
                {completedSubtasks}/{totalSubtasks}
              </span>
              <div className="subtasks-mini-bar" aria-hidden="true">
                <div
                  className="subtasks-mini-fill"
                  style={{ width: `${subtasksPercent}%` }}
                />
              </div>
              <svg
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth="2.5"
                stroke="currentColor"
                className={`subtasks-chevron ${subtasksExpanded ? "open" : ""}`}
                aria-hidden="true"
              >
                <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 8.25l-7.5 7.5-7.5-7.5" />
              </svg>
            </button>
          )}

          {dueStatus && (
            <div className={`due-pill due-${dueStatus.type}`}>
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  d="M6.75 3v2.25M17.25 3v2.25M3 18.75V7.5a2.25 2.25 0 012.25-2.25h13.5A2.25 2.25 0 0121 7.5v11.25m-18 0A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75m-18 0v-7.5A2.25 2.25 0 015.25 9h13.5A2.25 2.25 0 0121 11.25v7.5"
                />
              </svg>
              <span>{dueStatus.label}</span>
            </div>
          )}

          {!task.due_date && <span className="no-due">No deadline</span>}

          <span className="meta-separator">•</span>
          <span className="created-text">
            Added {new Date(task.created_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })}
          </span>
        </div>

        {/* Expandable Inline Subtasks Preview & Quick-Toggle */}
        {totalSubtasks > 0 && subtasksExpanded && (
          <div className="subtasks-preview-section">
            <ul className="subtasks-preview-list" aria-label={`Subtasks for ${task.title}`}>
              {subtasks.map((st) => (
                <li key={st.id} className={`subtask-mini-item ${st.is_completed ? "done" : ""}`}>
                  <label className="subtask-mini-label">
                    <input
                      type="checkbox"
                      checked={st.is_completed}
                      onChange={() => onToggleSubtask?.(task, st.id)}
                      disabled={!onToggleSubtask}
                    />
                    <span>{st.title}</span>
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* T-004 Optional Review Actions Slot */}
        {reviewActions && (
          <div className="task-review-actions-slot">{reviewActions}</div>
        )}
      </div>

      {/* Controls & Action Buttons */}
      <div className="task-actions">
        {/* Status Quick Select */}
        <select
          className="task-status-select"
          value={task.status}
          onChange={(e) => onStatusChange(task, e.target.value as TaskStatus)}
          aria-label={`Change status for ${task.title}`}
        >
          {STATUS_OPTIONS.map((status) => (
            <option key={status} value={status}>
              {STATUS_LABELS[status]}
            </option>
          ))}
        </select>

        {/* Phase 1: Recurring Task History & Quick Skip */}
        {task.is_recurring && onViewHistory && (
          <button
            type="button"
            className="action-icon-btn"
            onClick={() => onViewHistory(task)}
            title="View completion history, streaks, pause & reschedule"
            aria-label={`History for ${task.title}`}
          >
            <ChartBarIcon size={16} />
            <span className="btn-label">History</span>
          </button>
        )}

        {task.is_recurring &&
          onSkipOccurrence &&
          task.active_occurrence &&
          (task.active_occurrence.status === "Pending" ||
            task.active_occurrence.status === "InProgress") && (
            <button
              type="button"
              className="action-icon-btn"
              onClick={() => onSkipOccurrence(task)}
              title="Skip this occurrence"
              aria-label={`Skip occurrence for ${task.title}`}
            >
              <ForwardIcon size={16} />
              <span className="btn-label">Skip</span>
            </button>
          )}

        {/* Edit Button */}
        <button
          type="button"
          className="action-icon-btn edit"
          onClick={() => onEdit(task)}
          title="Edit task & view details"
          aria-label={`Edit task ${task.title}`}
        >
          <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M16.862 4.487l1.687-1.688a1.875 1.875 0 112.652 2.652L10.582 16.07a4.5 4.5 0 01-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 011.13-1.897l8.932-8.931zm0 0L19.5 7.125M18 14v4.75A2.25 2.25 0 0115.75 21H5.25A2.25 2.25 0 013 18.75V8.25A2.25 2.25 0 015.25 6H10"
            />
          </svg>
          <span className="btn-label">Edit</span>
        </button>

        {/* Delete Button */}
        <button
          type="button"
          className="action-icon-btn delete"
          onClick={() => onDelete(task)}
          title="Delete task"
          aria-label={`Delete task ${task.title}`}
        >
          <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M14.74 9l-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 01-2.244 2.077H8.084a2.25 2.25 0 01-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 00-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 013.478-.397m7.5 0v-.916c0-1.18-.91-2.164-2.09-2.201a51.964 51.964 0 00-3.32 0c-1.18.037-2.09 1.022-2.09 2.201v.916m7.5 0a48.667 48.667 0 00-7.5 0"
            />
          </svg>
        </button>
      </div>
    </li>
  );
}
