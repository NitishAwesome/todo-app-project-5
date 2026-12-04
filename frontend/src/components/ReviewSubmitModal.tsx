
import { useEffect, useRef, useState } from "react";
import { reviewApi } from "../reviewAPI";
import type { ReviewItem, ReviewTarget } from "../types/review";
import "./ReviewSubmit.css";

interface ReviewSubmitModalProps {
  target: ReviewTarget;
  title: string;
  latest: ReviewItem | null;
  onClose: () => void;
  onSubmitted: (item: ReviewItem) => void;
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
  const [success, setSuccess] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const modalRef = useRef<HTMLElement>(null);
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  const isResubmission = latest?.review_status === "changes_requested";
  const previousComments = isResubmission ? latest.feedback?.comments : null;
  const attemptNumber = (latest?.attempt_number ?? 0) + 1;

  useEffect(() => {
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;

    notesRef.current?.focus();

    return () => {
      previousFocusRef.current?.focus();
    };
  }, []);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
        event.preventDefault();
        onClose();
        return;
      }

      if (event.key !== "Tab" || !modalRef.current) return;

      const focusable = modalRef.current.querySelectorAll<HTMLElement>(
        'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], [tabindex]:not([tabindex="-1"])'
      );

      if (!focusable.length) {
        event.preventDefault();
        return;
      }

      const first = focusable[0];
      const last = focusable[focusable.length - 1];

      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose, submitting]);

  useEffect(() => {
    setNotes("");
    setProofUrl("");
    setError("");
    setSuccess("");
  }, [latest?.id]);

  const validateEvidenceUrl = (value: string): boolean => {
    if (!value) return true;

    if (value.length > 2048) return false;

    // Reject control characters, including embedded newlines and tabs.
    if (/[\u0000-\u001F\u007F]/.test(value)) return false;

    try {
      const url = new URL(value);

      if (url.protocol !== "http:" && url.protocol !== "https:") {
        return false;
      }

      if (url.username || url.password) return false;

      return Boolean(url.hostname);
    } catch {
      return false;
    }
  };

  const handleSubmit = async (
    event: React.FormEvent<HTMLFormElement>
  ) => {
    event.preventDefault();
    setError("");
    setSuccess("");

    const trimmedNotes = notes.trim();
    const trimmedUrl = proofUrl.trim();

    if (!trimmedNotes) {
      setError("Please add completion notes.");
      return;
    }

    if (trimmedNotes.length > 2000) {
      setError("Completion notes cannot exceed 2,000 characters.");
      return;
    }

    if (!validateEvidenceUrl(trimmedUrl)) {
      setError(
        "Enter a valid HTTP or HTTPS URL (maximum 2,048 characters). URLs with credentials or control characters are not allowed."
      );
      return;
    }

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
      setError(
        err instanceof Error ? err.message : "Failed to submit for review."
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="review-modal-overlay">
      <section
        ref={modalRef}
        className="review-submit-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="review-submit-title"
        aria-describedby="review-submit-description"
      >
        <header className="review-modal-header">
          <div>
            <h2 id="review-submit-title">
              {isResubmission ? "Resubmit for review" : "Submit for review"}
            </h2>
            <p className="review-modal-subtitle">{title}</p>
            <p className="review-modal-meta">
              Type: {target.target_type} · Attempt: {attemptNumber}
            </p>
          </div>

          <button
            type="button"
            className="review-modal-close"
            onClick={onClose}
            disabled={submitting}
            aria-label="Close"
          >
            &times;
          </button>
        </header>

        <form onSubmit={handleSubmit} noValidate>
          <div className="review-modal-body">
            <p
              className="review-modal-info"
              id="review-submit-description"
            >
              A snapshot of this task and your notes will be shared with
              eligible admins for review.
            </p>

            {isResubmission && previousComments && (
              <div className="review-previous-feedback">
                <strong>Changes requested by the reviewer</strong>
                <p>{previousComments}</p>
              </div>
            )}

            <div className="tfm-group">
              <label htmlFor="review-notes" className="tfm-label">
                Completion Notes <span className="review-required">*</span>
              </label>

              <textarea
                ref={notesRef}
                id="review-notes"
                className="tfm-textarea"
                rows={5}
                maxLength={2000}
                placeholder="Describe what you completed..."
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                disabled={submitting}
                aria-describedby="review-notes-count"
              />

              <div className="review-character-count" id="review-notes-count">
                {notes.length}/2000 characters
              </div>
            </div>

            <div className="tfm-group">
              <label htmlFor="review-proof" className="tfm-label">
                Evidence URL <span className="tfm-optional">(Optional)</span>
              </label>

              <input
                id="review-proof"
                type="url"
                className="tfm-input"
                maxLength={2048}
                placeholder="https://example.com/evidence"
                value={proofUrl}
                onChange={(event) => setProofUrl(event.target.value)}
                disabled={submitting}
              />
            </div>

            <p className="review-retention-note">
              Previous submissions are retained even if the task is deleted.
            </p>

            {error && (
              <div className="tfm-alert tfm-alert-error" role="alert">
                {error}
              </div>
            )}

            {success && (
              <div className="tfm-alert tfm-alert-success" role="status">
                {success}
              </div>
            )}
          </div>

          <footer className="tfm-actions">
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
              disabled={submitting}
            >
              {submitting
                ? "Submitting..."
                : isResubmission
                  ? "Resubmit"
                  : "Submit for Review"}
            </button>
          </footer>
        </form>
      </section>
    </div>
  );
}
