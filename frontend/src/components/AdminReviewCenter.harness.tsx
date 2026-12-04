import { useState } from "react";
import AdminReviewCenter from "./AdminReviewCenter";

declare global {
  interface Window {
    __t004SetHarness?: (opts: {
      theme?: "light" | "dark";
      initialReviewId?: number;
    }) => void;
    __t004ClearedCount?: number;
  }
}

export default function AdminReviewHarness() {
  const [initialReviewId, setInitialReviewId] = useState<number | undefined>(() => {
    const params = new URLSearchParams(window.location.search);
    const raw = params.get("reviewId");
    const parsed = raw ? Number(raw) : NaN;
    return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
  });

  window.__t004SetHarness = (opts) => {
    if (opts.theme) {
      document.documentElement.setAttribute("data-theme", opts.theme);
    }
    if (opts.initialReviewId !== undefined) {
      setInitialReviewId(opts.initialReviewId);
    }
  };

  return (
    <div style={{ padding: "24px", maxWidth: "1240px", margin: "0 auto" }}>
      <AdminReviewCenter
        initialReviewId={initialReviewId}
        onClearInitialReviewId={() => {
          window.__t004ClearedCount = (window.__t004ClearedCount ?? 0) + 1;
          setInitialReviewId(undefined);
        }}
      />
    </div>
  );
}
