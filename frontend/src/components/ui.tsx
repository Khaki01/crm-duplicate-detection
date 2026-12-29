import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import type { Json, Outcome } from "../api/types";
import { OUTCOME_LABELS, formatValue, isEmptyValue } from "../lib/format";

export function OutcomeBadge({ outcome }: { outcome: Outcome | null }) {
  if (!outcome) return <span className="badge badge-pending">Pending</span>;
  return <span className={`badge badge-${outcome.toLowerCase()}`}>{OUTCOME_LABELS[outcome]}</span>;
}

export function Tag({ children, tone = "neutral" }: { children: ReactNode; tone?: string }) {
  return <span className={`tag tag-${tone}`}>{children}</span>;
}

export function Card({
  title,
  actions,
  children,
  className = "",
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title ?? actions) && (
        <header className="card-header">
          <h2>{title}</h2>
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Value({ value }: { value: Json | undefined }) {
  const className = isEmptyValue(value) ? "value value-empty" : "value";
  return <span className={className}>{formatValue(value)}</span>;
}

export function JsonBlock({ value, summary = "JSON" }: { value: unknown; summary?: string }) {
  return (
    <details className="json">
      <summary>{summary}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}

export function DealLink({ workspaceId, dealId }: { workspaceId: number; dealId: number | null }) {
  if (dealId === null) return <span className="value-empty">—</span>;
  return (
    <Link className="deal-link" to={`/workspaces/${workspaceId}/deals/${dealId}`}>
      #{dealId}
    </Link>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div className="state">{label}</div>;
}

export function ErrorState({ error }: { error: unknown }) {
  const message = error instanceof Error ? error.message : "Something went wrong";
  return (
    <div className="alert alert-error" role="alert">
      <strong>{message}</strong>
      {error instanceof ApiError && error.details != null && (
        <pre>{JSON.stringify(error.details, null, 2)}</pre>
      )}
    </div>
  );
}

export function KeyValue({ items }: { items: [ReactNode, ReactNode][] }) {
  return (
    <dl className="kv">
      {items.map(([key, value], index) => (
        <div key={index}>
          <dt>{key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
