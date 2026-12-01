import { useEffect, useState, useCallback } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { taskApi, categoryApi, dependencyApi } from "../taskAPI";
import { subtaskApi, tagApi, reminderApi, activityApi } from "../productivityAPI";
import { recurrenceApi } from "../recurrenceAPI";
import {
  CheckCircleIcon,
  ClockIcon,
  ExclamationTriangleIcon,
  LinkIcon,
  LockClosedIcon,
  RepeatIcon,
  TrashIcon,
} from "./Icons";
import type { Task, TaskStatus, Category } from "../types/task";
import type { Subtask, Tag, Reminder, TaskActivityLog } from "../types/productivity";
import type { TaskDependencyInfo } from "../types/dependency";
import type {
  RecurrenceEditScope,
  RecurrenceEndType,
  RecurrenceFrequency,
  RecurrenceIntervalUnit,
  RecurrencePreviewResponse,
  RecurrenceRuleConfig,
} from "../types/recurrence";
import "./TaskFormModal.css";

const WEEKDAY_OPTIONS = [
  { id: 1, label: "Mon" },
  { id: 2, label: "Tue" },
  { id: 3, label: "Wed" },
  { id: 4, label: "Thu" },
  { id: 5, label: "Fri" },
  { id: 6, label: "Sat" },
  { id: 7, label: "Sun" },
];

// Validation rules
const taskSchema = z.object({
  title: z
    .string()
    .trim()
    .min(1, "Title is required")
    .max(255, "Title must be 255 characters or less"),
  description: z.string().optional(),
  category_id: z
    .union([z.number(), z.string()])
    .nullable()
    .optional(),
  priority: z.enum(["Low", "Medium", "High"]),
  due_date: z.string().optional(),
  due_time: z.string().optional(),
  status: z.enum(["Pending", "InProgress", "Completed"]),
});

type FormValues = z.infer<typeof taskSchema>;

interface TaskFormModalProps {
  open: boolean;
  mode: "add" | "edit";
  task?: Task | null;
  initialDueDate?: string | null;
  initialStatus?: TaskStatus;
  onClose: () => void;
  onSaved: () => void;
}

const emptyValues: FormValues = {
  title: "",
  description: "",
  category_id: null,
  priority: "Medium",
  due_date: "",
  due_time: "",
  status: "Pending",
};

const TAG_COLOR_PALETTE = [
  "#3b82f6", // Blue
  "#10b981", // Green
  "#f59e0b", // Amber
  "#ef4444", // Red
  "#8b5cf6", // Purple
  "#ec4899", // Pink
  "#06b6d4", // Cyan
  "#64748b", // Slate
];

function toFormValues(task?: Task | null): FormValues {
  if (!task) return emptyValues;
  return {
    title: task.title,
    description: task.description ?? "",
    category_id: task.category_id ?? null,
    priority: task.priority,
    due_date: task.due_date ? task.due_date.slice(0, 10) : "",
    due_time: task.due_time ? String(task.due_time).slice(0, 5) : "",
    status: task.status,
  };
}

