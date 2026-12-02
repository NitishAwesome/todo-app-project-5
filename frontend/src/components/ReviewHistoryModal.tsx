import "./MyReviews.css";
import { useEffect } from "react";

interface ReviewHistoryModalProps {
  onClose: () => void;
}

export default function ReviewHistoryModal({ onClose }: ReviewHistoryModalProps) {
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  return (
    <div className="t004-history-backdrop" onClick={onClose}>
      <div
        className="t004-history-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Review history"
        onClick={(event) => event.stopPropagation()}
      >
        <h3>Review history</h3>
        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
    </div>
  );
}