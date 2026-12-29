import { useState } from "react";
import { Link } from "react-router-dom";

import { useCreateRun, useRun, useRuns, useScenarios } from "../api/hooks";
import type { CreateRunPayload } from "../api/types";
import { RunResults } from "../components/RunResults";
import { Card, ErrorState, JsonBlock, Loading } from "../components/ui";
import { parseCustomRequests } from "../lib/format";

const EXAMPLE = `{
  "request_id": "custom-1",
  "title": "Online application",
  "category_id": 1,
  "stage_id": "NEW",
  "created_at": "2026-03-10T12:00:00Z",
  "contacts": [
    { "contact": { "phones": [{ "value_type": "MOBILE", "value": "+1 (202) 555-0102" }] },
      "is_primary": true, "sort": 0 }
  ],
  "custom_fields": { "student_name": "Smith John" }
}`;

function ScenarioList({ onRun, busy }: { onRun: (p: CreateRunPayload) => void; busy: boolean }) {
  const scenarios = useScenarios();
  if (scenarios.isPending) return <Loading />;
  if (scenarios.isError) return <ErrorState error={scenarios.error} />;
  return (
    <ol className="scenarios">
      {scenarios.data.map((s) => (
        <li key={s.index}>
          <div>
            <span className="mono muted">{s.request_id}</span>
            <span>{s.name}</span>
            <JsonBlock value={s.body} summary="body" />
          </div>
          <button
            className="button button-small"
            disabled={busy}
            onClick={() => {
              onRun({ mode: "SCENARIO", scenario_index: s.index });
            }}
          >
            Run
          </button>
        </li>
      ))}
    </ol>
  );
}

function CustomRequest({ onRun, busy }: { onRun: (p: CreateRunPayload) => void; busy: boolean }) {
  const [text, setText] = useState(EXAMPLE);
  const [error, setError] = useState<string | null>(null);
  const submit = () => {
    const parsed = parseCustomRequests(text);
    if (!parsed.ok) {
      setError(parsed.error);
      return;
    }
    setError(null);
    onRun({ mode: "CUSTOM", requests: parsed.requests });
  };
  return (
    <div className="stack">
      <p className="muted">
        One request body or an array of bodies, in the same format as <code>body</code> in
        mock.json. Runs on a fresh copy of the initial CRM state.
      </p>
      <textarea
        className="code-input"
        value={text}
        spellCheck={false}
        onChange={(e) => {
          setText(e.target.value);
        }}
        aria-label="Custom request JSON"
      />
      {error && <div className="alert alert-error">{error}</div>}
      <button className="button" disabled={busy} onClick={submit}>
        Run custom request
      </button>
    </div>
  );
}

export function DashboardPage() {
  const runs = useRuns();
  const createRun = useCreateRun();
  const [selected, setSelected] = useState<number>();
  const runId = selected ?? runs.data?.items[0]?.id;
  const run = useRun(runId);

  const start = (payload: CreateRunPayload) => {
    createRun.mutate(payload, {
      onSuccess: (created) => {
        setSelected(created.id);
      },
    });
  };

  return (
    <div className="dashboard">
      <aside className="stack">
        <Card
          title="Scenarios from mock.json"
          actions={
            <button
              className="button button-primary"
              disabled={createRun.isPending}
              onClick={() => {
                start({ mode: "ALL" });
              }}
            >
              Run all
            </button>
          }
        >
          <ScenarioList onRun={start} busy={createRun.isPending} />
        </Card>
        <Card title="Custom request">
          <CustomRequest onRun={start} busy={createRun.isPending} />
        </Card>
      </aside>

      <main className="stack">
        {createRun.isError && <ErrorState error={createRun.error} />}
        {runId === undefined && !runs.isPending && (
          <Card title="No runs yet">
            <p className="muted">Press “Run all” to process every scenario from mock.json.</p>
          </Card>
        )}
        {run.isError && <ErrorState error={run.error} />}
        {run.data && (
          <Card
            title={
              <>
                Run #{run.data.id} · {run.data.label}
              </>
            }
            actions={
              <Link className="button button-small" to={`/runs/${run.data.id}`}>
                Open run
              </Link>
            }
          >
            <RunResults run={run.data} />
          </Card>
        )}
      </main>
    </div>
  );
}
