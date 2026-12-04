import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { ReviewApiError, reviewApi } from "../reviewAPI";
import type {
  ReviewDecision,
  ReviewItem,
  ReviewTargetType,
} from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";

export interface AdminReviewDetailModalProps {
  submissionId: number | null;
  initialItem?: ReviewItem | null;
  nextPendingSubmissionId?: number | null;
  onOpenNextPending?: (submissionId: number) => void;
  onClose: () => void;
  onDecisionSuccess: (updatedItem: ReviewItem, message: string) => void;
  onConflictRefresh: () => void;
  returnFocusTo?: HTMLElement | null;
  fallbackFocusRef?: RefObject<HTMLElement | null>;
}

const TARGET_TYPE_LABELS: Record<ReviewTargetType, string> = {
  task: "Personal task",
  occurrence: "Recurring occurrence",
  assignment: "Team assignment",
};

const DECISION_LABELS: Record<ReviewDecision, string> = {
  approved: "Approve",
  changes_requested: "Request Changes",
  rejected: "Reject",
};

const FINALIZED_DECISION_LABELS: Record<ReviewDecision, string> = {
  approved: "Approved",
  changes_requested: "Changes Requested",
  rejected: "Rejected",
};

const MAX_COMMENTS_LENGTH = 2000;
const HISTORY_PAGE_SIZE = 10;