export default function TaskFormModal({
  open,
  mode,
  task,
  initialDueDate,
  initialStatus,
  onClose,
  onSaved,
}: TaskFormModalProps) {
  const [activeModalTab, setActiveModalTab] = useState<
    "details" | "subtasks" | "tags" | "dependencies" | "reminder" | "activity"
  >("details");

  const [apiError, setApiError] = useState("");
  const [success, setSuccess] = useState("");
  const [categories, setCategories] = useState<Category[]>([]);
  const [categoriesLoading, setCategoriesLoading] = useState(false);

  // Quick inline category creator
  const [showNewCatInput, setShowNewCatInput] = useState(false);
  const [newCatName, setNewCatName] = useState("");
  const [newCatError, setNewCatError] = useState("");
  const [newCatSaving, setNewCatSaving] = useState(false);

  // Step 7: Subtasks state
  const [subtasks, setSubtasks] = useState<Subtask[]>([]);
  const [newSubtaskTitle, setNewSubtaskTitle] = useState("");
  const [subtaskLoading, setSubtaskLoading] = useState(false);

  // Step 7: Tags state
  const [allTags, setAllTags] = useState<Tag[]>([]);
  const [selectedTagIds, setSelectedTagIds] = useState<number[]>([]);
  const [showNewTagInput, setShowNewTagInput] = useState(false);
  const [newTagName, setNewTagName] = useState("");
  const [newTagColor, setNewTagColor] = useState(TAG_COLOR_PALETTE[0]);
  const [tagSaving, setTagSaving] = useState(false);

  // Step 7 + Phase 4: Multiple Reminders state
  const [taskReminders, setTaskReminders] = useState<Reminder[]>([]);
  const [reminderDateTime, setReminderDateTime] = useState("");
  const [reminderRecurring, setReminderRecurring] = useState(false);
  const [reminderSaving, setReminderSaving] = useState(false);
  const [reminderMessage, setReminderMessage] = useState("");
  const [quickReminderPreset, setQuickReminderPreset] = useState<
    "none" | "at_time" | "10_min_before" | "30_min_before" | "1_hour_before" | "1_day_before"
  >("none");

  // Step 7: Activity history state
  const [activityLogs, setActivityLogs] = useState<TaskActivityLog[]>([]);
  const [activityLoading, setActivityLoading] = useState(false);

  // Phase 6: Task Dependencies state
  const [depInfo, setDepInfo] = useState<TaskDependencyInfo | null>(null);
  const [availableDepTasks, setAvailableDepTasks] = useState<Task[]>([]);
  const [selectedPrereqId, setSelectedPrereqId] = useState<string>("");
  const [depError, setDepError] = useState("");
  const [depSaving, setDepSaving] = useState(false);

  // Phase 1: Recurrence configuration state
  const [repeatFreq, setRepeatFreq] = useState<"none" | RecurrenceFrequency>("none");
  const [intervalValue, setIntervalValue] = useState(1);
  const [intervalUnit, setIntervalUnit] = useState<RecurrenceIntervalUnit>("day");
  const [weekdays, setWeekdays] = useState<number[]>([]);
  const [endType, setEndType] = useState<RecurrenceEndType>("never");
  const [endDate, setEndDate] = useState("");
  const [maxOccurrences, setMaxOccurrences] = useState<number>(10);
  const [editScope, setEditScope] = useState<RecurrenceEditScope>("entire_series");
  const [previewData, setPreviewData] = useState<RecurrencePreviewResponse | null>(null);

  const localTimezone =
    task?.timezone ||
    Intl.DateTimeFormat().resolvedOptions().timeZone ||
    "UTC";

  const {
    register,
    handleSubmit,
    reset,
    setValue,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    resolver: zodResolver(taskSchema),
    defaultValues: emptyValues,
  });

  const watchedDueDate = watch("due_date");
  const watchedDueTime = watch("due_time");

  // Close modal on Escape key press
  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isSubmitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, isSubmitting, onClose]);

  // Load Categories & Tags
  const loadInitialData = useCallback(async () => {
    try {
      setCategoriesLoading(true);
      const [cats, tags] = await Promise.all([
        categoryApi.getAll().catch(() => [] as Category[]),
        tagApi.getAll().catch(() => [] as Tag[]),
      ]);
      setCategories(cats);
      setAllTags(tags);
    } catch (err) {
      console.error("Failed to load modal dependencies:", err);
    } finally {
      setCategoriesLoading(false);
    }
  }, []);

  // Load Task-specific subtasks, assigned tags, reminders & activity logs
  const loadTaskExtraData = useCallback(async (taskId: number, occurrenceId?: number) => {
    try {
      setSubtaskLoading(true);
      const [fetchedSubtasks, taskTags, remindersForTask, depData, allTasks] = await Promise.all([
        subtaskApi.getForTask(taskId, occurrenceId).catch(() => [] as Subtask[]),
        tagApi.getForTask(taskId).catch(() => [] as Tag[]),
        reminderApi.getAll(taskId).catch(() => [] as Reminder[]),
        dependencyApi.getForTask(taskId).catch(() => null),
        taskApi.getAll().catch(() => [] as Task[]),
      ]);
      setSubtasks(fetchedSubtasks);
      setSelectedTagIds(taskTags.map((t) => t.id));
      setTaskReminders(remindersForTask);
      setReminderDateTime("");
      setDepInfo(depData);
      setAvailableDepTasks(allTasks.filter((t) => t.id !== taskId && !t.is_recurring));
      setDepError("");
      setSelectedPrereqId("");
    } catch (err) {
      console.error("Failed to load task relations:", err);
    } finally {
      setSubtaskLoading(false);
    }
  }, []);

  // Reset or initialize modal
  useEffect(() => {
    if (open) {
      setActiveModalTab("details");
      setApiError("");
      setSuccess("");
      setShowNewCatInput(false);
      setNewCatName("");
      setNewCatError("");
      setShowNewTagInput(false);
      setNewTagName("");
      setReminderMessage("");
      setEditScope("entire_series");

      loadInitialData();

      if (mode === "edit" && task) {
        reset(toFormValues(task));
        loadTaskExtraData(task.id, task.active_occurrence?.id);
        if (task.is_recurring && task.recurrence_rule) {
          const r = task.recurrence_rule;
          setRepeatFreq(r.frequency);
          setIntervalValue(r.interval_value || 1);
          setIntervalUnit(r.interval_unit || "day");
          setWeekdays(r.weekdays || []);
          setEndType(r.end_type || "never");
          setEndDate(r.end_date || "");
          setMaxOccurrences(r.max_occurrences || 10);
        } else {
          setRepeatFreq("none");
          setIntervalValue(1);
          setIntervalUnit("day");
          setWeekdays([]);
          setEndType("never");
          setEndDate("");
          setMaxOccurrences(10);
        }
      } else {
        reset({
          ...emptyValues,
          due_date: initialDueDate ?? "",
          status: initialStatus ?? "Pending",
        });
        setSubtasks([]);
        setSelectedTagIds([]);
        setTaskReminders([]);
        setReminderDateTime("");
        setQuickReminderPreset("none");
        setActivityLogs([]);
        setRepeatFreq("none");
        setIntervalValue(1);
        setIntervalUnit("day");
        setWeekdays([]);
        setEndType("never");
        setEndDate("");
        setMaxOccurrences(10);
      }
    }
  }, [open, mode, task, initialDueDate, initialStatus, reset, loadInitialData, loadTaskExtraData]);

  // Live upcoming occurrence preview when recurrence is active
  useEffect(() => {
    if (!open || repeatFreq === "none") {
      setPreviewData(null);
      return;
    }
    const timer = setTimeout(() => {
      const cfg: RecurrenceRuleConfig = {
        frequency: repeatFreq,
        interval_value: intervalValue,
        interval_unit: intervalUnit,
        weekdays,
        start_date: watchedDueDate || null,
        scheduled_time: watchedDueTime
          ? watchedDueTime.length === 5
            ? `${watchedDueTime}:00`
            : watchedDueTime
          : null,
        timezone: localTimezone,
        end_type: endType,
        end_date: endType === "on_date" && endDate ? endDate : null,
        max_occurrences: endType === "after_count" ? maxOccurrences : null,
      };
      recurrenceApi
        .preview(cfg, 5)
        .then(setPreviewData)
        .catch(() => setPreviewData(null));
    }, 200);
    return () => clearTimeout(timer);
  }, [
    open,
    repeatFreq,
    intervalValue,
    intervalUnit,
    weekdays,
    watchedDueDate,
    watchedDueTime,
    endType,
    endDate,
    maxOccurrences,
    localTimezone,
  ]);

  // Load activity history when switching to activity tab
  useEffect(() => {
    if (open && activeModalTab === "activity" && task?.id) {
      setActivityLoading(true);
      activityApi
        .getForTask(task.id)
        .then((logs) => setActivityLogs(logs))
        .catch((err) => console.error("Failed to fetch activity logs:", err))
        .finally(() => setActivityLoading(false));
    }
  }, [open, activeModalTab, task?.id]);

  // Handle inline category creation
  const handleCreateCategory = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newCatName.trim()) {
      setNewCatError("Category name cannot be empty");
      return;
    }
    setNewCatError("");
    setNewCatSaving(true);
    try {
      const created = await categoryApi.create(newCatName.trim());
      setCategories((prev) => [...prev, created]);
      setValue("category_id", created.id);
      setNewCatName("");
      setShowNewCatInput(false);
    } catch (err) {
      setNewCatError(err instanceof Error ? err.message : "Failed to create category");
    } finally {
      setNewCatSaving(false);
    }
  };

  // Handle Subtask Actions
  const handleAddSubtask = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newSubtaskTitle.trim() || !task?.id) return;
    try {
      const created = await subtaskApi.create(task.id, newSubtaskTitle.trim());
      setSubtasks((prev) => [...prev, created]);
      setNewSubtaskTitle("");
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to add subtask");
    }
  };

  const handleToggleSubtask = async (subtaskId: number) => {
    try {
      const occId = task?.is_recurring ? task.active_occurrence?.id : undefined;
      const updated = await subtaskApi.toggle(subtaskId, occId);
      setSubtasks((prev) => prev.map((s) => (s.id === subtaskId ? updated : s)));
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to update subtask");
    }
  };

  const handleDeleteSubtask = async (subtaskId: number) => {
    try {
      await subtaskApi.delete(subtaskId);
      setSubtasks((prev) => prev.filter((s) => s.id !== subtaskId));
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to delete subtask");
    }
  };

  // Handle Tag Actions
  const handleToggleTag = (tagId: number) => {
    setSelectedTagIds((prev) =>
      prev.includes(tagId) ? prev.filter((id) => id !== tagId) : [...prev, tagId]
    );
  };

  const handleCreateTag = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTagName.trim()) return;
    setTagSaving(true);
    try {
      const cleanName = newTagName.trim().replace(/^#/, "");
      const created = await tagApi.create(cleanName, newTagColor);
      setAllTags((prev) => [...prev, created]);
      setSelectedTagIds((prev) => [...prev, created.id]);
      setNewTagName("");
      setShowNewTagInput(false);
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to create tag");
    } finally {
      setTagSaving(false);
    }
  };

  // Handle Multi-Reminder + Preset + Snooze Actions
  const handleSaveReminder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!task?.id || !reminderDateTime) return;
    setReminderSaving(true);
    setReminderMessage("");
    try {
      const browserTimezone =
        Intl.DateTimeFormat().resolvedOptions().timeZone || localTimezone;
      const created = await reminderApi.create(task.id, reminderDateTime, {
        preset_type: "custom",
        occurrence_id: task.is_recurring ? task.active_occurrence?.id ?? null : null,
        recurrence_enabled: Boolean(task.is_recurring && reminderRecurring),
        timezone: browserTimezone,
      });
      setTaskReminders((prev) => [...prev.filter((r) => r.id !== created.id), created]);
      setReminderDateTime("");
      setReminderMessage("Custom reminder scheduled.");
      window.dispatchEvent(new CustomEvent("planova:reminders-changed"));
      setTimeout(() => setReminderMessage(""), 3000);
    } catch (err) {
      setReminderMessage(err instanceof Error ? err.message : "Failed to set reminder");
    } finally {
      setReminderSaving(false);
    }
  };

  const handleAddPresetReminder = async (
    preset: "at_time" | "10_min_before" | "30_min_before" | "1_hour_before" | "1_day_before"
  ) => {
    if (!task?.id) return;
    setReminderSaving(true);
    setReminderMessage("");
    try {
      const created = await reminderApi.create(task.id, "", {
        preset_type: preset,
        occurrence_id: task.is_recurring ? task.active_occurrence?.id ?? null : null,
        recurrence_enabled: Boolean(task.is_recurring && reminderRecurring),
        timezone: localTimezone,
      });
      setTaskReminders((prev) => [...prev.filter((r) => r.id !== created.id), created]);
      setReminderMessage("Preset reminder added.");
      window.dispatchEvent(new CustomEvent("planova:reminders-changed"));
      setTimeout(() => setReminderMessage(""), 3000);
    } catch (err) {
      setReminderMessage(err instanceof Error ? err.message : "Failed to add preset reminder");
    } finally {
      setReminderSaving(false);
    }
  };

  const handleSnoozeReminder = async (reminderId: number, minutes: number) => {
    setReminderSaving(true);
    try {
      const updated = await reminderApi.snooze(reminderId, minutes);
      setTaskReminders((prev) => prev.map((r) => (r.id === reminderId ? updated : r)));
      setReminderMessage(`Snoozed reminder by ${minutes}m.`);
      window.dispatchEvent(new CustomEvent("planova:reminders-changed"));
      setTimeout(() => setReminderMessage(""), 3000);
    } catch (err) {
      setReminderMessage(err instanceof Error ? err.message : "Failed to snooze reminder");
    } finally {
      setReminderSaving(false);
    }
  };

  const handleDeleteReminder = async (reminderId: number) => {
    try {
      setReminderSaving(true);
      await reminderApi.delete(reminderId);
      setTaskReminders((prev) => prev.filter((r) => r.id !== reminderId));
      setReminderMessage("Reminder removed.");
      setTimeout(() => setReminderMessage(""), 3000);
    } catch (err) {
      setReminderMessage(err instanceof Error ? err.message : "Failed to remove reminder");
    } finally {
      setReminderSaving(false);
    }
  };

  const handleAddDependency = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!task?.id || !selectedPrereqId) return;
    setDepSaving(true);
    setDepError("");
    try {
      await dependencyApi.add(task.id, Number(selectedPrereqId));
      const updated = await dependencyApi.getForTask(task.id);
      setDepInfo(updated);
      setSelectedPrereqId("");
      onSaved();
    } catch (err) {
      setDepError(err instanceof Error ? err.message : "Failed to add dependency");
    } finally {
      setDepSaving(false);
    }
  };

  const handleRemoveDependency = async (prereqId: number) => {
    if (!task?.id) return;
    setDepSaving(true);
    setDepError("");
    try {
      await dependencyApi.remove(task.id, prereqId);
      const updated = await dependencyApi.getForTask(task.id);
      setDepInfo(updated);
      onSaved();
    } catch (err) {
      setDepError(err instanceof Error ? err.message : "Failed to remove dependency");
    } finally {
      setDepSaving(false);
    }
  };

  // Form Submit
  const onSubmit = async (values: FormValues) => {
    setApiError("");
    const parsedCategoryId =
      values.category_id && !isNaN(Number(values.category_id))
        ? Number(values.category_id)
        : null;

    const recurrencePayload: RecurrenceRuleConfig | null =
      repeatFreq !== "none"
        ? {
            frequency: repeatFreq,
            interval_value: Number(intervalValue) || 1,
            interval_unit: intervalUnit,
            weekdays,
            start_date: values.due_date || null,
            scheduled_time: values.due_time
              ? values.due_time.length === 5
                ? `${values.due_time}:00`
                : values.due_time
              : null,
            timezone: localTimezone,
            end_type: endType,
            end_date: endType === "on_date" && endDate ? endDate : null,
            max_occurrences: endType === "after_count" ? Number(maxOccurrences) || 1 : null,
          }
        : null;

    const payload = {
      title: values.title.trim(),
      description: values.description?.trim() ? values.description.trim() : null,
      category_id: parsedCategoryId,
      priority: values.priority,
      due_date: values.due_date ? values.due_date : null,
      due_time: values.due_time ? (values.due_time.length === 5 ? `${values.due_time}:00` : values.due_time) : null,
      timezone: localTimezone,
      ...(recurrencePayload ? { recurrence: recurrencePayload } : {}),
    };

    try {
      let savedTaskId: number;
      if (mode === "edit" && task) {
        await taskApi.update(task.id, {
          ...payload,
          status: values.status,
          ...(task.is_recurring
            ? { edit_scope: editScope, occurrence_id: task.active_occurrence?.id ?? null }
            : {}),
        });
        savedTaskId = task.id;
        setSuccess("Task updated successfully.");
      } else {
        const created = await taskApi.create({
          ...payload,
          status: values.status || "Pending",
        });
        savedTaskId = created.id;
        setSuccess("Task created successfully.");
      }

      // Sync tags if any were selected
      if (selectedTagIds.length > 0) {
        await tagApi.assignToTask(savedTaskId, selectedTagIds).catch(() => {});
      }

      // Create quick preset reminder on task creation if chosen
      if (mode !== "edit" && quickReminderPreset !== "none" && values.due_date) {
        await reminderApi
          .create(savedTaskId, "", {
            preset_type: quickReminderPreset,
            recurrence_enabled: repeatFreq !== "none",
            timezone: localTimezone,
          })
          .catch(() => {});
        window.dispatchEvent(new CustomEvent("planova:reminders-changed"));
      }

      onSaved();
      setTimeout(onClose, 600);
    } catch (err) {
      setApiError(
        err instanceof Error ? err.message : "Something went wrong. Please try again."
      );
    }
  };

  if (!open) return null;

  const isEdit = mode === "edit";
  const completedSubtasksCount = subtasks.filter((s) => s.is_completed).length;

  return (
    <div className="tfm-overlay" role="presentation" onClick={() => !isSubmitting && onClose()}>
      <div
        className="tfm-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="tfm-heading"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Modal Header */}
        <div className="tfm-header">
          <div className="tfm-header-icon" aria-hidden="true">
            <svg fill="none" viewBox="0 0 24 24" strokeWidth="2.2" stroke="currentColor">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M16.862 4.487l1.687-1.688a1.875 1.875 0 112.652 2.652L10.582 16.07a4.5 4.5 0 01-1.897 1.13L6 18l.8-2.685a4.5 4.5 0 011.13-1.897l8.932-8.931zm0 0L19.5 7.125M18 14v4.75A2.25 2.25 0 0115.75 21H5.25A2.25 2.25 0 013 18.75V8.25A2.25 2.25 0 015.25 6H10"
              />
            </svg>
          </div>
          <div>
            <h2 id="tfm-heading" className="tfm-heading">
              {isEdit ? "Edit Task" : "Create New Task"}
            </h2>
            <p className="tfm-subheading">
              {isEdit
                ? "Update task details, checklist, tags, and reminders."
                : "Add a new task to your personal Planova workspace."}
            </p>
          </div>

          <button
            type="button"
            className="tfm-close-btn"
            onClick={onClose}
            aria-label="Close dialog"
            disabled={isSubmitting}
          >
            &times;
          </button>
        </div>

        {/* Modal Tabs for Edit Mode */}
        {isEdit && (
          <div className="tfm-nav-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeModalTab === "details"}
              className={`tfm-tab-btn ${activeModalTab === "details" ? "active" : ""}`}
              onClick={() => setActiveModalTab("details")}
            >
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "15px", height: "15px" }}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m0 12.75h7.5m-7.5 3H12M10.5 2.25H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
              </svg>
              <span>Details</span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeModalTab === "subtasks"}
              className={`tfm-tab-btn ${activeModalTab === "subtasks" ? "active" : ""}`}
              onClick={() => setActiveModalTab("subtasks")}
            >
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "15px", height: "15px" }}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              <span>Subtasks</span>
              {subtasks.length > 0 && (
                <span className="tfm-tab-pill">
                  {completedSubtasksCount}/{subtasks.length}
                </span>
              )}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeModalTab === "tags"}
              className={`tfm-tab-btn ${activeModalTab === "tags" ? "active" : ""}`}
              onClick={() => setActiveModalTab("tags")}
            >
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "15px", height: "15px" }}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M9.568 3H5.25A2.25 2.25 0 003 5.25v4.318c0 .597.237 1.17.659 1.591l9.581 9.581c.699.699 1.78.872 2.607.33a18.095 18.095 0 005.223-5.223c.542-.827.369-1.908-.33-2.607L11.16 3.66A2.25 2.25 0 009.568 3z" />
                <path strokeLinecap="round" strokeLinejoin="round" d="M6 6h.008v.008H6V6z" />
              </svg>
              <span>Tags</span>
              {selectedTagIds.length > 0 && (
                <span className="tfm-tab-pill">{selectedTagIds.length}</span>
              )}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeModalTab === "dependencies"}
              className={`tfm-tab-btn ${activeModalTab === "dependencies" ? "active" : ""}`}
              onClick={() => setActiveModalTab("dependencies")}
            >
              <LinkIcon size={15} />
              <span>Deps</span>
              {(depInfo?.depends_on.length || 0) > 0 && (
                <span className="tfm-tab-pill">{depInfo?.depends_on.length}</span>
              )}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeModalTab === "reminder"}
              className={`tfm-tab-btn ${activeModalTab === "reminder" ? "active" : ""}`}
              onClick={() => setActiveModalTab("reminder")}
            >
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "15px", height: "15px" }}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 6v6h4.5m4.5 0a9 9 0 11-18 0 9 9 0 0118 0z" />
              </svg>
              <span>Reminder</span>
              {taskReminders.length > 0 && (
                <span className="tfm-tab-pill">{taskReminders.length}</span>
              )}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeModalTab === "activity"}
              className={`tfm-tab-btn ${activeModalTab === "activity" ? "active" : ""}`}
              onClick={() => setActiveModalTab("activity")}
            >
              <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "15px", height: "15px" }}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M12 6.042A8.967 8.967 0 006 3.75c-1.052 0-2.062.18-3 .512v14.25A8.987 8.987 0 016 18c2.305 0 4.408.867 6 2.292m0-14.25a8.966 8.966 0 016-2.292c1.052 0 2.062.18 3 .512v14.25A8.987 8.987 0 0018 18a8.967 8.967 0 00-6 2.292m0-14.25v14.25" />
              </svg>
              <span>Activity</span>
            </button>
          </div>
        )}

        {/* Alerts */}
        {apiError && (
          <div className="tfm-alert tfm-alert-error" role="alert">
            <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z"
              />
            </svg>
            <span>{apiError}</span>
          </div>
        )}

        {success && (
          <div className="tfm-alert tfm-alert-success" role="status">
            <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.75l6 6 9-13.5" />
            </svg>
            <span>{success}</span>
          </div>
        )}

        {/* ================= TAB 1: DETAILS ================= */}
        {activeModalTab === "details" && (
          <form onSubmit={handleSubmit(onSubmit)} className="tfm-form" noValidate>
            {/* Title */}
            <div className="tfm-group">
              <label htmlFor="tfm-title" className="tfm-label">
                Task Title <span className="tfm-req">*</span>
              </label>
              <input
                id="tfm-title"
                type="text"
                placeholder="e.g., Prepare quarterly budget presentation"
                className={`tfm-input ${errors.title ? "tfm-input-error" : ""}`}
                {...register("title")}
                aria-invalid={errors.title ? "true" : "false"}
              />
              {errors.title && <p className="tfm-error-text">{errors.title.message}</p>}
            </div>

            {/* Description */}
            <div className="tfm-group">
              <label htmlFor="tfm-description" className="tfm-label">
                Description <span className="tfm-optional">(Optional)</span>
              </label>
              <textarea
                id="tfm-description"
                rows={3}
                placeholder="Add notes, specifications, or reference details..."
                className="tfm-textarea"
                {...register("description")}
              />
            </div>

            {/* Category Select + Inline Creator */}
            <div className="tfm-group">
              <div className="tfm-label-row">
                <label htmlFor="tfm-category" className="tfm-label">
                  Category
                </label>
                {!showNewCatInput && (
                  <button
                    type="button"
                    className="tfm-link-btn"
                    onClick={() => setShowNewCatInput(true)}
                  >
                    + New Category
                  </button>
                )}
              </div>

              {showNewCatInput ? (
                <div className="tfm-inline-creator">
                  <input
                    type="text"
                    placeholder="New category name"
                    value={newCatName}
                    onChange={(e) => setNewCatName(e.target.value)}
                    className="tfm-input tfm-input-sm"
                    autoFocus
                  />
                  <button
                    type="button"
                    className="btn btn-primary tfm-btn-sm"
                    onClick={handleCreateCategory}
                    disabled={newCatSaving}
                  >
                    {newCatSaving ? "Saving..." : "Add"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary tfm-btn-sm"
                    onClick={() => {
                      setShowNewCatInput(false);
                      setNewCatName("");
                      setNewCatError("");
                    }}
                  >
                    Cancel
                  </button>
                  {newCatError && <p className="tfm-error-text">{newCatError}</p>}
                </div>
              ) : (
                <select id="tfm-category" className="tfm-select" {...register("category_id")}>
                  <option value="none">-- No Category --</option>
                  {categoriesLoading && <option disabled>Loading categories...</option>}
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {/* Priority & Status in two columns */}
            <div className="tfm-row-2">
              <div className="tfm-group">
                <label htmlFor="tfm-priority" className="tfm-label">
                  Priority
                </label>
                <select id="tfm-priority" className="tfm-select" {...register("priority")}>
                  <option value="Low">Low</option>
                  <option value="Medium">Medium</option>
                  <option value="High">High</option>
                </select>
              </div>

              <div className="tfm-group">
                <label htmlFor="tfm-status" className="tfm-label">
                  Status
                </label>
                <select id="tfm-status" className="tfm-select" {...register("status")}>
                  <option value="Pending">Pending</option>
                  <option value="InProgress">In Progress</option>
                  <option value="Completed">Completed</option>
                </select>
              </div>
            </div>

            {/* Due Date & Exact Due Time */}
            <div className="tfm-row-2">
              <div className="tfm-group">
                <label htmlFor="tfm-due-date" className="tfm-label">
                  Due Date
                </label>
                <input
                  id="tfm-due-date"
                  type="date"
                  className="tfm-input"
                  {...register("due_date")}
                />
              </div>

              <div className="tfm-group">
                <label htmlFor="tfm-due-time" className="tfm-label">
                  Due Time <span className="tfm-optional">(Optional)</span>
                </label>
                <input
                  id="tfm-due-time"
                  type="time"
                  className="tfm-input"
                  {...register("due_time")}
                />
              </div>
            </div>

            {/* Quick Reminder Selector during task creation */}
            {!isEdit && (
              <div className="tfm-group">
                <label htmlFor="tfm-quick-reminder" className="tfm-label">
                  Reminder Alert <span className="tfm-optional">(Requires Due Date)</span>
                </label>
                <select
                  id="tfm-quick-reminder"
                  className="tfm-select"
                  disabled={!watchedDueDate}
                  value={watchedDueDate ? quickReminderPreset : "none"}
                  onChange={(e) =>
                    setQuickReminderPreset(
                      e.target.value as
                        | "none"
                        | "at_time"
                        | "10_min_before"
                        | "30_min_before"
                        | "1_hour_before"
                        | "1_day_before"
                    )
                  }
                >
                  <option value="none">No automatic reminder</option>
                  <option value="at_time">At due time</option>
                  <option value="10_min_before">10 minutes before</option>
                  <option value="30_min_before">30 minutes before</option>
                  <option value="1_hour_before">1 hour before</option>
                  <option value="1_day_before">1 day before</option>
                </select>
              </div>
            )}

            {/* Phase 1: 3-Scope Selector when editing an existing recurring task */}
            {isEdit && task?.is_recurring && (
              <div className="tfm-scope-banner">
                <span className="tfm-label">Apply Edit To (Recurring Series):</span>
                <div className="tfm-scope-options">
                  {(
                    [
                      { id: "this_occurrence", label: "This occurrence only" },
                      { id: "this_and_future", label: "This & future occurrences" },
                      { id: "entire_series", label: "Entire series" },
                    ] as const
                  ).map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`tfm-scope-btn ${editScope === opt.id ? "active" : ""}`}
                      onClick={() => setEditScope(opt.id)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Phase 1: Repeat Configuration */}
            <div className="tfm-recurrence-box">
              <div className="tfm-group" style={{ marginBottom: 0 }}>
                <label htmlFor="tfm-repeat-freq" className="tfm-label" style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                  <RepeatIcon size={14} />
                  <span>Repeat Schedule</span>
                </label>
                <select
                  id="tfm-repeat-freq"
                  className="tfm-select"
                  value={repeatFreq}
                  disabled={isEdit && task?.is_recurring && editScope === "this_occurrence"}
                  onChange={(e) => setRepeatFreq(e.target.value as "none" | RecurrenceFrequency)}
                >
                  <option value="none">Does not repeat (One-time task)</option>
                  <option value="daily">Every day</option>
                  <option value="weekdays">Every weekday (Mon–Fri)</option>
                  <option value="weekends">Every weekend (Sat–Sun)</option>
                  <option value="weekly">Every week</option>
                  <option value="custom_days">Selected days of the week</option>
                  <option value="monthly">Every month</option>
                  <option value="yearly">Every year</option>
                  <option value="custom_interval">Custom interval (e.g. every 2 days / 3 weeks)</option>
                </select>
              </div>

              {repeatFreq !== "none" && (
                <>
                  {repeatFreq === "custom_interval" && (
                    <div className="tfm-row-2">
                      <div className="tfm-group" style={{ marginBottom: 0 }}>
                        <label htmlFor="tfm-interval-val" className="tfm-label">
                          Repeat Every
                        </label>
                        <input
                          id="tfm-interval-val"
                          type="number"
                          min={1}
                          max={365}
                          value={intervalValue}
                          onChange={(e) => setIntervalValue(Math.max(1, Number(e.target.value) || 1))}
                          className="tfm-input"
                        />
                      </div>
                      <div className="tfm-group" style={{ marginBottom: 0 }}>
                        <label htmlFor="tfm-interval-unit" className="tfm-label">
                          Unit
                        </label>
                        <select
                          id="tfm-interval-unit"
                          className="tfm-select"
                          value={intervalUnit}
                          onChange={(e) => setIntervalUnit(e.target.value as RecurrenceIntervalUnit)}
                        >
                          <option value="day">Day(s)</option>
                          <option value="week">Week(s)</option>
                          <option value="month">Month(s)</option>
                          <option value="year">Year(s)</option>
                        </select>
                      </div>
                    </div>
                  )}

                  {(repeatFreq === "custom_days" ||
                    repeatFreq === "weekly" ||
                    (repeatFreq === "custom_interval" && intervalUnit === "week")) && (
                    <div className="tfm-group" style={{ marginBottom: 0 }}>
                      <span className="tfm-label">Repeat On Days</span>
                      <div className="tfm-weekday-pills">
                        {WEEKDAY_OPTIONS.map((wd) => {
                          const selected = weekdays.includes(wd.id);
                          return (
                            <button
                              key={wd.id}
                              type="button"
                              className={`tfm-weekday-pill ${selected ? "active" : ""}`}
                              onClick={() =>
                                setWeekdays((prev) =>
                                  prev.includes(wd.id)
                                    ? prev.filter((x) => x !== wd.id)
                                    : [...prev, wd.id].sort((a, b) => a - b)
                                )
                              }
                            >
                              {wd.label}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  <div className="tfm-row-2">
                    <div className="tfm-group" style={{ marginBottom: 0 }}>
                      <label htmlFor="tfm-end-type" className="tfm-label">
                        Ends
                      </label>
                      <select
                        id="tfm-end-type"
                        className="tfm-select"
                        value={endType}
                        onChange={(e) => setEndType(e.target.value as RecurrenceEndType)}
                      >
                        <option value="never">Never ends</option>
                        <option value="on_date">Ends on date</option>
                        <option value="after_count">Ends after occurrences</option>
                      </select>
                    </div>

                    {endType === "on_date" && (
                      <div className="tfm-group" style={{ marginBottom: 0 }}>
                        <label htmlFor="tfm-end-date" className="tfm-label">
                          End Date
                        </label>
                        <input
                          id="tfm-end-date"
                          type="date"
                          className="tfm-input"
                          value={endDate}
                          onChange={(e) => setEndDate(e.target.value)}
                        />
                      </div>
                    )}

                    {endType === "after_count" && (
                      <div className="tfm-group" style={{ marginBottom: 0 }}>
                        <label htmlFor="tfm-max-occ" className="tfm-label">
                          Max Occurrences
                        </label>
                        <input
                          id="tfm-max-occ"
                          type="number"
                          min={1}
                          max={1000}
                          className="tfm-input"
                          value={maxOccurrences}
                          onChange={(e) => setMaxOccurrences(Math.max(1, Number(e.target.value) || 1))}
                        />
                      </div>
                    )}
                  </div>

                  {previewData && (
                    <div className="tfm-preview-box">
                      <div className="tfm-preview-label">
                        {previewData.human_label} ({localTimezone})
                      </div>
                      <div className="tfm-preview-dates">
                        {previewData.upcoming_dates.map((d) => (
                          <span key={d} className="tfm-preview-chip">
                            {d}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Quick Tag Selector in Add Mode */}
            {!isEdit && allTags.length > 0 && (
              <div className="tfm-group">
                <label className="tfm-label">Assign Tags</label>
                <div className="tfm-tags-selector">
                  {allTags.map((tag) => {
                    const isSelected = selectedTagIds.includes(tag.id);
                    return (
                      <button
                        key={tag.id}
                        type="button"
                        className={`tfm-tag-pill ${isSelected ? "selected" : ""}`}
                        style={{
                          backgroundColor: isSelected ? tag.color : `${tag.color}18`,
                          color: isSelected ? "#ffffff" : tag.color,
                          borderColor: tag.color,
                        }}
                        onClick={() => handleToggleTag(tag.id)}
                      >
                        #{tag.name}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Modal Actions */}
            <div className="tfm-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={onClose}
                disabled={isSubmitting}
              >
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={isSubmitting}>
                {isSubmitting ? "Saving Task..." : isEdit ? "Save Changes" : "Create Task"}
              </button>
            </div>
          </form>
        )}

        {/* ================= TAB 2: SUBTASKS & CHECKLIST ================= */}
        {activeModalTab === "subtasks" && (
          <div className="tfm-subtasks-panel">
            {/* Progress Bar */}
            <div className="subtask-progress-box">
              <div className="subtask-progress-meta">
                <span className="subtask-progress-title">Checklist Progress</span>
                <span className="subtask-progress-pct">
                  {subtasks.length > 0
                    ? `${Math.round((completedSubtasksCount / subtasks.length) * 100)}% (${completedSubtasksCount}/${subtasks.length})`
                    : "0 subtasks"}
                </span>
              </div>
              <div className="subtask-progress-track">
                <div
                  className="subtask-progress-fill"
                  style={{
                    width: `${subtasks.length > 0 ? (completedSubtasksCount / subtasks.length) * 100 : 0}%`,
                  }}
                />
              </div>
            </div>

            {/* Subtasks List */}
            <div className="subtask-list">
              {subtaskLoading ? (
                <div className="subtask-empty">
                  <p>Loading subtasks...</p>
                </div>
              ) : subtasks.length === 0 ? (
                <div className="subtask-empty">
                  <p>No subtasks yet. Add steps or checklist items below.</p>
                </div>
              ) : (
                subtasks.map((sub) => (
                  <div
                    key={sub.id}
                    className={`subtask-item ${sub.is_completed ? "is-done" : ""}`}
                  >
                    <label className="subtask-label">
                      <input
                        type="checkbox"
                        checked={sub.is_completed}
                        onChange={() => handleToggleSubtask(sub.id)}
                      />
                      <span className="subtask-title-text">{sub.title}</span>
                    </label>
                    <button
                      type="button"
                      className="subtask-del-btn"
                      onClick={() => handleDeleteSubtask(sub.id)}
                      title="Delete subtask"
                    >
                      &times;
                    </button>
                  </div>
                ))
              )}
            </div>

            {/* Add Subtask Form */}
            <form onSubmit={handleAddSubtask} className="subtask-add-row">
              <input
                type="text"
                placeholder="Add a new checklist step..."
                value={newSubtaskTitle}
                onChange={(e) => setNewSubtaskTitle(e.target.value)}
                className="tfm-input tfm-input-sm"
              />
              <button
                type="submit"
                className="btn btn-primary tfm-btn-sm"
                disabled={!newSubtaskTitle.trim()}
              >
                + Add
              </button>
            </form>
          </div>
        )}

        {/* ================= TAB 3: TAGS ================= */}
        {activeModalTab === "tags" && (
          <div className="tfm-tags-panel">
            <p className="tfm-panel-desc">
              Select tags to assign to this task. Colored tags appear as badges on cards.
            </p>

            <div className="tfm-tags-grid">
              {allTags.map((tag) => {
                const isSelected = selectedTagIds.includes(tag.id);
                return (
                  <button
                    key={tag.id}
                    type="button"
                    className={`tfm-tag-item ${isSelected ? "selected" : ""}`}
                    style={{
                      borderColor: tag.color,
                      backgroundColor: isSelected ? tag.color : `${tag.color}15`,
                      color: isSelected ? "#ffffff" : tag.color,
                    }}
                    onClick={async () => {
                      handleToggleTag(tag.id);
                      if (task?.id) {
                        const nextIds = selectedTagIds.includes(tag.id)
                          ? selectedTagIds.filter((id) => id !== tag.id)
                          : [...selectedTagIds, tag.id];
                        await tagApi.assignToTask(task.id, nextIds);
                      }
                    }}
                  >
                    <span>#{tag.name}</span>
                    {isSelected && (
                      <svg fill="none" viewBox="0 0 24 24" strokeWidth="2.5" stroke="currentColor" style={{ width: "13px", height: "13px", display: "inline-block" }}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 12.75l6 6 9-13.5" />
                      </svg>
                    )}
                  </button>
                );
              })}
            </div>

            {/* Create New Tag */}
            {showNewTagInput ? (
              <form onSubmit={handleCreateTag} className="new-tag-form">
                <input
                  type="text"
                  placeholder="Tag name (e.g., #Testing)"
                  value={newTagName}
                  onChange={(e) => setNewTagName(e.target.value)}
                  className="tfm-input tfm-input-sm"
                  autoFocus
                />
                <div className="tag-color-palette">
                  {TAG_COLOR_PALETTE.map((c) => (
                    <button
                      key={c}
                      type="button"
                      className={`color-swatch ${newTagColor === c ? "swatch-active" : ""}`}
                      style={{ backgroundColor: c }}
                      onClick={() => setNewTagColor(c)}
                    />
                  ))}
                </div>
                <div className="new-tag-actions">
                  <button
                    type="submit"
                    className="btn btn-primary tfm-btn-sm"
                    disabled={tagSaving || !newTagName.trim()}
                  >
                    {tagSaving ? "Creating..." : "Save Tag"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary tfm-btn-sm"
                    onClick={() => setShowNewTagInput(false)}
                  >
                    Cancel
                  </button>
                </div>
              </form>
            ) : (
              <button
                type="button"
                className="btn btn-secondary tfm-btn-sm new-tag-trigger"
                onClick={() => setShowNewTagInput(true)}
              >
                + Create Custom Tag
              </button>
            )}
          </div>
        )}

        {/* ================= TAB 4: DEPENDENCIES (PHASE 6) ================= */}
        {activeModalTab === "dependencies" && (
          <div className="tfm-reminder-panel">
            <p className="tfm-panel-desc">
              Link prerequisite tasks that must be completed before this task becomes unblocked. Circular dependencies are automatically prevented.
            </p>

            {task?.is_recurring ? (
              <div className="tfm-alert tfm-alert-error">
                Task dependencies are supported for personal one-time tasks only.
              </div>
            ) : (
              <>
                {depError && (
                  <div className="tfm-alert tfm-alert-error" role="alert">
                    <span>{depError}</span>
                  </div>
                )}

                {depInfo?.blocked_reason && (
                  <div
                    className="tfm-reminder-alert"
                    style={{
                      background: "rgba(239, 68, 68, 0.1)",
                      color: "#b91c1c",
                      display: "flex",
                      alignItems: "center",
                      gap: "6px",
                    }}
                  >
                    <LockClosedIcon size={14} />
                    <span>{depInfo.blocked_reason}</span>
                  </div>
                )}

                <div>
                  <span className="tfm-label">Depends On (Prerequisites)</span>
                  {(!depInfo || depInfo.depends_on.length === 0) ? (
                    <p className="tfm-panel-desc" style={{ marginTop: "4px" }}>
                      No prerequisites. This task is ready to work on.
                    </p>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: "6px", marginTop: "6px" }}>
                      {depInfo.depends_on.map((p) => (
                        <div key={p.id} className="existing-reminder-card" style={{ padding: "8px 12px" }}>
                          <div className="existing-reminder-meta">
                            <span
                              className="existing-reminder-title"
                              style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}
                            >
                              {p.is_satisfied ? (
                                <CheckCircleIcon size={14} style={{ color: "#10b981" }} />
                              ) : p.in_trash ? (
                                <TrashIcon size={14} style={{ color: "#94a3b8" }} />
                              ) : (
                                <ClockIcon size={14} style={{ color: "#f59e0b" }} />
                              )}
                              <span>{p.title}</span>
                            </span>
                            <span className="existing-reminder-time" style={{ fontSize: "0.75rem" }}>
                              {p.in_trash ? "In Trash (restore or remove link)" : `Status: ${p.status} • Priority: ${p.priority}`}
                            </span>
                          </div>
                          <button
                            type="button"
                            className="btn-cancel-reminder"
                            disabled={depSaving}
                            onClick={() => handleRemoveDependency(p.id)}
                          >
                            Remove
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {depInfo && depInfo.blocking.length > 0 && (
                  <div>
                    <span className="tfm-label">Blocking (Waiting on this task)</span>
                    <div style={{ display: "flex", flexDirection: "column", gap: "6px", marginTop: "6px" }}>
                      {depInfo.blocking.map((b) => (
                        <div key={b.id} className="existing-reminder-card" style={{ padding: "8px 12px" }}>
                          <div className="existing-reminder-meta">
                            <span
                              className="existing-reminder-title"
                              style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}
                            >
                              <ExclamationTriangleIcon size={14} style={{ color: "#d97706" }} />
                              <span>{b.title}</span>
                            </span>
                            <span className="existing-reminder-time" style={{ fontSize: "0.75rem" }}>
                              Status: {b.status} • Priority: {b.priority}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <form onSubmit={handleAddDependency} className="reminder-form">
                  <label htmlFor="dep-prereq-select" className="tfm-label">
                    Add Prerequisite Task
                  </label>
                  <select
                    id="dep-prereq-select"
                    className="tfm-select"
                    value={selectedPrereqId}
                    onChange={(e) => setSelectedPrereqId(e.target.value)}
                  >
                    <option value="">-- Select prerequisite task --</option>
                    {availableDepTasks
                      .filter((t) => !(depInfo?.depends_on.some((d) => d.id === t.id)))
                      .map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.title} ({t.status})
                        </option>
                      ))}
                  </select>
                  <button
                    type="submit"
                    className="btn btn-primary tfm-btn-sm"
                    disabled={depSaving || !selectedPrereqId}
                  >
                    {depSaving ? "Linking..." : "+ Add Prerequisite"}
                  </button>
                </form>
              </>
            )}
          </div>
        )}

        {/* ================= TAB 5: REMINDER ================= */}
        {activeModalTab === "reminder" && (
          <div className="tfm-reminder-panel">
            <p className="tfm-panel-desc">
              {isEdit
                ? `Add one or more reminders using deadline presets or custom date/time (${localTimezone}). Due reminders trigger in-app alerts and optional open-tab browser notifications.`
                : "Select a Reminder Alert in the Details tab when creating a task, or save the task first to schedule multiple custom reminders and presets here."}
            </p>

            {reminderMessage && (
              <div className="tfm-reminder-alert">{reminderMessage}</div>
            )}

            {task?.is_recurring && (
              <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "0.84rem", fontWeight: 600 }}>
                <input
                  type="checkbox"
                  checked={reminderRecurring}
                  onChange={(e) => setReminderRecurring(e.target.checked)}
                />
                Repeat reminder automatically for future recurring occurrences
              </label>
            )}

            {/* Quick Deadline Presets */}
            <div>
              <span className="tfm-label" style={{ display: "block", marginBottom: "6px" }}>
                Quick Deadline Presets {(!task?.due_date && "(requires task Due Date)") || ""}
              </span>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                {(
                  [
                    { id: "at_time", label: "At due time" },
                    { id: "10_min_before", label: "10m before" },
                    { id: "30_min_before", label: "30m before" },
                    { id: "1_hour_before", label: "1h before" },
                    { id: "1_day_before", label: "1 day before" },
                  ] as const
                ).map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    className="btn btn-secondary tfm-btn-sm"
                    disabled={reminderSaving || !task?.due_date}
                    onClick={() => handleAddPresetReminder(p.id)}
                  >
                    + {p.label}
                  </button>
                ))}
              </div>
            </div>

            {taskReminders.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                {taskReminders.map((rem) => (
                  <div key={rem.id} className="existing-reminder-card">
                    <div className="existing-reminder-icon">
                      <ClockIcon size={18} />
                    </div>
                    <div className="existing-reminder-meta">
                      <span className="existing-reminder-title">
                        {rem.preset_type.replace(/_/g, " ")} ({rem.status})
                        {rem.recurrence_enabled ? " • Repeating" : ""}
                      </span>
                      <span className="existing-reminder-time">
                        {new Date(rem.remind_at + (rem.remind_at.endsWith("Z") ? "" : "Z")).toLocaleString(undefined, {
                          dateStyle: "medium",
                          timeStyle: "short",
                        })}
                      </span>
                    </div>
                    <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                      <button
                        type="button"
                        className="btn btn-secondary tfm-btn-sm"
                        onClick={() => handleSnoozeReminder(rem.id, 15)}
                        disabled={reminderSaving}
                        title="Snooze 15 minutes"
                      >
                        +15m
                      </button>
                      <button
                        type="button"
                        className="btn-cancel-reminder"
                        onClick={() => handleDeleteReminder(rem.id)}
                        disabled={reminderSaving}
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <form onSubmit={handleSaveReminder} className="reminder-form">
              <label className="tfm-label" htmlFor="reminder-datetime">
                Add Custom Date &amp; Time Reminder
              </label>
              <input
                id="reminder-datetime"
                type="datetime-local"
                value={reminderDateTime}
                onChange={(e) => setReminderDateTime(e.target.value)}
                className="tfm-input"
              />
              <button
                type="submit"
                className="btn btn-primary tfm-btn-sm"
                disabled={!isEdit || reminderSaving || !reminderDateTime}
              >
                {reminderSaving ? "Saving..." : "+ Add Custom Reminder"}
              </button>
            </form>
          </div>
        )}

        {/* ================= TAB 5: ACTIVITY LOG ================= */}
        {activeModalTab === "activity" && (
          <div className="tfm-activity-panel">
            <p className="tfm-panel-desc">
              Audit trail of actions and milestones recorded for this task.
            </p>

            {activityLoading ? (
              <div className="tfm-activity-loading">Loading activity history...</div>
            ) : activityLogs.length === 0 ? (
              <div className="tfm-activity-empty">
                <p>No activity logs recorded yet.</p>
              </div>
            ) : (
              <div className="activity-timeline">
                {activityLogs.map((log) => (
                  <div key={log.id} className="activity-item">
                    <div className="activity-dot" />
                    <div className="activity-content">
                      <div className="activity-meta">
                        <span className="activity-action-badge">{log.action}</span>
                        <span className="activity-time">
                          {new Date(log.created_at).toLocaleString(undefined, {
                            dateStyle: "short",
                            timeStyle: "short",
                          })}
                        </span>
                      </div>
                      <p className="activity-details">
                        {log.details || log.changed_fields || `Performed action: ${log.action}`}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
