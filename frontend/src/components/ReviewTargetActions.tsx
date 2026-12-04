import type { ReviewItem, ReviewTarget } from "../types/review";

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
      <div className="review-target-actions">
        <span>Loading review status...</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="review-target-actions">
        <span role="alert">{error}</span>
        <button type="button" onClick={onRefresh}>
          Retry
        </button>
      </div>
    );
  }

  const hasSubmission = latest !== null && latest !== undefined;

  const canSubmit =
    completed &&
    (!hasSubmission || latest.review_status === "changes_requested");

  return (
    <div className="review-target-actions">
      {hasSubmission && (
        <button
          type="button"
          className="btn btn-secondary"
          onClick={() => onViewFeedback(target)}
        >
          View feedback
        </button>
      )}

      {canSubmit && (
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => onSubmit(target, title, latest ?? null)}
        >
          {latest?.review_status === "changes_requested"
            ? "Resubmit for review"
            : "Submit for review"}
        </button>
      )}
    </div>
  );
}