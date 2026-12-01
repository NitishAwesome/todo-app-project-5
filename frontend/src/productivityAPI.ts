import { getStoredToken } from "./authAPI";
import type {
  Subtask,
  Tag,
  Reminder,
  ReminderPreset,
  Notification,
  TaskActivityLog,
  UserPreference,
  UserPreferenceUpdate,
} from "./types/productivity";

const BASE_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...((options.headers as Record<string, string>) || {}),
  };

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    if (res.status === 401) {
      throw new Error("Authentication required or session expired. Please log in.");
    }

    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") {
        message = body.detail;
      } else if (Array.isArray(body.detail) && body.detail.length > 0) {
        message = body.detail
          .map((d: { msg?: string }) => d.msg ?? "")
          .filter(Boolean)
          .join(", ");
      }
    } catch {
      if (res.statusText) message = res.statusText;
    }
    throw new Error(message);
  }

  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const subtaskApi = {
  getForTask: async (taskId: number, occurrenceId?: number): Promise<Subtask[]> => {
    const query = occurrenceId ? `?occurrence_id=${occurrenceId}` : "";
    return await request<Subtask[]>(`/api/tasks/${taskId}/subtasks${query}`);
  },

  create: async (taskId: number, title: string): Promise<Subtask> => {
    return await request<Subtask>(`/api/tasks/${taskId}/subtasks`, {
      method: "POST",
      body: JSON.stringify({ title }),
    });
  },

  toggle: async (subtaskId: number, occurrenceId?: number): Promise<Subtask> => {
    const query = occurrenceId ? `?occurrence_id=${occurrenceId}` : "";
    return await request<Subtask>(`/api/subtasks/${subtaskId}/toggle${query}`, {
      method: "PATCH",
    });
  },

  update: async (
    subtaskId: number,
    data: { title?: string; is_completed?: boolean; sort_order?: number; position?: number },
    occurrenceId?: number
  ): Promise<Subtask> => {
    const query = occurrenceId ? `?occurrence_id=${occurrenceId}` : "";
    return await request<Subtask>(`/api/subtasks/${subtaskId}${query}`, {
      method: "PATCH",
      body: JSON.stringify({
        title: data.title,
        is_completed: data.is_completed,
        sort_order: data.sort_order ?? data.position,
      }),
    });
  },

  delete: async (subtaskId: number): Promise<void> => {
    await request<void>(`/api/subtasks/${subtaskId}`, {
      method: "DELETE",
    });
  },
};

export const tagApi = {
  getAll: async (): Promise<Tag[]> => {
    return await request<Tag[]>("/api/tags/");
  },

  create: async (name: string, color: string = "#3b82f6"): Promise<Tag> => {
    return await request<Tag>("/api/tags/", {
      method: "POST",
      body: JSON.stringify({ name, color }),
    });
  },

  update: async (
    id: number,
    data: { name?: string; color?: string }
  ): Promise<Tag> => {
    return await request<Tag>(`/api/tags/${id}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },

  delete: async (id: number): Promise<void> => {
    await request<void>(`/api/tags/${id}`, {
      method: "DELETE",
    });
  },

  getForTask: async (taskId: number): Promise<Tag[]> => {
    return await request<Tag[]>(`/api/tasks/${taskId}/tags`);
  },

  assignToTask: async (taskId: number, tagIds: number[]): Promise<Tag[]> => {
    return await request<Tag[]>(`/api/tasks/${taskId}/tags`, {
      method: "POST",
      body: JSON.stringify({ tag_ids: tagIds }),
    });
  },
};

export const reminderApi = {
  getAll: async (taskId?: number): Promise<Reminder[]> => {
    const qs = taskId ? `?task_id=${taskId}` : "";
    return await request<Reminder[]>(`/api/reminders/${qs}`);
  },

  create: async (
    taskId: number,
    remindAt: string,
    options?: {
      preset_type?: ReminderPreset;
      occurrence_id?: number | null;
      recurrence_enabled?: boolean;
      timezone?: string;
    }
  ): Promise<Reminder> => {
    return await request<Reminder>("/api/reminders/", {
      method: "POST",
      body: JSON.stringify({
        task_id: taskId,
        remind_at: options?.preset_type && options.preset_type !== "custom" ? null : remindAt,
        preset_type: options?.preset_type ?? "custom",
        occurrence_id: options?.occurrence_id ?? null,
        recurrence_enabled: options?.recurrence_enabled ?? false,
        timezone: options?.timezone ?? (Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"),
      }),
    });
  },

  snooze: async (id: number, minutes: number): Promise<Reminder> => {
    return await request<Reminder>(`/api/reminders/${id}/snooze`, {
      method: "POST",
      body: JSON.stringify({ minutes }),
    });
  },

  update: async (
    id: number,
    payload: { remind_at?: string; status?: "Pending" | "Cancelled"; timezone?: string }
  ): Promise<Reminder> => {
    return await request<Reminder>(`/api/reminders/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  delete: async (id: number): Promise<void> => {
    await request<void>(`/api/reminders/${id}`, {
      method: "DELETE",
    });
  },

  processDue: async (): Promise<{
    triggered_count: number;
    triggered_notifications?: Notification[];
  }> => {
    return await request<{
      triggered_count: number;
      triggered_notifications?: Notification[];
    }>("/api/reminders/process-due", {
      method: "POST",
    });
  },
};

export const notificationApi = {
  getAll: async (): Promise<Notification[]> => {
    return await request<Notification[]>("/api/notifications/");
  },

  getUnreadCount: async (): Promise<number> => {
    const res = await request<{ unread_count: number }>("/api/notifications/unread-count");
    return res.unread_count;
  },

  markRead: async (id: number): Promise<Notification> => {
    return await request<Notification>(`/api/notifications/${id}/read`, {
      method: "PATCH",
    });
  },

  markAllRead: async (): Promise<void> => {
    await request<void>("/api/notifications/read-all", {
      method: "PATCH",
    });
  },

  delete: async (id: number): Promise<void> => {
    await request<void>(`/api/notifications/${id}`, {
      method: "DELETE",
    });
  },
};

export const activityApi = {
  getForTask: async (taskId: number): Promise<TaskActivityLog[]> => {
    return await request<TaskActivityLog[]>(`/api/tasks/${taskId}/activity`);
  },
};

export const preferenceApi = {
  get: async (): Promise<UserPreference> => {
    return await request<UserPreference>("/api/preferences/");
  },

  update: async (data: UserPreferenceUpdate): Promise<UserPreference> => {
    return await request<UserPreference>("/api/preferences/", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  },
};
