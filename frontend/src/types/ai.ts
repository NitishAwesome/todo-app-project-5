export interface WorkloadSummary {
  total_tasks_in_workspace: number;
  total_pending_tasks: number;
  personal_tasks_count: number;
  assigned_tasks_count: number;
  pending_status_count: number;
  in_progress_status_count: number;
  urgent_tasks: number;
  overdue_tasks: number;
  due_today_tasks: number;
  due_soon_tasks: number;
  high_priority_count: number;
  medium_priority_count: number;
  low_priority_count: number;
  incomplete_subtasks_total: number;
  active_team_assignments_count: number;
  blocked_tasks_count: number;
  summary_text: string;
}

export interface PrioritizedTaskItem {
  item_key: string;
  source_type: "personal" | "assigned";
  source_label: "Personal Task" | "Assigned Task";
  source_id: number;
  team_task_id?: number | null;
  task_id: number;
  rank: number;
  score: number;
  title: string;
  description: string | null;
  priority: "Low" | "Medium" | "High" | string;
  status: "Pending" | "InProgress" | "Completed" | string;
  category_name: string | null;
  due_date: string | null;
  due_time: string | null;
  deadline_warning: string | null;
  overdue_days?: number | null;
  is_overdue: boolean;
  is_due_today: boolean;
  incomplete_subtasks: number;
  total_subtasks: number;
  tags: string[];
  progress_percent?: number | null;
  assigned_by_name?: string | null;
  assigned_by_email?: string | null;
  blockers?: string | null;
  instructions?: string | null;
  score_breakdown?: Record<string, number> | null;
  recommended_action: string;
  reason: string;
}

export interface AIPrioritizeResponse {
  provider_used: string;
  model_used: string;
  generated_at: string;
  response_time_ms: number;
  scoring_method?: string;
  workload_summary: WorkloadSummary;
  overall_strategy: string;
  suggested_next_task: PrioritizedTaskItem | null;
  prioritized_tasks: PrioritizedTaskItem[];
}

export interface ProviderBenchmarkReference {
  source: string;
  accuracy_rating: number;
  clarity_rating: number;
  scale_max: number;
  benchmark_avg_sec: number;
}

export interface LiveQualityMetrics {
  json_validation_status: "Valid" | "Invalid" | "Skipped";
  tasks_explained: number;
  tasks_expected: number;
  deadline_mentions_ratio: number;
  priority_mentions_ratio: number;
  workload_mentions_ratio: number;
  live_accuracy_check: string;
  live_clarity_check: string;
}

export interface AIProviderComparisonResult {
  provider: "gemini" | "groq";
  provider_label: string;
  model_used: string;
  status: "Success" | "Failed";
  json_valid: boolean;
  error_message: string | null;
  trials_requested: number;
  trials_succeeded: number;
  response_time_ms: number | null;
  response_time_sec: number | null;
  average_response_time_ms: number | null;
  average_response_time_sec: number | null;
  trial_times_ms: number[];
  trial_times_sec: number[];
  is_fastest: boolean;
  benchmark_reference: ProviderBenchmarkReference;
  live_quality: LiveQualityMetrics;
  overall_strategy: string;
  suggested_next_task: PrioritizedTaskItem | null;
  prioritized_tasks: PrioritizedTaskItem[];
}

export interface AICompareResponse {
  generated_at: string;
  reference_timestamp: string;
  timezone_used: string;
  trials_run: number;
  scoring_method: string;
  fastest_provider: "gemini" | "groq" | "tie" | null;
  workload_summary: WorkloadSummary;
  gemini: AIProviderComparisonResult;
  groq: AIProviderComparisonResult;
}
