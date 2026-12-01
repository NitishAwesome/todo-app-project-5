import { useCallback, useEffect, useState } from "react";
import { trashApi } from "../trashAPI";
import type { TrashedOccurrenceItem, TrashedTaskItem } from "../types/trash";
import { RepeatIcon, TrashIcon } from "./Icons";
import "./TrashView.css";

interface TrashViewProps {
  onRestored?: () => void;
}

export default function TrashView({ onRestored }: TrashViewProps) {
  const [tasks, setTasks] = useState<TrashedTaskItem[]>([]);
  const [occurrences, setOccurrences] = useState<TrashedOccurrenceItem[]>([]);
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState("");
  const [error, setError] = useState("");

  const loadTrash = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await trashApi.list(search);
      setTasks(res.tasks);
      setOccurrences(res.occurrences);
      setSelectedIds([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Trash");
    } finally {
      setLoading(false);
    }
  }, [search]);

  useEffect(() => {
    const t = setTimeout(loadTrash, 150);
    return () => clearTimeout(t);
  }, [loadTrash]);

  const toggleSelect = (id: number) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleSelectAll = () => {
    if (selectedIds.length === tasks.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(tasks.map((t) => t.id));
    }
  };

  const handleRestore = async (task: TrashedTaskItem) => {
    setBusy(true);
    setError("");
    try {
      await trashApi.restore(task.id);
      setBanner(`Restored "${task.title}" back to your workspace.`);
      await loadTrash();
      onRestored?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to restore task");
    } finally {
      setBusy(false);
    }
  };

  const handleRestoreOccurrence = async (occ: TrashedOccurrenceItem) => {
    setBusy(true);
    setError("");
    try {
      await trashApi.restoreOccurrence(occ.id);
      setBanner(`Restored occurrence (${occ.scheduled_date}) for "${occ.task_title}".`);
      await loadTrash();
      onRestored?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to restore occurrence");
    } finally {
      setBusy(false);
    }
  };

  const handlePermanentDelete = async (task: TrashedTaskItem) => {
    const ok = window.confirm(
      `Permanently delete "${task.title}"?\n\nThis cannot be undone and removes all associated subtasks, reminders, and history.`
    );
    if (!ok) return;

    setBusy(true);
    setError("");
    try {
      await trashApi.permanentDelete(task.id);
      setBanner(`Permanently deleted "${task.title}".`);
      await loadTrash();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete permanently");
    } finally {
      setBusy(false);
    }
  };

  const handleBulkRestore = async () => {
    if (selectedIds.length === 0) return;
    setBusy(true);
    try {
      const res = await trashApi.bulkRestore(selectedIds);
      setBanner(`Restored ${res.restored_count} task(s).`);
      await loadTrash();
      onRestored?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk restore failed");
    } finally {
      setBusy(false);
    }
  };

  const handleBulkDelete = async () => {
    if (selectedIds.length === 0) return;
    const ok = window.confirm(
      `Permanently delete ${selectedIds.length} selected task(s)? This cannot be undone.`
    );
    if (!ok) return;

    setBusy(true);
    try {
      const res = await trashApi.bulkDelete(selectedIds);
      setBanner(`Permanently deleted ${res.deleted_count} task(s).`);
      await loadTrash();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk permanent delete failed");
    } finally {
      setBusy(false);
    }
  };

  const handleEmptyTrash = async () => {
    const total = tasks.length + occurrences.length;
    if (total === 0) return;
    const ok = window.confirm(
      `Empty Trash permanently?\n\nAll ${total} item(s) in Trash will be erased forever and cannot be recovered.`
    );
    if (!ok) return;

    setBusy(true);
    try {
      await trashApi.emptyTrash();
      setBanner("Trash emptied permanently.");
      await loadTrash();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to empty Trash");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="trash-view" aria-label="Trash and Restore">
      <div className="trash-header">
        <div>
          <h2 className="trash-title" style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <TrashIcon size={22} />
            <span>Trash &amp; Recovery</span>
          </h2>
          <p className="trash-subtitle">
            Deleted tasks are retained for 30 days before permanent removal. Restore anytime or erase permanently.
          </p>
        </div>

        {(tasks.length > 0 || occurrences.length > 0) && (
          <button
            type="button"
            className="trash-btn trash-btn-danger"
            onClick={handleEmptyTrash}
            disabled={busy}
          >
            Empty Trash
          </button>
        )}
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

      <div className="trash-controls">
        <input
          type="search"
          className="trash-search"
          placeholder="Search deleted tasks..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          aria-label="Search Trash"
        />
        {tasks.length > 0 && (
          <button type="button" className="trash-btn" onClick={handleSelectAll}>
            {selectedIds.length === tasks.length ? "Clear Selection" : `Select All (${tasks.length})`}
          </button>
        )}
      </div>

      {selectedIds.length > 0 && (
        <div className="trash-bulk-bar">
          <strong>{selectedIds.length} task(s) selected</strong>
          <div className="trash-card-actions">
            <button
              type="button"
              className="trash-btn trash-btn-restore"
              onClick={handleBulkRestore}
              disabled={busy}
            >
              Restore Selected
            </button>
            <button
              type="button"
              className="trash-btn trash-btn-danger"
              onClick={handleBulkDelete}
              disabled={busy}
            >
              Delete Forever
            </button>
          </div>
        </div>
      )}

      {loading ? (
        <p>Loading Trash...</p>
      ) : tasks.length === 0 && occurrences.length === 0 ? (
        <div className="trash-empty">
          <h3>Trash is empty</h3>
          <p>Tasks you delete appear here for 30 days so you never lose important work by accident.</p>
        </div>
      ) : (
        <div className="trash-list">
          {tasks.map((t) => (
            <div key={t.id} className="trash-card">
              <div className="trash-card-left">
                <input
                  type="checkbox"
                  checked={selectedIds.includes(t.id)}
                  onChange={() => toggleSelect(t.id)}
                  aria-label={`Select ${t.title}`}
                  style={{ marginTop: "4px" }}
                />
                <div>
                  <h3 className="trash-card-title" style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                    {t.is_recurring && <RepeatIcon size={15} />}
                    <span>{t.title}</span>
                  </h3>
                  <div className="trash-card-meta">
                    <span>Deleted: {new Date(t.deleted_at + "Z").toLocaleString()}</span>
                    {t.purge_after && (
                      <span className="trash-expiry-pill">
                        Eligible for purge in {t.days_remaining} day{t.days_remaining === 1 ? "" : "s"} ({t.purge_after.slice(0, 10)})
                      </span>
                    )}
                    {t.subtask_count > 0 && <span>{t.subtask_count} subtask(s)</span>}
                    {t.tag_count > 0 && <span>{t.tag_count} tag(s)</span>}
                    {t.recurrence_label && <span>{t.recurrence_label}</span>}
                  </div>
                </div>
              </div>

              <div className="trash-card-actions">
                <button
                  type="button"
                  className="trash-btn trash-btn-restore"
                  onClick={() => handleRestore(t)}
                  disabled={busy}
                >
                  Restore
                </button>
                <button
                  type="button"
                  className="trash-btn trash-btn-danger"
                  onClick={() => handlePermanentDelete(t)}
                  disabled={busy}
                >
                  Delete Forever
                </button>
              </div>
            </div>
          ))}

          {occurrences.map((occ) => (
            <div key={`occ-${occ.id}`} className="trash-card">
              <div className="trash-card-left">
                <div>
                  <h3 className="trash-card-title" style={{ display: "flex", alignItems: "center", gap: "6px" }}>
                    <RepeatIcon size={15} />
                    <span>Single Occurrence: {occ.task_title} ({occ.scheduled_date})</span>
                  </h3>
                  <div className="trash-card-meta">
                    <span>Deleted: {new Date(occ.deleted_at + "Z").toLocaleString()}</span>
                  </div>
                </div>
              </div>
              <div className="trash-card-actions">
                <button
                  type="button"
                  className="trash-btn trash-btn-restore"
                  onClick={() => handleRestoreOccurrence(occ)}
                  disabled={busy}
                >
                  Restore Occurrence
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
