import { useEffect, useRef, useState } from "react";
import { reviewApi } from "../reviewAPI";
import type { ReviewItem, ReviewTarget } from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./MyReviews.css";

interface ReviewHistoryModalProps {
  target: ReviewTarget;
  onClose: () => void;
}

function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

const FOCUSABLE = 'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function ReviewHistoryModal({ target, onClose }: ReviewHistoryModalProps) {
  const [attempts, setAttempts] = useState<ReviewItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const dialogRef = useRef<HTMLDivElement>(null);

  // Move focus into the dialog, and give it back to the old button when closing.
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null;
    dialogRef.current?.focus();
    return () => previouslyFocused?.focus();
  }, []);

  // Escape closes the dialog. Tab stays inside the dialog.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "Tab" || !dialogRef.current) return;

      const items = Array.from(dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];

      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  // Load the history of this target (all attempts).
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");

    reviewApi
      .getHistory(target, 1, 50, controller.signal)
      .then((page) => setAttempts(page.items))
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Could not load history.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [target.target_type, target.target_id]);

  return (
    <div className="t004-history-backdrop" onClick={onClose}>
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="t004-history-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Review history"
        onClick={(event) => event.stopPropagation()}
      >
        <h3>Review history</h3>
        <p>Each attempt is a saved snapshot and cannot be edited.</p>

        {loading && <p>Loading history...</p>}
        {error && <p role="alert">{error}</p>}
        {!loading && !error && attempts.length === 0 && <p>No history found.</p>}

        {attempts.map((attempt, index) => (
          <article key={attempt.id} className="t004-history-attempt">
            <h4>
              Attempt #{attempt.attempt_number}{" "}
              <ReviewStatusBadge status={attempt.review_status} />
            </h4>
            <p>Submitted: {formatDateTime(attempt.submitted_at)}</p>
            <p>Your notes: {attempt.completion_notes}</p>

            {attempt.proof_url && (
              <p>
                Proof:{" "}
                <a href={attempt.proof_url} target="_blank" rel="noopener noreferrer">
                  {attempt.proof_url}
                </a>
              </p>
            )}

            {attempt.feedback ? (
              <div>
                <p>
                  Reviewed by {attempt.feedback.reviewer_name} on{" "}
                  {formatDateTime(attempt.feedback.reviewed_at)}
                </p>
                <p>Admin comment: {attempt.feedback.comments ?? "No comment."}</p>
              </div>
            ) : (
              <p>Waiting for admin review. You will be notified when it is reviewed.</p>
            )}

            {/* Guidance only for the latest attempt (the first one in the list). */}
            {index === 0 && attempt.review_status === "changes_requested" && (
              <p className="t004-history-guidance">
                The admin asked for changes. Update your work, then resubmit it from the task.
              </p>
            )}
            {index === 0 && attempt.review_status === "rejected" && (
              <p className="t004-history-guidance">
                This review was rejected. A rejected review is final for this task.
              </p>
            )}
          </article>
        ))}

        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
    </div>
  );
}