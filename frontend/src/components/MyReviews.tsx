import { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { getReviewTargetKey } from "../hooks/useReviewStatuses";
import { reviewApi } from "../reviewAPI";
import type {
  ReviewItem,
  ReviewStatus,
  ReviewTarget,
  ReviewTargetType,
} from "../types/review";
import {
  checkBatchReviewSourceEligibility,
  checkReviewSourceEligibility,
  type SourceEligibilityResult,
} from "../utils/reviewEligibility";
import ReviewHistoryModal from "./ReviewHistoryModal";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./MyReviews.css";

const PAGE_SIZE = 20;

interface MyReviewsProps {
  initialTarget?: ReviewTarget;
  onClearInitialTarget?: () => void;
  onOpenReviewSubmit?: (
    target: ReviewTarget,
    title: string,
    latest: ReviewItem | null
  ) => void;
  reviewRefreshSignal?: number;
}

function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

const TARGET_TYPE_LABELS: Record<ReviewTargetType, string> = {
  task: "Personal task",
  occurrence: "Recurring occurrence",
  assignment: "Team assignment",
};

const STATUS_OPTIONS: { value: ReviewStatus; label: string }[] = [
  { value: "pending_review", label: "Pending review" },
  { value: "approved", label: "Approved" },
  { value: "changes_requested", label: "Changes requested" },
  { value: "rejected", label: "Rejected" },
];

export default function MyReviews({
  initialTarget,
  onClearInitialTarget,
  onOpenReviewSubmit,
  reviewRefreshSignal,
}: MyReviewsProps) {
  const { user } = useAuth();
  const accountScope = user ? `${user.id}:${user.role}` : "anonymous";

  const [scopedState, setScopedState] = useState<{
    accountScope: string;
    items: ReviewItem[];
    totalPages: number;
  }>({
    accountScope,
    items: [],
    totalPages: 1,
  });
  const [loading, setLoading] = useState(true);
  const [scopedError, setScopedError] = useState<{
    accountScope: string;
    message: string;
  }>({
    accountScope,
    message: "",
  });
  const [refreshKey, setRefreshKey] = useState(0);
  const [selectedState, setSelectedState] = useState<{
    accountScope: string;
    target: ReviewTarget | null;
  }>({
    accountScope,
    target: null,
  });

  // Filters
  const [searchText, setSearchText] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<ReviewStatus | "">("");
  const [targetType, setTargetType] = useState<ReviewTargetType | "">("");

  // Pagination
  const [page, setPage] = useState(1);

  // Live source eligibility for visible `changes_requested` rows
  const [eligibilityState, setEligibilityState] = useState<{
    accountScope: string;
    checking: boolean;
    map: Record<string, SourceEligibilityResult>;
  }>({
    accountScope,
    checking: false,
    map: {},
  });
  const [resubmitBusyKey, setResubmitBusyKey] = useState<string | null>(null);

  // Guard synchronously against showing a previous account's data before effects flush.
  const reviews = scopedState.accountScope === accountScope ? scopedState.items : [];
  const totalPages =
    scopedState.accountScope === accountScope
      ? Math.max(1, scopedState.totalPages)
      : 1;
  const error =
    scopedError.accountScope === accountScope ? scopedError.message : "";
  const selectedTarget =
    selectedState.accountScope === accountScope ? selectedState.target : null;
  const eligibilityMap =
    eligibilityState.accountScope === accountScope ? eligibilityState.map : {};
  const eligibilityChecking =
    eligibilityState.accountScope === accountScope && eligibilityState.checking;

  // Reset filters, page, and modal state when switching authenticated accounts.
  useEffect(() => {
    setScopedState({ accountScope, items: [], totalPages: 1 });
    setScopedError({ accountScope, message: "" });
    setSelectedState({ accountScope, target: null });
    setEligibilityState({ accountScope, checking: false, map: {} });
    setResubmitBusyKey(null);
    setSearchText("");
    setQ("");
    setStatus("");
    setTargetType("");
    setPage(1);
  }, [accountScope]);

  // If we came from a notification, open the history of that target.
  useEffect(() => {
    if (initialTarget) {
      setSelectedState({
        accountScope,
        target: {
          target_type: initialTarget.target_type,
          target_id: initialTarget.target_id,
        },
      });
    }
  }, [accountScope, initialTarget?.target_type, initialTarget?.target_id]);

  // Wait 300 ms after typing, then apply the search (so we do not call the API on every key).
  useEffect(() => {
    const timer = setTimeout(() => {
      const nextQ = searchText.trim();
      setQ((prevQ) => {
        if (prevQ !== nextQ) {
          setPage(1);
        }
        return nextQ;
      });
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    if (!user) {
      setLoading(false);
      setScopedState({ accountScope, items: [], totalPages: 1 });
      setScopedError({ accountScope, message: "" });
      return;
    }

    const controller = new AbortController();
    const requestScope = accountScope;
    setLoading(true);
    setScopedError({ accountScope: requestScope, message: "" });

    reviewApi
      .getMine(
        {
          q: q || undefined,
          review_status: status || undefined,
          target_type: targetType || undefined,
          page,
          page_size: PAGE_SIZE,
        },
        controller.signal
      )
      .then((result) => {
        if (controller.signal.aborted) return;

        const safeTotalPages = Math.max(1, result.total_pages || 1);
        // Handle out-of-range page after refresh or filter shrink.
        if (result.items.length === 0 && page > safeTotalPages) {
          setScopedState({
            accountScope: requestScope,
            items: [],
            totalPages: safeTotalPages,
          });
          setPage(safeTotalPages);
          return;
        }

        setScopedState({
          accountScope: requestScope,
          items: result.items,
          totalPages: safeTotalPages,
        });
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setScopedError({
          accountScope: requestScope,
          message:
            err instanceof Error ? err.message : "Could not load reviews.",
        });
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [accountScope, user, refreshKey, reviewRefreshSignal, q, status, targetType, page]);

  // Verify live source eligibility for rows in `changes_requested` before enabling Resubmit.
  useEffect(() => {
    if (!user || !onOpenReviewSubmit || scopedState.accountScope !== accountScope) {
      return;
    }
    const hasResubmittable = reviews.some(
      (r) => r.review_status === "changes_requested"
    );
    if (!hasResubmittable) {
      setEligibilityState({ accountScope, checking: false, map: {} });
      return;
    }

    let cancelled = false;
    setEligibilityState((prev) => ({
      accountScope,
      checking: true,
      map: prev.accountScope === accountScope ? prev.map : {},
    }));

    checkBatchReviewSourceEligibility(reviews).then((resultMap) => {
      if (cancelled) return;
      setEligibilityState({
        accountScope,
        checking: false,
        map: resultMap,
      });
    });

    return () => {
      cancelled = true;
    };
  }, [accountScope, user, onOpenReviewSubmit, reviews, scopedState.accountScope, refreshKey, reviewRefreshSignal]);

  async function handleVerifiedResubmit(review: ReviewItem) {
    if (!onOpenReviewSubmit || resubmitBusyKey !== null) return;
    const target: ReviewTarget = {
      target_type: review.target_type,
      target_id: review.target_id,
    };
    const key = getReviewTargetKey(target);
    setResubmitBusyKey(key);
    const fresh = await checkReviewSourceEligibility(target, review.source_snapshot);
    setResubmitBusyKey(null);
    if (!fresh.eligible) {
      setEligibilityState((prev) => ({
        accountScope,
        checking: false,
        map: {
          ...(prev.accountScope === accountScope ? prev.map : {}),
          [key]: fresh,
        },
      }));
      return;
    }
    onOpenReviewSubmit(target, review.title, review);
  }

  function handleRefresh() {
    setRefreshKey((key) => key + 1);
  }

  function handleCloseHistory() {
    setSelectedState({ accountScope, target: null });
    onClearInitialTarget?.();
  }

  const hasFilters = q !== "" || status !== "" || targetType !== "";

  return (
    <section className="t004-my-reviews">
      <div className="t004-my-reviews-header">
        <div>
          <h2>My Reviews</h2>
          <p>Track your submissions and admin feedback.</p>
        </div>
        <button
          type="button"
          className="t004-my-reviews-refresh"
          onClick={handleRefresh}
          disabled={loading}
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      <div className="t004-filters">
        <input
          type="search"
          placeholder="Search task title..."
          aria-label="Search by task title"
          value={searchText}
          onChange={(event) => setSearchText(event.target.value)}
        />
        <select
          aria-label="Filter by review status"
          value={status}
          onChange={(event) => {
            setStatus(event.target.value as ReviewStatus | "");
            setPage(1);
          }}
        >
          <option value="">All statuses</option>
          {STATUS_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter by task type"
          value={targetType}
          onChange={(event) => {
            setTargetType(event.target.value as ReviewTargetType | "");
            setPage(1);
          }}
        >
          <option value="">All task types</option>
          <option value="task">Personal task</option>
          <option value="occurrence">Recurring occurrence</option>
          <option value="assignment">Team assignment</option>
        </select>
      </div>

      {error && (
        <div className="t004-my-reviews-error" role="alert">
          <p>{error}</p>
          <button type="button" onClick={handleRefresh}>
            Retry
          </button>
        </div>
      )}

      {loading && reviews.length === 0 && !error && (
        <p className="t004-my-reviews-status" role="status">
          Loading your reviews...
        </p>
      )}

      {!loading && !error && reviews.length === 0 && (
        <p className="t004-my-reviews-empty">
          {hasFilters
            ? "No reviews match your filters."
            : "Complete a task and submit it for review."}
        </p>
      )}

      {!error && reviews.length > 0 && (
        <>
          <table>
            <thead>
              <tr>
                <th>Task</th>
                <th>Attempt</th>
                <th>Submitted</th>
                <th>Status</th>
                <th>Feedback</th>
              </tr>
            </thead>
            <tbody>
              {reviews.map((review) => (
                <tr key={`${review.target_type}-${review.target_id}`}>
                  <td data-label="Task">
                    <div className="t004-review-title">{review.title}</div>
                    <small>
                      {TARGET_TYPE_LABELS[review.target_type] ?? review.target_type}
                    </small>
                  </td>
                  <td data-label="Attempt">#{review.attempt_number}</td>
                  <td data-label="Submitted">{formatDate(review.submitted_at)}</td>
                  <td data-label="Status">
                    <ReviewStatusBadge status={review.review_status} />
                  </td>
                  <td data-label="Feedback">
                    <div className="t004-my-reviews-actions">
                      <button
                        type="button"
                        onClick={() =>
                          setSelectedState({
                            accountScope,
                            target: {
                              target_type: review.target_type,
                              target_id: review.target_id,
                            },
                          })
                        }
                      >
                        View feedback
                      </button>
                      {review.review_status === "changes_requested" &&
                        onOpenReviewSubmit &&
                        (() => {
                          const key = getReviewTargetKey(review);
                          const elig = eligibilityMap[key];
                          if (eligibilityChecking && !elig) {
                            return (
                              <span className="t004-my-reviews-checking" role="status">
                                Checking availability...
                              </span>
                            );
                          }
                          if (elig && !elig.eligible) {
                            return (
                              <span
                                className="t004-my-reviews-ineligible-note"
                                role="status"
                              >
                                {elig.reason}
                              </span>
                            );
                          }
                          if (elig?.eligible) {
                            return (
                              <button
                                type="button"
                                className="t004-my-reviews-resubmit-btn"
                                disabled={resubmitBusyKey === key}
                                onClick={() => handleVerifiedResubmit(review)}
                              >
                                {resubmitBusyKey === key ? "Checking..." : "Resubmit"}
                              </button>
                            );
                          }
                          return (
                            <span className="t004-my-reviews-checking" role="status">
                              Checking availability...
                            </span>
                          );
                        })()}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="t004-pagination">
            <button
              type="button"
              onClick={() => setPage((current) => Math.max(1, current - 1))}
              disabled={loading || page <= 1}
            >
              Previous
            </button>
            <span>
              Page {page} of {totalPages}
            </span>
            <button
              type="button"
              onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
              disabled={loading || page >= totalPages}
            >
              Next
            </button>
          </div>
        </>
      )}

      {selectedTarget && (
        <ReviewHistoryModal
          target={selectedTarget}
          onClose={handleCloseHistory}
          onResubmit={onOpenReviewSubmit}
        />
      )}
    </section>
  );
}
