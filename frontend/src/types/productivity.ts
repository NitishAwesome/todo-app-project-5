export interface Subtask {
  id: number;
  task_id: number;
  user_id: number;
  title: string;
  is_completed: boolean;
  sort_order: number;
  position?: number;
  created_at: string;
  updated_at: string;
}

export interface Tag {
  id: number;
  user_id: number;
  name: string;
  color: string;
  created_at: string;
}

export type ReminderPreset =
  | "at_time"
  | "10_min_before"
  | "30_min_before"
  | "1_hour_before"
  | "1_day_before"
  | "custom";

export interface Reminder {
  id: number;
  task_id?: number | null;
  occurrence_id?: number | null;
  habit_id?: number | null;
  user_id: number;
  remind_at: string;
  preset_type: ReminderPreset;
  offset_minutes?: number | null;
  recurrence_enabled: boolean;
  snoozed_until?: string | null;
  snooze_count: number;
  timezone: string;
  status: "Pending" | "Triggered" | "Cancelled";
  triggered_at?: string | null;
  is_sent?: boolean;
  created_at: string;
}

export interface Notification {
  id: number;
  user_id: number;
  task_id?: number | null;
  habit_id?: number | null;
  reminder_id?: number | null;
  assignment_id?: number | null;
  action_url?: string | null;
  actor_name?: string | null;
  title: string;
  message: string;
  type: string;
  is_read: boolean;
  created_at: string;
}

export interface TaskActivityLog {
  id: number;
  task_id: number;
  actor_user_id: number;
  user_id?: number;
  action: string;
  changed_fields?: string | null;
  details?: string | null;
  created_at: string;
}

export interface UserPreference {
  id: number;
  user_id: number;
  theme: "light" | "dark" | "system";
  default_task_view: "dashboard" | "tasks" | "kanban" | "calendar";
  notifications_enabled: boolean;
  timezone: string;
  updated_at: string;
}

export interface UserPreferenceUpdate {
  theme?: "light" | "dark" | "system";
  default_task_view?: "dashboard" | "tasks" | "kanban" | "calendar";
  notifications_enabled?: boolean;
  timezone?: string;
}
