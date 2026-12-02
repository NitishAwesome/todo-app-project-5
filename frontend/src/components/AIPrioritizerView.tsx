import { useState, useEffect, useCallback } from "react";
import { aiApi } from "../aiAPI";
import { taskApi } from "../taskAPI";
import type {
  AICompareResponse,
  AIProviderComparisonResult,
  PrioritizedTaskItem,
} from "../types/ai";
import type { Task } from "../types/task";
import "./AIPrioritizerView.css";

interface AIPrioritizerViewProps {
  onEditTask?: (task: Task) => void;
  onOpenAssignedTask?: (assignmentId: number) => void;
  onAddTask?: () => void;
}

function formatMsAndSec(ms: number | null, sec: number | null): string {
  if (ms === null || sec === null) return "—";
  return `${ms.toLocaleString()} ms (${sec.toFixed(2)} s)`;
}

function formatRatioPct(ratio: number): string {
  return `${Math.round(ratio * 100)}%`;
}

function renderPriorityBadge(priority: string) {
  const key = priority.toLowerCase();
  return <span className={`ai-pill ai-priority-${key}`}>{priority} Priority</span>;
}

function renderStatusBadge(status: string) {
  const label = status === "InProgress" ? "In Progress" : status;
  return <span className={`ai-pill ai-status-${status.toLowerCase()}`}>{label}</span>;
}

function renderSourceBadge(item: PrioritizedTaskItem) {
  const isAssigned = item.source_type === "assigned";
  return (
    <span className={`ai-pill ${isAssigned ? "ai-source-assigned" : "ai-source-personal"}`}>
      {item.source_label || (isAssigned ? "Assigned Task" : "Personal Task")}
    </span>
  );
}

interface ProviderColumnProps {
  variant: "gemini" | "groq";
  title: string;
  defaultModel: string;
  result: AIProviderComparisonResult | null;
  loading: boolean;
  pendingTrials: 1 | 3;
  openingItemKey: string | null;
  canEditPersonal: boolean;
  canOpenAssigned: boolean;
  onInspectItem: (item: PrioritizedTaskItem) => void;
  onRetry: () => void;
  onAddTask?: () => void;
}

