import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getStoredToken } from "../authAPI";
import { reviewApi, ReviewApiError } from "../reviewAPI";
import type {
  ReviewItem,
  ReviewStatus,
  ReviewTarget,
  ReviewTargetType,
} from "../types/review";

const MAX_BATCH_SIZE = 50;
const EMPTY_STATUS_MAP: ReviewStatusMap = Object.freeze({});
const VALID_TARGET_TYPES = new Set<ReviewTargetType>([
  "task",
  "occurrence",
  "assignment",
]);
const VALID_REVIEW_STATUSES = new Set<ReviewStatus>([
  "pending_review",
  "approved",
  "changes_requested",
  "rejected",
]);

export type ReviewStatusMap = Record<string, ReviewItem | null | undefined>;

export interface UseReviewStatusesOptions {
  enabled?: boolean;
  accountKey?: string | number | null;
}

export interface UseReviewStatusesResult {
  statuses: ReviewStatusMap;
  loading: boolean;
  error: string | null;
  refresh: () => void;
  getStatus: (target: ReviewTarget) => ReviewItem | null | undefined;
}

interface ScopedReviewStatusState {
  accountScope: string;
  stableKey: string;
  map: ReviewStatusMap;
}

interface ScopedErrorState {
  accountScope: string;
  stableKey: string;
  message: string | null;
}

export function getReviewTargetKey(target: ReviewTarget): string {
  return `${target.target_type}:${target.target_id}`;
}

function isValidTarget(target: unknown): target is ReviewTarget {
  if (!target || typeof target !== "object" || Array.isArray(target)) {
    return false;
  }
  const candidate = target as Partial<ReviewTarget>;
  return (
    typeof candidate.target_type === "string" &&
    VALID_TARGET_TYPES.has(candidate.target_type as ReviewTargetType) &&
    typeof candidate.target_id === "number" &&
    Number.isSafeInteger(candidate.target_id) &&
    candidate.target_id > 0
  );
}

function isValidReviewItemForTarget(
  value: unknown,
  expectedTarget: ReviewTarget
): value is ReviewItem {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  const item = value as Partial<ReviewItem>;
  return (
    typeof item.id === "number" &&
    Number.isSafeInteger(item.id) &&
    item.id > 0 &&
    item.target_type === expectedTarget.target_type &&
    item.target_id === expectedTarget.target_id &&
    typeof item.submitted_by === "number" &&
    Number.isSafeInteger(item.submitted_by) &&
    item.submitted_by > 0 &&
    typeof item.submitter_name === "string" &&
    item.submitter_name.trim().length > 0 &&
    typeof item.title === "string" &&
    item.title.trim().length > 0 &&
    typeof item.review_status === "string" &&
    VALID_REVIEW_STATUSES.has(item.review_status as ReviewStatus) &&
    typeof item.attempt_number === "number" &&
    Number.isSafeInteger(item.attempt_number) &&
    item.attempt_number > 0 &&
    typeof item.submitted_at === "string" &&
    item.submitted_at.trim().length > 0
  );
}

function normalizeAndDeduplicateTargets(
  targets: readonly ReviewTarget[]
): { uniqueTargets: ReviewTarget[]; stableKey: string } {
  const deduped = new Map<string, ReviewTarget>();

  for (const target of targets) {
    if (!isValidTarget(target)) {
      continue;
    }
    const key = getReviewTargetKey(target);
    if (!deduped.has(key)) {
      deduped.set(key, {
        target_type: target.target_type,
        target_id: target.target_id,
      });
    }
  }

  const uniqueTargets = Array.from(deduped.values()).sort((a, b) => {
    if (a.target_type !== b.target_type) {
      return a.target_type.localeCompare(b.target_type);
    }
    return a.target_id - b.target_id;
  });

  return {
    uniqueTargets,
    stableKey: uniqueTargets.map(getReviewTargetKey).join(","),
  };
}

function chunkTargets(
  targets: readonly ReviewTarget[],
  chunkSize: number
): ReviewTarget[][] {
  const chunks: ReviewTarget[][] = [];
  for (let i = 0; i < targets.length; i += chunkSize) {
    chunks.push(targets.slice(i, i + chunkSize));
  }
  return chunks;
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  );
}

function extractReadableError(err: unknown): string {
  if (err instanceof ReviewApiError || err instanceof Error) {
    return err.message || "Failed to load review statuses.";
  }
  return "Failed to load review statuses.";
}