function formatUtcDateTime(value: string | null | undefined): string {
  if (!value) return "Not recorded";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

function getSafeExternalUrl(rawUrl: string | null | undefined): string | null {
  if (!rawUrl) return null;
  const trimmed = rawUrl.trim();
  if (!trimmed || trimmed.length > 2048) return null;
  if (/[\u0000-\u001F\u007F]/.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    if (parsed.username || parsed.password) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export default function AdminReviewDetailModal({
  submissionId,
  initialItem = null,
  nextPendingSubmissionId = null,
  onOpenNextPending,
  onClose,
  onDecisionSuccess,
  onConflictRefresh,
  returnFocusTo = null,
  fallbackFocusRef,
}: AdminReviewDetailModalProps) {
  const [item, setItem] = useState<ReviewItem | null>(initialItem);
  const [authoritativeId, setAuthoritativeId] = useState<number | null>(null);
  const [conflictLocked, setConflictLocked] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [reloadToken, setReloadToken] = useState(0);

  // History disclosure state
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<ReviewItem[]>([]);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyTotalPages, setHistoryTotalPages] = useState(1);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");

  // Decision controls state
  const [decision, setDecision] = useState<ReviewDecision>("approved");
  const [comments, setComments] = useState("");
  const [validationError, setValidationError] = useState("");
  const [submitError, setSubmitError] = useState("");
  const [conflictNotice, setConflictNotice] = useState("");
  const [actionSuccess, setActionSuccess] = useState("");
  const [confirmingReject, setConfirmingReject] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const modalRef = useRef<HTMLDivElement | null>(null);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);
  const mountedRef = useRef(true);
  const activeSubmissionIdRef = useRef<number | null>(submissionId);
  activeSubmissionIdRef.current = submissionId;
  const modalSessionRef = useRef(0);
  const detailRequestIdRef = useRef(0);
  const historyRequestIdRef = useRef(0);
  const historyAbortRef = useRef<AbortController | null>(null);
  const submittingRef = useRef(false);

  const restoreFocus = useCallback(() => {
    const target = previousFocusRef.current;
    previousFocusRef.current = null;
    if (target && typeof target.focus === "function" && document.contains(target)) {
      target.focus();
      return;
    }
    const fallback = fallbackFocusRef?.current;
    if (
      fallback &&
      typeof fallback.focus === "function" &&
      document.contains(fallback)
    ) {
      fallback.focus();
    }
  }, [fallbackFocusRef]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      historyAbortRef.current?.abort();
      historyAbortRef.current = null;
    };
  }, []);

  // Capture focus target on open and restore (with fallback if row removed) on close/unmount
  useEffect(() => {
    const isOpen = submissionId !== null;
    if (isOpen && !wasOpenRef.current) {
      wasOpenRef.current = true;
      previousFocusRef.current =
        returnFocusTo ?? (document.activeElement as HTMLElement | null);
      const frame = window.requestAnimationFrame(() => {
        closeButtonRef.current?.focus();
      });
      return () => {
        window.cancelAnimationFrame(frame);
      };
    }
    if (!isOpen && wasOpenRef.current) {
      wasOpenRef.current = false;
      restoreFocus();
    }
    return undefined;
  }, [submissionId, returnFocusTo, restoreFocus]);

  useEffect(() => {
    return () => {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        restoreFocus();
      }
    };
  }, [restoreFocus]);

  // Reset modal transient & authoritative state when switching submissionId
  useEffect(() => {
    modalSessionRef.current += 1;
    historyAbortRef.current?.abort();
    historyAbortRef.current = null;
    historyRequestIdRef.current += 1;
    submittingRef.current = false;
    setSubmitting(false);

    if (submissionId === null) {
      setItem(null);
      setAuthoritativeId(null);
      setConflictLocked(false);
      return;
    }

    setItem(initialItem && initialItem.id === submissionId ? initialItem : null);
    setAuthoritativeId(null);
    setConflictLocked(false);
    setDetailError("");
    setHistoryOpen(false);
    setHistoryItems([]);
    setHistoryPage(1);
    setHistoryTotalPages(1);
    setHistoryLoading(false);
    setHistoryError("");
    setDecision("approved");
    setComments("");
    setValidationError("");
    setSubmitError("");
    setConflictNotice("");
    setActionSuccess("");
    setConfirmingReject(false);
  }, [submissionId, initialItem]);

  // Fetch authoritative submission detail
  useEffect(() => {
    if (submissionId === null) return;
    const controller = new AbortController();
    const reqId = ++detailRequestIdRef.current;
    const expectedId = submissionId;
    const expectedSession = modalSessionRef.current;
    setDetailLoading(true);
    setDetailError("");

    reviewApi
      .getAdminDetail(expectedId, controller.signal)
      .then((fetched) => {
        if (
          controller.signal.aborted ||
          !mountedRef.current ||
          reqId !== detailRequestIdRef.current ||
          modalSessionRef.current !== expectedSession ||
          activeSubmissionIdRef.current !== expectedId
        ) {
          return;
        }
        if (fetched.id !== expectedId) {
          setDetailError("Received mismatched review submission details.");
          return;
        }
        setItem(fetched);
        setAuthoritativeId(fetched.id);
        setConflictLocked(false);
      })
      .catch((err: unknown) => {
        if (
          controller.signal.aborted ||
          !mountedRef.current ||
          reqId !== detailRequestIdRef.current ||
          modalSessionRef.current !== expectedSession
        ) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") return;
        setDetailError(
          err instanceof Error
            ? err.message
            : "Failed to load review submission details."
        );
      })
      .finally(() => {
        if (
          !controller.signal.aborted &&
          mountedRef.current &&
          reqId === detailRequestIdRef.current &&
          modalSessionRef.current === expectedSession
        ) {
          setDetailLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [submissionId, reloadToken]);

  const loadHistory = useCallback(
    async (pageToLoad: number, append: boolean) => {
      if (submissionId === null) return;
      historyAbortRef.current?.abort();
      const controller = new AbortController();
      historyAbortRef.current = controller;

      const reqId = ++historyRequestIdRef.current;
      const expectedId = submissionId;
      const expectedSession = modalSessionRef.current;
      setHistoryLoading(true);
      setHistoryError("");

      try {
        const res = await reviewApi.getAdminHistory(
          expectedId,
          pageToLoad,
          HISTORY_PAGE_SIZE,
          controller.signal
        );
        if (
          controller.signal.aborted ||
          !mountedRef.current ||
          reqId !== historyRequestIdRef.current ||
          modalSessionRef.current !== expectedSession ||
          activeSubmissionIdRef.current !== expectedId
        ) {
          return;
        }
        setHistoryItems((prev) => {
          const base = append ? prev : [];
          const byId = new Map<number, ReviewItem>();
          for (const existing of base) {
            byId.set(existing.id, existing);
          }
          for (const entry of res.items) {
            byId.set(entry.id, entry);
          }
          return Array.from(byId.values()).sort(
            (a, b) => b.attempt_number - a.attempt_number || b.id - a.id
          );
        });
        setHistoryPage(res.page);
        setHistoryTotalPages(Math.max(1, res.total_pages || 1));
      } catch (err: unknown) {
        if (
          controller.signal.aborted ||
          !mountedRef.current ||
          reqId !== historyRequestIdRef.current ||
          modalSessionRef.current !== expectedSession ||
          activeSubmissionIdRef.current !== expectedId
        ) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") return;
        setHistoryError(
          err instanceof Error ? err.message : "Failed to load attempt history."
        );
      } finally {
        if (
          !controller.signal.aborted &&
          mountedRef.current &&
          reqId === historyRequestIdRef.current &&
          modalSessionRef.current === expectedSession &&
          activeSubmissionIdRef.current === expectedId
        ) {
          setHistoryLoading(false);
        }
      }
    },
    [submissionId]
  );

  // Load history page 1 when expanded; abort any in-flight Load More when collapsed or switched
  useEffect(() => {
    if (!historyOpen || submissionId === null) {
      historyAbortRef.current?.abort();
      historyAbortRef.current = null;
      historyRequestIdRef.current += 1;
      setHistoryLoading(false);
      return;
    }
    loadHistory(1, false);
    return () => {
      historyAbortRef.current?.abort();
      historyAbortRef.current = null;
    };
  }, [historyOpen, submissionId, loadHistory]);

  // Keyboard trap + Escape dismissal
  useEffect(() => {
    if (submissionId === null) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (!submitting) {
          e.preventDefault();
          onClose();
        }
        return;
      }

      if (e.key === "Tab" && modalRef.current) {
        const focusables = Array.from(
          modalRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
          )
        ).filter((el) => el.offsetParent !== null);

        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];

        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [submissionId, submitting, onClose]);

  if (submissionId === null) {
    return null;
  }

  // Synchronously ensure rendered item matches the currently selected submissionId
  const displayItem =
    item && item.id === submissionId ? item : null;
  const hasAuthoritativeDetail = Boolean(
    displayItem &&
      authoritativeId === submissionId &&
      !detailLoading &&
      !detailError &&
      !conflictLocked
  );
  const decisionControlsDisabled = submitting || !hasAuthoritativeDetail;

  const handleDecisionChange = (next: ReviewDecision) => {
    setDecision(next);
    setValidationError("");
    setSubmitError("");
    setConfirmingReject(false);
  };

  const executeDecisionSubmit = async () => {
    if (
      !displayItem ||
      !hasAuthoritativeDetail ||
      submitting ||
      submittingRef.current
    ) {
      return;
    }
    const trimmed = comments.trim();

    if (
      (decision === "changes_requested" || decision === "rejected") &&
      trimmed.length === 0
    ) {
      setValidationError(
        decision === "rejected"
          ? "Feedback comments are required when rejecting a submission."
          : "Feedback comments are required when requesting changes."
      );
      setConfirmingReject(false);
      return;
    }

    if (trimmed.length > MAX_COMMENTS_LENGTH) {
      setValidationError(
        `Feedback comments must be ${MAX_COMMENTS_LENGTH} characters or less.`
      );
      return;
    }

    if (decision === "rejected" && !confirmingReject) {
      setValidationError("");
      setConfirmingReject(true);
      return;
    }

    const requestSubmissionId = displayItem.id;
    const requestSession = modalSessionRef.current;

    submittingRef.current = true;
    setValidationError("");
    setSubmitError("");
    setConflictNotice("");
    setSubmitting(true);

    try {
      const updated = await reviewApi.decide(requestSubmissionId, {
        decision,
        comments: trimmed.length > 0 ? trimmed : null,
      });

      const isCurrentModalTarget =
        mountedRef.current &&
        activeSubmissionIdRef.current === requestSubmissionId &&
        modalSessionRef.current === requestSession;

      const message =
        decision === "approved"
          ? `Approved "${updated.title}" (Attempt #${updated.attempt_number}).`
          : decision === "changes_requested"
          ? `Requested changes for "${updated.title}" (Attempt #${updated.attempt_number}).`
          : `Rejected "${updated.title}" (Attempt #${updated.attempt_number}).`;

      onDecisionSuccess(updated, message);

      if (!isCurrentModalTarget) {
        return;
      }

      setItem(updated);
      setAuthoritativeId(updated.id);
      setConflictLocked(false);
      setConfirmingReject(false);
      setActionSuccess(message);
      if (historyOpen) {
        loadHistory(1, false);
      }
    } catch (err: unknown) {
      const isCurrentModalTarget =
        mountedRef.current &&
        activeSubmissionIdRef.current === requestSubmissionId &&
        modalSessionRef.current === requestSession;

      if (!isCurrentModalTarget) {
        if (err instanceof ReviewApiError && err.status === 409) {
          onConflictRefresh();
        }
        return;
      }

      if (err instanceof ReviewApiError && err.status === 409) {
        setConflictLocked(true);
        setAuthoritativeId(null);
        setConflictNotice(
          "This submission may have already been finalized. Refreshing the latest review status before decisions are re-enabled."
        );
        setConfirmingReject(false);
        setReloadToken((n) => n + 1);
        onConflictRefresh();
      } else {
        setSubmitError(
          err instanceof Error
            ? err.message
            : "Failed to record review decision. Your comments have been preserved."
        );
      }
    } finally {
      if (
        mountedRef.current &&
        activeSubmissionIdRef.current === requestSubmissionId &&
        modalSessionRef.current === requestSession
      ) {
        submittingRef.current = false;
        setSubmitting(false);
      }
    }
  };

  const safeProofUrl = getSafeExternalUrl(displayItem?.proof_url);
  const isPending = displayItem?.review_status === "pending_review";
  const snapshot = displayItem?.source_snapshot;

  return (
    <div
      className="t004-admin-modal-overlay"
      role="presentation"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        ref={modalRef}
        className="t004-admin-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="t004-admin-modal-title"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="t004-admin-modal-header">
          <div className="t004-admin-modal-title-wrap">
            {displayItem ? (
              <>
                <div className="t004-admin-modal-badges">
                  <span className="t004-admin-type-pill">
                    {TARGET_TYPE_LABELS[displayItem.target_type]}
                  </span>
                  <span className="t004-admin-attempt-pill">
                    Attempt #{displayItem.attempt_number}
                  </span>
                  <ReviewStatusBadge status={displayItem.review_status} />
                </div>
                <h2 id="t004-admin-modal-title" className="t004-admin-modal-title">
                  {displayItem.title}
                </h2>
                <div className="t004-admin-modal-meta">
                  <span>
                    Submitted by <strong>{displayItem.submitter_name}</strong>
                  </span>
                  <span>Submitted: {formatUtcDateTime(displayItem.submitted_at)}</span>
                </div>
              </>
            ) : (
              <h2 id="t004-admin-modal-title" className="t004-admin-modal-title">
                Submission Review Detail
              </h2>
            )}
          </div>

          <button
            ref={closeButtonRef}
            type="button"
            className="t004-admin-modal-close"
            onClick={onClose}
            disabled={submitting}
            aria-label="Close review detail dialog"
          >
            &times;
          </button>
        </div>

        {/* Body */}
        <div className="t004-admin-modal-body">
          {detailLoading && !displayItem && (
            <div className="t004-admin-state-box" role="status">
              <div className="t004-admin-spinner" />
              <p>Loading submission details...</p>
            </div>
          )}

          {detailError && (
            <div className="t004-admin-banner t004-admin-banner--error" role="alert">
              <span>{detailError}</span>
              <button
                type="button"
                className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
                onClick={() => setReloadToken((n) => n + 1)}
              >
                Retry
              </button>
            </div>
          )}

          {conflictNotice && (
            <div className="t004-admin-banner t004-admin-banner--warning" role="alert">
              <span>{conflictNotice}</span>
            </div>
          )}

          {actionSuccess && (
            <div className="t004-admin-banner t004-admin-banner--success" role="status">
              <span>{actionSuccess}</span>
            </div>
          )}

          {displayItem && (
            <>
              {/* Immutable Saved Submission Snapshot */}
              <section className="t004-admin-section" aria-label="Saved submission snapshot">
                <div className="t004-admin-section-head">
                  <h3 className="t004-admin-section-title">
                    Saved Submission Snapshot
                  </h3>
                  <span className="t004-admin-section-tag">
                    Read-only snapshot at submission
                  </span>
                </div>

                <div className="t004-admin-field">
                  <span className="t004-admin-field-label">Description</span>
                  <span className="t004-admin-field-value">
                    {snapshot?.description?.trim()
                      ? snapshot.description
                      : "No description provided."}
                  </span>
                </div>

                {snapshot?.instructions && (
                  <div className="t004-admin-field">
                    <span className="t004-admin-field-label">Instructions</span>
                    <span className="t004-admin-field-value">
                      {snapshot.instructions}
                    </span>
                  </div>
                )}

                <div className="t004-admin-snapshot-grid">
                  <div className="t004-admin-field">
                    <span className="t004-admin-field-label">Priority</span>
                    <span className="t004-admin-field-value">
                      {snapshot?.priority ?? "Medium"}
                    </span>
                  </div>
                  <div className="t004-admin-field">
                    <span className="t004-admin-field-label">Due Date</span>
                    <span className="t004-admin-field-value">
                      {snapshot?.due_date ?? "None"}
                    </span>
                  </div>
                  {snapshot?.occurrence_date && (
                    <div className="t004-admin-field">
                      <span className="t004-admin-field-label">Occurrence Date</span>
                      <span className="t004-admin-field-value">
                        {snapshot.occurrence_date}
                      </span>
                    </div>
                  )}
                  {snapshot?.completed_at && (
                    <div className="t004-admin-field">
                      <span className="t004-admin-field-label">Completed At</span>
                      <span className="t004-admin-field-value">
                        {formatUtcDateTime(snapshot.completed_at)}
                      </span>
                    </div>
                  )}
                  {snapshot?.task_id !== null && snapshot?.task_id !== undefined && (
                    <div className="t004-admin-field">
                      <span className="t004-admin-field-label">Source Task Context</span>
                      <span className="t004-admin-field-value">
                        Task #{snapshot.task_id}
                      </span>
                    </div>
                  )}
                  {snapshot?.team_task_id !== null &&
                    snapshot?.team_task_id !== undefined && (
                      <div className="t004-admin-field">
                        <span className="t004-admin-field-label">Team Task Context</span>
                        <span className="t004-admin-field-value">
                          Team Task #{snapshot.team_task_id}
                        </span>
                      </div>
                    )}
                </div>

                <div className="t004-admin-field">
                  <span className="t004-admin-field-label">
                    Checklist ({snapshot?.checklist?.length ?? 0})
                  </span>
                  {snapshot && snapshot.checklist.length > 0 ? (
                    <ul className="t004-admin-checklist">
                      {snapshot.checklist.map((entry, idx) => (
                        <li key={`${idx}-${entry.label}`} className="t004-admin-checklist-item">
                          <span
                            className={`t004-admin-checklist-state ${
                              entry.completed
                                ? "t004-admin-checklist-state--done"
                                : "t004-admin-checklist-state--todo"
                            }`}
                          >
                            {entry.completed ? "Done" : "Open"}
                          </span>
                          <span>{entry.label}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <span className="t004-admin-field-value">
                      No checklist items in this snapshot.
                    </span>
                  )}
                </div>
              </section>

              {/* Completion Evidence */}
              <section className="t004-admin-section" aria-label="Completion evidence">
                <h3 className="t004-admin-section-title">Completion Evidence</h3>

                <div className="t004-admin-field">
                  <span className="t004-admin-field-label">Completion Notes</span>
                  <span className="t004-admin-field-value">
                    {displayItem.completion_notes}
                  </span>
                </div>

                <div className="t004-admin-field">
                  <span className="t004-admin-field-label">Proof URL</span>
                  {safeProofUrl ? (
                    <a
                      href={safeProofUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="t004-admin-proof-link"
                    >
                      {safeProofUrl}
                    </a>
                  ) : displayItem.proof_url ? (
                    <span className="t004-admin-field-value">
                      Unsupported or unsafe URL hidden ({displayItem.proof_url})
                    </span>
                  ) : (
                    <span className="t004-admin-field-value">
                      No proof URL provided.
                    </span>
                  )}
                </div>
              </section>

              {/* Previous Attempts Inline Expandable History */}
              <section className="t004-admin-section" aria-label="Previous submission attempts">
                <button
                  type="button"
                  className="t004-admin-history-toggle"
                  aria-expanded={historyOpen}
                  aria-controls="t004-admin-history-region"
                  onClick={() => setHistoryOpen((prev) => !prev)}
                >
                  <span>Previous Attempts &amp; Submission History</span>
                  <span>{historyOpen ? "Hide" : "Show"}</span>
                </button>

                {historyOpen && (
                  <div id="t004-admin-history-region" className="t004-admin-history-list">
                    {historyLoading && historyItems.length === 0 && (
                      <div className="t004-admin-field-value" role="status">
                        Loading attempt history...
                      </div>
                    )}

                    {historyError && (
                      <div className="t004-admin-banner t004-admin-banner--error" role="alert">
                        <span>{historyError}</span>
                        <button
                          type="button"
                          className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
                          onClick={() => loadHistory(1, false)}
                        >
                          Retry
                        </button>
                      </div>
                    )}

                    {!historyLoading && !historyError && historyItems.length === 0 && (
                      <div className="t004-admin-field-value">
                        No submission attempts found in history.
                      </div>
                    )}

                    {historyItems.map((hist) => (
                      <div key={hist.id} className="t004-admin-history-item">
                        <div className="t004-admin-history-top">
                          <div className="t004-admin-modal-badges">
                            <span className="t004-admin-attempt-pill">
                              Attempt #{hist.attempt_number}
                              {hist.id === displayItem.id ? " (Current)" : ""}
                            </span>
                            <ReviewStatusBadge status={hist.review_status} />
                          </div>
                          <span className="t004-admin-date-text">
                            Submitted: {formatUtcDateTime(hist.submitted_at)}
                          </span>
                        </div>

                        <div className="t004-admin-field">
                          <span className="t004-admin-field-label">Submission Notes</span>
                          <span className="t004-admin-field-value">
                            {hist.completion_notes}
                          </span>
                        </div>

                        {hist.feedback ? (
                          <div className="t004-admin-snapshot-grid">
                            <div className="t004-admin-field">
                              <span className="t004-admin-field-label">
                                Admin Decision &amp; Reviewer
                              </span>
                              <span className="t004-admin-field-value">
                                {FINALIZED_DECISION_LABELS[hist.feedback.decision]} by{" "}
                                {hist.feedback.reviewer_name}
                              </span>
                            </div>
                            <div className="t004-admin-field">
                              <span className="t004-admin-field-label">Reviewed At</span>
                              <span className="t004-admin-field-value">
                                {formatUtcDateTime(hist.feedback.reviewed_at)}
                              </span>
                            </div>
                            <div
                              className="t004-admin-field"
                              style={{ gridColumn: "1 / -1" }}
                            >
                              <span className="t004-admin-field-label">
                                Feedback Comments
                              </span>
                              <span className="t004-admin-field-value">
                                {hist.feedback.comments?.trim()
                                  ? hist.feedback.comments
                                  : "No comments provided."}
                              </span>
                            </div>
                          </div>
                        ) : (
                          <span className="t004-admin-date-text">
                            Awaiting admin decision.
                          </span>
                        )}
                      </div>
                    ))}

                    {historyPage < historyTotalPages && (
                      <div>
                        <button
                          type="button"
                          className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
                          disabled={historyLoading}
                          onClick={() => loadHistory(historyPage + 1, true)}
                        >
                          {historyLoading ? "Loading..." : "Load More"}
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </section>

              {/* Finalized Read-Only Feedback OR Pending Decision Controls */}
              {!isPending ? (
                <section className="t004-admin-section" aria-label="Finalized review decision">
                  <div className="t004-admin-section-head">
                    <h3 className="t004-admin-section-title">
                      Finalized Review Feedback
                    </h3>
                    <ReviewStatusBadge status={displayItem.review_status} />
                  </div>

                  {displayItem.feedback ? (
                    <div className="t004-admin-snapshot-grid">
                      <div className="t004-admin-field">
                        <span className="t004-admin-field-label">Reviewer</span>
                        <span className="t004-admin-field-value">
                          {displayItem.feedback.reviewer_name}
                        </span>
                      </div>
                      <div className="t004-admin-field">
                        <span className="t004-admin-field-label">Decision</span>
                        <span className="t004-admin-field-value">
                          {FINALIZED_DECISION_LABELS[displayItem.feedback.decision]}
                        </span>
                      </div>
                      <div className="t004-admin-field">
                        <span className="t004-admin-field-label">Reviewed At</span>
                        <span className="t004-admin-field-value">
                          {formatUtcDateTime(displayItem.feedback.reviewed_at)}
                        </span>
                      </div>
                      <div
                        className="t004-admin-field"
                        style={{ gridColumn: "1 / -1" }}
                      >
                        <span className="t004-admin-field-label">Feedback Comments</span>
                        <span className="t004-admin-field-value">
                          {displayItem.feedback.comments?.trim()
                            ? displayItem.feedback.comments
                            : "No comments provided."}
                        </span>
                      </div>
                    </div>
                  ) : (
                    <span className="t004-admin-field-value">
                      This submission attempt is finalized and read-only.
                    </span>
                  )}
                </section>
              ) : (
                <section className="t004-admin-section" aria-label="Review decision controls">
                  <h3 className="t004-admin-section-title">Admin Decision</h3>

                  {!hasAuthoritativeDetail && (
                    <div className="t004-admin-date-text" role="status">
                      {detailError || conflictLocked
                        ? "Decision controls are disabled until authoritative submission status is loaded."
                        : "Verifying latest submission status..."}
                    </div>
                  )}

                  <div
                    className="t004-admin-decision-options"
                    role="radiogroup"
                    aria-label="Select review decision"
                  >
                    {(["approved", "changes_requested", "rejected"] as ReviewDecision[]).map(
                      (opt) => {
                        const selected = decision === opt;
                        const selectedClass = selected
                          ? opt === "rejected"
                            ? "is-selected-danger"
                            : "is-selected"
                          : "";
                        return (
                          <label
                            key={opt}
                            className={`t004-admin-decision-option ${selectedClass}`}
                          >
                            <input
                              type="radio"
                              name="t004-admin-decision"
                              value={opt}
                              checked={selected}
                              disabled={decisionControlsDisabled}
                              onChange={() => handleDecisionChange(opt)}
                            />
                            <span>{DECISION_LABELS[opt]}</span>
                          </label>
                        );
                      }
                    )}
                  </div>

                  <div className="t004-admin-textarea-wrap">
                    <div className="t004-admin-textarea-head">
                      <label
                        htmlFor="t004-admin-comments"
                        className="t004-admin-textarea-label"
                      >
                        Feedback Comments{" "}
                        {decision === "approved" ? "(Optional)" : "(Required)"}
                      </label>
                      <span className="t004-admin-char-counter">
                        {comments.length} / {MAX_COMMENTS_LENGTH}
                      </span>
                    </div>
                    <textarea
                      id="t004-admin-comments"
                      className="t004-admin-textarea"
                      maxLength={MAX_COMMENTS_LENGTH}
                      value={comments}
                      disabled={decisionControlsDisabled}
                      placeholder={
                        decision === "approved"
                          ? "Optional praise or notes for the submitter..."
                          : "Provide clear, actionable feedback explaining your decision..."
                      }
                      onChange={(e) => {
                        setComments(e.target.value);
                        if (validationError) setValidationError("");
                      }}
                    />
                  </div>

                  {validationError && (
                    <div className="t004-admin-banner t004-admin-banner--error" role="alert">
                      <span>{validationError}</span>
                    </div>
                  )}

                  {submitError && (
                    <div className="t004-admin-banner t004-admin-banner--error" role="alert">
                      <span>{submitError}</span>
                    </div>
                  )}

                  {confirmingReject && (
                    <div className="t004-admin-confirm-box" role="alert">
                      <span>
                        Confirm rejection? Rejected targets cannot be resubmitted.
                      </span>
                      <div className="t004-admin-confirm-actions">
                        <button
                          type="button"
                          className="t004-admin-btn t004-admin-btn--secondary t004-admin-btn--sm"
                          disabled={decisionControlsDisabled}
                          onClick={() => setConfirmingReject(false)}
                        >
                          Cancel Rejection
                        </button>
                        <button
                          type="button"
                          className="t004-admin-btn t004-admin-btn--danger t004-admin-btn--sm"
                          disabled={decisionControlsDisabled}
                          onClick={executeDecisionSubmit}
                        >
                          {submitting ? "Submitting..." : "Confirm Reject"}
                        </button>
                      </div>
                    </div>
                  )}
                </section>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="t004-admin-modal-footer">
          <button
            type="button"
            className="t004-admin-btn t004-admin-btn--secondary"
            onClick={onClose}
            disabled={submitting}
          >
            {isPending ? "Cancel" : "Close"}
          </button>

          {!isPending &&
            actionSuccess &&
            nextPendingSubmissionId &&
            onOpenNextPending && (
              <button
                type="button"
                className="t004-admin-btn t004-admin-btn--primary"
                onClick={() => onOpenNextPending(nextPendingSubmissionId)}
              >
                Next Pending
              </button>
            )}

          {isPending && !confirmingReject && (
            <button
              type="button"
              className={`t004-admin-btn ${
                decision === "rejected"
                  ? "t004-admin-btn--danger"
                  : "t004-admin-btn--primary"
              }`}
              disabled={decisionControlsDisabled}
              onClick={executeDecisionSubmit}
            >
              {submitting ? "Submitting..." : DECISION_LABELS[decision]}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
