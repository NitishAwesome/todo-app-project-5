import { useEffect, useState } from "react";
import { reviewApi } from "../reviewAPI";
import type { ReviewItem, ReviewStatus, ReviewTarget, ReviewTargetType } from "../types/review";
import ReviewHistoryModal from "./ReviewHistoryModal";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./MyReviews.css";

const PAGE_SIZE = 20;

interface MyReviewsProps {
  initialTarget?: ReviewTarget;
  onClearInitialTarget?: () => void;
}

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

const TARGET_TYPE_LABELS: Record<string, string> = {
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

export default function MyReviews({ initialTarget, onClearInitialTarget }: MyReviewsProps) {
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [selectedTarget, setSelectedTarget] = useState<ReviewTarget | null>(null);

  // Filters
  const [searchText, setSearchText] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<ReviewStatus | "">("");
  const [targetType, setTargetType] = useState<ReviewTargetType | "">("");

  // Pagination
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);

  // If we came from a notification, open the history of that target.
  useEffect(() => {
    if (initialTarget) {
      setSelectedTarget({
        target_type: initialTarget.target_type,
        target_id: initialTarget.target_id,
      });
    }
  }, [initialTarget?.target_type, initialTarget?.target_id]);

  // Wait 300 ms after typing, then apply the search (so we do not call the API on every key).
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(searchText.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    const controller = new AbortController();
    let movingToAnotherPage = false;
    setLoading(true);
    setError("");

    reviewApi
      .getMine(
        {
          q: q || undefined,
          review_status: status || undefined,
          target_type: targetType || undefined,
          page,
          page_size: PAGE_SIZE,
        },
        controller.signal,
      )
      .then((result) => {
        // Ignore an old response that arrives after a newer request started.
        if (controller.signal.aborted) return;

        // After a refresh the current page can become empty (for example when
        // items were removed). Go back to the last page that still has data.
        if (result.items.length === 0 && page > 1) {
          movingToAnotherPage = true;
          setPage(Math.max(1, Math.min(page - 1, result.total_pages)));
          return;
        }

        setReviews(result.items);
        setTotalPages(Math.max(1, result.total_pages));
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Could not load reviews.");
      })
      .finally(() => {
        if (!controller.signal.aborted && !movingToAnotherPage) setLoading(false);
      });

    return () => controller.abort();
  }, [refreshKey, q, status, targetType, page]);

  function handleRefresh() {
    setRefreshKey((key) => key + 1);
  }

  function handleCloseHistory() {
    setSelectedTarget(null);
    onClearInitialTarget?.();
  }

  const hasFilters = q !== "" || status !== "" || targetType !== "";

  return (
    <section className="t004-my-reviews">
      <h2>My Reviews</h2>
      <p>Track your submissions and admin feedback.</p>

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
        <button type="button" onClick={handleRefresh} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error && (
        <div role="alert">
          <p>{error}</p>
          <button type="button" onClick={handleRefresh}>
            Retry
          </button>
        </div>
      )}

      {!loading && !error && reviews.length === 0 && (
        <p>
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
                    <div>{review.title}</div>
                    <small>{TARGET_TYPE_LABELS[review.target_type]}</small>
                  </td>
                  <td data-label="Attempt">#{review.attempt_number}</td>
                  <td data-label="Submitted">{formatDate(review.submitted_at)}</td>
                  <td data-label="Status">
                    <ReviewStatusBadge status={review.review_status} />
                  </td>
                  <td data-label="Feedback">
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedTarget({
                          target_type: review.target_type,
                          target_id: review.target_id,
                        })
                      }
                    >
                      View feedback
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className="t004-pagination">
            <button
              type="button"
              onClick={() => setPage((current) => current - 1)}
              disabled={loading || page <= 1}
            >
              Previous
            </button>
            <span>
              Page {page} of {totalPages}
            </span>
            <button
              type="button"
              onClick={() => setPage((current) => current + 1)}
              disabled={loading || page >= totalPages}
            >
              Next
            </button>
          </div>
        </>
      )}

      {selectedTarget && (
        <ReviewHistoryModal target={selectedTarget} onClose={handleCloseHistory} />
      )}
    </section>
  );
}