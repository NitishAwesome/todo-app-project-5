import { getStoredToken } from "./authAPI";
import type {
  HabitCalendarResponse,
  HabitCreateRequest,
  HabitDashboardResponse,
  HabitItem,
  HabitLog,
} from "./types/habit";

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

export const habitApi = {
  getDashboard: async (): Promise<HabitDashboardResponse> => {
    return await request<HabitDashboardResponse>("/api/habits/dashboard");
  },

  create: async (payload: HabitCreateRequest): Promise<HabitItem> => {
    return await request<HabitItem>("/api/habits/", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  update: async (
    habitId: number,
    payload: Partial<HabitCreateRequest> & { is_paused?: boolean; paused_until?: string | null }
  ): Promise<HabitItem> => {
    return await request<HabitItem>(`/api/habits/${habitId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  logProgress: async (
    habitId: number,
    payload: {
      log_date?: string;
      logged_value?: number;
      status?: "Completed" | "Partial" | "Skipped" | "Pending";
      notes?: string;
    }
  ): Promise<HabitLog> => {
    return await request<HabitLog>(`/api/habits/${habitId}/log`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getCalendar: async (
    habitId: number,
    year: number,
    month: number
  ): Promise<HabitCalendarResponse> => {
    return await request<HabitCalendarResponse>(
      `/api/habits/${habitId}/calendar?year=${year}&month=${month}`
    );
  },

  remove: async (habitId: number): Promise<void> => {
    await request(`/api/habits/${habitId}`, { method: "DELETE" });
  },
};