export function useReviewStatuses(
  targets: readonly ReviewTarget[],
  options?: UseReviewStatusesOptions
): UseReviewStatusesResult {
  const enabled = options?.enabled ?? true;
  const accountKeyProp = options?.accountKey;
  const storedToken = getStoredToken();

  const hadTokenRef = useRef<boolean>(Boolean(storedToken));
  if (storedToken) {
    hadTokenRef.current = true;
  }

  // Logout is detected synchronously if accountKey === null or a previously present token was removed
  const isLoggedOut =
    accountKeyProp === null || (hadTokenRef.current && !storedToken);

  const normalizedAccountKey =
    accountKeyProp === undefined || accountKeyProp === null
      ? ""
      : String(accountKeyProp);
  const accountScope = `${normalizedAccountKey}::${storedToken ?? ""}`;

  const { uniqueTargets, stableKey } = useMemo(
    () => normalizeAndDeduplicateTargets(targets),
    [targets]
  );

  const isActiveScope = enabled && !isLoggedOut && Boolean(stableKey);

  const [statusState, setStatusState] = useState<ScopedReviewStatusState>({
    accountScope,
    stableKey,
    map: EMPTY_STATUS_MAP,
  });
  const [loading, setLoading] = useState<boolean>(false);
  const [errorState, setErrorState] = useState<ScopedErrorState>({
    accountScope,
    stableKey,
    message: null,
  });
  const [refreshSeq, setRefreshSeq] = useState<number>(0);

  const latestTargetsRef = useRef<ReviewTarget[]>(uniqueTargets);
  latestTargetsRef.current = uniqueTargets;
  const activeScopeRef = useRef<string>(accountScope);
  activeScopeRef.current = accountScope;
  const activeKeyRef = useRef<string>(stableKey);
  activeKeyRef.current = stableKey;
  const activeSessionRef = useRef<boolean>(isActiveScope);
  activeSessionRef.current = isActiveScope;

  const requestEpochRef = useRef<number>(0);
  const abortControllerRef = useRef<AbortController | null>(null);

  const refresh = useCallback(() => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    requestEpochRef.current += 1;
    setStatusState({
      accountScope: activeScopeRef.current,
      stableKey: activeKeyRef.current,
      map: EMPTY_STATUS_MAP,
    });
    setErrorState({
      accountScope: activeScopeRef.current,
      stableKey: activeKeyRef.current,
      message: null,
    });
    setRefreshSeq((prev) => prev + 1);
  }, []);

  useEffect(() => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    requestEpochRef.current += 1;
    const activeEpoch = requestEpochRef.current;

    const currentTargets = latestTargetsRef.current;
    if (!isActiveScope || currentTargets.length === 0) {
      setLoading(false);
      setErrorState({ accountScope, stableKey, message: null });
      setStatusState({ accountScope, stableKey, map: EMPTY_STATUS_MAP });
      return;
    }

    const controller = new AbortController();
    abortControllerRef.current = controller;
    setLoading(true);
    setErrorState({ accountScope, stableKey, message: null });
    setStatusState({ accountScope, stableKey, map: EMPTY_STATUS_MAP });

    const batches = chunkTargets(currentTargets, MAX_BATCH_SIZE);

    Promise.allSettled(
      batches.map((batch) => reviewApi.getStatuses(batch, controller.signal))
    ).then((results) => {
      if (
        controller.signal.aborted ||
        requestEpochRef.current !== activeEpoch ||
        !activeSessionRef.current ||
        activeScopeRef.current !== accountScope ||
        activeKeyRef.current !== stableKey
      ) {
        return;
      }

      const nextMap: ReviewStatusMap = {};
      let firstError: string | null = null;

      results.forEach((result, batchIdx) => {
        const batchTargets = batches[batchIdx];
        const expectedKeys = new Set(batchTargets.map(getReviewTargetKey));

        if (result.status === "fulfilled") {
          const items = result.value?.items;
          if (!Array.isArray(items)) {
            if (firstError === null) {
              firstError = "Invalid response format from review status service.";
            }
            return;
          }

          for (const entry of items) {
            if (
              !isValidTarget(entry) ||
              !Object.prototype.hasOwnProperty.call(entry, "latest")
            ) {
              continue;
            }
            const key = getReviewTargetKey(entry);
            if (!expectedKeys.has(key)) {
              continue;
            }

            // Only an explicit `null` confirms no existing submission;
            // malformed or target-mismatched entries stay `undefined` (unknown).
            if (entry.latest === null) {
              nextMap[key] = null;
            } else if (isValidReviewItemForTarget(entry.latest, entry)) {
              nextMap[key] = entry.latest;
            } else if (firstError === null) {
              firstError = "Received malformed review status data.";
            }
          }
        } else if (!isAbortError(result.reason)) {
          // Failed batches leave their target keys omitted (`undefined`).
          if (firstError === null) {
            firstError = extractReadableError(result.reason);
          }
        }
      });

      setStatusState({
        accountScope,
        stableKey,
        map: nextMap,
      });
      setErrorState({
        accountScope,
        stableKey,
        message: firstError,
      });
      setLoading(false);
    });

    return () => {
      controller.abort();
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      requestEpochRef.current += 1;
    };
  }, [isActiveScope, stableKey, accountScope, refreshSeq]);

  // Mask stale previous-account, logged-out, disabled, or scope-mismatched statuses synchronously on render
  const visibleStatuses: ReviewStatusMap =
    isActiveScope &&
    statusState.accountScope === accountScope &&
    statusState.stableKey === stableKey
      ? statusState.map
      : EMPTY_STATUS_MAP;

  const visibleLoading = isActiveScope ? loading : false;
  const visibleError =
    isActiveScope &&
    errorState.accountScope === accountScope &&
    errorState.stableKey === stableKey
      ? errorState.message
      : null;

  const getStatus = useCallback(
    (target: ReviewTarget): ReviewItem | null | undefined => {
      if (!isValidTarget(target)) {
        return undefined;
      }
      return visibleStatuses[getReviewTargetKey(target)];
    },
    [visibleStatuses]
  );

  return {
    statuses: visibleStatuses,
    loading: visibleLoading,
    error: visibleError,
    refresh,
    getStatus,
  };
}
