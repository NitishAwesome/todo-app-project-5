import { useCallback, useEffect, useRef, useState } from "react";
import { reviewApi } from "../reviewAPI";
import type {
  ReviewItem,
  ReviewStats,
  ReviewStatus,
  ReviewTargetType,
} from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";
import AdminReviewDetailModal from "./AdminReviewDetailModal";
import "./AdminReviewCenter.css";

interface AdminReviewCenterProps {
  initialReviewId?: number;
  onClearInitialReviewId?: () => void;
}

const PAGE_SIZE = 20;
const SEARCH_DEBOUNCE_MS = 300;

function isValidReviewId(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0;
}

const TARGET_TYPE_LABELS: Record<ReviewTargetType, string> = {
  task: "Personal task",
  occurrence: "Recurring occurrence",
  assignment: "Team assignment",
};

function formatSubmittedDate(isoString: string): string {
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return isoString;
  return parsed.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export default function AdminReviewCenter({
  initialReviewId,
  onClearInitialReviewId,
}: AdminReviewCenterProps) {
  // Stats state
  const [stats, setStats] = useState<ReviewStats | null>(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsError, setStatsError] = useState("");

  // Filters & pagination state
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | "all">(
    "pending_review"
  );
  const [targetTypeFilter, setTargetTypeFilter] = useState<
    ReviewTargetType | "all"
  >("all");
  const [page, setPage] = useState(1);

  // Queue list state
  const [items, setItems] = useState<ReviewItem[]>([]);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);

  // Notification & modal state
  const [liveSuccess, setLiveSuccess] = useState("");
  const [activeSubmissionId, setActiveSubmissionId] = useState<number | null>(
    () => (isValidReviewId(initialReviewId) ? initialReviewId : null)
  );
  const [activeInitialItem, setActiveInitialItem] = useState<ReviewItem | null>(
    null
  );
  const [modalTriggerEl, setModalTriggerEl] = useState<HTMLElement | null>(null);

  const refreshButtonRef = useRef<HTMLButtonElement | null>(null);
  const listRequestIdRef = useRef(0);
  const statsRequestIdRef = useRef(0);

  // Sync external initialReviewId prop (e.g., from notification click)
  useEffect(() => {
    if (isValidReviewId(initialReviewId)) {
      setActiveInitialItem(null);
      setActiveSubmissionId(initialReviewId);
    }
  }, [initialReviewId]);

  // Debounce search input and reset page to 1 when search text changes
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const trimmed = searchInput.trim();
      setDebouncedSearch((prev) => {
        if (prev !== trimmed) {
          setPage(1);
        }
        return trimmed;
      });
    }, SEARCH_DEBOUNCE_MS);

    return () => window.clearTimeout(timer);
  }, [searchInput]);

  // Fetch KPI stats
  const fetchStats = useCallback((signal?: AbortSignal) => {
    const reqId = ++statsRequestIdRef.current;
    setStatsLoading(true);
    setStatsError("");

    reviewApi
      .getAdminStats(signal)
      .then((data) => {
        if (signal?.aborted || reqId !== statsRequestIdRef.current) return;
        setStats(data);
      })
      .catch((err: unknown) => {
        if (signal?.aborted || reqId !== statsRequestIdRef.current) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        setStatsError(
          err instanceof Error
            ? err.message
            : "Failed to load review statistics."
        );
      })
      .finally(() => {
        if (!signal?.aborted && reqId === statsRequestIdRef.current) {
          setStatsLoading(false);
        }
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchStats(controller.signal);
    return () => {
      controller.abort();
    };
  }, [fetchStats, refreshTick]);

  // Fetch paginated review queue
  useEffect(() => {
    const controller = new AbortController();
    const reqId = ++listRequestIdRef.current;
    setListLoading(true);
    setListError("");

    reviewApi
      .getAdminList(
        {
          q: debouncedSearch || undefined,
          review_status: statusFilter !== "all" ? statusFilter : undefined,
          target_type:
            targetTypeFilter !== "all" ? targetTypeFilter : undefined,
          page,
          page_size: PAGE_SIZE,
        },
        controller.signal
      )
      .then((res) => {
        if (controller.signal.aborted || reqId !== listRequestIdRef.current) {
          return;
        }
        const safeTotalPages = Math.max(1, res.total_pages || 1);
        if (res.items.length === 0 && page > safeTotalPages) {
          setTotal(res.total);
          setTotalPages(safeTotalPages);
          setPage(safeTotalPages);
          return;
        }
        setItems(res.items);
        setTotal(res.total);
        setTotalPages(safeTotalPages);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted || reqId !== listRequestIdRef.current) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") return;
        setListError(
          err instanceof Error ? err.message : "Failed to load task reviews."
        );
      })
      .finally(() => {
        if (!controller.signal.aborted && reqId === listRequestIdRef.current) {
          setListLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [debouncedSearch, statusFilter, targetTypeFilter, page, refreshTick]);

  const handleRefreshAll = () => {
    setRefreshTick((t) => t + 1);
  };

  const handleOpenDetail = (
    item: ReviewItem,
    triggerElement: HTMLElement | null
  ) => {
    setModalTriggerEl(triggerElement);
    setActiveInitialItem(item);
    setActiveSubmissionId(item.id);
    if (isValidReviewId(initialReviewId)) {
      onClearInitialReviewId?.();
    }
  };

  const handleCloseDetail = useCallback(() => {
    setActiveSubmissionId(null);
    setActiveInitialItem(null);
    if (isValidReviewId(initialReviewId)) {
      onClearInitialReviewId?.();
    }
  }, [initialReviewId, onClearInitialReviewId]);

  const handleDecisionSuccess = useCallback(
    (_updatedItem: ReviewItem, message: string) => {
      setLiveSuccess(message);
      setRefreshTick((t) => t + 1);
    },
    []
  );

  const handleConflictRefresh = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  const nextPendingItem =
    items.find(
      (entry) =>
        entry.review_status === "pending_review" && entry.id !== activeSubmissionId
    ) ?? null;

  const handleOpenNextPending = useCallback(
    (nextId: number) => {
      const nextInitial = items.find((entry) => entry.id === nextId) ?? null;
      setActiveInitialItem(nextInitial);
      setActiveSubmissionId(nextId);
    },
    [items]
  );

  const handleKpiFilterSelect = (nextStatus: ReviewStatus) => {
    setStatusFilter((prev) => (prev === nextStatus ? "all" : nextStatus));
    setPage(1);
  };

  const hasCustomFilters =
    debouncedSearch !== "" ||
    statusFilter !== "pending_review" ||
    targetTypeFilter !== "all";

  const handleResetFilters = () => {
    setSearchInput("");
    setDebouncedSearch("");
    setStatusFilter("pending_review");
    setTargetTypeFilter("all");
    setPage(1);
  };

  const rangeStart = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const rangeEnd = Math.min(total, page * PAGE_SIZE);

  return (
    <section className="t004-admin-center" aria-label="Task Reviews">
      {/* Header */}
      <header className="t004-admin-header">
        <div className="t004-admin-title-group">
          <div className="t004-admin-title-row">
            <h1 className="t004-admin-title">Task Reviews</h1>
          </div>
          <p className="t004-admin-subtitle">
            Review completed task submissions, provide feedback and manage
            approval decisions.
          </p>
        </div>

        <div className="t004-admin-header-actions">
          <button
            ref={refreshButtonRef}
            type="button"
            className="t004-admin-btn t004-admin-btn--secondary"
            onClick={handleRefreshAll}
            disabled={listLoading && statsLoading}
          >
            <svg
              className="t004-admin-btn-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0l3.181 3.183a8.25 8.25 0 0013.803-3.7M4.031 9.865a8.25 8.25 0 0113.803-3.7l3.181 3.182m0-4.991v4.99"
              />
            </svg>
            <span>Refresh</span>
          </button>
        </div>
      </header>

      {/* Live Success Announcement */}
      {liveSuccess && (
        <div className="t004-admin-banner t004-admin-banner--success" role="status">
          <span>{liveSuccess}</span>
          <button
            type="button"
            className="t004-admin-banner-dismiss"
            onClick={() => setLiveSuccess("")}
            aria-label="Dismiss status message"
          >
            &times;
          </button>
        </div>
      )}

      {/* Stats Error Banner */}
      {statsError && (
        <div className="t004-admin-banner t004-admin-banner--error" role="alert">
          <span>{statsError}</span>
          <button
            type="button"
            className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
            onClick={() => fetchStats()}
          >
            Retry
          </button>
        </div>
      )}

      {/* Four Clickable Status Summary Cards */}
      <div
        className="t004-admin-kpi-grid"
        role="region"
        aria-label="Review submission statistics"
      >
        <button
          type="button"
          className={`t004-admin-kpi-card ${
            statusFilter === "pending_review" ? "is-active" : ""
          }`}
          aria-pressed={statusFilter === "pending_review"}
          onClick={() => handleKpiFilterSelect("pending_review")}
        >
          <div className="t004-admin-kpi-top">
            <span className="t004-admin-kpi-label">Pending Review</span>
            <span
              className="t004-admin-kpi-dot t004-admin-kpi-dot--pending"
              aria-hidden="true"
            />
          </div>
          {statsLoading && !stats ? (
            <div className="t004-admin-kpi-skeleton" aria-label="Loading pending count" />
          ) : (
            <div className="t004-admin-kpi-value">
              {stats ? stats.pending_review : "--"}
            </div>
          )}
          <span className="t004-admin-kpi-hint">Submission attempts awaiting decision</span>
        </button>

        <button
          type="button"
          className={`t004-admin-kpi-card ${
            statusFilter === "approved" ? "is-active" : ""
          }`}
          aria-pressed={statusFilter === "approved"}
          onClick={() => handleKpiFilterSelect("approved")}
        >
          <div className="t004-admin-kpi-top">
            <span className="t004-admin-kpi-label">Approved</span>
            <span
              className="t004-admin-kpi-dot t004-admin-kpi-dot--approved"
              aria-hidden="true"
            />
          </div>
          {statsLoading && !stats ? (
            <div className="t004-admin-kpi-skeleton" aria-label="Loading approved count" />
          ) : (
            <div className="t004-admin-kpi-value">
              {stats ? stats.approved : "--"}
            </div>
          )}
          <span className="t004-admin-kpi-hint">Approved submission attempts</span>
        </button>

        <button
          type="button"
          className={`t004-admin-kpi-card ${
            statusFilter === "changes_requested" ? "is-active" : ""
          }`}
          aria-pressed={statusFilter === "changes_requested"}
          onClick={() => handleKpiFilterSelect("changes_requested")}
        >
          <div className="t004-admin-kpi-top">
            <span className="t004-admin-kpi-label">Changes Requested</span>
            <span
              className="t004-admin-kpi-dot t004-admin-kpi-dot--changes"
              aria-hidden="true"
            />
          </div>
          {statsLoading && !stats ? (
            <div
              className="t004-admin-kpi-skeleton"
              aria-label="Loading changes requested count"
            />
          ) : (
            <div className="t004-admin-kpi-value">
              {stats ? stats.changes_requested : "--"}
            </div>
          )}
          <span className="t004-admin-kpi-hint">Attempts returned for revision</span>
        </button>

        <button
          type="button"
          className={`t004-admin-kpi-card ${
            statusFilter === "rejected" ? "is-active" : ""
          }`}
          aria-pressed={statusFilter === "rejected"}
          onClick={() => handleKpiFilterSelect("rejected")}
        >
          <div className="t004-admin-kpi-top">
            <span className="t004-admin-kpi-label">Rejected</span>
            <span
              className="t004-admin-kpi-dot t004-admin-kpi-dot--rejected"
              aria-hidden="true"
            />
          </div>
          {statsLoading && !stats ? (
            <div className="t004-admin-kpi-skeleton" aria-label="Loading rejected count" />
          ) : (
            <div className="t004-admin-kpi-value">
              {stats ? stats.rejected : "--"}
            </div>
          )}
          <span className="t004-admin-kpi-hint">Rejected submission attempts</span>
        </button>
      </div>

      {/* Search & Filters */}
      <div className="t004-admin-filters" role="search" aria-label="Filter task reviews">
        <div className="t004-admin-search-wrap">
          <svg
            className="t004-admin-search-icon"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M21 21l-5.197-5.197m0 0A7.5 7.5 0 105.196 5.196a7.5 7.5 0 0010.607 10.607z"
            />
          </svg>
          <input
            type="text"
            className="t004-admin-input t004-admin-input--search"
            placeholder="Search by task title or submitter..."
            maxLength={100}
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            aria-label="Search reviews by task title or submitter name"
          />
          {searchInput && (
            <button
              type="button"
              className="t004-admin-search-clear"
              onClick={() => {
                setSearchInput("");
                setDebouncedSearch("");
                setPage(1);
              }}
              aria-label="Clear search query"
            >
              &times;
            </button>
          )}
        </div>

        <div className="t004-admin-filter-group">
          <select
            className="t004-admin-select"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as ReviewStatus | "all");
              setPage(1);
            }}
            aria-label="Filter by review status"
          >
            <option value="all">All statuses</option>
            <option value="pending_review">Pending review</option>
            <option value="approved">Approved</option>
            <option value="changes_requested">Changes requested</option>
            <option value="rejected">Rejected</option>
          </select>

          <select
            className="t004-admin-select"
            value={targetTypeFilter}
            onChange={(e) => {
              setTargetTypeFilter(e.target.value as ReviewTargetType | "all");
              setPage(1);
            }}
            aria-label="Filter by task type"
          >
            <option value="all">All task types</option>
            <option value="task">Personal task</option>
            <option value="occurrence">Recurring occurrence</option>
            <option value="assignment">Team assignment</option>
          </select>
        </div>
      </div>

      {/* Review Queue Panel */}
      <div className="t004-admin-panel">
        {listLoading ? (
          <div className="t004-admin-state-box" role="status">
            <div className="t004-admin-spinner" />
            <p>Loading task review submissions...</p>
          </div>
        ) : listError ? (
          <div className="t004-admin-state-box" role="alert">
            <h3>Unable to load task reviews</h3>
            <p>{listError}</p>
            <button
              type="button"
              className="t004-admin-btn t004-admin-btn--secondary"
              onClick={handleRefreshAll}
            >
              Retry
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="t004-admin-state-box">
            <h3>
              {hasCustomFilters
                ? "No reviews match your filters"
                : "No pending reviews right now"}
            </h3>
            <p>
              {hasCustomFilters
                ? "Try adjusting your search query, status filter, or task type filter."
                : "Submitted task completions awaiting your review will appear here."}
            </p>
            {hasCustomFilters && (
              <button
                type="button"
                className="t004-admin-btn t004-admin-btn--secondary"
                onClick={handleResetFilters}
              >
                Reset Filters
              </button>
            )}
          </div>
        ) : (
          <>
            {/* Desktop Table */}
            <div className="t004-admin-table-wrap">
              <table className="t004-admin-table">
                <thead>
                  <tr>
                    <th scope="col">Task Title</th>
                    <th scope="col">Submitted By</th>
                    <th scope="col">Task Type</th>
                    <th scope="col">Attempt</th>
                    <th scope="col">Submitted</th>
                    <th scope="col">Review Status</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => {
                    const isPending = item.review_status === "pending_review";
                    return (
                      <tr key={item.id}>
                        <td className="t004-admin-cell-title">
                          <span className="t004-admin-task-title" title={item.title}>
                            {item.title}
                          </span>
                        </td>
                        <td>{item.submitter_name}</td>
                        <td>
                          <span className="t004-admin-type-pill">
                            {TARGET_TYPE_LABELS[item.target_type]}
                          </span>
                        </td>
                        <td>
                          <span className="t004-admin-attempt-pill">
                            #{item.attempt_number}
                          </span>
                        </td>
                        <td>
                          <span className="t004-admin-date-text">
                            {formatSubmittedDate(item.submitted_at)}
                          </span>
                        </td>
                        <td>
                          <ReviewStatusBadge status={item.review_status} />
                        </td>
                        <td>
                          <button
                            type="button"
                            className={`t004-admin-btn t004-admin-btn--sm ${
                              isPending
                                ? "t004-admin-btn--primary"
                                : "t004-admin-btn--secondary"
                            }`}
                            onClick={(e) =>
                              handleOpenDetail(item, e.currentTarget)
                            }
                          >
                            {isPending ? "Review" : "View"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Mobile Cards */}
            <div className="t004-admin-mobile-list">
              {items.map((item) => {
                const isPending = item.review_status === "pending_review";
                return (
                  <article key={item.id} className="t004-admin-mobile-card">
                    <div className="t004-admin-mobile-top">
                      <span className="t004-admin-task-title">{item.title}</span>
                      <ReviewStatusBadge status={item.review_status} />
                    </div>

                    <div className="t004-admin-mobile-meta">
                      <div className="t004-admin-mobile-meta-item">
                        <span className="t004-admin-mobile-meta-label">
                          Submitted By
                        </span>
                        <span>{item.submitter_name}</span>
                      </div>
                      <div className="t004-admin-mobile-meta-item">
                        <span className="t004-admin-mobile-meta-label">
                          Task Type
                        </span>
                        <span>{TARGET_TYPE_LABELS[item.target_type]}</span>
                      </div>
                      <div className="t004-admin-mobile-meta-item">
                        <span className="t004-admin-mobile-meta-label">
                          Attempt
                        </span>
                        <span>#{item.attempt_number}</span>
                      </div>
                      <div className="t004-admin-mobile-meta-item">
                        <span className="t004-admin-mobile-meta-label">
                          Submitted
                        </span>
                        <span>{formatSubmittedDate(item.submitted_at)}</span>
                      </div>
                    </div>

                    <div className="t004-admin-mobile-footer">
                      <button
                        type="button"
                        className={`t004-admin-btn t004-admin-btn--sm ${
                          isPending
                            ? "t004-admin-btn--primary"
                            : "t004-admin-btn--secondary"
                        }`}
                        style={{ width: "100%" }}
                        onClick={(e) => handleOpenDetail(item, e.currentTarget)}
                      >
                        {isPending ? "Review" : "View"}
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>

            {/* Pagination */}
            <div className="t004-admin-pagination">
              <span className="t004-admin-page-summary">
                Showing {rangeStart}–{rangeEnd} of {total} submission attempts
              </span>

              <div className="t004-admin-page-controls">
                <button
                  type="button"
                  className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
                  disabled={page <= 1 || listLoading}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  Previous
                </button>
                <span className="t004-admin-page-indicator">
                  Page {page} of {totalPages}
                </span>
                <button
                  type="button"
                  className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
                  disabled={page >= totalPages || listLoading}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                >
                  Next
                </button>
              </div>
            </div>
          </>
        )}
      </div>

      {/* Review Detail Modal */}
      <AdminReviewDetailModal
        submissionId={activeSubmissionId}
        initialItem={activeInitialItem}
        nextPendingSubmissionId={nextPendingItem?.id ?? null}
        onOpenNextPending={handleOpenNextPending}
        onClose={handleCloseDetail}
        onDecisionSuccess={handleDecisionSuccess}
        onConflictRefresh={handleConflictRefresh}
        returnFocusTo={modalTriggerEl}
        fallbackFocusRef={refreshButtonRef}
      />
    </section>
  );
}
