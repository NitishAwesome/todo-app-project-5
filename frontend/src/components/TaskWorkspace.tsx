import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { useReviewStatuses } from "../hooks/useReviewStatuses";
import { reviewApi } from "../reviewAPI";
import { taskApi, categoryApi } from "../taskAPI";
import { subtaskApi, tagApi } from "../productivityAPI";
import { recurrenceApi } from "../recurrenceAPI";
import { trashApi } from "../trashAPI";
import type { Task, TaskStatus, Category } from "../types/task";
import type { Tag } from "../types/productivity";
import type { ReviewItem, ReviewTarget } from "../types/review";
import ReviewTargetActions from "./ReviewTargetActions";
import TaskCard from "./TaskCard";
import TaskToolbar, {
  DEFAULT_FILTERS,
  type StatusFilter,
  type TaskFilters,
} from "./TaskToolbar";
import TaskHistoryModal from "./TaskHistoryModal";
import { ArrowPathIcon, CheckIcon, TrashIcon } from "./Icons";
import "./TaskDisplay.css";

const PRIORITY_ORDER = { High: 0, Medium: 1, Low: 2 } as const;

interface TaskWorkspaceProps {
  onEdit: (task: Task) => void;
  onAddTask?: () => void;
  initialStatusFilter?: StatusFilter;
  onOpenReviewSubmit?: (
    target: ReviewTarget,
    title: string,
    latest: ReviewItem | null
  ) => void;
  onOpenReviewHistory?: (target: ReviewTarget) => void;
  reviewRefreshSignal?: number;
}

