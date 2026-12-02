import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getStoredToken } from "../authAPI";
import { reviewApi, ReviewApiError } from "../reviewAPI";
import type { ReviewItem, ReviewTarget, ReviewTargetType } from "../types/review";

const MAX_BATCH_SIZE = 50;
const VALID_TARGET_TYPES = new Set<ReviewTargetType>([
  "task",
  "occurrence",
  "assignment",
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

export function getReviewTargetKey(target: ReviewTarget): string {
  return `${target.target_type}:${target.target_id}`;
}

function isValidTarget(target: unknown): target is ReviewTarget {
  if (!target || typeof target !== "object") {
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
  const accountScope = `${String(options?.accountKey ?? "")}::${getStoredToken() ?? ""}`;

  const { uniqueTargets, stableKey } = useMemo(
    () => normalizeAndDeduplicateTargets(targets),
    [targets]
  );

  const [statuses, setStatuses] = useState<ReviewStatusMap>({});
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshSeq, setRefreshSeq] = useState<number>(0);

  const latestTargetsRef = useRef<ReviewTarget[]>(uniqueTargets);
  latestTargetsRef.current = uniqueTargets;

  const requestEpochRef = useRef<number>(0);
  const abortControllerRef = useRef<AbortController | null>(null);
  const prevAccountScopeRef = useRef<string>(accountScope);

  // Immediately wipe cached review state when switching/logging out accounts
  useEffect(() => {
    if (prevAccountScopeRef.current !== accountScope) {
      prevAccountScopeRef.current = accountScope;
      abortControllerRef.current?.abort();
      abortControllerRef.current = null;
      requestEpochRef.current += 1;
      setStatuses({});
      setError(null);
      setLoading(false);
    }
  }, [accountScope]);

  const refresh = useCallback(() => {
    setRefreshSeq((prev) => prev + 1);
  }, []);

  useEffect(() => {
    abortControllerRef.current?.abort();
    abortControllerRef.current = null;
    requestEpochRef.current += 1;
    const activeEpoch = requestEpochRef.current;

    const currentTargets = latestTargetsRef.current;
    if (!enabled || !stableKey || currentTargets.length === 0) {
      setLoading(false);
      setError(null);
      setStatuses((prev) => (Object.keys(prev).length === 0 ? prev : {}));
      return;
    }

    const controller = new AbortController();
    abortControllerRef.current = controller;
    setLoading(true);
    setError(null);

    const batches = chunkTargets(currentTargets, MAX_BATCH_SIZE);

    Promise.allSettled(
      batches.map((batch) => reviewApi.getStatuses(batch, controller.signal))
    ).then((results) => {
      if (
        controller.signal.aborted ||
        requestEpochRef.current !== activeEpoch
      ) {
        return;
      }

      const nextMap: ReviewStatusMap = {};
      let firstError: string | null = null;

      results.forEach((result, batchIdx) => {
        const batchTargets = batches[batchIdx];
        const expectedKeys = new Set(batchTargets.map(getReviewTargetKey));

        if (result.status === "fulfilled") {
          for (const entry of result.value.items) {
            if (!isValidTarget(entry) || !("latest" in entry)) {
              continue;
            }
            const key = getReviewTargetKey(entry);
            if (expectedKeys.has(key)) {
              // Preserve explicit null (confirmed no submission) vs ReviewItem;
              // any target omitted by the server stays undefined (unknown).
              nextMap[key] = entry.latest ?? null;
            }
          }
        } else if (!isAbortError(result.reason)) {
          // Failed batches must NOT set keys to null; leaving them omitted preserves undefined.
          if (firstError === null) {
            firstError = extractReadableError(result.reason);
          }
        }
      });

      setStatuses(nextMap);
      setError(firstError);
      setLoading(false);
    });

    return () => {
      controller.abort();
      if (abortControllerRef.current === controller) {
        abortControllerRef.current = null;
      }
      requestEpochRef.current += 1;
    };
  }, [enabled, stableKey, accountScope, refreshSeq]);

  const getStatus = useCallback(
    (target: ReviewTarget): ReviewItem | null | undefined => {
      if (!isValidTarget(target)) {
        return undefined;
      }
      return statuses[getReviewTargetKey(target)];
    },
    [statuses]
  );

  return {
    statuses,
    loading,
    error,
    refresh,
    getStatus,
  };
}
