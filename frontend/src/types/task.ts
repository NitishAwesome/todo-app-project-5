import type { Subtask, Tag } from "./productivity";
import type { DependencyTaskSummary } from "./dependency";
import type {
  RecurrenceEditScope,
  RecurrenceRule,
  RecurrenceRuleConfig,
  TaskOccurrence,
} from "./recurrence";

export type TaskStatus = "Pending" | "InProgress" | "Completed";
export type TaskPriority = "Low" | "Medium" | "High";

export interface Category {
  id: number;
  user_id: number;
  name: string;
  created_at?: string | null;
}

export interface Task {
  id: number;
  user_id: number;
  category_id: number | null;
  title: string;
  description: string | null;
  status: TaskStatus;
  priority: TaskPriority;
  due_date: string | null;
  due_time?: string | null;
  due_datetime?: string | null;
  timezone?: string | null;
  is_recurring?: boolean;
  series_root_id?: number | null;
  recurrence_label?: string | null;
  recurrence_rule?: RecurrenceRule | null;
  active_occurrence?: TaskOccurrence | null;
  upcoming_occurrences?: TaskOccurrence[];
  is_blocked?: boolean;
  blocked_reason?: string | null;
  depends_on?: DependencyTaskSummary[];
  blocking?: DependencyTaskSummary[];
  created_at: string;
  updated_at: string;
  subtasks?: Subtask[];
  tags?: Tag[];
}

export interface CreateTaskRequest {
  title: string;
  description?: string | null;
  category_id?: number | null;
  status?: TaskStatus;
  priority?: TaskPriority;
  due_date?: string | null;
  due_time?: string | null;
  due_datetime?: string | null;
  timezone?: string | null;
  recurrence?: RecurrenceRuleConfig | null;
}

export interface UpdateTaskRequest extends Partial<CreateTaskRequest> {
  edit_scope?: RecurrenceEditScope;
  occurrence_id?: number | null;
  force_override?: boolean;
}
