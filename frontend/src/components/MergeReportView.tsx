import type { MergeReport } from "../api/types";
import { fieldLabel } from "../lib/format";
import { Tag, Value } from "./ui";

const RESOLUTION_TEXT: Record<string, string> = {
  KEPT: "kept",
  FILLED: "filled from secondary",
  CONFLICT_KEPT: "conflict · primary kept",
  CONFLICT_REPLACED: "conflict · secondary chosen",
  UNION: "united",
  APPENDED: "appended",
  PROCESS: "primary process kept",
};

export function MergeReportView({ report }: { report: MergeReport }) {
  return (
    <div className="stack">
      <p>
        Deal <strong>#{report.secondary_deal_id}</strong> merged into{" "}
        <strong>#{report.primary_deal_id}</strong>
        {report.conflicts.length > 0 && (
          <>
            {" "}
            · <Tag tone="warning">{report.conflicts.length} conflicts resolved</Tag>
          </>
        )}
      </p>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Field</th>
              <th>Primary #{report.primary_deal_id}</th>
              <th>Secondary #{report.secondary_deal_id}</th>
              <th>Result</th>
              <th>Rule</th>
            </tr>
          </thead>
          <tbody>
            {report.fields.map((f) => (
              <tr key={f.key} className={f.conflict ? "conflict" : undefined}>
                <th>{fieldLabel(f.key)}</th>
                <td>
                  <Value value={f.primary} />
                </td>
                <td>
                  <Value value={f.secondary} />
                </td>
                <td>
                  <strong>
                    <Value value={f.result} />
                  </strong>
                </td>
                <td>
                  <span className="muted">{RESOLUTION_TEXT[f.resolution] ?? f.resolution}</span>
                  {f.note && <div className="note">{f.note}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid-2">
        <div>
          <h4>Contacts on the merged deal</h4>
          <ul className="plain">
            {report.contacts.map((c) => (
              <li key={c.contact_id}>
                <span className="mono">#{c.contact_id}</span>{" "}
                <Tag tone={c.status === "ADDED" ? "success" : "neutral"}>
                  {c.status.toLowerCase()}
                </Tag>
                {c.is_primary && <Tag tone="info">primary</Tag>}
                {c.note && <span className="muted"> {c.note}</span>}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h4>Documents on the merged deal</h4>
          <ul className="plain">
            {report.files.map((f) => (
              <li key={`${f.field_code}:${f.file_id}`}>
                <span className="mono">#{f.file_id}</span> {fieldLabel(f.field_code)}{" "}
                <Tag tone={f.status === "ADDED" ? "success" : "neutral"}>
                  {f.status.toLowerCase()}
                </Tag>
                {f.is_current ? <Tag tone="success">current</Tag> : <Tag>previous version</Tag>}
                <span className="muted"> from #{f.source_deal_id}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
