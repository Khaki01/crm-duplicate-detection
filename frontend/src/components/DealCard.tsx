import type { DealView } from "../api/types";
import { dealFields } from "../lib/deals";
import { fieldLabel } from "../lib/format";
import { DealLink, Tag, Value } from "./ui";

export function StageTag({ deal }: { deal: DealView }) {
  const tone = { OPEN: "info", WON: "success", LOST: "danger", DUPLICATE: "neutral" }[
    deal.stage_semantic
  ];
  return (
    <Tag tone={tone ?? "neutral"}>
      {deal.pipeline} · {deal.stage_id}
    </Tag>
  );
}

export function DealCard({
  deal,
  workspaceId,
  highlight = new Set<string>(),
  label,
}: {
  deal: DealView;
  workspaceId: number;
  highlight?: Set<string>;
  label?: string;
}) {
  return (
    <article className="deal-card">
      <header>
        <div>
          {label && <span className="eyebrow">{label}</span>}
          <h3>
            <DealLink workspaceId={workspaceId} dealId={deal.id} /> {deal.title}
          </h3>
        </div>
        <div className="deal-tags">
          <StageTag deal={deal} />
          <Tag>v{deal.version}</Tag>
          {deal.merged_into_id !== null && (
            <Tag tone="warning">merged into #{deal.merged_into_id}</Tag>
          )}
        </div>
      </header>

      {deal.student_names.length > 0 && (
        <p className="students">
          Student:{" "}
          {deal.student_names.map((n) => (
            <span key={n.source + n.value} title={`from ${n.source}`}>
              {n.value} <small className="muted">({n.source})</small>
            </span>
          ))}
        </p>
      )}

      <table className="table table-compact">
        <tbody>
          {dealFields(deal).map(([key, value]) => (
            <tr key={key} className={highlight.has(key) ? "changed" : undefined}>
              <th>{fieldLabel(key)}</th>
              <td>
                <Value value={value} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h4>Contacts</h4>
      <ul className="plain">
        {deal.contacts.map((c) => (
          <li
            key={c.contact_id}
            className={highlight.has(`contact:${c.contact_id}`) ? "changed" : undefined}
          >
            <span className="mono">#{c.contact_id}</span> {c.name}{" "}
            {c.is_primary && <Tag tone="info">primary</Tag>}
            <span className="muted">
              {" "}
              {c.communications.map((m) => m.value_normalized).join(" · ")}
            </span>
          </li>
        ))}
      </ul>

      {deal.attachments.length > 0 && (
        <>
          <h4>Documents</h4>
          <ul className="plain">
            {deal.attachments.map((a) => (
              <li
                key={`${a.field_code}:${a.file_id}`}
                className={
                  highlight.has(`file:${a.field_code}:${a.file_id}`) ? "changed" : undefined
                }
              >
                <span className="mono">#{a.file_id}</span> {a.name}{" "}
                <span className="muted">{fieldLabel(a.field_code)}</span>{" "}
                {a.is_current ? <Tag tone="success">current</Tag> : <Tag>previous version</Tag>}
                {a.source_deal_id !== deal.id && (
                  <span className="muted"> from #{a.source_deal_id}</span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}
