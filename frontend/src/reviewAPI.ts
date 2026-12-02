import { getStoredToken } from "./authAPI";
import type {
  ReviewDecisionRequest,
  ReviewFilters,
  ReviewItem,
  ReviewPage,
  ReviewStats,
  ReviewStatuses,
  ReviewSubmitRequest,
  ReviewTarget,
} from "./types/review";

const BASE_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export class ReviewApiError extends Error {
  readonly status: number;
  readonly detail?: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ReviewApiError";
    this.status = status;
    this.detail = detail;
    Object.setPrototypeOf(this, ReviewApiError.prototype);
  }
}

interface ValidationDetailItem {
  loc?: unknown[];
  msg?: string;
}

function getDefaultErrorMessage(status: number, statusText: string): string {
  if (status === 401) {
    return "Authentication required or session expired. Please sign in again.";
  }
  if (status === 403) {
    return "Access denied: you do not have permission for this review action.";
  }
  if (status === 404) {
    return "Review record or target could not be found.";
  }
  if (status === 409) {
    return "This review state has changed. Refresh and try again.";
  }
  if (status === 422) {
    return "Invalid review input. Please check the highlighted fields.";
  }
  if (status >= 500) {
    return `Server error (${status}). Please try again shortly.`;
  }
  return statusText ? `${statusText} (${status})` : `Request failed (${status})`;
}

async function parseErrorResponse(res: Response): Promise<ReviewApiError> {
  let parsedBody: unknown = undefined;
  let message = getDefaultErrorMessage(res.status, res.statusText);

  try {
    const rawText = await res.text();
    if (rawText) {
      parsedBody = JSON.parse(rawText);
      if (parsedBody && typeof parsedBody === "object" && "detail" in parsedBody) {
        const detail = (parsedBody as { detail: unknown }).detail;
        if (typeof detail === "string" && detail.trim()) {
          message = detail.trim();
        } else if (Array.isArray(detail) && detail.length > 0) {
          const parts = detail
            .map((item) => {
              if (!item || typeof item !== "object") return "";
              const entry = item as ValidationDetailItem;
              const msg = typeof entry.msg === "string" ? entry.msg.trim() : "";
              if (!msg) return "";
              const loc = Array.isArray(entry.loc)
                ? entry.loc
                    .filter((seg) => seg !== "body")
                    .map((seg) => String(seg))
                    .join(".")
                : "";
              return loc ? `${loc}: ${msg}` : msg;
            })
            .filter(Boolean);
          if (parts.length > 0) {
            message = parts.join("; ");
          }
        }
      }
    }
  } catch {
    // Preserve default status-specific message when body is non-JSON or empty
  }

  return new ReviewApiError(res.status, message, parsedBody);
}

function buildFilterQuery(filters?: ReviewFilters): string {
  if (!filters) return "";
  const params = new URLSearchParams();

  if (filters.q !== undefined) {
    const trimmed = filters.q.trim();
    if (trimmed) {
      params.set("q", trimmed);
    }
  }
  if (filters.review_status) {
    params.set("review_status", filters.review_status);
  }
  if (filters.target_type) {
    params.set("target_type", filters.target_type);
  }
  if (filters.page !== undefined) {
    params.set("page", String(filters.page));
  }
  if (filters.page_size !== undefined) {
    params.set("page_size", String(filters.page_size));
  }

  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

function buildPaginationQuery(page?: number, page_size?: number): string {
  const params = new URLSearchParams();
  if (page !== undefined) {
    params.set("page", String(page));
  }
  if (page_size !== undefined) {
    params.set("page_size", String(page_size));
  }
  const qs = params.toString();
  return qs ? `?${qs}` : "";
}

async function reviewFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...((options.headers as Record<string, string> | undefined) ?? {}),
  };

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  const text = await res.text();
  if (!text) {
    throw new ReviewApiError(res.status, "Unexpected empty response from review API.");
  }
  return JSON.parse(text) as T;
}

export const reviewApi = {
  submit: async (payload: ReviewSubmitRequest): Promise<ReviewItem> => {
    return await reviewFetch<ReviewItem>("/api/reviews/submit", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getMine: async (
    filters?: ReviewFilters,
    signal?: AbortSignal
  ): Promise<ReviewPage> => {
    const qs = buildFilterQuery(filters);
    return await reviewFetch<ReviewPage>(`/api/reviews/me${qs}`, {
      method: "GET",
      signal,
    });
  },

  getHistory: async (
    target: ReviewTarget,
    page?: number,
    page_size?: number,
    signal?: AbortSignal
  ): Promise<ReviewPage> => {
    const qs = buildPaginationQuery(page, page_size);
    const targetType = encodeURIComponent(target.target_type);
    const targetId = encodeURIComponent(String(target.target_id));
    return await reviewFetch<ReviewPage>(
      `/api/reviews/history/${targetType}/${targetId}${qs}`,
      {
        method: "GET",
        signal,
      }
    );
  },

  getStatuses: async (
    targets: ReviewTarget[],
    signal?: AbortSignal
  ): Promise<ReviewStatuses> => {
    return await reviewFetch<ReviewStatuses>("/api/reviews/statuses", {
      method: "POST",
      body: JSON.stringify({ targets }),
      signal,
    });
  },

  getAdminList: async (
    filters?: ReviewFilters,
    signal?: AbortSignal
  ): Promise<ReviewPage> => {
    const qs = buildFilterQuery(filters);
    return await reviewFetch<ReviewPage>(`/api/admin/reviews${qs}`, {
      method: "GET",
      signal,
    });
  },

  getAdminStats: async (signal?: AbortSignal): Promise<ReviewStats> => {
    return await reviewFetch<ReviewStats>("/api/admin/reviews/stats", {
      method: "GET",
      signal,
    });
  },

  getAdminDetail: async (
    submission_id: number,
    signal?: AbortSignal
  ): Promise<ReviewItem> => {
    const id = encodeURIComponent(String(submission_id));
    return await reviewFetch<ReviewItem>(`/api/admin/reviews/${id}`, {
      method: "GET",
      signal,
    });
  },

  getAdminHistory: async (
    submission_id: number,
    page?: number,
    page_size?: number,
    signal?: AbortSignal
  ): Promise<ReviewPage> => {
    const qs = buildPaginationQuery(page, page_size);
    const id = encodeURIComponent(String(submission_id));
    return await reviewFetch<ReviewPage>(`/api/admin/reviews/${id}/history${qs}`, {
      method: "GET",
      signal,
    });
  },

  decide: async (
    submission_id: number,
    payload: ReviewDecisionRequest
  ): Promise<ReviewItem> => {
    const id = encodeURIComponent(String(submission_id));
    return await reviewFetch<ReviewItem>(`/api/admin/reviews/${id}/decision`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};
