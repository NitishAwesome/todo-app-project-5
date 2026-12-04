import { useEffect, useRef, useState } from "react";
import { ReviewApiError, reviewApi } from "../reviewAPI";
import type { ReviewItem, ReviewTarget, ReviewTargetType } from "../types/review";
import ReviewStatusBadge from "./ReviewStatusBadge";
import "./ReviewSubmit.css";

interface ReviewSubmitModalProps {
  target: ReviewTarget;
  title: string;
  latest: ReviewItem | null;
  onClose: () => void;
  onSubmitted: (item: ReviewItem) => void;
}

const TARGET_TYPE_LABELS: Record<ReviewTargetType, string> = {
  task: "Personal task",
  occurrence: "Recurring occurrence",
  assignment: "Team assignment",
};

const MAX_NOTES_LENGTH = 2000;
const MAX_URL_LENGTH = 2048;
const CONTROL_OR_SPACE_PATTERN = /[\u0000-\u001F\u007F\s]/;
const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

function validateProofUrl(rawUrl: string): string | null {
  if (rawUrl.length > MAX_URL_LENGTH) {
    return "Evidence URL cannot exceed 2,048 characters.";
  }
  if (CONTROL_OR_SPACE_PATTERN.test(rawUrl)) {
    return "Evidence URL must not contain spaces or control characters.";
  }

  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return "Please enter a valid HTTP or HTTPS URL.";
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return "Evidence URL must start with http:// or https://.";
  }
  if (parsed.username !== "" || parsed.password !== "") {
    return "Evidence URL cannot contain embedded credentials.";
  }
  if (!parsed.hostname) {
    return "Please enter a valid HTTP or HTTPS URL.";
  }

  return null;
}

