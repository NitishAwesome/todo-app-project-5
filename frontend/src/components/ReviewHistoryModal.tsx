import { useEffect, useRef, useState } from "react";
import { reviewApi } from "../reviewAPI";
import type { ReviewItem, ReviewTarget } from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./MyReviews.css";

interface ReviewHistoryModalProps {
  target: ReviewTarget;
  onClose: () => void;
}

const HISTORY_PAGE_SIZE = 10;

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
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [moreError, setMoreError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  const dialogRef = useRef<HTMLDivElement>(null);
  const moreControllerRef = useRef<AbortController | null>(null);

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

  // Load the first page of history. Old history is cleared first, so a
  // different target never shows the previous target's attempts.
  useEffect(() => {
    const controller = new AbortController();

    setAttempts([]);
    setPage(1);
    setTotalPages(1);
    setError("");
    setMoreError("");
    setLoading(true);
    setLoadingMore(false);

    reviewApi
      .getHistory(target, 1, HISTORY_PAGE_SIZE, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setAttempts(result.items);
        setPage(result.page);
        setTotalPages(result.total_pages);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Could not load history.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => {
      controller.abort();
      moreControllerRef.current?.abort();
    };
  }, [target.target_type, target.target_id, reloadKey]);

  function handleLoadMore() {
    if (loadingMore) return;

    moreControllerRef.current?.abort();
    const controller = new AbortController();
    moreControllerRef.current = controller;

    setLoadingMore(true);
    setMoreError("");

    reviewApi
      .getHistory(target, page + 1, HISTORY_PAGE_SIZE, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setAttempts((current) => {
          const known = new Set(current.map((item) => item.id));
          return [...current, ...result.items.filter((item) => !known.has(item.id))];
        });
        setPage(result.page);
        setTotalPages(result.total_pages);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setMoreError(err instanceof Error ? err.message : "Could not load more attempts.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingMore(false);
      });
  }

  const hasMore = page < totalPages;

  return (
    <div className="t004-history-backdrop" onClick={onClose}>
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="t004-history-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Review history"
        style={{ overflowWrap: "anywhere" }}
        onClick={(event) => event.stopPropagation()}
      >
        <h3>Review history</h3>
        <p>Each attempt is a saved snapshot and cannot be edited.</p>

        {loading && <p>Loading history...</p>}

        {error && (
          <div>
            <p role="alert">{error}</p>
            <button type="button" onClick={() => setReloadKey((key) => key + 1)}>
              Retry
            </button>
          </div>
        )}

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

        {moreError && <p role="alert">{moreError}</p>}

        {!loading && !error && hasMore && (
          <button type="button" onClick={handleLoadMore} aria-busy={loadingMore}>
            {loadingMore ? "Loading..." : moreError ? "Retry loading more" : "Load more"}
          </button>
        )}

        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
    </div>
  );
}