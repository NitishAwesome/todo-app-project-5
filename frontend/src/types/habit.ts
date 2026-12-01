export type HabitType = "boolean" | "quantitative";
export type HabitFrequencyType =
  | "daily"
  | "weekdays"
  | "weekends"
  | "weekly"
  | "custom_days"
  | "interval";

export interface HabitLog {
  id: number;
  habit_id: number;
  user_id: number;
  log_date: string;
  status: "Completed" | "Partial" | "Skipped" | "Missed" | "Pending";
  logged_value: number;
  target_value_snapshot: number;
  notes?: string | null;
  completed_at?: string | null;
}

export interface HabitStats {
  completed_count: number;
  missed_count: number;
  skipped_count: number;
  completion_rate: number;
  current_streak: number;
  longest_streak: number;
  weekly_completed: number;
  weekly_target: number;
}

export interface HabitItem {
  id: number;
  user_id: number;
  name: string;
  description?: string | null;
  icon: string;
  color: string;
  habit_type: HabitType;
  target_value: number;
  target_unit?: string | null;
  frequency_type: HabitFrequencyType;
  interval_days: number;
  weekdays: number[];
  target_days_per_week?: number | null;
  schedule_label: string;
  start_date: string;
  reminder_time?: string | null;
  timezone: string;
  is_paused: boolean;
  paused_until?: string | null;
  is_scheduled_today: boolean;
  today_date: string;
  today_log?: HabitLog | null;
  stats: HabitStats;
  created_at: string;
  updated_at: string;
}

export interface HabitDashboardResponse {
  today_date: string;
  total_active_habits: number;
  scheduled_today_count: number;
  completed_today_count: number;
  overall_completion_rate: number;
  best_current_streak: number;
  habits: HabitItem[];
}

export interface HabitCreateRequest {
  name: string;
  description?: string | null;
  icon?: string;
  color?: string;
  habit_type: HabitType;
  target_value?: number;
  target_unit?: string | null;
  frequency_type: HabitFrequencyType;
  interval_days?: number;
  weekdays?: number[];
  target_days_per_week?: number | null;
  start_date?: string | null;
  reminder_time?: string | null;
  timezone?: string;
}

export interface HabitCalendarDay {
  date: string;
  scheduled: boolean;
  status: string;
  logged_value: number;
  target_value_snapshot: number;
  notes?: string | null;
}

export interface HabitCalendarResponse {
  habit_id: number;
  habit_name: string;
  year: number;
  month: number;
  stats: HabitStats;
  days: HabitCalendarDay[];
  recent_logs: HabitLog[];
}