export default function ReviewSubmitModal({
  target,
  title,
  latest,
  onClose,
  onSubmitted,
}: ReviewSubmitModalProps) {
  const [notes, setNotes] = useState("");
  const [proofUrl, setProofUrl] = useState("");
  const [error, setError] = useState("");
  const [conflictRefreshPrompt, setConflictRefreshPrompt] = useState(false);
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const dialogRef = useRef<HTMLElement>(null);
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const inFlightRef = useRef(false);

  const isResubmission = latest?.review_status === "changes_requested";
  const isBlockedStatus =
    latest !== null && latest.review_status !== "changes_requested";
  const nextAttemptNumber = latest ? latest.attempt_number + 1 : 1;
  const previousComments = isResubmission ? latest.feedback?.comments : null;
  const targetTypeLabel =
    TARGET_TYPE_LABELS[target.target_type] ?? target.target_type;

  // Reset form state whenever the selected target or latest submission changes.
  useEffect(() => {
    setNotes("");
    setProofUrl("");
    setError("");
    setConflictRefreshPrompt(false);
    setSuccess("");
  }, [target.target_type, target.target_id, latest?.id]);

  // Move focus into the dialog and restore invoking focus on close.
  useEffect(() => {
    const previouslyFocused = document.activeElement as HTMLElement | null;
    if (notesRef.current && !notesRef.current.disabled) {
      notesRef.current.focus();
    } else {
      dialogRef.current?.focus();
    }
    return () => {
      if (previouslyFocused && typeof previouslyFocused.focus === "function") {
        previouslyFocused.focus();
      }
    };
  }, []);

  // Escape closes when not submitting; Tab wraps inside the modal dialog.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (!submitting && !inFlightRef.current) {
          event.preventDefault();
          onClose();
        }
        return;
      }

      if (event.key !== "Tab" || !dialogRef.current) return;

      const items = Array.from(
        dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)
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
  }, [onClose, submitting]);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (inFlightRef.current || submitting || isBlockedStatus) {
      return;
    }

    setError("");
    setConflictRefreshPrompt(false);
    setSuccess("");

    const trimmedNotes = notes.trim();
    const trimmedUrl = proofUrl.trim();

    if (!trimmedNotes) {
      setError("Please add completion notes.");
      notesRef.current?.focus();
      return;
    }

    if (trimmedNotes.length > MAX_NOTES_LENGTH) {
      setError("Completion notes cannot exceed 2,000 characters.");
      notesRef.current?.focus();
      return;
    }

    if (trimmedUrl) {
      const urlError = validateProofUrl(trimmedUrl);
      if (urlError) {
        setError(urlError);
        return;
      }
    }

    inFlightRef.current = true;
    setSubmitting(true);

    try {
      const item = await reviewApi.submit({
        ...target,
        completion_notes: trimmedNotes,
        proof_url: trimmedUrl || null,
      });

      setSuccess("Your work has been submitted for review.");
      onSubmitted(item);
    } catch (err) {
      if (err instanceof ReviewApiError && err.status === 409) {
        setConflictRefreshPrompt(true);
        setError(
          `${err.message} Close this dialog to refresh the current review status.`
        );
      } else {
        setError(
          err instanceof Error ? err.message : "Failed to submit for review."
        );
      }
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <div
      className="t004-submit-overlay"
      onClick={(event) => {
        if (event.target === event.currentTarget && !submitting) {
          onClose();
        }
      }}
    >
      <section
        ref={dialogRef}
        tabIndex={-1}
        className="t004-submit-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="t004-submit-title"
        aria-describedby="t004-submit-description"
      >
        <header className="t004-submit-header">
          <div className="t004-submit-heading">
            <h2 id="t004-submit-title">
              {isResubmission ? "Resubmit for review" : "Submit for review"}
            </h2>
            <p className="t004-submit-subtitle">{title}</p>
            <div className="t004-submit-meta">
              <span className="t004-submit-chip">{targetTypeLabel}</span>
              <span className="t004-submit-chip">
                Attempt #{nextAttemptNumber}
              </span>
              <ReviewStatusBadge status={latest ? latest.review_status : null} />
            </div>
          </div>

          <button
            type="button"
            className="t004-submit-close"
            onClick={onClose}
            disabled={submitting}
            aria-label="Close submission dialog"
          >
            &times;
          </button>
        </header>

        <form onSubmit={handleSubmit} noValidate className="t004-submit-form">
          <div className="t004-submit-body">
            <p className="t004-submit-info" id="t004-submit-description">
              A snapshot of this task and your notes will be shared with
              eligible admins for review.
            </p>

            {isResubmission && (
              <div className="t004-submit-feedback">
                <strong>Changes requested on attempt #{latest.attempt_number}</strong>
                <p>
                  {previousComments
                    ? previousComments
                    : "The reviewer requested changes. Update your completion notes before resubmitting."}
                </p>
              </div>
            )}

            {isBlockedStatus && (
              <div className="t004-submit-alert t004-submit-alert--error" role="alert">
                Submission is currently unavailable for status:{" "}
                {latest.review_status}.
              </div>
            )}

            <div className="t004-submit-group">
              <label htmlFor="t004-submit-notes" className="t004-submit-label">
                Completion Notes{" "}
                <span className="t004-submit-required" aria-hidden="true">
                  *
                </span>
              </label>

              <textarea
                ref={notesRef}
                id="t004-submit-notes"
                className="t004-submit-textarea"
                rows={5}
                maxLength={MAX_NOTES_LENGTH}
                required
                placeholder="Describe what you completed..."
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                disabled={submitting || isBlockedStatus}
                aria-describedby="t004-submit-notes-count"
              />

              <div
                className="t004-submit-char-count"
                id="t004-submit-notes-count"
              >
                {notes.trim().length}/{MAX_NOTES_LENGTH} trimmed characters (
                {notes.length} raw)
              </div>
            </div>

            <div className="t004-submit-group">
              <label htmlFor="t004-submit-proof" className="t004-submit-label">
                Evidence URL{" "}
                <span className="t004-submit-optional">(Optional)</span>
              </label>

              <input
                id="t004-submit-proof"
                type="url"
                maxLength={MAX_URL_LENGTH}
                className="t004-submit-input"
                placeholder="https://example.com/evidence"
                value={proofUrl}
                onChange={(event) => setProofUrl(event.target.value)}
                disabled={submitting || isBlockedStatus}
              />
            </div>

            <p className="t004-submit-retention-note">
              Previous submissions are retained even if the task is deleted.
            </p>

            {error && (
              <div
                className="t004-submit-alert t004-submit-alert--error"
                role="alert"
              >
                <p>{error}</p>
                {conflictRefreshPrompt && (
                  <button
                    type="button"
                    className="btn btn-secondary t004-submit-conflict-btn"
                    onClick={onClose}
                  >
                    Close and refresh status
                  </button>
                )}
              </div>
            )}

            {success && (
              <div
                className="t004-submit-alert t004-submit-alert--success"
                role="status"
              >
                {success}
              </div>
            )}
          </div>

          <footer className="t004-submit-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onClose}
              disabled={submitting}
            >
              Cancel
            </button>

            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting || isBlockedStatus}
            >
              {submitting
                ? "Submitting..."
                : isResubmission
                  ? "Resubmit for Review"
                  : "Submit for Review"}
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}
