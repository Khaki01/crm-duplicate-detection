import { useNavigate, useParams } from "react-router-dom";

import { useRun, useRuns } from "../api/hooks";
import { RunResults } from "../components/RunResults";
import { Card, ErrorState, Loading, Tag } from "../components/ui";
import { formatDateTime, formatDuration } from "../lib/format";

export function RunsPage() {
  const runs = useRuns();
  const navigate = useNavigate();
  if (runs.isPending) return <Loading />;
  if (runs.isError) return <ErrorState error={runs.error} />;
  return (
    <Card title={`Run history (${runs.data.total})`}>
      <div className="table-wrap">
        <table className="table table-clickable">
          <thead>
            <tr>
              <th>Run</th>
              <th>Started</th>
              <th className="num">Duration</th>
              <th className="num">Requests</th>
              <th>Results</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {runs.data.items.map((run) => {
              const s = run.summary;
              return (
                <tr
                  key={run.id}
                  tabIndex={0}
                  onClick={() => void navigate(`/runs/${run.id}`)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void navigate(`/runs/${run.id}`);
                  }}
                >
                  <td>
                    <strong>#{run.id}</strong> <span className="muted">{run.label}</span>
                  </td>
                  <td>{formatDateTime(run.started_at ?? run.created_at)}</td>
                  <td className="num">{formatDuration(run.duration_ms)}</td>
                  <td className="num">{s.total ?? 0}</td>
                  <td className="summary-cell">
                    <Tag tone="info">{s.created ?? 0} new</Tag>
                    <Tag tone="success">{s.merged ?? 0} merged</Tag>
                    <Tag tone="warning">{s.needs_review ?? 0} review</Tag>
                    <Tag>{s.duplicate_deliveries ?? 0} repeated</Tag>
                    {(s.errors ?? 0) > 0 && <Tag tone="danger">{s.errors} errors</Tag>}
                  </td>
                  <td>
                    <Tag tone={run.status === "COMPLETED" ? "neutral" : "warning"}>
                      {run.status.toLowerCase()}
                    </Tag>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function RunPage() {
  const runId = Number(useParams().runId);
  const run = useRun(runId);
  if (run.isPending) return <Loading />;
  if (run.isError) return <ErrorState error={run.error} />;
  return (
    <Card title={`Run #${run.data.id} · ${run.data.label}`}>
      <RunResults run={run.data} />
    </Card>
  );
}
