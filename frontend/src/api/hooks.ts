import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ReviewDistinctPayload, type ReviewMergePayload } from "./client";
import type { CreateRunPayload, RunStatus } from "./types";

const ACTIVE: RunStatus[] = ["QUEUED", "RUNNING"];
const POLL_MS = 400;

export const keys = {
  scenarios: ["scenarios"] as const,
  runs: ["runs"] as const,
  run: (id: number) => ["runs", id] as const,
  item: (runId: number, itemId: number) => ["runs", runId, "items", itemId] as const,
  deal: (ws: number, id: number) => ["workspaces", ws, "deals", id] as const,
  review: (ws: number, id: number) => ["workspaces", ws, "reviews", id] as const,
};

export const useScenarios = () =>
  useQuery({ queryKey: keys.scenarios, queryFn: api.scenarios, staleTime: Infinity });

export const useRuns = () =>
  useQuery({
    queryKey: keys.runs,
    queryFn: () => api.runs(),
    refetchInterval: (query) =>
      query.state.data?.items.some((r) => ACTIVE.includes(r.status)) ? POLL_MS * 2 : false,
  });

export const useRun = (id: number | undefined) =>
  useQuery({
    queryKey: keys.run(id ?? 0),
    queryFn: () => api.run(id ?? 0),
    enabled: id !== undefined,
    refetchInterval: (query) =>
      query.state.data && ACTIVE.includes(query.state.data.status) ? POLL_MS : false,
  });

export const useRunItem = (runId: number, itemId: number) =>
  useQuery({ queryKey: keys.item(runId, itemId), queryFn: () => api.runItem(runId, itemId) });

export const useDeal = (ws: number, id: number) =>
  useQuery({ queryKey: keys.deal(ws, id), queryFn: () => api.deal(ws, id) });

export const useReviewCase = (ws: number, id: number) =>
  useQuery({ queryKey: keys.review(ws, id), queryFn: () => api.reviewCase(ws, id) });

export function useCreateRun() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (payload: CreateRunPayload) => api.createRun(payload),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.runs }),
  });
}

type Resolution =
  | { action: "merge"; payload: ReviewMergePayload }
  | { action: "distinct"; payload: ReviewDistinctPayload };

export function useResolveReview(ws: number, caseId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (resolution: Resolution) =>
      resolution.action === "merge"
        ? api.mergeReview(ws, caseId, resolution.payload)
        : api.distinctReview(ws, caseId, resolution.payload),
    // Deals, run items and other cases may all reflect the resolution.
    onSettled: () => client.invalidateQueries(),
  });
}
