import type { Json, Outcome } from "../api/types";

export const OUTCOMES: Outcome[] = [
  "CREATED",
  "MERGED",
  "NEEDS_REVIEW",
  "DUPLICATE_DELIVERY",
  "ERROR",
];

export const OUTCOME_LABELS: Record<Outcome, string> = {
  CREATED: "New deal",
  MERGED: "Merged",
  NEEDS_REVIEW: "Needs review",
  DUPLICATE_DELIVERY: "Repeated delivery",
  ERROR: "Error",
};

/** Keeps omitted, null, "", [] , 0 and false visibly distinct - they mean different things. */
export function formatValue(value: Json | undefined): string {
  if (value === undefined) return "—";
  if (value === null) return "null";
  if (value === "") return '""';
  if (Array.isArray(value)) return value.length ? value.map(formatValue).join(", ") : "[ ]";
  if (typeof value === "object") {
    if ("amount" in value && "currency" in value) {
      return `${formatValue(value.amount)} ${formatValue(value.currency)}`;
    }
    return JSON.stringify(value);
  }
  return String(value);
}

export function isEmptyValue(value: Json | undefined): boolean {
  return (
    value === undefined || value === null || value === "" || (Array.isArray(value) && !value.length)
  );
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${ms} ms`;
  return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
}

const dateTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "medium",
});

export function formatDateTime(iso: string | null | undefined): string {
  return iso ? dateTime.format(new Date(iso)) : "—";
}

export type ParsedRequests = { ok: true; requests: Json[] } | { ok: false; error: string };

/** Accepts one request body or an array of bodies, in the same format as mock.json `body`. */
export function parseCustomRequests(text: string): ParsedRequests {
  if (!text.trim()) return { ok: false, error: "Paste a request body first." };
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (error) {
    return { ok: false, error: `Invalid JSON: ${(error as Error).message}` };
  }
  const requests = Array.isArray(parsed) ? parsed : [parsed];
  if (!requests.length) return { ok: false, error: "The array is empty." };
  if (requests.some((r) => typeof r !== "object" || r === null || Array.isArray(r))) {
    return { ok: false, error: "Each request must be a JSON object." };
  }
  return { ok: true, requests: requests as Json[] };
}

const CORE_LABELS: Record<string, string> = {
  assigned_by_id: "assigned rep",
  source_id: "source",
  opportunity: "amount",
  currency_id: "currency",
  category_id: "pipeline",
  stage_id: "stage",
};

export function fieldLabel(key: string): string {
  return CORE_LABELS[key] ?? key.replace(/^custom_fields\./, "").replaceAll("_", " ");
}
