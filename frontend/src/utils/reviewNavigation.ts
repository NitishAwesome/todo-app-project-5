import type { Notification } from "../types/productivity";
import type { ReviewTarget, ReviewTargetType } from "../types/review";

export type ReviewNotificationType =
  | "review_submitted"
  | "review_approved"
  | "review_changes_requested"
  | "review_rejected";

export type ReviewNavigationDestination =
  | {
      tab: "admin-reviews";
      initialReviewId: number;
    }
  | {
      tab: "my-reviews";
      initialTarget: ReviewTarget;
    };

export interface ParseReviewNavigationOptions {
  userRole?: string | null;
}

export const REVIEW_NOTIFICATION_TYPES: readonly ReviewNotificationType[] = [
  "review_submitted",
  "review_approved",
  "review_changes_requested",
  "review_rejected",
] as const;

const REVIEW_DECISION_TYPES = new Set<string>([
  "review_approved",
  "review_changes_requested",
  "review_rejected",
]);

const VALID_TARGET_TYPES = new Set<ReviewTargetType>([
  "task",
  "occurrence",
  "assignment",
]);

const POSITIVE_INT_RE = /^[1-9]\d*$/;
const CONTROL_CHAR_RE = /[\x00-\x1f\x7f]/;

export function isReviewNotificationType(
  type: unknown
): type is ReviewNotificationType {
  return (
    typeof type === "string" &&
    (REVIEW_NOTIFICATION_TYPES as readonly string[]).includes(type)
  );
}

function parsePositiveSafeInt(raw: string | undefined): number | null {
  if (!raw || !POSITIVE_INT_RE.test(raw)) {
    return null;
  }
  const parsed = Number(raw);
  if (!Number.isSafeInteger(parsed) || parsed <= 0) {
    return null;
  }
  return parsed;
}

function parseStrictQueryPairs(queryString: string): Map<string, string> | null {
  if (!queryString) {
    return null;
  }

  const segments = queryString.split("&");
  const result = new Map<string, string>();

  for (const segment of segments) {
    if (!segment) {
      return null;
    }
    const eqIndex = segment.indexOf("=");
    if (eqIndex <= 0) {
      return null;
    }
    const rawKey = segment.slice(0, eqIndex);
    const rawValue = segment.slice(eqIndex + 1);

    let key: string;
    let value: string;
    try {
      key = decodeURIComponent(rawKey.replace(/\+/g, " "));
      value = decodeURIComponent(rawValue.replace(/\+/g, " "));
    } catch {
      return null;
    }

    if (!key || !value || CONTROL_CHAR_RE.test(key) || CONTROL_CHAR_RE.test(value)) {
      return null;
    }

    // Reject duplicate keys so conflicting parameters cannot override each other
    if (result.has(key)) {
      return null;
    }

    result.set(key, value);
  }

  return result;
}

function hasExactKeys(map: Map<string, string>, expected: readonly string[]): boolean {
  if (map.size !== expected.length) {
    return false;
  }
  for (const key of expected) {
    if (!map.has(key)) {
      return false;
    }
  }
  return true;
}

export function parseReviewActionUrl(
  actionUrl: unknown,
  notificationType: unknown,
  options?: ParseReviewNavigationOptions
): ReviewNavigationDestination | null {
  if (!isReviewNotificationType(notificationType)) {
    return null;
  }
  if (typeof actionUrl !== "string") {
    return null;
  }
  if (
    !actionUrl ||
    actionUrl !== actionUrl.trim() ||
    CONTROL_CHAR_RE.test(actionUrl) ||
    actionUrl.includes("#") ||
    actionUrl.includes("\\")
  ) {
    return null;
  }

  // Only allow strict relative /app?<query> paths (reject external, protocol-relative, or subpaths)
  if (!actionUrl.startsWith("/app?")) {
    return null;
  }

  const queryString = actionUrl.slice("/app?".length);
  if (queryString.includes("?")) {
    return null;
  }

  const params = parseStrictQueryPairs(queryString);
  if (!params) {
    return null;
  }

  const tab = params.get("tab");
  if (tab === "admin-reviews") {
    if (notificationType !== "review_submitted") {
      return null;
    }
    if (options?.userRole !== "Admin") {
      return null;
    }
    if (!hasExactKeys(params, ["tab", "review_id"])) {
      return null;
    }
    const reviewId = parsePositiveSafeInt(params.get("review_id"));
    if (reviewId === null) {
      return null;
    }
    return {
      tab: "admin-reviews",
      initialReviewId: reviewId,
    };
  }

  if (tab === "my-reviews") {
    if (!REVIEW_DECISION_TYPES.has(notificationType)) {
      return null;
    }
    if (!hasExactKeys(params, ["tab", "target_type", "target_id"])) {
      return null;
    }
    const rawTargetType = params.get("target_type") as ReviewTargetType | undefined;
    if (!rawTargetType || !VALID_TARGET_TYPES.has(rawTargetType)) {
      return null;
    }
    const targetId = parsePositiveSafeInt(params.get("target_id"));
    if (targetId === null) {
      return null;
    }
    return {
      tab: "my-reviews",
      initialTarget: {
        target_type: rawTargetType,
        target_id: targetId,
      },
    };
  }

  return null;
}

export function parseReviewNotificationDestination(
  notification: Pick<Notification, "type" | "action_url"> | null | undefined,
  options?: ParseReviewNavigationOptions
): ReviewNavigationDestination | null {
  if (!notification) {
    return null;
  }
  return parseReviewActionUrl(notification.action_url, notification.type, options);
}
