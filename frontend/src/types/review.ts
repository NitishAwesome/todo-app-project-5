export type ReviewTargetType = "task" | "occurrence" | "assignment";

export type ReviewStatus =
  | "pending_review"
  | "approved"
  | "changes_requested"
  | "rejected";

export type ReviewDecision = Exclude<ReviewStatus, "pending_review">;

export interface ReviewTarget {
  target_type: ReviewTargetType;
  target_id: number;
}

export interface ReviewSnapshot {
  description: string | null;
  instructions: string | null;
  priority: "Low" | "Medium" | "High";
  due_date: string | null;
  completed_at: string | null;
  task_id: number | null;
  team_task_id: number | null;
  occurrence_date: string | null;
  checklist: { label: string; completed: boolean }[];
}

export interface ReviewFeedback {
  reviewed_by: number | null;
  reviewer_name: string;
  decision: ReviewDecision;
  comments: string | null;
  reviewed_at: string;
}

export interface ReviewItem extends ReviewTarget {
  id: number;
  submitted_by: number;
  submitter_name: string;
  title: string;
  source_snapshot: ReviewSnapshot;
  completion_notes: string;
  proof_url: string | null;
  review_status: ReviewStatus;
  attempt_number: number;
  submitted_at: string;
  feedback: ReviewFeedback | null;
}

export interface ReviewSubmitRequest extends ReviewTarget {
  completion_notes: string;
  proof_url?: string | null;
}

export interface ReviewDecisionRequest {
  decision: ReviewDecision;
  comments?: string | null;
}

export interface ReviewPage {
  items: ReviewItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface ReviewFilters {
  q?: string;
  review_status?: ReviewStatus;
  target_type?: ReviewTargetType;
  page?: number;
  page_size?: number;
}

export interface ReviewStatuses {
  items: (ReviewTarget & { latest: ReviewItem | null })[];
}

export interface ReviewStats {
  total: number;
  pending_review: number;
  approved: number;
  changes_requested: number;
  rejected: number;
}
