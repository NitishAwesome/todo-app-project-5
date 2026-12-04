import { getReviewTargetKey } from "../hooks/useReviewStatuses";
import { recurrenceApi } from "../recurrenceAPI";
import { taskApi } from "../taskAPI";
import { teamApi } from "../teamAPI";
import type { TaskAssignment } from "../types/team";
import type { TaskOccurrence } from "../types/recurrence";
import type { ReviewItem, ReviewSnapshot, ReviewTarget } from "../types/review";
import type { Task } from "../types/task";

export type SourceEligibilityStatus =
  | "eligible"
  | "reopened"
  | "incomplete"
  | "deleted"
  | "unavailable"
  | "error";

export interface SourceEligibilityResult {
  eligible: boolean;
  code: SourceEligibilityStatus;
  reason?: string;
}

function getHttpStatus(err: unknown): number | undefined {
  if (err && typeof err === "object" && "status" in err) {
    const val = (err as { status?: unknown }).status;
    return typeof val === "number" ? val : undefined;
  }
  return undefined;
}

function evaluatePersonalTask(task: Task | undefined): SourceEligibilityResult {
  if (!task) {
    return {
      eligible: false,
      code: "deleted",
      reason: "Task was moved to Trash or deleted. Restore and complete it before resubmitting.",
    };
  }
  if (task.is_recurring) {
    return {
      eligible: false,
      code: "unavailable",
      reason: "Recurring parent tasks cannot be submitted directly; submit a completed occurrence instead.",
    };
  }
  if (task.status !== "Completed") {
    return {
      eligible: false,
      code: "reopened",
      reason: `Task was reopened (currently ${task.status}). Mark it Completed before resubmitting.`,
    };
  }
  return { eligible: true, code: "eligible" };
}

function evaluateAssignment(
  assignment: TaskAssignment | undefined
): SourceEligibilityResult {
  if (!assignment) {
    return {
      eligible: false,
      code: "deleted",
      reason: "Team assignment is no longer available or was removed.",
    };
  }
  const pct = Number(assignment.progress_percent ?? 0);
  if (assignment.status !== "Completed" || pct !== 100) {
    return {
      eligible: false,
      code: "incomplete",
      reason: `Assignment is currently ${assignment.status} (${pct}%). Set it to Completed at 100% progress before resubmitting.`,
    };
  }
  return { eligible: true, code: "eligible" };
}

function evaluateOccurrence(
  occurrenceId: number,
  occurrences: { id: number; status: string }[] | null
): SourceEligibilityResult {
  if (occurrences === null) {
    return {
      eligible: false,
      code: "deleted",
      reason: "Recurring task series was moved to Trash or deleted and cannot be resubmitted.",
    };
  }
  const occ = occurrences.find((o) => o.id === occurrenceId);
  if (!occ || occ.status === "Deleted") {
    return {
      eligible: false,
      code: "deleted",
      reason: "This recurring occurrence was deleted or removed from Trash and cannot be resubmitted.",
    };
  }
  if (occ.status !== "Completed") {
    return {
      eligible: false,
      code: "reopened",
      reason: `Occurrence is currently ${occ.status}. Complete it before resubmitting.`,
    };
  }
  return { eligible: true, code: "eligible" };
}

/**
 * Authoritatively check whether a review target's underlying task/occurrence/assignment
 * still satisfies backend completion rules for resubmission.
 */
export async function checkReviewSourceEligibility(
  target: ReviewTarget,
  snapshot?: ReviewSnapshot | null
): Promise<SourceEligibilityResult> {
  if (target.target_type === "task") {
    try {
      const task = await taskApi.getById(target.target_id);
      return evaluatePersonalTask(task);
    } catch (err) {
      const status = getHttpStatus(err);
      const msg = err instanceof Error ? err.message : "";
      if (status === 404 || /not found/i.test(msg)) {
        return evaluatePersonalTask(undefined);
      }
      return {
        eligible: false,
        code: "error",
        reason: msg || "Unable to verify current task status. Please refresh and try again.",
      };
    }
  }

  if (target.target_type === "assignment") {
    try {
      const assignments = await teamApi.getMyAssignedTasks();
      return evaluateAssignment(
        assignments.find((entry) => entry.id === target.target_id)
      );
    } catch (err) {
      return {
        eligible: false,
        code: "error",
        reason:
          err instanceof Error
            ? err.message
            : "Unable to verify current assignment status. Please refresh and try again.",
      };
    }
  }

  const parentTaskId = snapshot?.task_id;
  if (!parentTaskId) {
    return {
      eligible: false,
      code: "unavailable",
      reason: "Open My Tasks History to verify this occurrence before resubmitting.",
    };
  }

  try {
    const history = await recurrenceApi.getHistory(parentTaskId, "all");
    return evaluateOccurrence(target.target_id, history.occurrences);
  } catch (err) {
    const msg = err instanceof Error ? err.message : "";
    if (/not found|deleted|not a recurring/i.test(msg)) {
      return evaluateOccurrence(target.target_id, null);
    }
    return {
      eligible: false,
      code: "error",
      reason: msg || "Unable to verify current occurrence status. Please refresh and try again.",
    };
  }
}

