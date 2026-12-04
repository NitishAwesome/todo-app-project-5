import React from "react";
import type { ReviewStatus } from "../types/review";
import "./ReviewStatusBadge.css";

interface ReviewStatusBadgeProps {
  status: ReviewStatus | null;
}

interface StatusConfig {
  label: string;
  modifier: string;
}

const STATUS_MAP: Record<ReviewStatus, StatusConfig> = {
  pending_review: {
    label: "Pending review",
    modifier: "t004-review-badge--pending",
  },
  approved: {
    label: "Approved",
    modifier: "t004-review-badge--approved",
  },
  changes_requested: {
    label: "Changes requested",
    modifier: "t004-review-badge--changes-requested",
  },
  rejected: {
    label: "Rejected",
    modifier: "t004-review-badge--rejected",
  },
};

const renderStatusIcon = (status: ReviewStatus | null): React.ReactNode => {
  switch (status) {
    case "pending_review":
      return (
        <svg
          className="t004-review-badge-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 7v5l3 2" />
        </svg>
      );
    case "approved":
      return (
        <svg
          className="t004-review-badge-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          aria-hidden="true"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
          />
        </svg>
      );
    case "changes_requested":
      return (
        <svg
          className="t004-review-badge-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          aria-hidden="true"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z"
          />
        </svg>
      );
    case "rejected":
      return (
        <svg
          className="t004-review-badge-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          aria-hidden="true"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M9.75 9.75l4.5 4.5m0-4.5l-4.5 4.5M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
          />
        </svg>
      );
    default:
      return (
        <svg
          className="t004-review-badge-icon"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="9" />
          <path strokeLinecap="round" d="M8.5 12h7" />
        </svg>
      );
  }
};

const ReviewStatusBadge: React.FC<ReviewStatusBadgeProps> = ({ status }) => {
  const config =
    status !== null && status in STATUS_MAP
      ? STATUS_MAP[status]
      : {
          label: "Not submitted",
          modifier: "t004-review-badge--not-submitted",
        };

  return (
    <span
      className={`t004-review-badge ${config.modifier}`}
      data-review-status={status ?? "not_submitted"}
    >
      {renderStatusIcon(status)}
      <span className="t004-review-badge-label">{config.label}</span>
    </span>
  );
};

export default ReviewStatusBadge;
