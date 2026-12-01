import { getStoredToken } from "./authAPI";
import type { TrashListResponse } from "./types/trash";
import type { Task } from "./types/task";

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
      }
    } catch {
      if (res.statusText) message = res.statusText;
    }
    throw new Error(message);
  }
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const trashApi = {
  list: async (q?: string): Promise<TrashListResponse> => {
    const qs = q && q.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
    return await request<TrashListResponse>(`/api/trash/${qs}`);
  },

  restore: async (taskId: number): Promise<Task> => {
    return await request<Task>(`/api/trash/${taskId}/restore`, { method: "POST" });
  },

  restoreOccurrence: async (occId: number): Promise<void> => {
    await request(`/api/trash/occurrences/${occId}/restore`, { method: "POST" });
  },

  permanentDelete: async (taskId: number): Promise<void> => {
    await request(`/api/trash/${taskId}/permanent?confirm=true`, { method: "DELETE" });
  },

  bulkRestore: async (taskIds: number[]): Promise<{ restored_count: number }> => {
    return await request(`/api/trash/bulk-restore`, {
      method: "POST",
      body: JSON.stringify({ task_ids: taskIds }),
    });
  },

  bulkDelete: async (taskIds: number[]): Promise<{ deleted_count: number }> => {
    return await request(`/api/trash/bulk-delete?confirm=true`, {
      method: "POST",
      body: JSON.stringify({ task_ids: taskIds }),
    });
  },

  emptyTrash: async (): Promise<{ deleted_tasks: number; deleted_occurrences: number }> => {
    return await request(`/api/trash/empty`, {
      method: "DELETE",
      body: JSON.stringify({ confirm: true }),
    });
  },
};
