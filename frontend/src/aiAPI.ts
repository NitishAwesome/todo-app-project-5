import { getStoredToken } from "./authAPI";
import type { AICompareResponse, AIPrioritizeResponse } from "./types/ai";

const BASE_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function postAi<T>(path: string, body?: unknown): Promise<T> {
  const token = getStoredToken();
  if (!token) {
    throw new Error("Authentication required or session expired. Please log in.");
  }

  const res = await fetch(`${BASE_URL}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });

  if (!res.ok) {
    if (res.status === 401) {
      throw new Error("Authentication required or session expired. Please log in.");
    }

    let message = `AI request failed (${res.status})`;
    try {
      const payload = await res.json();
      if (typeof payload.detail === "string") {
        message = payload.detail;
      }
    } catch {
      if (res.statusText) message = res.statusText;
    }
    throw new Error(message);
  }

  return (await res.json()) as T;
}

export const aiApi = {
  prioritize: (): Promise<AIPrioritizeResponse> =>
    postAi<AIPrioritizeResponse>("/api/ai/prioritize"),

  compare: (trials: 1 | 3 = 1): Promise<AICompareResponse> =>
    postAi<AICompareResponse>("/api/ai/compare", { trials }),
};
