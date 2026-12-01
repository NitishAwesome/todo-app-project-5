export interface DependencyTaskSummary {
  id: number;
  title: string;
  status: string;
  priority: string;
  in_trash: boolean;
  is_satisfied: boolean;
}

export interface TaskDependencyInfo {
  task_id: number;
  is_blocked: boolean;
  blocked_reason?: string | null;
  depends_on: DependencyTaskSummary[];
  blocking: DependencyTaskSummary[];
}
