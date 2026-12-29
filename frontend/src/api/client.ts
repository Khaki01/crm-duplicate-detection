import type {
  ApiErrorBody,
  CreateRunPayload,
  DealDetail,
  ReviewCase,
  ReviewCaseDetail,
  RunDetail,
  RunItemDetail,
  RunList,
  Scenario,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, body: ApiErrorBody | null) {
    super(body?.message ?? `Request failed with status ${status}`);
    this.status = status;
    this.code = body?.code ?? "http_error";
    this.details = body?.details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("Content-Type", "application/json");
  const response = await fetch(`/api${path}`, { ...init, headers });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (body as { error?: ApiErrorBody } | null)?.error ?? null;
    throw new ApiError(response.status, error);
  }
  return body as T;
}

const post = <T>(path: string, payload: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(payload) });

export interface ReviewMergePayload {
  primary_deal_id: number;
  expected_versions: Record<string, number>;
  choices: Record<string, number>;
  resolved_by: string;
  note?: string;
}

export interface ReviewDistinctPayload {
  expected_versions: Record<string, number>;
  resolved_by: string;
  note?: string;
}

export const api = {
  scenarios: () => request<Scenario[]>("/scenarios"),
  runs: (limit = 50) => request<RunList>(`/runs?limit=${limit}`),
  run: (id: number) => request<RunDetail>(`/runs/${id}`),
  runItem: (runId: number, itemId: number) =>
    request<RunItemDetail>(`/runs/${runId}/items/${itemId}`),
  createRun: (payload: CreateRunPayload) =>
    post<{ id: number; workspace_id: number; status: string }>("/runs", payload),
  deal: (workspaceId: number, dealId: number) =>
    request<DealDetail>(`/workspaces/${workspaceId}/deals/${dealId}`),
  reviewCase: (workspaceId: number, caseId: number) =>
    request<ReviewCaseDetail>(`/workspaces/${workspaceId}/review-cases/${caseId}`),
  mergeReview: (workspaceId: number, caseId: number, payload: ReviewMergePayload) =>
    post<ReviewCase>(`/workspaces/${workspaceId}/review-cases/${caseId}/merge`, payload),
  distinctReview: (workspaceId: number, caseId: number, payload: ReviewDistinctPayload) =>
    post<ReviewCase>(`/workspaces/${workspaceId}/review-cases/${caseId}/distinct`, payload),
};
