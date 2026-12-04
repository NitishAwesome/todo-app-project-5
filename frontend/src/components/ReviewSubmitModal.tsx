
import { useEffect, useState } from "react";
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

  const isResubmission = latest?.review_status === "changes_requested";
  const previousComments = isResubmission ? latest.feedback?.comments : null;

  useEffect(() => {
    setNotes("");
    setProofUrl("");
    setError("");
    setSuccess("");
  }, [latest?.id]);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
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

    if (trimmedUrl) {
      try {
        const url = new URL(trimmedUrl);
        if (url.protocol !== "http:" && url.protocol !== "https:") {
          throw new Error("Invalid protocol");
        }
      } catch {
        setError("Please enter a valid HTTP or HTTPS URL.");
        return;
      }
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
        className="review-submit-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="review-submit-title"
      >
        <header className="review-modal-header">
          <div>
            <h2 id="review-submit-title">
              {isResubmission ? "Resubmit for review" : "Submit for review"}
            </h2>
            <p className="review-modal-subtitle">{title}</p>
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
            <p className="review-modal-info">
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
