import type { DealView } from "../api/types";
import { changedKeys } from "./deals";

const agreement: DealView["attachments"][number] = {
  file_id: 501,
  field_code: "signed_agreement",
  is_current: true,
  source_deal_id: 1001,
  name: "contract.pdf",
  mime_type: "application/pdf",
  size: 1,
};

const before: DealView = {
  id: 1001,
  title: "Online application",
  category_id: 1,
  pipeline: "Sales US",
  stage_id: "IN_PROGRESS",
  stage_semantic: "OPEN",
  closed: false,
  assigned_by_id: 15,
  source_id: "WEB",
  source_description: null,
  opportunity: 1500,
  currency_id: "USD",
  comments: "Call on Friday",
  custom_fields: { signed_agreement: 501, academic_transcripts: [506] },
  student_names: [{ value: "John Smith", source: "student_name" }],
  merged_into_id: null,
  version: 1,
  created_at: "2026-03-02T12:00:00Z",
  updated_at: "2026-03-02T12:00:00Z",
  contacts: [
    { contact_id: 101, is_primary: true, sort: 0, name: "Anna Smith", communications: [] },
  ],
  attachments: [agreement],
};

test("detects changed fields, added contacts and attached files", () => {
  const after: DealView = {
    ...before,
    version: 2,
    comments: "Call on Friday\n\n[From deal 1031] Registration paid",
    custom_fields: { ...before.custom_fields, payment_proof: 507 },
    contacts: [
      ...before.contacts,
      { contact_id: 114, is_primary: false, sort: 1, name: "Ada Shaw", communications: [] },
    ],
    attachments: [
      ...before.attachments,
      { ...agreement, file_id: 502, is_current: false, source_deal_id: 1031 },
    ],
  };
  expect(changedKeys(before, after)).toEqual(
    new Set([
      "comments",
      "custom_fields.payment_proof",
      "contact:114",
      "file:signed_agreement:502",
    ]),
  );
});

test("a newly created deal has nothing to compare against", () => {
  expect(changedKeys(undefined, before).size).toBe(0);
});
