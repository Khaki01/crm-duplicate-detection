import { Link, useParams } from "react-router-dom";

import { useDeal } from "../api/hooks";
import { DealCard } from "../components/DealCard";
import { MergeReportView } from "../components/MergeReportView";
import { Card, DealLink, ErrorState, Loading, OutcomeBadge, Tag } from "../components/ui";
import { formatDateTime } from "../lib/format";

export function DealPage() {
  const params = useParams();
  const ws = Number(params.workspaceId);
  const deal = useDeal(ws, Number(params.dealId));
  if (deal.isPending) return <Loading />;
  if (deal.isError) return <ErrorState error={deal.error} />;
  const { deal: view, origin, merges, links, review_cases: cases } = deal.data;

  return (
    <div className="deal-page">
      <DealCard deal={view} workspaceId={ws} />
      <div className="stack">
        <Card title="History">
          <ul className="timeline">
            <li>
              Created {formatDateTime(view.created_at)}
              {origin && (
                <>
                  {" "}
                  by request <span className="mono">{origin.request_id}</span>{" "}
                  <OutcomeBadge outcome={origin.outcome} />
                </>
              )}
            </li>
            {merges.map((m) => (
              <li key={m.id}>
                {m.role === "PRIMARY" ? (
                  <>
                    Absorbed <DealLink workspaceId={ws} dealId={m.secondary_deal_id} />
                  </>
                ) : (
                  <>
                    Merged into <DealLink workspaceId={ws} dealId={m.primary_deal_id} />
                  </>
                )}{" "}
                <Tag tone={m.mode === "AUTO" ? "info" : "success"}>{m.mode.toLowerCase()}</Tag>
                <span className="muted">
                  {" "}
                  by {m.actor} · {formatDateTime(m.created_at)}
                </span>
              </li>
            ))}
            {links.map((l) => (
              <li key={`${l.kind}-${l.deal_id}`}>
                {l.kind === "PREVIOUS_DEAL"
                  ? "Linked to earlier lost deal"
                  : "Marked distinct from"}{" "}
                <DealLink workspaceId={ws} dealId={l.deal_id} />
                {l.note && <span className="muted"> · {l.note}</span>}
              </li>
            ))}
            {cases.map((c) => (
              <li key={c.id}>
                <Link to={`/workspaces/${ws}/reviews/${c.id}`}>Review case #{c.id}</Link>{" "}
                <Tag tone={c.status === "OPEN" ? "warning" : "neutral"}>
                  {c.status.toLowerCase()}
                </Tag>
                <span className="muted"> {c.reason}</span>
              </li>
            ))}
          </ul>
        </Card>
        {merges.map((m) => (
          <Card key={m.id} title={`Merge #${m.secondary_deal_id} → #${m.primary_deal_id}`}>
            <MergeReportView report={m.report} />
          </Card>
        ))}
      </div>
    </div>
  );
}
