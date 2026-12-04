import { useState, useEffect, useRef, useCallback } from "react";
import { getStoredToken } from "../authAPI";
import { notificationApi, reminderApi } from "../productivityAPI";
import type { Notification } from "../types/productivity";
import {
  isReviewNotificationType,
  parseReviewNotificationDestination,
} from "../utils/reviewNavigation";
import "./NotificationBell.css";

interface NotificationBellProps {
  onNotificationClick?: (task_id?: number | null) => void;
  onReviewNotificationClick?: (notification: Notification) => void;
  userRole?: string | null;
  accountKey?: string | number | null;
}

export default function NotificationBell({
  onNotificationClick,
  onReviewNotificationClick,
  userRole,
  accountKey,
}: NotificationBellProps) {
  const storedToken = getStoredToken();
  const notifScope = `${accountKey === undefined || accountKey === null ? "" : String(accountKey)}::${userRole ?? ""}::${storedToken ?? ""}`;
  const [open, setOpen] = useState(false);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState<number>(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>("");
  const dropdownRef = useRef<HTMLDivElement>(null);
  const fetchEpochRef = useRef(0);

  // Clear cached notifications and close panel cleanly on account switch or logout
  useEffect(() => {
    fetchEpochRef.current += 1;
    setOpen(false);
    setNotifications([]);
    setUnreadCount(0);
    setError("");
  }, [notifScope]);

  // Fetch notifications and unread count (+ safe catch-up & open-tab browser alert)
  const fetchNotifications = useCallback(async () => {
    if (accountKey === null) {
      return;
    }
    const requestEpoch = fetchEpochRef.current;
    try {
      // First process any due reminders into notifications
      try {
        const res = await reminderApi.processDue();
        if (fetchEpochRef.current !== requestEpoch) return;
        if (
          res?.triggered_notifications &&
          res.triggered_notifications.length > 0
        ) {
          window.dispatchEvent(
            new CustomEvent("planova:notifications-updated", {
              detail: res.triggered_notifications,
            })
          );
          if (
            typeof window !== "undefined" &&
            "Notification" in window &&
            window.Notification.permission === "granted" &&
            localStorage.getItem("planova_browser_notif") === "true"
          ) {
            for (const item of res.triggered_notifications) {
              new window.Notification(item.title, { body: item.message });
            }
          }
        }
      } catch {
        // Non-blocking if reminder processing fails
      }

      const [items, count] = await Promise.all([
        notificationApi.getAll(),
        notificationApi.getUnreadCount(),
      ]);
      if (fetchEpochRef.current !== requestEpoch) return;
      setNotifications(items);
      setUnreadCount(count);
      setError("");
    } catch (err) {
      if (fetchEpochRef.current !== requestEpoch) return;
      console.error("Failed to load notifications:", err);
    }
  }, [accountKey]);

  // Poll notifications periodically (every 15s), on mount, window focus, visibility change, and reminder updates
  useEffect(() => {
    fetchNotifications();
    const interval = setInterval(fetchNotifications, 15000);
    const onFocusOrVisible = () => {
      if (document.visibilityState === "visible") {
        fetchNotifications();
      }
    };
    const onRemindersChanged = () => {
      fetchNotifications();
    };
    window.addEventListener("focus", onFocusOrVisible);
    document.addEventListener("visibilitychange", onFocusOrVisible);
    window.addEventListener("planova:reminders-changed", onRemindersChanged);
    return () => {
      clearInterval(interval);
      window.removeEventListener("focus", onFocusOrVisible);
      document.removeEventListener("visibilitychange", onFocusOrVisible);
      window.removeEventListener("planova:reminders-changed", onRemindersChanged);
    };
  }, [fetchNotifications]);

  // Close dropdown on outside click
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    if (open) {
      document.addEventListener("mousedown", handleClickOutside);
    }
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, [open]);

  // Toggle dropdown
  const handleToggle = () => {
    setOpen((prev) => {
      const next = !prev;
      if (next) {
        fetchNotifications();
      }
      return next;
    });
  };

  // Mark single as read
  const handleMarkRead = async (id: number, e?: React.MouseEvent) => {
    e?.stopPropagation();
    try {
      const updated = await notificationApi.markRead(id);
      setNotifications((prev) => prev.map((n) => (n.id === id ? updated : n)));
      setUnreadCount((c) => Math.max(0, c - 1));
    } catch (err) {
      console.error("Failed to mark notification as read:", err);
    }
  };

  // Mark all as read
  const handleMarkAllRead = async () => {
    try {
      setLoading(true);
      await notificationApi.markAllRead();
      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })));
      setUnreadCount(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to mark all as read");
    } finally {
      setLoading(false);
    }
  };

  const handleSnoozeFromNotif = async (
    notif: Notification,
    minutes: number,
    e: React.MouseEvent
  ) => {
    e.stopPropagation();
    if (!notif.reminder_id) return;
    try {
      await reminderApi.snooze(notif.reminder_id, minutes);
      if (!notif.is_read) {
        await handleMarkRead(notif.id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to snooze reminder");
    }
  };

  const handleActivateNotification = (notif: Notification) => {
    if (!notif.is_read) {
      handleMarkRead(notif.id);
    }

    if (isReviewNotificationType(notif.type)) {
      if (
        onReviewNotificationClick &&
        parseReviewNotificationDestination(notif, { userRole }) !== null
      ) {
        onReviewNotificationClick(notif);
        setOpen(false);
      }
      return;
    }

    if (notif.task_id && onNotificationClick) {
      onNotificationClick(notif.task_id);
      setOpen(false);
    }
  };

  const handleNotificationKeyDown = (
    notif: Notification,
    e: React.KeyboardEvent<HTMLDivElement>
  ) => {
    if (
      e.target !== e.currentTarget &&
      (e.target as HTMLElement).closest("button")
    ) {
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      handleActivateNotification(notif);
    }
  };

  // Format relative time
  const formatTimeAgo = (dateStr: string) => {
    try {
      const date = new Date(dateStr);
      const diffMs = Date.now() - date.getTime();
      const diffMins = Math.floor(diffMs / 60000);
      if (diffMins < 1) return "Just now";
      if (diffMins < 60) return `${diffMins}m ago`;
      const diffHours = Math.floor(diffMins / 60);
      if (diffHours < 24) return `${diffHours}h ago`;
      const diffDays = Math.floor(diffHours / 24);
      return `${diffDays}d ago`;
    } catch {
      return dateStr.slice(0, 10);
    }
  };

  return (
    <div className="planova-notif-container" ref={dropdownRef}>
      {/* Bell Button */}
      <button
        type="button"
        className={`notif-bell-btn ${open ? "active" : ""}`}
        onClick={handleToggle}
        aria-label={`Notifications (${unreadCount} unread)`}
        aria-expanded={open}
        title="View Notifications"
      >
        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor">
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M14.857 17.082a23.848 23.848 0 005.454-1.31A8.967 8.967 0 0118 9.75v-.7V9A6 6 0 006 9v.75a8.967 8.967 0 01-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 01-5.714 0m5.714 0a3 3 0 11-5.714 0"
          />
        </svg>

        {unreadCount > 0 && (
          <span className="notif-badge" aria-hidden="true">
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {/* Notifications Dropdown Panel */}
      {open && (
        <div className="notif-dropdown" role="region" aria-label="Notifications panel">
          <div className="notif-header">
            <div className="notif-header-title">
              <h3>Notifications</h3>
              {unreadCount > 0 && (
                <span className="notif-unread-pill">{unreadCount} new</span>
              )}
            </div>
            {unreadCount > 0 && (
              <button
                type="button"
                className="notif-mark-all-btn"
                onClick={handleMarkAllRead}
                disabled={loading}
              >
                Mark all read
              </button>
            )}
          </div>

          {error && <div className="notif-error">{error}</div>}

          <div className="notif-list">
            {notifications.length === 0 ? (
              <div className="notif-empty">
                <div className="notif-empty-icon" aria-hidden="true">
                  <svg fill="none" viewBox="0 0 24 24" strokeWidth="1.5" stroke="currentColor">
                    <path
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
                    />
                  </svg>
                </div>
                <p className="notif-empty-text">No notifications</p>
                <span className="notif-empty-sub">You're completely caught up!</span>
              </div>
            ) : (
              notifications.map((notif) => (
                <div
                  key={notif.id}
                  className={`notif-item ${notif.is_read ? "is-read" : "is-unread"}`}
                  onClick={() => handleActivateNotification(notif)}
                  onKeyDown={(e) => handleNotificationKeyDown(notif, e)}
                  role="button"
                  tabIndex={0}
                >
                  <div className="notif-item-icon" aria-hidden="true">
                    {notif.type === "reminder" ? (
                      <span className="notif-type-icon reminder" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "var(--primary, #6366f1)" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M12 6v6h4.5m4.5 0a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                      </span>
                    ) : notif.type === "due_soon" ? (
                      <span className="notif-type-icon due" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "#d97706" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376c-.866 1.5.217 3.374 1.948 3.374h14.71c1.73 0 2.813-1.874 1.948-3.374L13.949 3.378c-.866-1.5-3.032-1.5-3.898 0L2.697 16.126zM12 15.75h.007v.008H12v-.008z" />
                        </svg>
                      </span>
                    ) : notif.type === "review_submitted" ? (
                      <span className="notif-type-icon review" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "var(--primary, #4f46e5)" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                        </svg>
                      </span>
                    ) : notif.type === "review_approved" ? (
                      <span className="notif-type-icon review-approved" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "var(--success-text, #065f46)" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75L11.25 15 15 9.75M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                      </span>
                    ) : notif.type === "review_changes_requested" ? (
                      <span className="notif-type-icon review-changes" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "var(--warning-text, #92400e)" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
                        </svg>
                      </span>
                    ) : notif.type === "review_rejected" ? (
                      <span className="notif-type-icon review-rejected" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "var(--danger-text, #991b1b)" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M9.75 9.75l4.5 4.5m0-4.5l-4.5 4.5M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                        </svg>
                      </span>
                    ) : (
                      <span className="notif-type-icon general" style={{ display: "inline-flex", alignItems: "center" }}>
                        <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "18px", height: "18px", color: "#64748b" }}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M14.857 17.082a23.848 23.848 0 005.454-1.31A8.967 8.967 0 0118 9.75v-.7V9A6 6 0 006 9v.75a8.967 8.967 0 01-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 01-5.714 0m5.714 0a3 3 0 11-5.714 0" />
                        </svg>
                      </span>
                    )}
                  </div>

                  <div className="notif-item-content">
                    <div className="notif-item-top">
                      <h4 className="notif-item-title">{notif.title}</h4>
                      <span className="notif-item-time">{formatTimeAgo(notif.created_at)}</span>
                    </div>
                    <p className="notif-item-msg">{notif.message}</p>
                    {notif.reminder_id && (
                      <div
                        style={{ display: "flex", gap: "5px", flexWrap: "wrap", marginTop: "6px" }}
                        onClick={(e) => e.stopPropagation()}
                      >
                        {[5, 15, 30, 60].map((mins) => (
                          <button
                            key={mins}
                            type="button"
                            onClick={(e) => handleSnoozeFromNotif(notif, mins, e)}
                            style={{
                              padding: "2px 7px",
                              fontSize: "0.7rem",
                              fontWeight: 600,
                              borderRadius: "6px",
                              border: "1px solid var(--border, #cbd5e1)",
                              background: "var(--surface, #ffffff)",
                              color: "var(--text, #334155)",
                              cursor: "pointer",
                            }}
                          >
                            Snooze {mins === 60 ? "1h" : `${mins}m`}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {!notif.is_read && (
                    <button
                      type="button"
                      className="notif-read-dot-btn"
                      title="Mark as read"
                      onClick={(e) => handleMarkRead(notif.id, e)}
                      aria-label="Mark as read"
                    >
                      <span className="notif-dot" />
                    </button>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
