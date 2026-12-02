import { useState } from "react";
import "./MyReviews.css";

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

export default function MyReviews() {
  // Later this will come from the API. For now it is an empty list.
  const reviews: unknown[] = [];
  const [loading, setLoading] = useState(false);

  function handleRefresh() {
    setLoading(true);
    // Later: call the API here. For now just stop loading after a short wait.
    setTimeout(() => setLoading(false), 500);
  }

  return (
    <section className="t004-my-reviews">
      <h2>My Reviews</h2>
      <p>Track your submissions and admin feedback.</p>
      <button type="button" onClick={handleRefresh} disabled={loading}>
        {loading ? "Refreshing..." : "Refresh"}
      </button>

      {reviews.length === 0 ? (
        <p>Complete a task and submit it for review.</p>
      ) : (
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
          <tbody></tbody>
        </table>
      )}
    </section>
  );
}