function ProviderComparisonColumn({
  variant,
  title,
  defaultModel,
  result,
  loading,
  pendingTrials,
  openingItemKey,
  canEditPersonal,
  canOpenAssigned,
  onInspectItem,
  onRetry,
  onAddTask,
}: ProviderColumnProps) {
  const modelName = result?.model_used ?? defaultModel;
  const items = result?.prioritized_tasks ?? [];
  const nextTask = result?.suggested_next_task ?? null;
  const isSuccess = result?.status === "Success";
  const isFailed = result?.status === "Failed";

  return (
    <section
      className={`card ai-provider-column ai-col-${variant}`}
      aria-label={`${title} AI Prioritization Column`}
    >
      {/* Column Header */}
      <header className="ai-col-header">
        <div className="ai-col-identity">
          <div className="ai-col-title-row">
            <span className={`ai-provider-dot ai-dot-${variant}`} aria-hidden="true" />
            <h3 className="ai-col-title">{title}</h3>
            {!loading && result?.is_fastest && (
              <span className={`ai-fastest-badge ai-fastest-${variant}`}>Fastest</span>
            )}
          </div>
          <code className="ai-model-tag">{modelName}</code>
        </div>

        <div className="ai-col-status-pills">
          {loading ? (
            <span className="ai-pill ai-status-running">
              Running ({pendingTrials} {pendingTrials === 1 ? "trial" : "trials"})...
            </span>
          ) : result ? (
            <>
              <span
                className={`ai-pill ${isSuccess ? "ai-exec-success" : "ai-exec-failed"}`}
              >
                {result.status}
              </span>
              <span
                className={`ai-pill ${
                  result.live_quality.json_validation_status === "Valid"
                    ? "ai-json-valid"
                    : result.live_quality.json_validation_status === "Skipped"
                    ? "ai-json-skipped"
                    : "ai-json-invalid"
                }`}
              >
                JSON: {result.live_quality.json_validation_status}
              </span>
            </>
          ) : (
            <span className="ai-pill ai-status-pending">Ready</span>
          )}
        </div>
      </header>

      {/* Independent Provider Loading State */}
      {loading && (
        <div className="ai-col-loading" role="status" aria-live="polite">
          <div className={`ai-spinner ai-spinner-${variant}`} />
          <strong>
            Querying {title} ({modelName})...
          </strong>
          <p>
            {pendingTrials === 3
              ? "Running 3 live API trials sequentially for accurate latency averaging."
              : "Analyzing identical tasks, deadlines, and deterministic ranking context."}
          </p>
        </div>
      )}

      {/* Performance Metrics & Ratings (Shown when result exists & not loading) */}
      {!loading && result && (
        <>
          <div className="ai-metrics-panel">
            <div className="ai-metric-grid">
              <div className="ai-metric-box">
                <span className="ai-metric-label">Live Response Time</span>
                <span className="ai-metric-val">
                  {formatMsAndSec(result.response_time_ms, result.response_time_sec)}
                </span>
              </div>

              <div className="ai-metric-box">
                <span className="ai-metric-label">
                  {result.trials_requested > 1
                    ? `Average (${result.trials_succeeded}/${result.trials_requested} Trials)`
                    : "Average Time"}
                </span>
                <span className="ai-metric-val">
                  {formatMsAndSec(
                    result.average_response_time_ms,
                    result.average_response_time_sec
                  )}
                </span>
              </div>
            </div>

            {result.trial_times_sec.length > 1 && (
              <div className="ai-trials-strip">
                <span className="ai-trials-label">Trial Times:</span>
                {result.trial_times_sec.map((sec, idx) => (
                  <span key={idx} className="ai-trial-chip">
                    T{idx + 1}: {sec.toFixed(2)}s ({result.trial_times_ms[idx]} ms)
                  </span>
                ))}
              </div>
            )}

            {/* Live Quality Checks vs Documented Benchmark Reference */}
            <div className="ai-ratings-split">
              <div className="ai-rating-block">
                <span className="ai-rating-heading">Live Output Checks</span>
                <p className="ai-rating-line">
                  <strong>Grounding:</strong> {result.live_quality.live_accuracy_check}
                </p>
                <p className="ai-rating-line">
                  <strong>Clarity:</strong> {result.live_quality.live_clarity_check}
                </p>
                {result.live_quality.tasks_expected > 0 && isSuccess && (
                  <div className="ai-factor-pills">
                    <span>
                      Deadlines {formatRatioPct(result.live_quality.deadline_mentions_ratio)}
                    </span>
                    <span>
                      Priority {formatRatioPct(result.live_quality.priority_mentions_ratio)}
                    </span>
                    <span>
                      Workload {formatRatioPct(result.live_quality.workload_mentions_ratio)}
                    </span>
                  </div>
                )}
              </div>

              <div className="ai-rating-block ai-benchmark-block">
                <span className="ai-rating-heading">
                  Documented Benchmark ({result.benchmark_reference.source})
                </span>
                <div className="ai-score-badges">
                  <span className="ai-bench-pill">
                    Accuracy:{" "}
                    <strong>
                      {result.benchmark_reference.accuracy_rating}/
                      {result.benchmark_reference.scale_max}
                    </strong>
                  </span>
                  <span className="ai-bench-pill">
                    Clarity:{" "}
                    <strong>
                      {result.benchmark_reference.clarity_rating}/
                      {result.benchmark_reference.scale_max}
                    </strong>
                  </span>
                </div>
                <p className="ai-bench-footnote">
                  Historical 3-trial avg: {result.benchmark_reference.benchmark_avg_sec.toFixed(2)}s
                </p>
              </div>
            </div>
          </div>

          {/* Independent Provider Failure State (other provider column remains usable) */}
          {isFailed ? (
            <div className="ai-col-error" role="alert">
              <strong>{title} failed to respond</strong>
              <p>{result.error_message || "No valid JSON recommendations returned."}</p>
              <button type="button" className="btn btn-secondary" onClick={onRetry}>
                Retry Comparison
              </button>
            </div>
          ) : items.length === 0 ? (
            <div className="ai-col-empty">
              <strong>No active tasks to prioritize</strong>
              <p>{result.overall_strategy}</p>
              {onAddTask && (
                <button type="button" className="btn" onClick={onAddTask}>
                  + Create New Task
                </button>
              )}
            </div>
          ) : (
            <div className="ai-col-results">
              {/* Partial-trial warning if benchmark had a transient drop */}
              {result.error_message && (
                <div className="ai-partial-note">
                  Note: {result.trials_succeeded}/{result.trials_requested} trials succeeded (
                  {result.error_message}). Showing latest successful run.
                </div>
              )}

              {/* Workload & Strategy Overview */}
              <div className="ai-col-strategy">
                <h4>Workload &amp; Strategy Overview</h4>
                <p>{result.overall_strategy}</p>
              </div>

              {/* Suggested Next Task */}
              {nextTask && (
                <div className={`ai-col-next ai-next-${variant}`}>
                  <div className="ai-col-next-head">
                    <span className="ai-next-kicker">Suggested Next Task · Rank #{nextTask.rank}</span>
                    <span className="ai-score-pill">Score {nextTask.score}/100</span>
                  </div>

                  <div className="ai-col-next-body">
                    <div className="ai-next-details">
                      <h5>{nextTask.title}</h5>
                      <div className="ai-badges">
                        {renderSourceBadge(nextTask)}
                        {renderPriorityBadge(nextTask.priority)}
                        {renderStatusBadge(nextTask.status)}
                        {nextTask.source_type === "assigned" &&
                          nextTask.progress_percent !== null &&
                          nextTask.progress_percent !== undefined && (
                            <span className="ai-pill ai-progress-pill">
                              Progress: {nextTask.progress_percent}%
                            </span>
                          )}
                        {nextTask.deadline_warning && (
                          <span
                            className={`ai-pill ${
                              nextTask.is_overdue ? "ai-warn-overdue" : "ai-warn-soon"
                            }`}
                          >
                            {nextTask.deadline_warning}
                          </span>
                        )}
                      </div>

                      {nextTask.source_type === "assigned" && (
                        <div className="ai-assigned-meta-line">
                          {nextTask.assigned_by_name && (
                            <span>Assigned by {nextTask.assigned_by_name}</span>
                          )}
                          {nextTask.due_date && (
                            <span>
                              Due: {nextTask.due_date}
                              {nextTask.due_time ? ` ${nextTask.due_time.slice(0, 5)}` : ""}
                            </span>
                          )}
                          {nextTask.blockers && (
                            <span className="ai-blocker-inline">Blocker: {nextTask.blockers}</span>
                          )}
                        </div>
                      )}

                      <p className="ai-task-action">
                        <strong>Recommended Action:</strong> {nextTask.recommended_action}
                      </p>
                      <p className="ai-task-reason">
                        <strong>Reason:</strong> {nextTask.reason}
                      </p>
                    </div>

                    {(nextTask.source_type === "assigned" ? canOpenAssigned : canEditPersonal) && (
                      <button
                        type="button"
                        className="btn btn-secondary ai-open-btn"
                        onClick={() => onInspectItem(nextTask)}
                        disabled={openingItemKey === nextTask.item_key}
                      >
                        {openingItemKey === nextTask.item_key ? "Opening..." : "Open Task"}
                      </button>
                    )}
                  </div>
                </div>
              )}

              {/* Recommended Task Order */}
              <div className="ai-col-list-wrap">
                <div className="ai-col-list-head">
                  <h4>Combined Recommended Order ({items.length})</h4>
                  <span className="ai-readonly-note">Server-ranked deterministic score</span>
                </div>

                <ol className="ai-col-ranked-list">
                  {items.map((item) => {
                    const isAssigned = item.source_type === "assigned";
                    const canOpen = isAssigned ? canOpenAssigned : canEditPersonal;
                    return (
                      <li
                        key={`${variant}-${item.item_key}`}
                        className={`ai-col-task-card ${
                          item.is_overdue
                            ? "ai-card-overdue"
                            : item.is_due_today
                            ? "ai-card-today"
                            : ""
                        }`}
                      >
                        <div className="ai-col-task-top">
                          <div className="ai-col-task-left">
                            <span className={`ai-rank-badge ai-rank-${variant}`}>#{item.rank}</span>
                            <div>
                              <h5 className="ai-task-title">{item.title}</h5>
                              <div className="ai-sublabel-row">
                                {item.assigned_by_name ? (
                                  <span className="ai-category-tag">
                                    Assigned by {item.assigned_by_name}
                                  </span>
                                ) : (
                                  item.category_name && (
                                    <span className="ai-category-tag">{item.category_name}</span>
                                  )
                                )}
                              </div>
                            </div>
                          </div>

                          <div className="ai-badges">
                            {renderSourceBadge(item)}
                            <span className="ai-score-pill">Score {item.score}/100</span>
                            {renderPriorityBadge(item.priority)}
                            {renderStatusBadge(item.status)}
                            {isAssigned &&
                              item.progress_percent !== null &&
                              item.progress_percent !== undefined && (
                                <span className="ai-pill ai-progress-pill">
                                  {item.progress_percent}% Complete
                                </span>
                              )}
                            {item.deadline_warning && (
                              <span
                                className={`ai-pill ${
                                  item.is_overdue ? "ai-warn-overdue" : "ai-warn-soon"
                                }`}
                              >
                                {item.deadline_warning}
                              </span>
                            )}
                          </div>
                        </div>

                        {isAssigned &&
                          item.progress_percent !== null &&
                          item.progress_percent !== undefined && (
                            <div className="ai-assign-progress-row" aria-label="Assignment Progress">
                              <div className="ai-assign-progress-track">
                                <div
                                  className="ai-assign-progress-fill"
                                  style={{ width: `${Math.max(0, Math.min(100, item.progress_percent))}%` }}
                                />
                              </div>
                              <span className="ai-assign-progress-label">
                                Progress: {item.progress_percent}%
                              </span>
                            </div>
                          )}

                        <div className="ai-task-meta">
                          <span>
                            Due:{" "}
                            {item.due_date
                              ? `${item.due_date}${
                                  item.due_time ? ` ${item.due_time.slice(0, 5)}` : ""
                                }`
                              : "No deadline"}
                          </span>
                          <span>
                            {isAssigned ? "Checklist" : "Subtasks"}:{" "}
                            {item.total_subtasks > 0
                              ? `${item.incomplete_subtasks} remaining of ${item.total_subtasks}`
                              : "None"}
                          </span>
                          {item.tags.length > 0 && <span>Tags: {item.tags.join(", ")}</span>}
                        </div>

                        {item.blockers && (
                          <div className="ai-blocker-box">
                            <strong>Reported Blocker:</strong> {item.blockers}
                          </div>
                        )}

                        <p className="ai-task-reason">
                          <strong>Reason for prioritization:</strong> {item.reason}
                        </p>
                        <p className="ai-task-action">
                          <strong>Recommended action:</strong> {item.recommended_action}
                        </p>

                        {canOpen && (
                          <div className="ai-col-task-footer">
                            <button
                              type="button"
                              className="btn btn-secondary ai-compact-btn"
                              onClick={() => onInspectItem(item)}
                              disabled={openingItemKey === item.item_key}
                            >
                              {openingItemKey === item.item_key ? "Loading..." : "View Task"}
                            </button>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ol>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

export default function AIPrioritizerView({
  onEditTask,
  onOpenAssignedTask,
  onAddTask,
}: AIPrioritizerViewProps) {
  const [data, setData] = useState<AICompareResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [pendingTrials, setPendingTrials] = useState<1 | 3>(1);
  const [confirmBenchmark, setConfirmBenchmark] = useState(false);
  const [error, setError] = useState("");
  const [openingItemKey, setOpeningItemKey] = useState<string | null>(null);

  const runComparison = useCallback(async (trials: 1 | 3 = 1) => {
    setConfirmBenchmark(false);
    setPendingTrials(trials);
    setLoading(true);
    setError("");
    try {
      const result = await aiApi.compare(trials);
      setData(result);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to compare Gemini and Groq right now."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    runComparison(1);
  }, [runComparison]);

  const handleInspectItem = async (item: PrioritizedTaskItem) => {
    if (item.source_type === "assigned") {
      onOpenAssignedTask?.(item.source_id);
      return;
    }
    if (!onEditTask) return;
    setOpeningItemKey(item.item_key);
    try {
      const fullTask = await taskApi.getById(item.source_id);
      onEditTask(fullTask);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open task details.");
    } finally {
      setOpeningItemKey(null);
    }
  };

  const summary = data?.workload_summary;
  const geminiResult = data?.gemini ?? null;
  const groqResult = data?.groq ?? null;

  const gAvgMs = geminiResult?.average_response_time_ms ?? null;
  const qAvgMs = groqResult?.average_response_time_ms ?? null;
  const maxLatencyMs = Math.max(gAvgMs ?? 0, qAvgMs ?? 0, 1);
  const geminiBarWidth = gAvgMs !== null ? Math.max(6, Math.round((gAvgMs / maxLatencyMs) * 100)) : 0;
  const groqBarWidth = qAvgMs !== null ? Math.max(6, Math.round((qAvgMs / maxLatencyMs) * 100)) : 0;

  let winnerBannerText = "Waiting for live timing results";
  if (data) {
    if (data.fastest_provider === "gemini") {
      winnerBannerText =
        qAvgMs !== null && gAvgMs !== null
          ? `Fastest Live Response: Google Gemini (${((qAvgMs - gAvgMs) / 1000).toFixed(2)}s faster)`
          : "Fastest Live Response: Google Gemini";
    } else if (data.fastest_provider === "groq") {
      winnerBannerText =
        qAvgMs !== null && gAvgMs !== null
          ? `Fastest Live Response: Groq (${((gAvgMs - qAvgMs) / 1000).toFixed(2)}s faster)`
          : "Fastest Live Response: Groq";
    } else if (data.fastest_provider === "tie") {
      winnerBannerText = "Live Response Tie";
    } else if (summary && summary.total_pending_tasks === 0) {
      winnerBannerText = "No active tasks (provider API calls skipped)";
    } else {
      winnerBannerText = "No provider completed cleanly";
    }
  }

  return (
    <div className="ai-prioritizer-page">
      {/* Header Banner + Comparison Controls */}
      <section className="ai-header-card" aria-label="AI Comparison Dashboard Header">
        <div className="ai-header-info">
          <div className="ai-eyebrow-row">
            <span className="ai-eyebrow-badge">AI Comparison Dashboard</span>
            {data && (
              <>
                <span className="ai-provider-chip">
                  {data.trials_run === 3
                    ? "3-Trial Benchmark Run"
                    : "Single Live Comparison"}
                </span>
                <span className="ai-provider-chip">
                  Deterministic Hybrid Scoring · {data.timezone_used}
                </span>
              </>
            )}
          </div>
          <h2 className="ai-page-title">Gemini vs Groq · Smart Task Prioritizer</h2>
          <p className="ai-page-subtitle">
            Runs Google Gemini and Groq concurrently across your combined active{" "}
            <strong>My Tasks</strong> and <strong>Assigned to Me</strong> items so you see one
            unified execution order without modifying any task records.
          </p>
        </div>

        <div className="ai-header-actions">
          <button
            type="button"
            className="btn ai-refresh-btn"
            onClick={() => runComparison(1)}
            disabled={loading}
          >
            <svg
              className={loading && pendingTrials === 1 ? "ai-spin-icon" : ""}
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth="2.2"
              stroke="currentColor"
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M16.023 9.348h4.992v-.001M2.985 19.644v-4.992m0 0h4.992m-4.993 0l3.181 3.183a8.25 8.25 0 0013.803-3.7M4.031 9.865a8.25 8.25 0 0113.803-3.7l3.181 3.182m0-4.991v4.99"
              />
            </svg>
            <span>
              {loading && pendingTrials === 1 ? "Comparing Both AIs..." : "Compare Both AIs"}
            </span>
          </button>

          <button
            type="button"
            className="btn ai-secondary-hero-btn"
            onClick={() => runComparison(1)}
            disabled={loading || !data}
            title="Re-run side-by-side live comparison with current tasks"
          >
            Refresh Comparison
          </button>

          <button
            type="button"
            className="btn ai-benchmark-hero-btn"
            onClick={() => setConfirmBenchmark((prev) => !prev)}
            disabled={loading}
            title="Execute 3 live requests per provider (6 total API calls)"
          >
            {loading && pendingTrials === 3
              ? "Running 3-Trial Benchmark..."
              : "Run 3-Trial Benchmark"}
          </button>
        </div>
      </section>

      {/* Pre-Run API Usage Confirmation Banner for 3-Trial Benchmark */}
      {confirmBenchmark && !loading && (
        <section className="ai-confirm-banner" role="region" aria-label="Confirm 3-Trial Benchmark">
          <div className="ai-confirm-text">
            <strong>Additional API Usage Notice · 3-Trial Live Benchmark</strong>
            <p>
              This benchmark sends <strong>3 live requests to Google Gemini</strong> and{" "}
              <strong>3 live requests to Groq</strong> (<strong>6 total API calls</strong>{" "}
              instead of 2) to measure real trial latency and compute exact averages.
            </p>
          </div>
          <div className="ai-confirm-actions">
            <button
              type="button"
              className="btn"
              onClick={() => runComparison(3)}
            >
              Confirm &amp; Run 6 Calls
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setConfirmBenchmark(false)}
            >
              Cancel
            </button>
          </div>
        </section>
      )}

      {/* Global Request Failure Banner (auth, network, unexpected server error) */}
      {error && (
        <section className="ai-error-banner" role="alert">
          <div className="ai-error-content">
            <strong>Unable to execute AI comparison</strong>
            <p>{error}</p>
          </div>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => runComparison(1)}
          >
            Retry Comparison
          </button>
        </section>
      )}

      {/* Shared Deterministic Workload KPIs */}
      {summary && (
        <section className="ai-kpi-grid" aria-label="Combined Task Workload Summary">
          <div className="card ai-kpi-card">
            <span className="ai-kpi-label">Total Active Tasks</span>
            <span className="ai-kpi-value">{summary.total_pending_tasks}</span>
            <span className="ai-kpi-meta">
              {summary.in_progress_status_count} In Progress · {summary.pending_status_count} Pending
            </span>
          </div>

          <div className="card ai-kpi-card ai-kpi-personal">
            <span className="ai-kpi-label">Personal Tasks</span>
            <span className="ai-kpi-value">{summary.personal_tasks_count}</span>
            <span className="ai-kpi-meta">Active items from My Tasks</span>
          </div>

          <div className="card ai-kpi-card ai-kpi-assigned">
            <span className="ai-kpi-label">Assigned Tasks</span>
            <span className="ai-kpi-value">{summary.assigned_tasks_count}</span>
            <span className="ai-kpi-meta">
              From Assigned to Me
              {summary.blocked_tasks_count > 0
                ? ` · ${summary.blocked_tasks_count} Blocked`
                : ""}
            </span>
          </div>

          <div className="card ai-kpi-card ai-kpi-urgent">
            <span className="ai-kpi-label">Urgent &amp; Overdue</span>
            <span className="ai-kpi-value">{summary.urgent_tasks}</span>
            <span className="ai-kpi-meta">
              {summary.overdue_tasks} Overdue · {summary.due_today_tasks} Today ·{" "}
              {summary.due_soon_tasks} Soon
            </span>
          </div>

          <div className="card ai-kpi-card">
            <span className="ai-kpi-label">Combined Workload Summary</span>
            <span className="ai-kpi-value">{summary.incomplete_subtasks_total}</span>
            <span className="ai-kpi-meta">{summary.summary_text}</span>
          </div>
        </section>
      )}

      {/* Live Response-Time Comparison Bars */}
      {data && summary && summary.total_pending_tasks > 0 && (
        <section className="card ai-speed-card" aria-label="Response Time Comparison">
          <div className="ai-speed-head">
            <div>
              <h3>Live Response-Time Comparison</h3>
              <span className="ai-readonly-note">
                Measured server-side across {data.trials_run}{" "}
                {data.trials_run === 1 ? "concurrent run" : "trials per provider"} · Shared
                reference time {data.reference_timestamp}
              </span>
            </div>
            <span
              className={`ai-winner-pill ${
                data.fastest_provider === "gemini"
                  ? "ai-winner-gemini"
                  : data.fastest_provider === "groq"
                  ? "ai-winner-groq"
                  : ""
              }`}
            >
              {winnerBannerText}
            </span>
          </div>

          <div className="ai-bars-stack">
            <div className="ai-bar-row">
              <div className="ai-bar-label">
                <span className="ai-provider-dot ai-dot-gemini" aria-hidden="true" />
                <span>Google Gemini</span>
                {geminiResult?.is_fastest && (
                  <span className="ai-fastest-badge ai-fastest-gemini">Fastest</span>
                )}
              </div>
              <div className="ai-bar-track">
                <div
                  className="ai-bar-fill ai-bar-gemini"
                  style={{ width: `${loading ? 0 : geminiBarWidth}%` }}
                />
              </div>
              <span className="ai-bar-value">
                {loading
                  ? "Measuring..."
                  : formatMsAndSec(
                      geminiResult?.average_response_time_ms ?? null,
                      geminiResult?.average_response_time_sec ?? null
                    )}
              </span>
            </div>

            <div className="ai-bar-row">
              <div className="ai-bar-label">
                <span className="ai-provider-dot ai-dot-groq" aria-hidden="true" />
                <span>Groq</span>
                {groqResult?.is_fastest && (
                  <span className="ai-fastest-badge ai-fastest-groq">Fastest</span>
                )}
              </div>
              <div className="ai-bar-track">
                <div
                  className="ai-bar-fill ai-bar-groq"
                  style={{ width: `${loading ? 0 : groqBarWidth}%` }}
                />
              </div>
              <span className="ai-bar-value">
                {loading
                  ? "Measuring..."
                  : formatMsAndSec(
                      groqResult?.average_response_time_ms ?? null,
                      groqResult?.average_response_time_sec ?? null
                    )}
              </span>
            </div>
          </div>
        </section>
      )}

      {/* Side-by-Side Comparison Columns: LEFT = Google Gemini | RIGHT = Groq */}
      <div className="ai-compare-columns">
        <ProviderComparisonColumn
          variant="gemini"
          title="Google Gemini"
          defaultModel="gemini-3.5-flash-lite"
          result={geminiResult}
          loading={loading}
          pendingTrials={pendingTrials}
          openingItemKey={openingItemKey}
          canEditPersonal={Boolean(onEditTask)}
          canOpenAssigned={Boolean(onOpenAssignedTask)}
          onInspectItem={handleInspectItem}
          onRetry={() => runComparison(pendingTrials)}
          onAddTask={onAddTask}
        />

        <ProviderComparisonColumn
          variant="groq"
          title="Groq"
          defaultModel="openai/gpt-oss-20b"
          result={groqResult}
          loading={loading}
          pendingTrials={pendingTrials}
          openingItemKey={openingItemKey}
          canEditPersonal={Boolean(onEditTask)}
          canOpenAssigned={Boolean(onOpenAssignedTask)}
          onInspectItem={handleInspectItem}
          onRetry={() => runComparison(pendingTrials)}
          onAddTask={onAddTask}
        />
      </div>
    </div>
  );
}
