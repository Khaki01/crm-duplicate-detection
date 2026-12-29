import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../api/client";
import { useResolveReview, useReviewCase } from "../api/hooks";
import type { ReviewCaseDetail } from "../api/types";
import { DealCard } from "../components/DealCard";
import { Card, ErrorState, Loading, Tag, Value } from "../components/ui";
import { fieldLabel, formatDateTime } from "../lib/format";

function Resolved({ detail }: { detail: ReviewCaseDetail }) {
  const { case: c } = detail;
  return (
    <div className="alert alert-info">
      This case is <strong>{c.status.toLowerCase()}</strong>
      {c.resolved_by && ` by ${c.resolved_by}`}{" "}
      {c.resolved_at && `on ${formatDateTime(c.resolved_at)}`}
      {c.resolution?.note && <> — “{c.resolution.note}”</>}
    </div>
  );
}

function ReviewForm({ detail, ws }: { detail: ReviewCaseDetail; ws: number }) {
  const caseId = detail.case.id;
  const ids = [detail.case.deal_id, detail.case.candidate_deal_id];
  const [primaryId, setPrimaryId] = useState(detail.suggested_primary_id);
  const [overrides, setOverrides] = useState<Record<string, number>>({});
  const [reviewer, setReviewer] = useState("reviewer");
  const [note, setNote] = useState("");
  const resolve = useResolveReview(ws, caseId);

  const blockers = detail.merge_blockers[String(primaryId)] ?? [];
  const conflicts = detail.fields.filter((f) => f.needs_choice);
  const choiceFor = (key: string) => overrides[key] ?? primaryId;
  const stale = resolve.error instanceof ApiError && resolve.error.code === "stale_data";
  const base = {
    expected_versions: detail.current_versions,
    resolved_by: reviewer,
    note: note || undefined,
  };

  const merge = () => {
    const choices = Object.fromEntries(conflicts.map((f) => [f.key, choiceFor(f.key)]));
    resolve.mutate({ action: "merge", payload: { ...base, primary_deal_id: primaryId, choices } });
  };

  return (
    <div className="stack">
      <Card title="1 · Which deal continues?">
        <div className="choice-row">
          {ids.map((id) => (
            <label key={id} className={primaryId === id ? "option option-active" : "option"}>
              <input
                type="radio"
                name="primary"
                checked={primaryId === id}
                onChange={() => {
                  setPrimaryId(id);
                }}
              />
              Deal #{id}
              {id === detail.suggested_primary_id && <Tag tone="info">suggested</Tag>}
            </label>
          ))}
        </div>
        <p className="muted small">{detail.suggestion_reason}</p>
        {blockers.map((b) => (
          <div key={b} className="alert alert-warning">
            {b}
          </div>
        ))}
      </Card>

      <Card title={`2 · Values to keep (${conflicts.length} conflicting)`}>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Field</th>
                {ids.map((id) => (
                  <th key={id}>Deal #{id}</th>
                ))}
                <th>On merge</th>
              </tr>
            </thead>
            <tbody>
              {detail.fields
                .filter((f) => f.differs)
                .map((f) => (
                  <tr key={f.key} className={f.needs_choice ? "conflict" : undefined}>
                    <th>{fieldLabel(f.key)}</th>
                    {ids.map((id) => (
                      <td key={id}>
                        {f.needs_choice ? (
                          <label className="inline-choice">
                            <input
                              type="radio"
                              name={f.key}
                              checked={choiceFor(f.key) === id}
                              onChange={() => {
                                setOverrides({ ...overrides, [f.key]: id });
                              }}
                            />
                            <Value value={f.values[String(id)]} />
                          </label>
                        ) : (
                          <Value value={f.values[String(id)]} />
                        )}
                      </td>
                    ))}
                    <td className="muted">
                      {f.needs_choice
                        ? f.kind === "FILE"
                          ? "chosen file is current, the other stays attached"
                          : "your choice"
                        : f.kind === "TEXT"
                          ? "appended"
                          : f.kind.includes("LIST")
                            ? "united"
                            : "the non-empty value"}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">
          Contacts are always united and no document is ever dropped. The other deal is archived in
          the Duplicates pipeline with a link to the deal that continues.
        </p>
      </Card>

      <Card title="3 · Decide">
        <div className="form-row">
          <label>
            Reviewed by
            <input
              value={reviewer}
              onChange={(e) => {
                setReviewer(e.target.value);
              }}
            />
          </label>
          <label className="grow">
            Note
            <input
              value={note}
              placeholder="optional"
              onChange={(e) => {
                setNote(e.target.value);
              }}
            />
          </label>
        </div>
        {stale && (
          <div className="alert alert-warning">
            Somebody changed these deals while you were comparing them. Nothing was saved — reload
            to see the current data.
          </div>
        )}
        {resolve.isError && !stale && <ErrorState error={resolve.error} />}
        <div className="button-row">
          <button
            className="button button-primary"
            disabled={resolve.isPending || blockers.length > 0 || !reviewer.trim()}
            onClick={merge}
          >
            Merge into #{primaryId}
          </button>
          <button
            className="button"
            disabled={resolve.isPending || !reviewer.trim()}
            onClick={() => {
              resolve.mutate({ action: "distinct", payload: base });
            }}
          >
            Different students — keep both
          </button>
        </div>
      </Card>
    </div>
  );
}

export function ReviewPage() {
  const params = useParams();
  const ws = Number(params.workspaceId);
  const review = useReviewCase(ws, Number(params.caseId));
  if (review.isPending) return <Loading />;
  if (review.isError) return <ErrorState error={review.error} />;
  const detail = review.data;
  const deals = [detail.case.deal_id, detail.case.candidate_deal_id].map(
    (id) => detail.deals[String(id)],
  );

  return (
    <div className="stack">
      <Card title={`Review case #${detail.case.id}`}>
        <p className="lead">{detail.case.reason}</p>
        <ul className="plain">
          {detail.case.evidence.matched.map((e) => (
            <li key={e.detail}>✓ {e.detail}</li>
          ))}
          {detail.case.evidence.doubts.map((d) => (
            <li key={d}>? {d}</li>
          ))}
        </ul>
        {detail.case.request_id && (
          <p className="muted small">
            Raised by request <span className="mono">{detail.case.request_id}</span> on{" "}
            {formatDateTime(detail.case.created_at)}
          </p>
        )}
      </Card>
      {detail.case.status !== "OPEN" && <Resolved detail={detail} />}
      <div className="grid-2">
        {deals.map((deal) => deal && <DealCard key={deal.id} deal={deal} workspaceId={ws} />)}
      </div>
      {detail.case.status === "OPEN" ? (
        <ReviewForm key={JSON.stringify(detail.current_versions)} detail={detail} ws={ws} />
      ) : (
        <Link className="back" to={`/workspaces/${ws}/deals/${detail.case.deal_id}`}>
          Open deal #{detail.case.deal_id} →
        </Link>
      )}
    </div>
  );
}
