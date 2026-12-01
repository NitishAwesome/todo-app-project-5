import { getStoredToken } from "./authAPI";
import type {
  RecurrencePreviewResponse,
  RecurrenceRule,
  RecurrenceRuleConfig,
  TaskHistoryResponse,
  TaskOccurrence,
} from "./types/recurrence";
import type { TaskStatus } from "./types/task";

const BASE_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };

  const res = await fetch(`${BASE_URL}${path}`, { ...options, headers });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") {
        message = body.detail;
      } else if (Array.isArray(body.detail) && body.detail.length > 0) {
        message = body.detail.map((d: { msg?: string }) => d.msg ?? "").filter(Boolean).join(", ");
      }
    } catch {
      if (res.statusText) message = res.statusText;
    }
    throw new Error(message);
  }
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const recurrenceApi = {
  preview: async (rule: RecurrenceRuleConfig, limit = 6): Promise<RecurrencePreviewResponse> => {
    return await request<RecurrencePreviewResponse>("/api/recurrences/preview", {
      method: "POST",
      body: JSON.stringify({ rule, limit }),
    });
  },

  syncAll: async (): Promise<{ status: string }> => {
    return await request<{ status: string }>("/api/recurrences/sync", { method: "POST" });
  },

  getHistory: async (
    taskId: number,
    period: "daily" | "weekly" | "monthly" | "all" = "all"
  ): Promise<TaskHistoryResponse> => {
    return await request<TaskHistoryResponse>(`/api/tasks/${taskId}/history?period=${period}`);
  },

  getOccurrences: async (
    taskId: number,
    fromDate?: string,
    toDate?: string
  ): Promise<TaskOccurrence[]> => {
    const params = new URLSearchParams();
    if (fromDate) params.set("from_date", fromDate);
    if (toDate) params.set("to_date", toDate);
    const qs = params.toString() ? `?${params.toString()}` : "";
    return await request<TaskOccurrence[]>(`/api/tasks/${taskId}/occurrences${qs}`);
  },

  updateOccurrenceStatus: async (
    occId: number,
    status: TaskStatus
  ): Promise<TaskOccurrence> => {
    return await request<TaskOccurrence>(`/api/recurrences/occurrences/${occId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },

  skipOccurrence: async (occId: number): Promise<TaskOccurrence> => {
    return await request<TaskOccurrence>(`/api/recurrences/occurrences/${occId}/skip`, {
      method: "POST",
    });
  },

  rescheduleOccurrence: async (
    occId: number,
    payload: {
      scheduled_date: string;
      scheduled_time?: string | null;
      title_override?: string | null;
      description_override?: string | null;
      priority_override?: "Low" | "Medium" | "High" | null;
    }
  ): Promise<TaskOccurrence> => {
    return await request<TaskOccurrence>(`/api/recurrences/occurrences/${occId}/reschedule`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  pauseRecurrence: async (taskId: number, pauseUntil?: string | null): Promise<RecurrenceRule> => {
    return await request<RecurrenceRule>(`/api/tasks/${taskId}/recurrence/pause`, {
      method: "POST",
      body: JSON.stringify({ pause_until: pauseUntil || null }),
    });
  },

  resumeRecurrence: async (taskId: number): Promise<RecurrenceRule> => {
    return await request<RecurrenceRule>(`/api/tasks/${taskId}/recurrence/resume`, {
      method: "POST",
    });
  },
};