export default function TaskWorkspace({
  onEdit,
  onAddTask,
  initialStatusFilter,
  onOpenReviewSubmit,
  onOpenReviewHistory,
  reviewRefreshSignal,
}: TaskWorkspaceProps) {
  const { user } = useAuth();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [tags, setTags] = useState<Tag[]>([]);
  const [filters, setFilters] = useState<TaskFilters>(() => ({
    ...DEFAULT_FILTERS,
    status: initialStatusFilter ?? "All",
  }));
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionSuccess, setActionSuccess] = useState("");

  // Phase 1: Recurring Task History modal state
  const [historyTaskId, setHistoryTaskId] = useState<number | null>(null);

  // Phase 2: Undo soft-delete toast state
  const [undoTarget, setUndoTarget] = useState<{
    taskId: number;
    title: string;
    scope: "series" | "occurrence";
    occurrenceId?: number | null;
  } | null>(null);

  // T-004: 1-click shortcut to submit a just-completed task/occurrence directly from the workspace banner
  const [quickReviewBanner, setQuickReviewBanner] = useState<{
    target: ReviewTarget;
    title: string;
    latest: ReviewItem | null;
    ctaLabel: string;
  } | null>(null);
  const bannerTimerRef = useRef<number | null>(null);
  const bannerRequestSeqRef = useRef(0);

  const scheduleBannerClear = useCallback((ms: number) => {
    if (bannerTimerRef.current !== null) {
      window.clearTimeout(bannerTimerRef.current);
    }
    bannerTimerRef.current = window.setTimeout(() => {
      setActionSuccess("");
      setUndoTarget(null);
      setQuickReviewBanner(null);
      bannerTimerRef.current = null;
    }, ms);
  }, []);

  useEffect(() => {
    return () => {
      if (bannerTimerRef.current !== null) {
        window.clearTimeout(bannerTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    bannerRequestSeqRef.current += 1;
    setQuickReviewBanner(null);
    setUndoTarget(null);
    setActionSuccess("");
  }, [user?.id]);

  // Phase 5: Bulk Selection & Toolbar state
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [bulkDueDate, setBulkDueDate] = useState("");

  // Keep filters in sync if parent changes initialStatusFilter
  useEffect(() => {
    if (initialStatusFilter) {
      setFilters((prev) => ({ ...prev, status: initialStatusFilter }));
    }
  }, [initialStatusFilter]);

  // Phase 5: Clear bulk selection whenever active filters/search change so hidden tasks are never silently mutated
  useEffect(() => {
    setSelectedIds([]);
  }, [filters]);

  // Load tasks, categories, and tags from FastAPI
  const loadData = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const [fetchedTasks, fetchedCategories, fetchedTags] = await Promise.all([
        taskApi.getAll(),
        categoryApi.getAll().catch(() => [] as Category[]),
        tagApi.getAll().catch(() => [] as Tag[]),
      ]);
      setTasks(fetchedTasks);
      setCategories(fetchedCategories);
      setTags(fetchedTags);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : "Failed to load tasks");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const toggleSelectTask = useCallback((taskId: number) => {
    setSelectedIds((prev) =>
      prev.includes(taskId) ? prev.filter((id) => id !== taskId) : [...prev, taskId]
    );
  }, []);

  async function runBulkAction(
    action:
      | "complete"
      | "pending"
      | "set_priority"
      | "set_category"
      | "add_tags"
      | "remove_tags"
      | "reschedule"
      | "trash",
    extra?: {
      priority?: "Low" | "Medium" | "High";
      category_id?: number | null;
      tag_ids?: number[];
      due_date?: string;
    }
  ) {
    if (selectedIds.length === 0) return;
    if (action === "trash") {
      const ok = window.confirm(
        `Move ${selectedIds.length} selected task(s) to Trash?\n\nYou can restore them within 30 days from Trash.`
      );
      if (!ok) return;
    }
    setBulkBusy(true);
    setActionError("");
    setActionSuccess("");
    try {
      const res = await taskApi.bulkAction({
        task_ids: selectedIds,
        action,
        ...extra,
      });
      await loadData();
      setSelectedIds([]);
      if (res.skipped_count > 0) {
        const firstReason = res.skipped_items[0]?.reason || "constraints";
        setActionSuccess(`${res.message} (${res.skipped_count} skipped: ${firstReason})`);
      } else {
        setActionSuccess(res.message);
      }
      setTimeout(() => setActionSuccess(""), 4500);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Bulk operation failed");
    } finally {
      setBulkBusy(false);
    }
  }

  // Build a lookup map of category ID -> Name
  const categoriesMap = useMemo(() => {
    const map: Record<number, string> = {};
    for (const c of categories) {
      map[c.id] = c.name;
    }
    return map;
  }, [categories]);

  const resolveQuickReviewBanner = useCallback(
    async (
      target: ReviewTarget,
      targetTitle: string,
      taskDisplayTitle: string,
      occDate?: string
    ) => {
      if (!onOpenReviewSubmit) return;
      const reqSeq = ++bannerRequestSeqRef.current;
      const baseSuccess = occDate
        ? `Completed "${taskDisplayTitle}" (${occDate}).`
        : `Completed "${taskDisplayTitle}". Great work!`;

      setQuickReviewBanner(null);
      setActionSuccess(
        occDate
          ? `${baseSuccess} Checking review status...`
          : baseSuccess
      );
      scheduleBannerClear(5000);

      try {
        const res = await reviewApi.getStatuses([target]);
        if (bannerRequestSeqRef.current !== reqSeq) {
          return;
        }
        const matchedEntry = Array.isArray(res?.items)
          ? res.items.find(
              (entry) =>
                entry.target_type === target.target_type &&
                entry.target_id === target.target_id
            )
          : undefined;
        if (!matchedEntry) {
          // Unknown status: keep quick-submit disabled.
          setQuickReviewBanner(null);
          setActionSuccess(
            occDate
              ? `${baseSuccess} Open History to check review status.`
              : baseSuccess
          );
          scheduleBannerClear(5000);
          return;
        }

        const latest = matchedEntry.latest ?? null;
        if (latest === null) {
          setQuickReviewBanner({
            target,
            title: targetTitle,
            latest: null,
            ctaLabel: occDate
              ? `Submit occurrence (${occDate}) for review`
              : "Submit for review",
          });
          setActionSuccess(
            occDate
              ? `${baseSuccess} Ready to submit this occurrence for review.`
              : baseSuccess
          );
          scheduleBannerClear(10000);
        } else if (latest.review_status === "changes_requested") {
          setQuickReviewBanner({
            target,
            title: targetTitle,
            latest,
            ctaLabel: occDate
              ? `Resubmit occurrence (${occDate}) for review`
              : "Resubmit for review",
          });
          setActionSuccess(
            occDate
              ? `${baseSuccess} Admin requested changes — ready to resubmit.`
              : `${baseSuccess} Admin requested changes — ready to resubmit.`
          );
          scheduleBannerClear(10000);
        } else {
          // pending_review, approved, or rejected: never enable quick submit/resubmit.
          setQuickReviewBanner(null);
          const statusNote =
            latest.review_status === "pending_review"
              ? "Review is already pending."
              : latest.review_status === "approved"
                ? "Already approved by admin."
                : "Review is finalized (Rejected).";
          setActionSuccess(`${baseSuccess} ${statusNote}`);
          scheduleBannerClear(5000);
        }
      } catch {
        if (bannerRequestSeqRef.current !== reqSeq) {
          return;
        }
        // Authoritative lookup failed (unknown status): never assume submittable.
        setQuickReviewBanner(null);
        setActionSuccess(
          occDate
            ? `${baseSuccess} Could not verify review status — check History.`
            : baseSuccess
        );
        scheduleBannerClear(5000);
      }
    },
    [onOpenReviewSubmit, scheduleBannerClear]
  );

  // Handle status update (e.g. checkbox or status select)
  async function handleStatusChange(task: Task, status: TaskStatus) {
    bannerRequestSeqRef.current += 1;
    setActionError("");
    setActionSuccess("");
    setQuickReviewBanner(null);
    const completingOcc =
      task.is_recurring && status === "Completed" && task.active_occurrence
        ? task.active_occurrence
        : null;
    try {
      const updated = await taskApi.update(task.id, {
        status,
        ...(task.is_recurring && task.active_occurrence
          ? { occurrence_id: task.active_occurrence.id }
          : {}),
      });
      setTasks((prev) => prev.map((t) => (t.id === task.id ? updated : t)));
      if (completingOcc && onOpenReviewSubmit) {
        await resolveQuickReviewBanner(
          { target_type: "occurrence", target_id: completingOcc.id },
          completingOcc.title_override || task.title,
          task.title,
          completingOcc.scheduled_date
        );
      } else if (!task.is_recurring && status === "Completed" && onOpenReviewSubmit) {
        await resolveQuickReviewBanner(
          { target_type: "task", target_id: task.id },
          task.title,
          task.title
        );
      } else {
        setActionSuccess(
          status === "Completed"
            ? `Completed "${task.title}". Great work!`
            : `Moved "${task.title}" to ${status}.`
        );
        scheduleBannerClear(3500);
      }
    } catch (e) {
      const errWithStatus = e as Error & { status?: number };
      if (errWithStatus.status === 409 && status === "Completed") {
        const override = window.confirm(
          `${errWithStatus.message}\n\nDo you want to complete "${task.title}" anyway (override prerequisite dependency)?`
        );
        if (override) {
          try {
            const updated = await taskApi.update(task.id, {
              status,
              force_override: true,
            });
            setTasks((prev) => prev.map((t) => (t.id === task.id ? updated : t)));
            if (!task.is_recurring && onOpenReviewSubmit) {
              await resolveQuickReviewBanner(
                { target_type: "task", target_id: task.id },
                task.title,
                task.title
              );
            } else {
              setActionSuccess(`Completed "${task.title}" (dependency override applied).`);
              scheduleBannerClear(3500);
            }
            return;
          } catch (ovErr) {
            setActionError(ovErr instanceof Error ? ovErr.message : "Override failed");
            return;
          }
        }
      }
      setActionError(e instanceof Error ? e.message : "Failed to update task status");
    }
  }

  // Handle inline subtask checkbox toggle from TaskCard
  async function handleToggleSubtask(task: Task, subtaskId: number) {
    setActionError("");
    try {
      const occId = task.is_recurring ? task.active_occurrence?.id : undefined;
      const updated = await subtaskApi.toggle(subtaskId, occId);
      setTasks((prev) =>
        prev.map((t) =>
          t.id === task.id
            ? {
                ...t,
                subtasks: (t.subtasks || []).map((s) => (s.id === subtaskId ? updated : s)),
              }
            : t
        )
      );
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Failed to update subtask");
    }
  }

  // Handle skipping single recurring occurrence
  async function handleSkipOccurrence(task: Task) {
    if (!task.active_occurrence) return;
    setActionError("");
    setActionSuccess("");
    try {
      await recurrenceApi.skipOccurrence(task.active_occurrence.id);
      await loadData();
      setActionSuccess(`Skipped today's occurrence for "${task.title}".`);
      setTimeout(() => setActionSuccess(""), 3500);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Failed to skip occurrence");
    }
  }

  // Handle task soft deletion to Trash with recurring scope support & immediate Undo
  async function handleDelete(task: Task) {
    let deleteScope: "series" | "occurrence" = "series";
    let occId: number | undefined;

    if (task.is_recurring && task.active_occurrence) {
      const onlyOcc = window.confirm(
        `"${task.title}" is a recurring task.\n\nClick OK to move ONLY today's occurrence (${task.active_occurrence.scheduled_date}) to Trash, or Cancel to choose deleting the entire recurring series.`
      );
      if (onlyOcc) {
        deleteScope = "occurrence";
        occId = task.active_occurrence.id;
      } else {
        const wholeSeries = window.confirm(
          `Move the ENTIRE recurring series "${task.title}" to Trash?\n\nYou can restore it within 30 days from Trash.`
        );
        if (!wholeSeries) return;
      }
    } else {
      const confirmed = window.confirm(
        `Move "${task.title}" to Trash?\n\nYou can restore it anytime within 30 days from Trash.`
      );
      if (!confirmed) return;
    }

    setActionError("");
    try {
      const res = await taskApi.remove(task.id, {
        scope: deleteScope,
        occurrenceId: occId,
      });
      await loadData();
      setUndoTarget({
        taskId: res.task_id,
        title: task.title,
        scope: deleteScope,
        occurrenceId: res.occurrence_id,
      });
      setActionSuccess(res.message);
      setTimeout(() => {
        setActionSuccess("");
        setUndoTarget(null);
      }, 8000);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Failed to move task to Trash");
    }
  }

  async function handleUndoDelete() {
    if (!undoTarget) return;
    try {
      if (undoTarget.scope === "occurrence" && undoTarget.occurrenceId) {
        await trashApi.restoreOccurrence(undoTarget.occurrenceId);
      } else {
        await trashApi.restore(undoTarget.taskId);
      }
      setUndoTarget(null);
      setActionSuccess(`Restored "${undoTarget.title}" from Trash.`);
      await loadData();
      setTimeout(() => setActionSuccess(""), 3500);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Failed to undo delete");
    }
  }

  // Calculate real status counts for toolbar tabs
  const counts = useMemo<Record<StatusFilter, number>>(
    () => ({
      All: tasks.length,
      Pending: tasks.filter((t) => t.status === "Pending").length,
      InProgress: tasks.filter((t) => t.status === "InProgress").length,
      Completed: tasks.filter((t) => t.status === "Completed").length,
    }),
    [tasks]
  );

  // Filter and sort the tasks list
  const visibleTasks = useMemo(() => {
    const search = filters.search.trim().toLowerCase();
    const today = new Date();
    today.setHours(0, 0, 0, 0);

    const filtered = tasks.filter((t) => {
      // 1. Status Filter
      if (filters.status !== "All" && t.status !== filters.status) {
        return false;
      }

      // 2. Priority Filter
      if (filters.priority !== "All" && t.priority !== filters.priority) {
        return false;
      }

      // 3. Category Filter
      if (filters.categoryId !== "all" && t.category_id !== filters.categoryId) {
        return false;
      }

      // 4. Tag Filter
      if (filters.tagId !== "all") {
        const taskTags = t.tags || [];
        if (!taskTags.some((tag) => tag.id === filters.tagId)) {
          return false;
        }
      }

      // 5. Due Date Filter
      if (filters.dueDate !== "all") {
        if (!t.due_date) return false;
        const [y, m, d] = t.due_date.slice(0, 10).split("-").map(Number);
        const due = new Date(y, m - 1, d);
        due.setHours(0, 0, 0, 0);
        const diffDays = Math.round((due.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));

        if (filters.dueDate === "overdue") {
          if (t.status === "Completed" || diffDays >= 0) return false;
        } else if (filters.dueDate === "today") {
          if (diffDays !== 0) return false;
        } else if (filters.dueDate === "week") {
          if (diffDays < 0 || diffDays > 7) return false;
        }
      }

      // 6. Search Filter (searches title, description, and recurrence label)
      if (search !== "") {
        const titleMatch = t.title.toLowerCase().includes(search);
        const descMatch = t.description ? t.description.toLowerCase().includes(search) : false;
        const recMatch = t.recurrence_label ? t.recurrence_label.toLowerCase().includes(search) : false;
        if (!titleMatch && !descMatch && !recMatch) return false;
      }

      return true;
    });

    // Sorting
    return [...filtered].sort((a, b) => {
      if (filters.sort === "priority") {
        return PRIORITY_ORDER[a.priority] - PRIORITY_ORDER[b.priority];
      }
      if (filters.sort === "dueDate") {
        if (!a.due_date && !b.due_date) return 0;
        if (!a.due_date) return 1;
        if (!b.due_date) return -1;
        return a.due_date.localeCompare(b.due_date);
      }
      if (filters.sort === "title") {
        return a.title.localeCompare(b.title);
      }
      // default: newest first
      return b.created_at.localeCompare(a.created_at);
    });
  }, [tasks, filters]);

  // T-004: Batched review status lookup for visible non-recurring tasks
  const taskReviewTargets = useMemo<ReviewTarget[]>(() => {
    return visibleTasks
      .filter((t) => !t.is_recurring)
      .map((t) => ({ target_type: "task" as const, target_id: t.id }));
  }, [visibleTasks]);

  const {
    loading: reviewStatusesLoading,
    error: reviewStatusesError,
    refresh: refreshTaskReviewStatuses,
    getStatus: getTaskReviewStatus,
  } = useReviewStatuses(taskReviewTargets, {
    enabled:
      Boolean(user) &&
      Boolean(onOpenReviewSubmit) &&
      taskReviewTargets.length > 0,
    accountKey: user?.id ?? null,
  });

  useEffect(() => {
    if (reviewRefreshSignal && reviewRefreshSignal > 0) {
      refreshTaskReviewStatuses();
    }
  }, [reviewRefreshSignal, refreshTaskReviewStatuses]);

  // Loading state
  if (loading) {
    return (
      <div className="planova-workspace-loading" role="status">
        <div className="workspace-spinner" />
        <p>Loading your tasks and categories...</p>
      </div>
    );
  }

  // Error state
  if (loadError) {
    return (
      <div className="planova-workspace-error" role="alert">
        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z"
          />
        </svg>
        <h3>Failed to load tasks</h3>
        <p>{loadError}</p>
        <button type="button" className="btn-retry" onClick={loadData}>
          Try Again
        </button>
      </div>
    );
  }

  return (
    <div className="planova-task-workspace">
      {/* Toast Alert Notifications */}
      {actionSuccess && (
        <div className="workspace-banner workspace-banner-success" role="status">
          <span>{actionSuccess}</span>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
            {quickReviewBanner && onOpenReviewSubmit && (
              <button
                type="button"
                className="btn btn-primary"
                style={{ padding: "4px 12px", fontSize: "0.8rem" }}
                onClick={() => {
                  const item = quickReviewBanner;
                  setActionSuccess("");
                  setQuickReviewBanner(null);
                  onOpenReviewSubmit(item.target, item.title, item.latest);
                }}
              >
                {quickReviewBanner.ctaLabel}
              </button>
            )}
            {undoTarget && (
              <button
                type="button"
                className="btn btn-secondary"
                style={{ padding: "3px 10px", fontSize: "0.78rem" }}
                onClick={handleUndoDelete}
              >
                Undo
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setActionSuccess("");
                setUndoTarget(null);
                setQuickReviewBanner(null);
              }}
            >
              &times;
            </button>
          </div>
        </div>
      )}

      {actionError && (
        <div className="workspace-banner workspace-banner-error" role="alert">
          <span>{actionError}</span>
          <button type="button" onClick={() => setActionError("")}>
            &times;
          </button>
        </div>
      )}

      {/* Workspace Quick Actions Bar */}
      {onAddTask && (
        <div style={{ display: "flex", justifyContent: "flex-end", alignItems: "center", marginBottom: "1rem" }}>
          <button type="button" className="btn btn-primary" onClick={onAddTask}>
            + New Task
          </button>
        </div>
      )}

      {/* Toolbar & Filters */}
      <TaskToolbar
        filters={filters}
        counts={counts}
        categories={categories}
        tags={tags}
        onChange={setFilters}
      />

      {/* Phase 5: Bulk Selection Header + Floating/Sticky Action Toolbar */}
      {visibleTasks.length > 0 && (
        <div className="bulk-select-bar">
          <div className="bulk-select-left">
            <button
              type="button"
              className="btn btn-secondary"
              style={{ padding: "5px 11px", fontSize: "0.8rem" }}
              onClick={() => {
                const visibleIds = visibleTasks.map((t) => t.id);
                const allSelected =
                  visibleIds.length > 0 && visibleIds.every((id) => selectedIds.includes(id));
                setSelectedIds(allSelected ? [] : visibleIds);
              }}
            >
              {visibleTasks.length > 0 && visibleTasks.every((t) => selectedIds.includes(t.id))
                ? "Clear Selection"
                : `Select All Visible (${visibleTasks.length})`}
            </button>
            {selectedIds.length > 0 && (
              <>
                <span className="bulk-count-pill">{selectedIds.length} selected</span>
                <button
                  type="button"
                  className="btn btn-secondary"
                  style={{ padding: "4px 9px", fontSize: "0.78rem" }}
                  onClick={() => setSelectedIds([])}
                >
                  Clear
                </button>
              </>
            )}
          </div>
        </div>
      )}

      {selectedIds.length > 0 && (
        <div className="bulk-action-toolbar" role="region" aria-label="Bulk actions toolbar">
          <button
            type="button"
            className="bulk-btn bulk-btn-success"
            disabled={bulkBusy}
            onClick={() => runBulkAction("complete")}
            style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}
          >
            <CheckIcon size={14} />
            <span>Complete</span>
          </button>
          <button
            type="button"
            className="bulk-btn"
            disabled={bulkBusy}
            onClick={() => runBulkAction("pending")}
            style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}
          >
            <ArrowPathIcon size={14} />
            <span>Pending</span>
          </button>

          <select
            className="bulk-select"
            value=""
            disabled={bulkBusy}
            aria-label="Bulk set priority"
            onChange={(e) => {
              if (e.target.value) {
                runBulkAction("set_priority", {
                  priority: e.target.value as "Low" | "Medium" | "High",
                });
              }
            }}
          >
            <option value="">Set Priority...</option>
            <option value="High">High</option>
            <option value="Medium">Medium</option>
            <option value="Low">Low</option>
          </select>

          <select
            className="bulk-select"
            value=""
            disabled={bulkBusy}
            aria-label="Bulk set category"
            onChange={(e) => {
              const val = e.target.value;
              if (val === "none") {
                runBulkAction("set_category", { category_id: null });
              } else if (val) {
                runBulkAction("set_category", { category_id: Number(val) });
              }
            }}
          >
            <option value="">Set Category...</option>
            <option value="none">Uncategorized</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>

          {tags.length > 0 && (
            <select
              className="bulk-select"
              value=""
              disabled={bulkBusy}
              aria-label="Bulk add tag"
              onChange={(e) => {
                if (e.target.value) {
                  runBulkAction("add_tags", { tag_ids: [Number(e.target.value)] });
                }
              }}
            >
              <option value="">+ Add Tag...</option>
              {tags.map((tg) => (
                <option key={tg.id} value={tg.id}>
                  #{tg.name}
                </option>
              ))}
            </select>
          )}

          {tags.length > 0 && (
            <select
              className="bulk-select"
              value=""
              disabled={bulkBusy}
              aria-label="Bulk remove tag"
              onChange={(e) => {
                if (e.target.value) {
                  runBulkAction("remove_tags", { tag_ids: [Number(e.target.value)] });
                }
              }}
            >
              <option value="">- Remove Tag...</option>
              {tags.map((tg) => (
                <option key={tg.id} value={tg.id}>
                  #{tg.name}
                </option>
              ))}
            </select>
          )}

          <div style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
            <input
              type="date"
              className="bulk-select"
              value={bulkDueDate}
              onChange={(e) => setBulkDueDate(e.target.value)}
              aria-label="Bulk reschedule due date"
            />
            <button
              type="button"
              className="bulk-btn"
              disabled={bulkBusy || !bulkDueDate}
              onClick={() => runBulkAction("reschedule", { due_date: bulkDueDate })}
            >
              Reschedule
            </button>
          </div>

          <button
            type="button"
            className="bulk-btn bulk-btn-danger"
            disabled={bulkBusy}
            onClick={() => runBulkAction("trash")}
            style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}
          >
            <TrashIcon size={14} />
            <span>Trash</span>
          </button>
        </div>
      )}

      {/* Visible Tasks List */}
      {visibleTasks.length === 0 ? (
        <div className="workspace-empty-state">
          <div className="empty-icon-wrap" aria-hidden="true">
            <svg fill="none" viewBox="0 0 24 24" strokeWidth="1.75" stroke="currentColor">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M9 12h3.75M9 15h3.75M9 18h3.75m3 .75H18a2.25 2.25 0 002.25-2.25V6.108c0-1.135-.845-2.098-1.976-2.192a48.424 48.424 0 00-1.123-.08m-5.801 0c-.065.21-.1.433-.1.664 0 .414.336.75.75.75h4.5a.75.75 0 00.75-.75 2.25 2.25 0 00-.1-.664m-5.8 0A2.251 2.251 0 0113.5 2.25H15c1.012 0 1.867.668 2.15 1.586m-5.8 0c-.376.023-.75.05-1.124.08C9.095 4.01 8.25 4.973 8.25 6.108V8.25m0 0H4.875c-.621 0-1.125.504-1.125 1.125v11.25c0 .621.504 1.125 1.125 1.125h9.75c.621 0 1.125-.504 1.125-1.125V9.375c0-.621-.504-1.125-1.125-1.125H8.25zM6.75 12h.008v.008H6.75V12zm0 3h.008v.008H6.75V15zm0 3h.008v.008H6.75V18z"
              />
            </svg>
          </div>
          <h3>No tasks match your criteria</h3>
          <p>
            {tasks.length === 0
              ? "You haven't created any tasks yet. Click below to add your first task."
              : "Try adjusting your search query, status tabs, or filters."}
          </p>
          {onAddTask && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={onAddTask}
            >
              + Create First Task
            </button>
          )}
        </div>
      ) : (
        <ul className="planova-tasks-list" aria-label="Tasks list">
          {visibleTasks.map((task) => {
            const isEligiblePersonalTarget =
              !task.is_recurring &&
              Boolean(onOpenReviewSubmit) &&
              Boolean(onOpenReviewHistory);

            return (
              <TaskCard
                key={task.id}
                task={task}
                categoriesMap={categoriesMap}
                onStatusChange={handleStatusChange}
                onDelete={handleDelete}
                onEdit={onEdit}
                onViewHistory={(t) => setHistoryTaskId(t.id)}
                onSkipOccurrence={handleSkipOccurrence}
                onToggleSubtask={handleToggleSubtask}
                selected={selectedIds.includes(task.id)}
                onToggleSelect={toggleSelectTask}
                reviewActions={
                  isEligiblePersonalTarget ? (
                    <ReviewTargetActions
                      target={{ target_type: "task", target_id: task.id }}
                      title={task.title}
                      completed={task.status === "Completed"}
                      latest={getTaskReviewStatus({
                        target_type: "task",
                        target_id: task.id,
                      })}
                      loading={reviewStatusesLoading}
                      error={reviewStatusesError ?? undefined}
                      onRefresh={refreshTaskReviewStatuses}
                      onSubmit={onOpenReviewSubmit!}
                      onViewFeedback={onOpenReviewHistory!}
                    />
                  ) : undefined
                }
              />
            );
          })}
        </ul>
      )}

      {/* Phase 1: Recurring Task Completion History, Streaks, Pause & Reschedule */}
      <TaskHistoryModal
        open={historyTaskId !== null}
        taskId={historyTaskId}
        onClose={() => setHistoryTaskId(null)}
        onChanged={loadData}
        onOpenReviewSubmit={onOpenReviewSubmit}
        onOpenReviewHistory={onOpenReviewHistory}
        reviewRefreshSignal={reviewRefreshSignal}
      />
    </div>
  );
}