/**
 * Batch source eligibility check for visible `changes_requested` items in MyReviews,
 * avoiding N+1 task/assignment requests.
 */
export async function checkBatchReviewSourceEligibility(
  items: readonly ReviewItem[]
): Promise<Record<string, SourceEligibilityResult>> {
  const candidates = items.filter(
    (item) => item.review_status === "changes_requested"
  );
  if (candidates.length === 0) {
    return {};
  }

  const results: Record<string, SourceEligibilityResult> = {};
  const hasTasks = candidates.some((i) => i.target_type === "task");
  const hasAssignments = candidates.some((i) => i.target_type === "assignment");
  const parentTaskIds = Array.from(
    new Set(
      candidates
        .filter((i) => i.target_type === "occurrence")
        .map((i) => i.source_snapshot?.task_id)
        .filter((id): id is number => typeof id === "number" && id > 0)
    )
  );

  interface OccOutcome {
    ok: boolean;
    list: TaskOccurrence[];
    errMessage: string;
  }

  const [tasksOutcome, assignmentsOutcome, occOutcomes] = await Promise.all([
    hasTasks
      ? taskApi
          .getAll()
          .then((list) => ({ ok: true as const, list }))
          .catch((err) => ({ ok: false as const, err }))
      : Promise.resolve(null),
    hasAssignments
      ? teamApi
          .getMyAssignedTasks()
          .then((list) => ({ ok: true as const, list }))
          .catch((err) => ({ ok: false as const, err }))
      : Promise.resolve(null),
    Promise.all(
      parentTaskIds.map(async (parentId): Promise<readonly [number, OccOutcome]> => {
        try {
          const hist = await recurrenceApi.getHistory(parentId, "all");
          return [parentId, { ok: true, list: hist.occurrences, errMessage: "" }];
        } catch (err) {
          const errMessage = err instanceof Error ? err.message : "";
          return [parentId, { ok: false, list: [], errMessage }];
        }
      })
    ),
  ]);

  const tasksById = new Map<number, Task>();
  if (tasksOutcome && tasksOutcome.ok) {
    for (const t of tasksOutcome.list) {
      tasksById.set(t.id, t);
    }
  }

  const assignmentsById = new Map<number, TaskAssignment>();
  if (assignmentsOutcome && assignmentsOutcome.ok) {
    for (const a of assignmentsOutcome.list) {
      assignmentsById.set(a.id, a);
    }
  }

  const occMap = new Map(occOutcomes);

  for (const item of candidates) {
    const key = getReviewTargetKey(item);
    if (item.target_type === "task") {
      if (!tasksOutcome || !tasksOutcome.ok) {
        results[key] = {
          eligible: false,
          code: "error",
          reason: "Unable to verify current task status.",
        };
      } else {
        results[key] = evaluatePersonalTask(tasksById.get(item.target_id));
      }
    } else if (item.target_type === "assignment") {
      if (!assignmentsOutcome || !assignmentsOutcome.ok) {
        results[key] = {
          eligible: false,
          code: "error",
          reason: "Unable to verify current assignment status.",
        };
      } else {
        results[key] = evaluateAssignment(assignmentsById.get(item.target_id));
      }
    } else {
      const parentId = item.source_snapshot?.task_id;
      if (!parentId) {
        results[key] = {
          eligible: false,
          code: "unavailable",
          reason: "Open My Tasks History to verify this occurrence.",
        };
        continue;
      }
      const outcome = occMap.get(parentId);
      if (!outcome) {
        results[key] = {
          eligible: false,
          code: "error",
          reason: "Unable to verify current occurrence status.",
        };
      } else if (!outcome.ok) {
        if (/not found|deleted|not a recurring/i.test(outcome.errMessage)) {
          results[key] = evaluateOccurrence(item.target_id, null);
        } else {
          results[key] = {
            eligible: false,
            code: "error",
            reason: "Unable to verify current occurrence status.",
          };
        }
      } else {
        results[key] = evaluateOccurrence(item.target_id, outcome.list);
      }
    }
  }

  return results;
}
