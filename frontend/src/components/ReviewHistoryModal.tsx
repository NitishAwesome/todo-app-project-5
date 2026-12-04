import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { reviewApi } from "../reviewAPI";
import type { ReviewItem, ReviewTarget } from "../types/review";
import {
  checkReviewSourceEligibility,
  type SourceEligibilityResult,
} from "../utils/reviewEligibility";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./MyReviews.css";

interface ReviewHistoryModalProps {
  target: ReviewTarget;
  onClose: () => void;
  onResubmit?: (
    target: ReviewTarget,
    title: string,
    latest: ReviewItem | null
  ) => void;
}

const HISTORY_PAGE_SIZE = 20;

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

function formatDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function isSafeHttpUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export default function ReviewHistoryModal({
  target,
  onClose,
  onResubmit,
}: ReviewHistoryModalProps) {
  const { user } = useAuth();
  const scopeKey = `${user?.id ?? "anon"}:${target.target_type}:${target.target_id}`;

  const [historyState, setHistoryState] = useState<{
    scopeKey: string;
    attempts: ReviewItem[];
    page: number;
    totalPages: number;
  }>({
    scopeKey,
    attempts: [],
    page: 1,
    totalPages: 1,
  });
  const [pageToFetch, setPageToFetch] = useState(1);
  const [retryCount, setRetryCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    scopeKey: string;
    message: string;
  }>({
    scopeKey,
    message: "",
  });
  const [eligibilityState, setEligibilityState] = useState<{
    scopeKey: string;
    attemptId: number;
    checking: boolean;
    result: SourceEligibilityResult | null;
  } | null>(null);
  const [resubmitBusy, setResubmitBusy] = useState(false);

  const dialogRef = useRef<HTMLDivElement>(null);

  const attempts =
    historyState.scopeKey === scopeKey ? historyState.attempts : [];
  const loadedPage =
    historyState.scopeKey === scopeKey ? historyState.page : 1;
  const totalPages =
    historyState.scopeKey === scopeKey ? historyState.totalPages : 1;
  const error = errorState.scopeKey === scopeKey ? errorState.message : "";
  const hasMore = loadedPage < totalPages;
  const latestAttempt = attempts.length > 0 ? attempts[0] : null;
  const latestAttemptId = latestAttempt?.id ?? null;
  const latestAttemptStatus = latestAttempt?.review_status ?? null;
  const latestAttemptSnapshot = latestAttempt?.source_snapshot ?? null;

  // Move focus into the dialog, and restore it cleanly on close.
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null;
    dialogRef.current?.focus();
    return () => {
      if (previouslyFocused && typeof previouslyFocused.focus === "function") {
        previouslyFocused.focus();
      }
    };
  }, []);

  // Escape closes the dialog; Tab stays trapped inside the dialog.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab" || !dialogRef.current) return;

      const items = Array.from(
        dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)
      ).filter((el) => el.offsetParent !== null || el === document.activeElement);

      if (items.length === 0) {
        event.preventDefault();
        dialogRef.current.focus();
        return;
      }

      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;

      if (!dialogRef.current.contains(active)) {
        event.preventDefault();
        first.focus();
        return;
      }

      if (event.shiftKey && (active === first || active === dialogRef.current)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  // Clear stale history immediately whenever target or authenticated account changes.
  useEffect(() => {
    setHistoryState({
      scopeKey,
      attempts: [],
      page: 1,
      totalPages: 1,
    });
    setErrorState({ scopeKey, message: "" });
    setPageToFetch(1);
    setRetryCount(0);
  }, [scopeKey]);

  // Load history page (supports paginated Load More while ignoring aborted/stale responses).
  useEffect(() => {
    const controller = new AbortController();
    const requestScope = scopeKey;
    const requestedPage = pageToFetch;
    setLoading(true);
    setErrorState({ scopeKey: requestScope, message: "" });

    reviewApi
      .getHistory(target, requestedPage, HISTORY_PAGE_SIZE, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;

        const safeTotalPages = Math.max(1, result.total_pages || 1);
        setHistoryState((prev) => {
          const baseItems =
            prev.scopeKey === requestScope && requestedPage > 1
              ? prev.attempts
              : [];
          const byId = new Map<number, ReviewItem>();
          for (const item of baseItems) {
            byId.set(item.id, item);
          }
          for (const item of result.items) {
            byId.set(item.id, item);
          }
          const merged = Array.from(byId.values()).sort(
            (a, b) => b.attempt_number - a.attempt_number || b.id - a.id
          );
          return {
            scopeKey: requestScope,
            attempts: merged,
            page: requestedPage,
            totalPages: safeTotalPages,
          };
        });
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setErrorState({
          scopeKey: requestScope,
          message:
            err instanceof Error ? err.message : "Could not load history.",
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [scopeKey, target.target_type, target.target_id, pageToFetch, retryCount]);

  // Verify live source eligibility before showing direct resubmission when changes are requested.
  useEffect(() => {
    if (
      loading ||
      !onResubmit ||
      latestAttemptId === null ||
      latestAttemptStatus !== "changes_requested"
    ) {
      setEligibilityState(null);
      return;
    }

    let cancelled = false;
    setEligibilityState({
      scopeKey,
      attemptId: latestAttemptId,
      checking: true,
      result: null,
    });

    checkReviewSourceEligibility(target, latestAttemptSnapshot).then((result) => {
      if (cancelled) return;
      setEligibilityState({
        scopeKey,
        attemptId: latestAttemptId,
        checking: false,
        result,
      });
    });

    return () => {
      cancelled = true;
    };
  }, [
    scopeKey,
    loading,
    onResubmit,
    target.target_type,
    target.target_id,
    latestAttemptId,
    latestAttemptStatus,
    latestAttemptSnapshot,
  ]);

  const handleVerifiedResubmit = useCallback(
    async (attempt: ReviewItem) => {
      if (!onResubmit || resubmitBusy) return;
      setResubmitBusy(true);
      const fresh = await checkReviewSourceEligibility(
        target,
        attempt.source_snapshot
      );
      setResubmitBusy(false);
      if (!fresh.eligible) {
        setEligibilityState({
          scopeKey,
          attemptId: attempt.id,
          checking: false,
          result: fresh,
        });
        return;
      }
      onClose();
      onResubmit(target, attempt.title, attempt);
    },
    [onClose, onResubmit, resubmitBusy, scopeKey, target]
  );

  const handleRetry = useCallback(() => {
    setRetryCount((count) => count + 1);
  }, []);

  const handleLoadMore = useCallback(() => {
    if (!loading && hasMore) {
      setPageToFetch(loadedPage + 1);
    }
  }, [loading, hasMore, loadedPage]);

  const latestAttemptNumber =
    attempts.length > 0 ? attempts[0].attempt_number : null;

  return (
    <div
      className="t004-history-backdrop"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="t004-history-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="t004-history-title"
      >
        <header className="t004-history-header">
          <div>
            <h3 id="t004-history-title">Review history</h3>
            <p className="t004-history-subtitle">
              Each attempt is a saved snapshot and cannot be edited.
            </p>
          </div>
          <button
            type="button"
            className="t004-history-close-icon"
            onClick={onClose}
            aria-label="Close review history"
          >
            &times;
          </button>
        </header>

        <div className="t004-history-body">
          {loading && attempts.length === 0 && (
            <p className="t004-history-status" role="status">
              Loading history...
            </p>
          )}

          {error && (
            <div className="t004-history-error" role="alert">
              <p>{error}</p>
              <button type="button" onClick={handleRetry}>
                Retry
              </button>
            </div>
          )}

          {!loading && !error && attempts.length === 0 && (
            <p className="t004-history-empty">No history found.</p>
          )}

          {attempts.map((attempt) => {
            const isLatestAttempt =
              latestAttemptNumber !== null &&
              attempt.attempt_number === latestAttemptNumber;
            const hasSafeProof =
              typeof attempt.proof_url === "string" &&
              isSafeHttpUrl(attempt.proof_url);

            return (
              <article key={attempt.id} className="t004-history-attempt">
                <h4>
                  <span>Attempt #{attempt.attempt_number}</span>
                  <ReviewStatusBadge status={attempt.review_status} />
                </h4>
                <p>
                  <strong>Submitted:</strong> {formatDateTime(attempt.submitted_at)}
                </p>
                <p>
                  <strong>Your notes:</strong> {attempt.completion_notes}
                </p>

                {attempt.proof_url && (
                  <p>
                    <strong>Proof:</strong>{" "}
                    {hasSafeProof ? (
                      <a
                        href={attempt.proof_url}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        {attempt.proof_url}
                      </a>
                    ) : (
                      <span>{attempt.proof_url}</span>
                    )}
                  </p>
                )}

                {attempt.feedback ? (
                  <div className="t004-history-feedback">
                    <p>
                      Reviewed by {attempt.feedback.reviewer_name} on{" "}
                      {formatDateTime(attempt.feedback.reviewed_at)}
                    </p>
                    <p>
                      <strong>Admin comment:</strong>{" "}
                      {attempt.feedback.comments ?? "No comment."}
                    </p>
                  </div>
                ) : (
                  <p className="t004-history-pending">
                    Waiting for admin review. You will be notified when it is
                    reviewed.
                  </p>
                )}

                {isLatestAttempt &&
                  attempt.review_status === "changes_requested" && (() => {
                    const currentElig =
                      eligibilityState &&
                      eligibilityState.scopeKey === scopeKey &&
                      eligibilityState.attemptId === attempt.id
                        ? eligibilityState
                        : null;
                    const checkingElig = !onResubmit ? false : !currentElig || currentElig.checking;
                    const eligResult = currentElig?.result ?? null;

                    if (onResubmit && checkingElig) {
                      return (
                        <div className="t004-history-guidance t004-history-guidance--warning">
                          <p style={{ margin: 0 }}>
                            The admin asked for changes. Checking current task availability...
                          </p>
                        </div>
                      );
                    }

                    if (onResubmit && eligResult && !eligResult.eligible) {
                      return (
                        <div
                          className="t004-history-guidance t004-history-guidance--danger"
                          role="status"
                        >
                          <p style={{ margin: 0 }}>
                            <strong>Cannot resubmit yet:</strong> {eligResult.reason}
                          </p>
                        </div>
                      );
                    }

                    return (
                      <div className="t004-history-guidance t004-history-guidance--warning">
                        <p style={{ margin: 0 }}>
                          The admin asked for changes. Update your work, then resubmit
                          {onResubmit ? " below or from the task." : " it from the task."}
                        </p>
                        {onResubmit && eligResult?.eligible && (
                          <button
                            type="button"
                            className="t004-history-resubmit-btn"
                            disabled={resubmitBusy}
                            onClick={() => handleVerifiedResubmit(attempt)}
                          >
                            {resubmitBusy ? "Checking..." : "Resubmit for review"}
                          </button>
                        )}
                      </div>
                    );
                  })()}
                {isLatestAttempt && attempt.review_status === "rejected" && (
                  <p className="t004-history-guidance t004-history-guidance--danger">
                    This review was rejected. A rejected review is final for this
                    task.
                  </p>
                )}
              </article>
            );
          })}

          {hasMore && (
            <div className="t004-history-load-more">
              <button
                type="button"
                onClick={handleLoadMore}
                disabled={loading}
              >
                {loading
                  ? "Loading..."
                  : `Load more attempts (page ${loadedPage} of ${totalPages})`}
              </button>
            </div>
          )}
        </div>

        <footer className="t004-history-footer">
          <button type="button" onClick={onClose}>
            Close
          </button>
        </footer>
      </div>
    </div>
  );
}
