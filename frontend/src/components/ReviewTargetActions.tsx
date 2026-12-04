
import type { ReviewItem, ReviewTarget } from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";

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
  // Show API errors first so they are not hidden by loading state.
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

  // Undefined means the review status is not yet confirmed.
  if (loading || latest === undefined) {
    return (
      <div
        className="review-target-actions"
        aria-live="polite"
      >
        <span>Loading review status...</span>
      </div>
    );
  }

  // Null means the target has no previous submission.
  const hasSubmission = latest !== null;

  const canSubmit =
    completed &&
    (latest === null ||
      latest.review_status === "changes_requested");

  return (
    <div className="review-target-actions">
      <ReviewStatusBadge status={latest?.review_status ?? null} />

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
          onClick={() => onSubmit(target, title, latest)}
        >
          {latest?.review_status === "changes_requested"
            ? "Resubmit for review"
            : "Submit for review"}
        </button>
      )}
    </div>
  );
}
