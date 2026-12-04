import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { useReviewStatuses } from "../hooks/useReviewStatuses";
import { recurrenceApi } from "../recurrenceAPI";
import type { TaskHistoryResponse, TaskOccurrence } from "../types/recurrence";
import type { ReviewItem, ReviewTarget } from "../types/review";
import ReviewTargetActions from "./ReviewTargetActions";
import {
  CheckIcon,
  FlameIcon,
  ForwardIcon,
  PauseIcon,
  PlayIcon,
  RepeatIcon,
  TrophyIcon,
} from "./Icons";
import "./TaskHistoryModal.css";

interface TaskHistoryModalProps {
  open: boolean;
  taskId: number | null;
  onClose: () => void;
  onChanged?: () => void;
  onOpenReviewSubmit?: (
    target: ReviewTarget,
    title: string,
    latest: ReviewItem | null
  ) => void;
  onOpenReviewHistory?: (target: ReviewTarget) => void;
  reviewRefreshSignal?: number;
}

const WEEKDAY_HEADERS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function TaskHistoryModal({
  open,
  taskId,
  onClose,
  onChanged,
  onOpenReviewSubmit,
  onOpenReviewHistory,
  reviewRefreshSignal,
}: TaskHistoryModalProps) {
  const { user } = useAuth();
  const [period, setPeriod] = useState<"daily" | "weekly" | "monthly" | "all">("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "completed" | "pending">("all");
  const [history, setHistory] = useState<TaskHistoryResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [actionBusy, setActionBusy] = useState(false);
  const [pauseDate, setPauseDate] = useState("");
  const [rescheduleId, setRescheduleId] = useState<number | null>(null);
  const [rescheduleDate, setRescheduleDate] = useState("");
  const [rescheduleTime, setRescheduleTime] = useState("");
  const [calMonth, setCalMonth] = useState(() => new Date());

  const occReviewTargets = useMemo<ReviewTarget[]>(() => {
    if (!open || !history?.occurrences) return [];
    return history.occurrences
      .filter((o) => o.status !== "Deleted")
      .map((o) => ({ target_type: "occurrence" as const, target_id: o.id }));
  }, [open, history]);

  const {
    loading: reviewLoading,
    error: reviewError,
    refresh: refreshOccurrenceReviews,
    getStatus: getOccurrenceReviewStatus,
  } = useReviewStatuses(occReviewTargets, {
    enabled:
      open &&
      Boolean(user) &&
      Boolean(onOpenReviewSubmit) &&
      occReviewTargets.length > 0,
    accountKey: user?.id ?? null,
  });

  useEffect(() => {
    if (open && reviewRefreshSignal && reviewRefreshSignal > 0) {
      refreshOccurrenceReviews();
    }
  }, [open, reviewRefreshSignal, refreshOccurrenceReviews]);

  const loadHistory = useCallback(async () => {
    if (!open || !taskId) return;
    setLoading(true);
    setError("");
    try {
      const data = await recurrenceApi.getHistory(taskId, period);
      setHistory(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load task history");
    } finally {
      setLoading(false);
    }
  }, [open, taskId, period]);

  useEffect(() => {
    setStatusFilter("all");
  }, [open, taskId]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  // Surface newly completed occurrences first (newest completed_at first), then upcoming pending ascending
  const { displayedOccurrences, completedCount, pendingCount } = useMemo(() => {
    const raw = history?.occurrences ?? [];
    const comp = raw.filter((o) => o.status === "Completed").length;
    const pend = raw.filter((o) => o.status === "Pending" || o.status === "InProgress").length;
    const filtered = raw.filter((o) => {
      if (statusFilter === "completed") return o.status === "Completed";
      if (statusFilter === "pending") return o.status === "Pending" || o.status === "InProgress";
      return true;
    });
    const sorted = [...filtered].sort((a, b) => {
      const aDone = a.status === "Completed" ? 0 : a.status === "Pending" || a.status === "InProgress" ? 1 : 2;
      const bDone = b.status === "Completed" ? 0 : b.status === "Pending" || b.status === "InProgress" ? 1 : 2;
      if (aDone !== bDone) return aDone - bDone;
      if (aDone === 0) {
        const ta = a.completed_at || a.scheduled_date;
        const tb = b.completed_at || b.scheduled_date;
        return tb.localeCompare(ta);
      }
      return a.scheduled_date.localeCompare(b.scheduled_date);
    });
    return { displayedOccurrences: sorted, completedCount: comp, pendingCount: pend };
  }, [history, statusFilter]);

  // Build calendar lookup map by scheduled_date
  const occByDate = useMemo(() => {
    const map: Record<string, TaskOccurrence> = {};
    for (const o of history?.occurrences ?? []) {
      map[o.scheduled_date] = o;
    }
    return map;
  }, [history]);

  const calendarCells = useMemo(() => {
    const year = calMonth.getFullYear();
    const month = calMonth.getMonth();
    const firstDayJs = new Date(year, month, 1).getDay(); // 0=Sun..6=Sat
    const mondayOffset = (firstDayJs + 6) % 7;
    const daysInMonth = new Date(year, month + 1, 0).getDate();

    const cells: Array<{ day: number | null; dateStr: string | null }> = [];
    for (let i = 0; i < mondayOffset; i++) {
      cells.push({ day: null, dateStr: null });
    }
    for (let d = 1; d <= daysInMonth; d++) {
      const dateStr = `${year}-${String(month + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      cells.push({ day: d, dateStr });
    }
    return cells;
  }, [calMonth]);

  if (!open || !taskId) return null;

  const notifyAndReload = async () => {
    await loadHistory();
    refreshOccurrenceReviews();
    onChanged?.();
  };

  const handleToggleOcc = async (occ: TaskOccurrence) => {
    setActionBusy(true);
    try {
      const nextStatus = occ.status === "Completed" ? "Pending" : "Completed";
      await recurrenceApi.updateOccurrenceStatus(occ.id, nextStatus);
      await notifyAndReload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update occurrence");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSkipOcc = async (occId: number) => {
    setActionBusy(true);
    try {
      await recurrenceApi.skipOccurrence(occId);
      await notifyAndReload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to skip occurrence");
    } finally {
      setActionBusy(false);
    }
  };

  const handleSaveReschedule = async (occId: number) => {
    if (!rescheduleDate) return;
    setActionBusy(true);
    try {
      await recurrenceApi.rescheduleOccurrence(occId, {
        scheduled_date: rescheduleDate,
        scheduled_time: rescheduleTime ? `${rescheduleTime}:00` : null,
      });
      setRescheduleId(null);
      await notifyAndReload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reschedule occurrence");
    } finally {
      setActionBusy(false);
    }
  };

  const handlePause = async (indefinite: boolean) => {
    setActionBusy(true);
    try {
      await recurrenceApi.pauseRecurrence(taskId, indefinite ? null : pauseDate || null);
      await notifyAndReload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to pause recurrence");
    } finally {
      setActionBusy(false);
    }
  };

  const handleResume = async () => {
    setActionBusy(true);
    try {
      await recurrenceApi.resumeRecurrence(taskId);
      await notifyAndReload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resume recurrence");
    } finally {
      setActionBusy(false);
    }
  };

  const statusSymbol = (st?: string) => {
    if (st === "Completed") return <CheckIcon size={12} />;
    if (st === "Missed") return "✕";
    if (st === "Skipped") return <ForwardIcon size={12} />;
    if (st === "Paused") return <PauseIcon size={12} />;
    if (st === "Pending" || st === "InProgress") return "•";
    return "";
  };

  return (
    <div className="thm-overlay" onClick={onClose} role="presentation">
      <div
        className="thm-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="thm-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="thm-header">
          <div>
            <h2 id="thm-title" className="thm-title">
              <RepeatIcon size={18} />
              <span>{history?.task_title || "Recurring Task History"}</span>
            </h2>
            <p className="thm-subtitle">
              {history?.recurrence_label || "Loading schedule..."}
            </p>
          </div>
          <button type="button" className="thm-close" onClick={onClose} aria-label="Close history">
            &times;
          </button>
        </div>

        <div className="thm-body">
          {error && (
            <div className="thm-policy-note" style={{ borderLeftColor: "#ef4444", color: "#b91c1c" }}>
              {error}
            </div>
          )}

          {loading && !history ? (
            <p>Loading completion history...</p>
          ) : history ? (
            <>
              {/* Stats Grid */}
              <div className="thm-stats-grid">
                <div className="thm-stat-card">
                  <span className="thm-stat-label">Current Streak</span>
                  <span className="thm-stat-val" style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                    <FlameIcon size={18} style={{ color: "#f97316" }} />
                    <span>{history.stats.current_streak}</span>
                  </span>
                  <span className="thm-stat-sub">Consecutive scheduled wins</span>
                </div>
                <div className="thm-stat-card">
                  <span className="thm-stat-label">Longest Streak</span>
                  <span className="thm-stat-val" style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                    <TrophyIcon size={18} style={{ color: "#eab308" }} />
                    <span>{history.stats.longest_streak}</span>
                  </span>
                  <span className="thm-stat-sub">Personal best</span>
                </div>
                <div className="thm-stat-card">
                  <span className="thm-stat-label">Completion Rate</span>
                  <span className="thm-stat-val">{history.stats.completion_rate}%</span>
                  <span className="thm-stat-sub">
                    {history.stats.completed_count} done / {history.stats.missed_count} missed
                  </span>
                </div>
                <div className="thm-stat-card">
                  <span className="thm-stat-label">Skipped / Paused</span>
                  <span className="thm-stat-val">
                    {history.stats.skipped_count} / {history.stats.paused_count}
                  </span>
                  <span className="thm-stat-sub">{history.stats.pending_count} upcoming pending</span>
                </div>
              </div>

              <div className="thm-policy-note">{history.stats.skipped_policy_note}</div>

              {/* Pause / Resume Series Bar */}
              <div className={`thm-pause-bar ${history.rule_status === "paused" ? "is-paused" : ""}`}>
                <div>
                  <strong>Series Status: </strong>
                  {history.rule_status === "paused" ? (
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}>
                      <PauseIcon size={14} />
                      <span>
                        Paused {history.paused_until ? `until ${history.paused_until}` : "(Indefinitely)"}
                      </span>
                    </span>
                  ) : (
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                      <span
                        style={{
                          width: "8px",
                          height: "8px",
                          borderRadius: "50%",
                          background: "#10b981",
                          display: "inline-block",
                        }}
                        aria-hidden="true"
                      />
                      <span>Active</span>
                    </span>
                  )}
                </div>

                <div className="thm-pause-controls">
                  {history.rule_status === "paused" ? (
                    <button
                      type="button"
                      className="thm-btn thm-btn-primary"
                      onClick={handleResume}
                      disabled={actionBusy}
                      style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}
                    >
                      <PlayIcon size={13} />
                      <span>Resume Series</span>
                    </button>
                  ) : (
                    <>
                      <input
                        type="date"
                        className="thm-date-input"
                        value={pauseDate}
                        onChange={(e) => setPauseDate(e.target.value)}
                        aria-label="Pause until date"
                      />
                      <button
                        type="button"
                        className="thm-btn thm-btn-warn"
                        onClick={() => handlePause(false)}
                        disabled={actionBusy || !pauseDate}
                      >
                        Pause Until Date
                      </button>
                      <button
                        type="button"
                        className="thm-btn"
                        onClick={() => handlePause(true)}
                        disabled={actionBusy}
                      >
                        Pause Indefinitely
                      </button>
                    </>
                  )}
                </div>
              </div>

              {/* Monthly Completion Calendar */}
              <div className="thm-calendar-box">
                <div className="thm-cal-header">
                  <button
                    type="button"
                    className="thm-btn"
                    onClick={() =>
                      setCalMonth(new Date(calMonth.getFullYear(), calMonth.getMonth() - 1, 1))
                    }
                  >
                    &larr; Prev
                  </button>
                  <span>
                    {calMonth.toLocaleDateString("en-US", { month: "long", year: "numeric" })}
                  </span>
                  <button
                    type="button"
                    className="thm-btn"
                    onClick={() =>
                      setCalMonth(new Date(calMonth.getFullYear(), calMonth.getMonth() + 1, 1))
                    }
                  >
                    Next &rarr;
                  </button>
                </div>

                <div className="thm-cal-grid">
                  {WEEKDAY_HEADERS.map((wd) => (
                    <div key={wd} className="thm-cal-wd">
                      {wd}
                    </div>
                  ))}
                  {calendarCells.map((cell, i) => {
                    if (!cell.day || !cell.dateStr) {
                      return <div key={`e-${i}`} className="thm-cal-cell empty" />;
                    }
                    const occ = occByDate[cell.dateStr];
                    const cls = occ ? `status-${occ.status.toLowerCase()}` : "";
                    return (
                      <div
                        key={cell.dateStr}
                        className={`thm-cal-cell ${cls}`}
                        title={occ ? `${cell.dateStr}: ${occ.status}` : cell.dateStr}
                      >
                        <span>{cell.day}</span>
                        {occ && <span>{statusSymbol(occ.status)}</span>}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Filter Tabs + Timeline List */}
              <div className="thm-section-bar" style={{ flexWrap: "wrap", gap: "8px" }}>
                <h3 style={{ margin: 0, fontSize: "0.95rem" }}>Occurrence History</h3>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center" }}>
                  <div className="thm-tabs" role="tablist" aria-label="Filter by status">
                    {([
                      ["all", `All (${history.occurrences.length})`],
                      ["completed", `Completed (${completedCount})`],
                      ["pending", `Pending (${pendingCount})`],
                    ] as const).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        role="tab"
                        aria-selected={statusFilter === key}
                        className={`thm-tab ${statusFilter === key ? "active" : ""}`}
                        onClick={() => setStatusFilter(key)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                  <div className="thm-tabs" role="tablist" aria-label="Filter by period">
                    {(["daily", "weekly", "monthly", "all"] as const).map((p) => (
                      <button
                        key={p}
                        type="button"
                        role="tab"
                        aria-selected={period === p}
                        className={`thm-tab ${period === p ? "active" : ""}`}
                        onClick={() => setPeriod(p)}
                      >
                        {p.charAt(0).toUpperCase() + p.slice(1)}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="thm-occ-list">
                {displayedOccurrences.length === 0 ? (
                  <p className="thm-subtitle">No occurrences match this filter.</p>
                ) : (
                  displayedOccurrences.map((occ) => (
                    <div key={occ.id} className="thm-occ-row">
                      <div className="thm-occ-info">
                        <div className="thm-occ-date">
                          {occ.title_override || history.task_title} — {occ.scheduled_date}
                          {occ.scheduled_time ? ` at ${String(occ.scheduled_time).slice(0, 5)}` : ""}
                        </div>
                        <div className="thm-occ-meta">
                          Occurrence #{occ.occurrence_index}
                          {occ.is_exception && " • Modified exception"}
                          {occ.completed_at &&
                            ` • Completed ${new Date(occ.completed_at + "Z").toLocaleString()}`}
                          {occ.skipped_at &&
                            ` • Skipped ${new Date(occ.skipped_at + "Z").toLocaleString()}`}
                        </div>
                      </div>

                      <div className="thm-occ-actions">
                        <span
                          className={`thm-status-pill thm-pill-${occ.status.toLowerCase()}`}
                        >
                          {occ.status}
                        </span>

                        {occ.status !== "Paused" && (
                          <button
                            type="button"
                            className="thm-btn"
                            disabled={actionBusy}
                            onClick={() => handleToggleOcc(occ)}
                          >
                            {occ.status === "Completed" ? "Reopen" : "Complete"}
                          </button>
                        )}

                        {(occ.status === "Pending" || occ.status === "InProgress") && (
                          <button
                            type="button"
                            className="thm-btn"
                            disabled={actionBusy}
                            onClick={() => handleSkipOcc(occ.id)}
                          >
                            Skip
                          </button>
                        )}

                        <button
                          type="button"
                          className="thm-btn"
                          disabled={actionBusy}
                          onClick={() => {
                            if (rescheduleId === occ.id) {
                              setRescheduleId(null);
                            } else {
                              setRescheduleId(occ.id);
                              setRescheduleDate(occ.scheduled_date);
                              setRescheduleTime(
                                occ.scheduled_time ? String(occ.scheduled_time).slice(0, 5) : ""
                              );
                            }
                          }}
                        >
                          Reschedule
                        </button>
                      </div>

                      {rescheduleId === occ.id && (
                        <div className="thm-resched-box">
                          <input
                            type="date"
                            className="thm-date-input"
                            value={rescheduleDate}
                            onChange={(e) => setRescheduleDate(e.target.value)}
                          />
                          <input
                            type="time"
                            className="thm-date-input"
                            value={rescheduleTime}
                            onChange={(e) => setRescheduleTime(e.target.value)}
                          />
                          <button
                            type="button"
                            className="thm-btn thm-btn-primary"
                            disabled={actionBusy || !rescheduleDate}
                            onClick={() => handleSaveReschedule(occ.id)}
                          >
                            Save New Date
                          </button>
                          <button
                            type="button"
                            className="thm-btn"
                            onClick={() => setRescheduleId(null)}
                          >
                            Cancel
                          </button>
                        </div>
                      )}

                      {onOpenReviewSubmit &&
                        onOpenReviewHistory &&
                        occ.status !== "Deleted" && (
                          <div className="thm-occ-review-slot">
                            <ReviewTargetActions
                              target={{
                                target_type: "occurrence",
                                target_id: occ.id,
                              }}
                              title={occ.title_override || history.task_title}
                              completed={occ.status === "Completed"}
                              latest={getOccurrenceReviewStatus({
                                target_type: "occurrence",
                                target_id: occ.id,
                              })}
                              loading={reviewLoading}
                              error={reviewError ?? undefined}
                              onRefresh={refreshOccurrenceReviews}
                              onSubmit={(tgt, ttl, lat) => {
                                onClose();
                                onOpenReviewSubmit(tgt, ttl, lat);
                              }}
                              onViewFeedback={(tgt) => {
                                onClose();
                                onOpenReviewHistory(tgt);
                              }}
                            />
                          </div>
                        )}
                    </div>
                  ))
                )}
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
