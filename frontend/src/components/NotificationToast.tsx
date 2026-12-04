import { useState, useEffect, useRef } from "react";
import { getStoredToken } from "../authAPI";
import { notificationApi } from "../productivityAPI";
import type { Notification } from "../types/productivity";
import {
  isReviewNotificationType,
  parseReviewNotificationDestination,
} from "../utils/reviewNavigation";
import "./NotificationToast.css";

interface NotificationToastProps {
  onNavigateToTask?: (taskId?: number | null, assignmentId?: number | null) => void;
  onReviewNotificationClick?: (notification: Notification) => void;
  userRole?: string | null;
  accountKey?: string | number | null;
}

export default function NotificationToast({
  onNavigateToTask,
  onReviewNotificationClick,
  userRole,
  accountKey,
}: NotificationToastProps) {
  const storedToken = getStoredToken();
  const toastScope = `${accountKey === undefined || accountKey === null ? "" : String(accountKey)}::${userRole ?? ""}::${storedToken ?? ""}`;
  const [activeToasts, setActiveToasts] = useState<Notification[]>([]);
  const seenIdsRef = useRef<Set<number>>(new Set());
  const isInitialMount = useRef(true);
  const toastEpochRef = useRef(0);

  // Reset active toasts and seen tracking on account switch or logout
  useEffect(() => {
    toastEpochRef.current += 1;
    seenIdsRef.current.clear();
    isInitialMount.current = true;
    setActiveToasts([]);
  }, [toastScope]);

  // Poll notifications
  useEffect(() => {
    if (accountKey === null) {
      return;
    }
    let isSubscribed = true;
    const activeEpoch = toastEpochRef.current;

    const checkNewNotifications = async () => {
      try {
        const notifications = await notificationApi.getAll();
        if (!isSubscribed || toastEpochRef.current !== activeEpoch) return;

        // On first mount, mark all current notifications as already seen so we don't spam toasts
        if (isInitialMount.current) {
          notifications.forEach((n) => seenIdsRef.current.add(n.id));
          isInitialMount.current = false;
          return;
        }

        // Find genuinely new unread notifications
        const brandNew = notifications.filter(
          (n) => !n.is_read && !seenIdsRef.current.has(n.id)
        );

        if (brandNew.length > 0) {
          brandNew.forEach((n) => seenIdsRef.current.add(n.id));
          // Take up to 2 most recent new toasts
          setActiveToasts((prev) => [...prev, ...brandNew.slice(0, 2)]);
        }
      } catch {
        // Silently ignore network polling failures
      }
    };

    checkNewNotifications();
    const interval = setInterval(checkNewNotifications, 6000);
    const onTriggeredNotifications = (e: Event) => {
      if (!isSubscribed || toastEpochRef.current !== activeEpoch) return;
      const triggered = (e as CustomEvent<Notification[]>).detail;
      if (Array.isArray(triggered) && triggered.length > 0) {
        const fresh = triggered.filter((n) => !seenIdsRef.current.has(n.id));
        if (fresh.length > 0) {
          fresh.forEach((n) => seenIdsRef.current.add(n.id));
          setActiveToasts((prev) => [...prev, ...fresh.slice(0, 2)]);
        }
      } else {
        checkNewNotifications();
      }
    };
    window.addEventListener("planova:notifications-updated", onTriggeredNotifications);
    return () => {
      isSubscribed = false;
      clearInterval(interval);
      window.removeEventListener("planova:notifications-updated", onTriggeredNotifications);
    };
  }, [toastScope, accountKey]);

  // Auto-dismiss toasts after 6 seconds
  useEffect(() => {
    if (activeToasts.length === 0) return;
    const timer = setTimeout(() => {
      setActiveToasts((prev) => prev.slice(1));
    }, 6000);
    return () => clearTimeout(timer);
  }, [activeToasts]);

  const handleDismiss = (id: number) => {
    setActiveToasts((prev) => prev.filter((t) => t.id !== id));
  };

  const canNavigateToast = (notif: Notification): boolean => {
    if (isReviewNotificationType(notif.type)) {
      return (
        Boolean(onReviewNotificationClick) &&
        parseReviewNotificationDestination(notif, { userRole }) !== null
      );
    }
    return Boolean(notif.assignment_id || notif.task_id);
  };

  const handleToastAction = (
    notif: Notification,
    e?: React.MouseEvent<HTMLButtonElement>
  ) => {
    e?.stopPropagation();
    // Mark as read
    notificationApi.markRead(notif.id).catch(() => {});
    handleDismiss(notif.id);

    if (isReviewNotificationType(notif.type)) {
      if (
        onReviewNotificationClick &&
        parseReviewNotificationDestination(notif, { userRole }) !== null
      ) {
        onReviewNotificationClick(notif);
      }
      return;
    }

    if (onNavigateToTask) {
      onNavigateToTask(notif.task_id, notif.assignment_id);
    }
  };

  if (activeToasts.length === 0) return null;

  return (
    <div className="planova-toast-container" aria-live="polite" aria-atomic="true">
      {activeToasts.map((toast) => (
        <div key={toast.id} className="planova-toast-item" role="alert">
          <div className="planova-toast-icon" aria-hidden="true">
            <svg fill="none" viewBox="0 0 24 24" strokeWidth="2" stroke="currentColor" style={{ width: "20px", height: "20px" }}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M14.857 17.082a23.848 23.848 0 005.454-1.31A8.967 8.967 0 0118 9.75v-.7V9A6 6 0 006 9v.75a8.967 8.967 0 01-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 01-5.714 0m5.714 0a3 3 0 11-5.714 0" />
            </svg>
          </div>

          <div className="planova-toast-content">
            <h5 className="planova-toast-title">
              {toast.title}
            </h5>
            <p className="planova-toast-msg">{toast.message}</p>

            <div className="planova-toast-actions">
              {canNavigateToast(toast) && (
                <button
                  type="button"
                  className="planova-toast-btn-action"
                  onClick={(e) => handleToastAction(toast, e)}
                >
                  View Details
                </button>
              )}
            </div>
          </div>

          <button
            type="button"
            className="planova-toast-close"
            onClick={(e) => {
              e.stopPropagation();
              handleDismiss(toast.id);
            }}
            aria-label="Dismiss toast"
          >
            ✕
          </button>
        </div>
      ))}
    </div>
  );
}
