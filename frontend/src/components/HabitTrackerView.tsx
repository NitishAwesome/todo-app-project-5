import { useCallback, useEffect, useState } from "react";
import { habitApi } from "../habitAPI";
import type {
  HabitCalendarResponse,
  HabitDashboardResponse,
  HabitFrequencyType,
  HabitItem,
  HabitType,
} from "../types/habit";
import {
  CalendarIcon,
  CheckIcon,
  FlameIcon,
  ForwardIcon,
  HABIT_ICON_KEYS,
  HabitIconSvg,
  PauseIcon,
  normalizeHabitIconKey,
} from "./Icons";
import "./HabitTrackerView.css";

const COLOR_CHOICES = ["#6366f1", "#10b981", "#0ea5e9", "#f59e0b", "#ec4899", "#8b5cf6"];
const WEEKDAYS = [
  { id: 1, label: "Mon" },
  { id: 2, label: "Tue" },
  { id: 3, label: "Wed" },
  { id: 4, label: "Thu" },
  { id: 5, label: "Fri" },
  { id: 6, label: "Sat" },
  { id: 7, label: "Sun" },
];

export default function HabitTrackerView() {
  const [dashboard, setDashboard] = useState<HabitDashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [banner, setBanner] = useState("");

  // Create / Edit modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingHabit, setEditingHabit] = useState<HabitItem | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [icon, setIcon] = useState("spark");
  const [color, setColor] = useState("#6366f1");
  const [habitType, setHabitType] = useState<HabitType>("boolean");
  const [targetValue, setTargetValue] = useState(1);
  const [targetUnit, setTargetUnit] = useState("minutes");
  const [frequencyType, setFrequencyType] = useState<HabitFrequencyType>("daily");
  const [intervalDays, setIntervalDays] = useState(2);
  const [weekdays, setWeekdays] = useState<number[]>([]);
  const [targetDaysPerWeek, setTargetDaysPerWeek] = useState(5);
  const [saving, setSaving] = useState(false);

  // Calendar / History modal state
  const [calHabit, setCalHabit] = useState<HabitItem | null>(null);
  const [calData, setCalData] = useState<HabitCalendarResponse | null>(null);
  const [calYear, setCalYear] = useState(() => new Date().getFullYear());
  const [calMonth, setCalMonth] = useState(() => new Date().getMonth() + 1);

  const localTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await habitApi.getDashboard();
      setDashboard(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load habits");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const loadHabitCalendar = useCallback(async (habitId: number, yr: number, mo: number) => {
    try {
      const res = await habitApi.getCalendar(habitId, yr, mo);
      setCalData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load habit calendar");
    }
  }, []);

  useEffect(() => {
    if (calHabit) {
      loadHabitCalendar(calHabit.id, calYear, calMonth);
    }
  }, [calHabit, calYear, calMonth, loadHabitCalendar]);

  const openCreateModal = () => {
    setEditingHabit(null);
    setName("");
    setDescription("");
    setIcon("spark");
    setColor("#6366f1");
    setHabitType("boolean");
    setTargetValue(1);
    setTargetUnit("minutes");
    setFrequencyType("daily");
    setIntervalDays(2);
    setWeekdays([]);
    setTargetDaysPerWeek(5);
    setModalOpen(true);
  };

  const openEditModal = (h: HabitItem) => {
    setEditingHabit(h);
    setName(h.name);
    setDescription(h.description || "");
    setIcon(normalizeHabitIconKey(h.icon));
    setColor(h.color);
    setHabitType(h.habit_type);
    setTargetValue(h.target_value);
    setTargetUnit(h.target_unit || "units");
    setFrequencyType(h.frequency_type);
    setIntervalDays(h.interval_days || 1);
    setWeekdays(h.weekdays || []);
    setTargetDaysPerWeek(h.target_days_per_week || 5);
    setModalOpen(true);
  };

  const handleSaveHabit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    setError("");
    try {
      const payload = {
        name: name.trim(),
        description: description.trim() || null,
        icon,
        color,
        habit_type: habitType,
        target_value: habitType === "boolean" ? 1 : Math.max(1, targetValue),
        target_unit: habitType === "boolean" ? null : targetUnit.trim() || null,
        frequency_type: frequencyType,
        interval_days: frequencyType === "interval" ? Math.max(1, intervalDays) : 1,
        weekdays: frequencyType === "custom_days" ? weekdays : [],
        target_days_per_week: frequencyType === "weekly" ? targetDaysPerWeek : null,
        timezone: localTimezone,
      };
      if (editingHabit) {
        await habitApi.update(editingHabit.id, payload);
        setBanner(`Updated habit "${name.trim()}". Historical progress preserved.`);
      } else {
        await habitApi.create(payload);
        setBanner(`Created habit "${name.trim()}".`);
      }
      setModalOpen(false);
      await loadDashboard();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save habit");
    } finally {
      setSaving(false);
    }
  };

  const handleToggleBoolean = async (h: HabitItem) => {
    const done = h.today_log?.status === "Completed";
    await habitApi.logProgress(h.id, {
      log_date: h.today_date,
      status: done ? "Pending" : "Completed",
      logged_value: done ? 0 : 1,
    });
    await loadDashboard();
  };

  const handleStepQuantity = async (h: HabitItem, delta: number) => {
    const currentVal = h.today_log?.logged_value ?? 0;
    const nextVal = Math.max(0, currentVal + delta);
    await habitApi.logProgress(h.id, {
      log_date: h.today_date,
      logged_value: nextVal,
      status: nextVal === 0 ? "Pending" : nextVal >= h.target_value ? "Completed" : "Partial",
    });
    await loadDashboard();
  };

  const handleSkipToday = async (h: HabitItem) => {
    await habitApi.logProgress(h.id, { log_date: h.today_date, status: "Skipped" });
    await loadDashboard();
  };

  const handleTogglePause = async (h: HabitItem) => {
    await habitApi.update(h.id, { is_paused: !h.is_paused, paused_until: null });
    await loadDashboard();
  };

  const handleDeleteHabit = async (h: HabitItem) => {
    if (!window.confirm(`Delete habit "${h.name}"?`)) return;
    await habitApi.remove(h.id);
    await loadDashboard();
  };

  return (
    <section className="habits-view" aria-label="Habit Tracker">
      <div className="habits-header">
        <div>
          <h2 className="habits-title">Habit Tracker</h2>
          <p className="habits-subtitle">
            Build lasting routines with daily &amp; weekly consistency goals, streaks, and monthly calendars.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={openCreateModal}>
          + New Habit
        </button>
      </div>

      {banner && (
        <div className="workspace-banner workspace-banner-success" role="status">
          <span>{banner}</span>
          <button type="button" onClick={() => setBanner("")}>&times;</button>
        </div>
      )}
      {error && (
        <div className="workspace-banner workspace-banner-error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setError("")}>&times;</button>
        </div>
      )}

      {dashboard && (
        <div className="habits-kpis">
          <div className="habit-kpi-card">
            <span className="habit-kpi-label">Today&apos;s Progress</span>
            <span className="habit-kpi-value">
              {dashboard.completed_today_count} / {dashboard.scheduled_today_count}
            </span>
          </div>
          <div className="habit-kpi-card">
            <span className="habit-kpi-label">Active Habits</span>
            <span className="habit-kpi-value">{dashboard.total_active_habits}</span>
          </div>
          <div className="habit-kpi-card">
            <span className="habit-kpi-label">Best Active Streak</span>
            <span className="habit-kpi-value" style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
              <FlameIcon size={18} style={{ color: "#f97316" }} />
              <span>{dashboard.best_current_streak}</span>
            </span>
          </div>
          <div className="habit-kpi-card">
            <span className="habit-kpi-label">Avg Consistency</span>
            <span className="habit-kpi-value">{dashboard.overall_completion_rate}%</span>
          </div>
        </div>
      )}

      {loading && !dashboard ? (
        <p>Loading your habits...</p>
      ) : !dashboard || dashboard.habits.length === 0 ? (
        <div className="trash-empty">
          <h3>No habits yet</h3>
          <p>Start small — track daily reading, drinking 8 glasses of water, or exercising 5 days a week.</p>
          <button type="button" className="btn btn-primary" onClick={openCreateModal}>
            + Create First Habit
          </button>
        </div>
      ) : (
        <div className="habits-grid">
          {dashboard.habits.map((h) => {
            const todayStatus = h.today_log?.status ?? "Pending";
            const loggedVal = h.today_log?.logged_value ?? 0;
            const targetSnap = h.today_log?.target_value_snapshot ?? h.target_value;
            const pct =
              h.habit_type === "boolean"
                ? todayStatus === "Completed"
                  ? 100
                  : 0
                : Math.min(100, Math.round((loggedVal / Math.max(1, targetSnap)) * 100));

            return (
              <div
                key={h.id}
                className={`habit-card ${h.is_paused ? "is-paused" : ""}`}
                style={{ borderTopColor: h.color }}
              >
                <div className="habit-card-top">
                  <div className="habit-card-id">
                    <div
                      className="habit-icon-badge"
                      style={{ background: `${h.color}20`, color: h.color }}
                    >
                      <HabitIconSvg icon={h.icon} size={18} />
                    </div>
                    <div>
                      <h3 className="habit-name">{h.name}</h3>
                      <div className="habit-schedule">
                        {h.schedule_label}
                        {h.is_paused && (
                          <span style={{ display: "inline-flex", alignItems: "center", gap: "4px", marginLeft: "6px" }}>
                            • <PauseIcon size={12} /> Paused
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                  <span
                    className="habit-streak-pill"
                    style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}
                  >
                    <FlameIcon size={13} style={{ color: "#f97316" }} />
                    <span>{h.stats.current_streak} (Best: {h.stats.longest_streak})</span>
                  </span>
                </div>

                {h.description && (
                  <p className="habits-subtitle" style={{ margin: 0 }}>{h.description}</p>
                )}

                <div className="habit-progress-row">
                  <div className="habit-progress-meta">
                    <span>
                      {h.habit_type === "quantitative"
                        ? `Today: ${loggedVal} / ${targetSnap} ${h.target_unit || ""}`
                        : `Today: ${todayStatus}`}
                    </span>
                    <span>
                      Week: {h.stats.weekly_completed}/{h.stats.weekly_target} • {h.stats.completion_rate}%
                    </span>
                  </div>
                  <div className="habit-progress-track">
                    <div
                      className="habit-progress-fill"
                      style={{ width: `${pct}%`, background: h.color }}
                    />
                  </div>
                </div>

                <div className="habit-actions-bar">
                  {!h.is_paused && (
                    <div className="habit-quant-controls">
                      {h.habit_type === "boolean" ? (
                        <button
                          type="button"
                          className={`habit-btn ${todayStatus === "Completed" ? "habit-btn-done" : ""}`}
                          onClick={() => handleToggleBoolean(h)}
                          style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}
                        >
                          {todayStatus === "Completed" ? (
                            <>
                              <CheckIcon size={13} />
                              <span>Done Today</span>
                            </>
                          ) : (
                            "Mark Done"
                          )}
                        </button>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="habit-btn"
                            onClick={() => handleStepQuantity(h, -1)}
                            disabled={loggedVal <= 0}
                          >
                            -1
                          </button>
                          <button
                            type="button"
                            className={`habit-btn ${todayStatus === "Completed" ? "habit-btn-done" : ""}`}
                            onClick={() => handleStepQuantity(h, 1)}
                          >
                            +1 {h.target_unit || ""}
                          </button>
                        </>
                      )}

                      {todayStatus !== "Completed" && todayStatus !== "Skipped" && (
                        <button
                          type="button"
                          className="habit-btn"
                          onClick={() => handleSkipToday(h)}
                          title="Skip today without breaking streak"
                        >
                          Skip
                        </button>
                      )}
                    </div>
                  )}

                  <div className="habit-quant-controls">
                    <button
                      type="button"
                      className="habit-btn"
                      onClick={() => {
                        setCalHabit(h);
                        setCalYear(new Date().getFullYear());
                        setCalMonth(new Date().getMonth() + 1);
                      }}
                      style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}
                    >
                      <CalendarIcon size={13} />
                      <span>Calendar</span>
                    </button>
                    <button
                      type="button"
                      className="habit-btn"
                      onClick={() => handleTogglePause(h)}
                    >
                      {h.is_paused ? "Resume" : "Pause"}
                    </button>
                    <button type="button" className="habit-btn" onClick={() => openEditModal(h)}>
                      Edit
                    </button>
                    <button type="button" className="habit-btn" onClick={() => handleDeleteHabit(h)}>
                      Del
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Create / Edit Habit Modal */}
      {modalOpen && (
        <div className="habit-modal-overlay" onClick={() => setModalOpen(false)} role="presentation">
          <form
            className="habit-modal"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleSaveHabit}
          >
            <h3 style={{ margin: 0 }}>{editingHabit ? "Edit Habit" : "Create New Habit"}</h3>

            <label className="tfm-label">
              Habit Name
              <input
                type="text"
                className="tfm-input"
                required
                placeholder="e.g., Drink 8 glasses of water"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>

            <label className="tfm-label">
              Description (Optional)
              <input
                type="text"
                className="tfm-input"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>

            <div className="tfm-row-2">
              <div>
                <span className="tfm-label">Icon</span>
                <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", marginTop: "4px" }}>
                  {HABIT_ICON_KEYS.map((ic) => (
                    <button
                      key={ic.key}
                      type="button"
                      className={`habit-btn ${icon === ic.key ? "habit-btn-done" : ""}`}
                      onClick={() => setIcon(ic.key)}
                      title={ic.label}
                      aria-label={ic.label}
                      style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", padding: "6px 8px" }}
                    >
                      <HabitIconSvg icon={ic.key} size={16} />
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <span className="tfm-label">Color</span>
                <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", marginTop: "6px" }}>
                  {COLOR_CHOICES.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setColor(c)}
                      style={{
                        width: "26px",
                        height: "26px",
                        borderRadius: "50%",
                        background: c,
                        border: color === c ? "3px solid var(--text)" : "2px solid transparent",
                        cursor: "pointer",
                      }}
                    />
                  ))}
                </div>
              </div>
            </div>

            <div className="tfm-row-2">
              <label className="tfm-label">
                Habit Type
                <select
                  className="tfm-select"
                  value={habitType}
                  onChange={(e) => setHabitType(e.target.value as HabitType)}
                >
                  <option value="boolean">Yes / No Checklist</option>
                  <option value="quantitative">Measurable Target (pages, glasses, mins)</option>
                </select>
              </label>

              <label className="tfm-label">
                Frequency
                <select
                  className="tfm-select"
                  value={frequencyType}
                  onChange={(e) => setFrequencyType(e.target.value as HabitFrequencyType)}
                >
                  <option value="daily">Every day</option>
                  <option value="weekdays">Every weekday (Mon–Fri)</option>
                  <option value="weekends">Every weekend (Sat–Sun)</option>
                  <option value="weekly">Target days per week</option>
                  <option value="custom_days">Specific days of week</option>
                  <option value="interval">Every N days</option>
                </select>
              </label>
            </div>

            {habitType === "quantitative" && (
              <div className="tfm-row-2">
                <label className="tfm-label">
                  Daily Target Quantity
                  <input
                    type="number"
                    min={1}
                    max={10000}
                    className="tfm-input"
                    value={targetValue}
                    onChange={(e) => setTargetValue(Math.max(1, Number(e.target.value) || 1))}
                  />
                </label>
                <label className="tfm-label">
                  Unit
                  <input
                    type="text"
                    className="tfm-input"
                    placeholder="glasses, pages, minutes"
                    value={targetUnit}
                    onChange={(e) => setTargetUnit(e.target.value)}
                  />
                </label>
              </div>
            )}

            {frequencyType === "weekly" && (
              <label className="tfm-label">
                Target Days Per Week (1–7)
                <input
                  type="number"
                  min={1}
                  max={7}
                  className="tfm-input"
                  value={targetDaysPerWeek}
                  onChange={(e) =>
                    setTargetDaysPerWeek(Math.min(7, Math.max(1, Number(e.target.value) || 1)))
                  }
                />
              </label>
            )}

            {frequencyType === "interval" && (
              <label className="tfm-label">
                Repeat Every N Days
                <input
                  type="number"
                  min={1}
                  max={365}
                  className="tfm-input"
                  value={intervalDays}
                  onChange={(e) => setIntervalDays(Math.max(1, Number(e.target.value) || 1))}
                />
              </label>
            )}

            {frequencyType === "custom_days" && (
              <div>
                <span className="tfm-label">Select Scheduled Days</span>
                <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", marginTop: "6px" }}>
                  {WEEKDAYS.map((wd) => (
                    <button
                      key={wd.id}
                      type="button"
                      className={`habit-btn ${weekdays.includes(wd.id) ? "habit-btn-done" : ""}`}
                      onClick={() =>
                        setWeekdays((prev) =>
                          prev.includes(wd.id)
                            ? prev.filter((x) => x !== wd.id)
                            : [...prev, wd.id].sort((a, b) => a - b)
                        )
                      }
                    >
                      {wd.label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px", marginTop: "8px" }}>
              <button type="button" className="btn btn-secondary" onClick={() => setModalOpen(false)}>
                Cancel
              </button>
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? "Saving..." : editingHabit ? "Save Changes" : "Create Habit"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Monthly Habit Calendar & History Modal */}
      {calHabit && calData && (
        <div
          className="habit-modal-overlay"
          onClick={() => {
            setCalHabit(null);
            setCalData(null);
          }}
          role="presentation"
        >
          <div className="habit-modal" style={{ maxWidth: "660px" }} onClick={(e) => e.stopPropagation()}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <h3 style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: "8px" }}>
                <HabitIconSvg icon={calHabit.icon} size={18} />
                <span>{calData.habit_name} — Monthly Calendar</span>
              </h3>
              <button
                type="button"
                className="habit-btn"
                onClick={() => {
                  setCalHabit(null);
                  setCalData(null);
                }}
              >
                Close
              </button>
            </div>

            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <button
                type="button"
                className="habit-btn"
                onClick={() => {
                  if (calMonth === 1) {
                    setCalYear(calYear - 1);
                    setCalMonth(12);
                  } else {
                    setCalMonth(calMonth - 1);
                  }
                }}
              >
                &larr; Prev Month
              </button>
              <strong style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                <span>{calYear}-{String(calMonth).padStart(2, "0")}</span>
                <span>|</span>
                <FlameIcon size={14} style={{ color: "#f97316" }} />
                <span>Streak: {calData.stats.current_streak}</span>
                <span>|</span>
                <span>{calData.stats.completion_rate}%</span>
              </strong>
              <button
                type="button"
                className="habit-btn"
                onClick={() => {
                  if (calMonth === 12) {
                    setCalYear(calYear + 1);
                    setCalMonth(1);
                  } else {
                    setCalMonth(calMonth + 1);
                  }
                }}
              >
                Next Month &rarr;
              </button>
            </div>

            <div className="habit-cal-grid">
              {calData.days.map((d) => (
                <div
                  key={d.date}
                  className={`habit-cal-day st-${d.status.toLowerCase()}`}
                  title={`${d.date}: ${d.status} (${d.logged_value}/${d.target_value_snapshot})`}
                >
                  <span>{Number(d.date.slice(-2))}</span>
                  <span>
                    {d.status === "Completed"
                      ? <CheckIcon size={12} />
                      : d.status === "Partial"
                      ? `${d.logged_value}`
                      : d.status === "Missed"
                      ? "✕"
                      : d.status === "Skipped"
                      ? <ForwardIcon size={12} />
                      : ""}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
