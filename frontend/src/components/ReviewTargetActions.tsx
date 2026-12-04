import type { ReviewItem, ReviewTarget } from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./ReviewSubmit.css";

interface ReviewTargetActionsProps {
  target: ReviewTarget;
  title: string;
  completed: boolean;
  latest: ReviewItem | null | undefined;
  loading: boolean;
  error?: string;
  onRefresh: () => void;
  onSubmit: (
    target: ReviewTarget,
    title: string,
    latest: ReviewItem | null
  ) => void;
  onViewFeedback: (target: ReviewTarget) => void;
}

export default function ReviewTargetActions({
  target,
  title,
  completed,
  latest,
  loading,
  error,
  onRefresh,
  onSubmit,
  onViewFeedback,
}: ReviewTargetActionsProps) {
  if (loading) {
    return (
      <div className="t004-target-actions" aria-busy="true">
        <span className="t004-target-status-text" role="status">
          Loading review status...
        </span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="t004-target-actions">
        <span className="t004-target-error" role="alert">
          {error}
        </span>
        <button
          type="button"
          className="btn btn-secondary t004-action-btn"
          onClick={onRefresh}
        >
          Retry
        </button>
      </div>
    );
  }

  // Critical rule: undefined means unknown status; never treat it as unsubmitted.
  if (latest === undefined) {
    return (
      <div className="t004-target-actions">
        <span className="t004-target-status-text">
          Review status unavailable
        </span>
        <button
          type="button"
          className="btn btn-secondary t004-action-btn"
          onClick={onRefresh}
        >
          Retry
        </button>
      </div>
    );
  }

  const hasSubmission = latest !== null;
  const isResubmittable =
    latest !== null && latest.review_status === "changes_requested";
  const canSubmit = completed && (latest === null || isResubmittable);

  return (
    <div className="t004-target-actions">
      <ReviewStatusBadge status={latest ? latest.review_status : null} />

      {hasSubmission && (
        <button
          type="button"
          className="btn btn-secondary t004-action-btn"
          onClick={() => onViewFeedback(target)}
        >
          View feedback
        </button>
      )}

      {canSubmit && (
        <button
          type="button"
          className="btn btn-primary t004-action-btn"
          onClick={() => onSubmit(target, title, latest)}
        >
          {isResubmittable ? "Resubmit for review" : "Submit for review"}
        </button>
      )}
    </div>
  );
}
