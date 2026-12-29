import { Link, useParams } from "react-router-dom";

import { useRunItem } from "../api/hooks";
import type { Candidate, Decision, RunItemDetail } from "../api/types";
import { DealCard } from "../components/DealCard";
import { changedKeys } from "../lib/deals";
import { MergeReportView } from "../components/MergeReportView";
import { Card, DealLink, ErrorState, KeyValue, Loading, OutcomeBadge, Tag } from "../components/ui";
import { formatDateTime, formatDuration } from "../lib/format";

const VERDICT_TONE: Record<Candidate["verdict"], string> = {
  AUTO_MERGE: "success",
  REVIEW: "warning",
  LINK_PREVIOUS: "info",
  DISTINCT: "neutral",
  IGNORED: "neutral",
};

function Candidates({ decision, ws }: { decision: Decision; ws: number }) {
  const candidates = decision.candidates ?? [];
  if (!candidates.length) {
    return (
      <p className="muted">
        No existing deal shares a contact or a payment ID with the application.
      </p>
    );
  }
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Deal</th>
            <th>Verdict</th>
            <th>What matched</th>
            <th>Student name</th>
            <th>Doubts</th>
          </tr>
        </thead>
        <tbody>
          {candidates.map((c) => (
            <tr key={c.deal_id}>
              <td>
                <DealLink workspaceId={ws} dealId={c.deal_id} />
              </td>
              <td>
                <Tag tone={VERDICT_TONE[c.verdict]}>
                  {c.verdict.replace("_", " ").toLowerCase()}
                </Tag>
                <div className="note">{c.reason}</div>
              </td>
              <td>
                <ul className="plain">
                  {c.matched.map((e) => (
                    <li key={e.detail}>{e.detail}</li>
                  ))}
                </ul>
              </td>
              <td>
                <Tag
                  tone={
                    c.name.result === "EXACT"
                      ? "success"
                      : c.name.result === "DIFFERENT"
                        ? "danger"
                        : "warning"
                  }
                >
                  {c.name.result.toLowerCase()}
                </Tag>
                <div className="note">{c.name.detail}</div>
              </td>
              <td>
                <ul className="plain">
                  {c.doubts.map((d) => (
                    <li key={d}>{d}</li>
                  ))}
                </ul>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PrimarySelectionView({ decision }: { decision: Decision }) {
  const selection = decision.primary_selection;
  if (!selection) return null;
  return (
    <Card title="Why this primary deal">
      <p>{selection.reason}</p>
      <table className="table table-compact">
        <thead>
          <tr>
            <th>Rank</th>
            <th>Deal</th>
            <th>Pipeline</th>
            <th>Stage</th>
            <th>Created</th>
          </tr>
        </thead>
        <tbody>
          {selection.ranking.map((r) => (
            <tr
              key={r.deal_id}
              className={r.deal_id === selection.primary_deal_id ? "changed" : undefined}
            >
              <td>{r.position ?? <span className="muted">cannot be primary</span>}</td>
              <td>
                #{r.deal_id} {r.is_incoming && <Tag tone="info">new application</Tag>}
              </td>
              <td>{r.pipeline}</td>
              <td>{r.stage}</td>
              <td>{formatDateTime(r.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        Order: pipeline priority → existing deal before the new application → furthest funnel stage
        → oldest → lowest ID.
      </p>
    </Card>
  );
}

function BeforeAfter({ decision, ws }: { decision: Decision; ws: number }) {
  const after = decision.after ?? {};
  const before = decision.before ?? {};
  return (
    <Card title="Data before and after processing">
      <div className="stack">
        {Object.keys(after).map((id) => {
          const next = after[id];
          if (!next) return null;
          const prev = before[id];
          const changed = changedKeys(prev, next);
          return (
            <div key={id} className="grid-2">
              {prev ? (
                <DealCard deal={prev} workspaceId={ws} label="Before" />
              ) : (
                <div className="placeholder">
                  Deal #{id} did not exist yet (created by this request)
                </div>
              )}
              <DealCard deal={next} workspaceId={ws} label="After" highlight={changed} />
            </div>
          );
        })}
      </div>
    </Card>
  );
}

function FollowUp({ item }: { item: RunItemDetail }) {
  if (!item.review_cases.length) return null;
  return (
    <Card title="Manual review">
      <table className="table">
        <thead>
          <tr>
            <th>Case</th>
            <th>Deals</th>
            <th>System decision</th>
            <th>Reviewer action</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {item.review_cases.map((c) => (
            <tr key={c.id}>
              <td>#{c.id}</td>
              <td>
                <DealLink workspaceId={item.workspace_id} dealId={c.deal_id} /> ↔{" "}
                <DealLink workspaceId={item.workspace_id} dealId={c.candidate_deal_id} />
              </td>
              <td className="reason">{c.reason}</td>
              <td>
                <Tag
                  tone={
                    c.status === "OPEN" ? "warning" : c.status === "MERGED" ? "success" : "neutral"
                  }
                >
                  {c.status.toLowerCase()}
                </Tag>
                {c.resolved_at && (
                  <div className="note">
                    by {c.resolved_by} · {formatDateTime(c.resolved_at)}
                    {c.resolution?.primary_deal_id !== undefined &&
                      ` · kept #${c.resolution.primary_deal_id}`}
                    {c.resolution?.note && ` · “${c.resolution.note}”`}
                  </div>
                )}
              </td>
              <td>
                <Link
                  className="button button-small"
                  to={`/workspaces/${item.workspace_id}/reviews/${c.id}`}
                >
                  {c.status === "OPEN" ? "Review" : "View"}
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

export function ItemPage() {
  const params = useParams();
  const runId = Number(params.runId);
  const item = useRunItem(runId, Number(params.itemId));
  if (item.isPending) return <Loading />;
  if (item.isError) return <ErrorState error={item.error} />;
  const data = item.data;
  const decision = data.decision;
  const ws = data.workspace_id;

  return (
    <div className="stack">
      <Link to={`/runs/${runId}`} className="back">
        ← Run #{runId}
      </Link>
      <Card
        title={
          <>
            {data.scenario ?? "Request"} <OutcomeBadge outcome={data.outcome} />
          </>
        }
      >
        <p className="lead">{data.reason}</p>
        <KeyValue
          items={[
            ["Request ID", <span className="mono">{data.request_id ?? "—"}</span>],
            ["Deal for this application", <DealLink workspaceId={ws} dealId={data.deal_id} />],
            ["Primary deal", <DealLink workspaceId={ws} dealId={data.primary_deal_id} />],
            [
              "Processed",
              `${formatDateTime(data.started_at)} · ${formatDuration(data.duration_ms)}`,
            ],
          ]}
        />
        {data.is_prerequisite && (
          <p className="muted">
            Run first so that the repeated delivery can be replayed in this run.
          </p>
        )}
      </Card>

      {data.error && (
        <div className="alert alert-error">
          <strong>{data.error.message}</strong> <span className="mono">({data.error.code})</span>
          {data.error.details != null && <pre>{JSON.stringify(data.error.details, null, 2)}</pre>}
        </div>
      )}

      {decision?.original && (
        <Card title="Original delivery">
          <p>
            First processed {formatDateTime(decision.original.processed_at)} as{" "}
            <OutcomeBadge outcome={decision.original.outcome} />. {decision.original.reason}
          </p>
          <p className="muted">No deal was created and no merge was repeated.</p>
        </Card>
      )}

      <FollowUp item={data} />

      <div className="grid-2">
        <Card title="Original request">
          <pre className="code">{JSON.stringify(data.body, null, 2)}</pre>
        </Card>
        {decision?.application && (
          <Card title="How the application was read">
            <h4>Contacts</h4>
            <ul className="plain">
              {decision.application.contacts.map((c) => (
                <li key={c.contact_id}>
                  <span className="mono">#{c.contact_id}</span>{" "}
                  <Tag tone={c.resolution === "CREATED" ? "info" : "success"}>
                    {c.resolution.toLowerCase()}
                  </Tag>
                  {c.is_primary && <Tag tone="info">primary</Tag>}{" "}
                  <span className="muted">{c.note}</span>
                </li>
              ))}
            </ul>
            <h4>Student name</h4>
            {decision.application.student_names.length ? (
              <ul className="plain">
                {decision.application.student_names.map((n) => (
                  <li key={n.source}>
                    {n.value} <span className="muted">from {n.source}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">Not provided in any field, title or comment.</p>
            )}
            {decision.application.identifiers.length > 0 && (
              <>
                <h4>Identifiers</h4>
                <ul className="plain">
                  {decision.application.identifiers.map((i) => (
                    <li key={i.field}>
                      {i.field}: <span className="mono">{i.value}</span>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </Card>
        )}
      </div>

      {decision?.candidates && (
        <Card title="Matches found">
          <Candidates decision={decision} ws={ws} />
          {decision.notes?.map((note) => (
            <p key={note} className="muted">
              {note}
            </p>
          ))}
        </Card>
      )}

      {decision && <PrimarySelectionView decision={decision} />}

      {decision?.merges?.map((m) => (
        <Card
          key={m.secondary_deal_id}
          title={`Merge #${m.secondary_deal_id} → #${m.primary_deal_id}`}
        >
          <MergeReportView report={m} />
        </Card>
      ))}

      {decision?.after && <BeforeAfter decision={decision} ws={ws} />}
    </div>
  );
}
