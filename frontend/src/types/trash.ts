export interface TrashedTaskItem {
  id: number;
  user_id: number;
  category_id?: number | null;
  title: string;
  description?: string | null;
  status: string;
  priority: string;
  due_date?: string | null;
  is_recurring: boolean;
  recurrence_label?: string | null;
  subtask_count: number;
  tag_count: number;
  deleted_at: string;
  purge_after?: string | null;
  days_remaining: number;
}

export interface TrashedOccurrenceItem {
  id: number;
  task_id: number;
  task_title: string;
  scheduled_date: string;
  deleted_at: string;
}

export interface TrashListResponse {
  tasks: TrashedTaskItem[];
  occurrences: TrashedOccurrenceItem[];
}

export interface SoftDeleteResponse {
  message: string;
  deleted_scope: string;
  task_id: number;
  occurrence_id?: number | null;
  deleted_at: string;
  purge_after?: string | null;
}
