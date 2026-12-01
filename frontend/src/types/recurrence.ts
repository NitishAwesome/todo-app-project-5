import type { Subtask } from "./productivity";

export type RecurrenceFrequency =
  | "daily"
  | "weekdays"
  | "weekends"
  | "weekly"
  | "custom_days"
  | "monthly"
  | "yearly"
  | "custom_interval";

export type RecurrenceIntervalUnit = "day" | "week" | "month" | "year";
export type RecurrenceEndType = "never" | "on_date" | "after_count";
export type RecurrenceEditScope = "this_occurrence" | "this_and_future" | "entire_series";
export type OccurrenceStatus =
  | "Pending"
  | "InProgress"
  | "Completed"
  | "Skipped"
  | "Missed"
  | "Paused"
  | "Deleted";

export interface RecurrenceRuleConfig {
  frequency: RecurrenceFrequency;
  interval_value?: number;
  interval_unit?: RecurrenceIntervalUnit;
  weekdays?: number[];
  month_day?: number | null;
  start_date?: string | null;
  scheduled_time?: string | null;
  timezone?: string;
  end_type?: RecurrenceEndType;
  end_date?: string | null;
  max_occurrences?: number | null;
}

export interface RecurrenceRule {
  id: number;
  task_id: number;
  user_id: number;
  frequency: RecurrenceFrequency;
  interval_value: number;
  interval_unit: RecurrenceIntervalUnit;
  weekdays_mask?: string | null;
  weekdays: number[];
  month_day?: number | null;
  start_date: string;
  scheduled_time?: string | null;
  timezone: string;
  end_type: RecurrenceEndType;
  end_date?: string | null;
  max_occurrences?: number | null;
  generated_count: number;
  status: "active" | "paused" | "completed" | "archived";
  paused_at?: string | null;
  pause_until?: string | null;
  human_label: string;
  created_at: string;
  updated_at: string;
}

export interface TaskOccurrence {
  id: number;
  recurrence_rule_id: number;
  task_id: number;
  user_id: number;
  occurrence_index: number;
  original_date: string;
  scheduled_date: string;
  scheduled_time?: string | null;
  scheduled_at_utc?: string | null;
  status: OccurrenceStatus;
  completed_at?: string | null;
  skipped_at?: string | null;
  rescheduled_at?: string | null;
  is_exception: boolean;
  is_overdue: boolean;
  title_override?: string | null;
  description_override?: string | null;
  priority_override?: "Low" | "Medium" | "High" | null;
  subtasks: Subtask[];
  created_at: string;
  updated_at: string;
}

export interface RecurrencePreviewResponse {
  human_label: string;
  upcoming_dates: string[];
}

export interface TaskHistoryStats {
  total_scheduled: number;
  completed_count: number;
  missed_count: number;
  skipped_count: number;
  paused_count: number;
  pending_count: number;
  completion_rate: number;
  current_streak: number;
  longest_streak: number;
  skipped_policy_note: string;
}

export interface TaskHistoryResponse {
  task_id: number;
  task_title: string;
  recurrence_label: string;
  rule_status: string;
  paused_until?: string | null;
  period: string;
  stats: TaskHistoryStats;
  occurrences: TaskOccurrence[];
}
