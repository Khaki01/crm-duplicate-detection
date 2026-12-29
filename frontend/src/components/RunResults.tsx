import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";

import type { Outcome, RunDetail, RunItem, RunSummary } from "../api/types";
import { OUTCOMES, OUTCOME_LABELS, formatDateTime, formatDuration } from "../lib/format";
import { DealLink, OutcomeBadge, Tag } from "./ui";

const TILES: { key: keyof RunSummary; label: string; outcome?: Outcome }[] = [
  { key: "processed", label: "Processed" },
  { key: "created", label: "New deals", outcome: "CREATED" },
  { key: "merged", label: "Auto-merged", outcome: "MERGED" },
  { key: "needs_review", label: "Manual review", outcome: "NEEDS_REVIEW" },
  { key: "duplicate_deliveries", label: "Repeated deliveries", outcome: "DUPLICATE_DELIVERY" },
  { key: "errors", label: "Errors", outcome: "ERROR" },
];

export function SummaryTiles({ run }: { run: RunDetail }) {
  return (
    <div className="tiles">
      {TILES.map((tile) => (
        <div
          key={tile.key}
          className={`tile ${tile.outcome ? `tile-${tile.outcome.toLowerCase()}` : ""}`}
        >
          <span className="tile-value">
            {run.summary[tile.key] ?? 0}
            {tile.key === "processed" && <small> / {run.summary.total ?? 0}</small>}
          </span>
          <span className="tile-label">{tile.label}</span>
        </div>
      ))}
    </div>
  );
}

export function RunProgress({ run }: { run: RunDetail }) {
  const total = run.summary.total ?? run.items.length;
  const processed = run.summary.processed ?? 0;
  const active = run.status === "QUEUED" || run.status === "RUNNING";
  const percent = total ? Math.round((processed / total) * 100) : 0;
  return (
    <div className="progress" aria-live="polite">
      <div className="progress-text">
        <strong>
          {processed} of {total} processed
        </strong>
        <span>
          {active ? "Running…" : run.status === "INTERRUPTED" ? "Interrupted by a restart" : "Done"}
          {run.duration_ms !== null && ` · ${formatDuration(run.duration_ms)}`}
          {` · started ${formatDateTime(run.started_at ?? run.created_at)}`}
        </span>
      </div>
      <div className="progress-track">
        <div
          className={`progress-bar ${active ? "progress-active" : ""}`}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
}

export function OutcomeFilter({
  items,
  value,
  onChange,
}: {
  items: RunItem[];
  value: Outcome | "ALL";
  onChange: (value: Outcome | "ALL") => void;
}) {
  const counts = useMemo(() => {
    const result = new Map<Outcome, number>();
    for (const item of items)
      if (item.outcome) result.set(item.outcome, (result.get(item.outcome) ?? 0) + 1);
    return result;
  }, [items]);
  return (
    <div className="filter" role="group" aria-label="Filter by outcome">
      <button
        className={value === "ALL" ? "chip chip-active" : "chip"}
        onClick={() => {
          onChange("ALL");
        }}
      >
        All <span>{items.length}</span>
      </button>
      {OUTCOMES.map((outcome) => (
        <button
          key={outcome}
          className={value === outcome ? "chip chip-active" : "chip"}
          onClick={() => {
            onChange(outcome);
          }}
          disabled={!counts.get(outcome)}
        >
          {OUTCOME_LABELS[outcome]} <span>{counts.get(outcome) ?? 0}</span>
        </button>
      ))}
    </div>
  );
}

export function ResultsTable({ run, items }: { run: RunDetail; items: RunItem[] }) {
  const navigate = useNavigate();
  if (!items.length) return <div className="state">No requests match this filter.</div>;
  return (
    <div className="table-wrap">
      <table className="table table-clickable">
        <thead>
          <tr>
            <th>#</th>
            <th>Scenario</th>
            <th>Outcome</th>
            <th>Deals</th>
            <th>Reason</th>
            <th className="num">Time</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const open = () => {
              void navigate(`/runs/${run.id}/items/${item.id}`);
            };
            return (
              <tr
                key={item.id}
                onClick={open}
                onKeyDown={(e) => {
                  if (e.key === "Enter") open();
                }}
                tabIndex={0}
              >
                <td className="muted">{item.position + 1}</td>
                <td>
                  <div className="scenario-cell">
                    <span>{item.scenario ?? "—"}</span>
                    <span className="muted mono">
                      {item.request_id ?? "no request_id"}
                      {item.is_prerequisite && <Tag tone="info">prerequisite</Tag>}
                    </span>
                  </div>
                </td>
                <td>
                  <OutcomeBadge outcome={item.outcome} />
                </td>
                <td
                  className="deals-cell"
                  onClick={(e) => {
                    e.stopPropagation();
                  }}
                >
                  {item.primary_deal_id !== null && (
                    <DealLink workspaceId={run.workspace_id} dealId={item.primary_deal_id} />
                  )}
                  {item.affected_deal_ids
                    .filter((id) => id !== item.primary_deal_id)
                    .map((id) => (
                      <DealLink key={id} workspaceId={run.workspace_id} dealId={id} />
                    ))}
                </td>
                <td className="reason">{item.reason ?? ""}</td>
                <td className="num muted">{formatDuration(item.duration_ms)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function RunResults({ run }: { run: RunDetail }) {
  const [filter, setFilter] = useState<Outcome | "ALL">("ALL");
  const items = filter === "ALL" ? run.items : run.items.filter((i) => i.outcome === filter);
  return (
    <div className="stack">
      <RunProgress run={run} />
      <SummaryTiles run={run} />
      <OutcomeFilter items={run.items} value={filter} onChange={setFilter} />
      <ResultsTable run={run} items={items} />
    </div>
  );
}
