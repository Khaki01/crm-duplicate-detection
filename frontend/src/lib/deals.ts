import type { DealView, Json } from "../api/types";

const CORE_FIELDS: (keyof DealView)[] = [
  "title",
  "assigned_by_id",
  "source_id",
  "opportunity",
  "currency_id",
  "comments",
];

export function dealFields(deal: DealView): [string, Json | undefined][] {
  return [
    ...CORE_FIELDS.map((key) => [key, deal[key] as Json] as [string, Json]),
    ...Object.entries(deal.custom_fields).map(
      ([key, value]) => [`custom_fields.${key}`, value] as [string, Json],
    ),
  ];
}

/** Keys that differ between two snapshots of the same deal (fields, contacts, documents). */
export function changedKeys(before: DealView | undefined, after: DealView): Set<string> {
  const changed = new Set<string>();
  if (!before) return changed;
  const old = new Map(dealFields(before).map(([k, v]) => [k, JSON.stringify(v)]));
  for (const [key, value] of dealFields(after)) {
    if (old.get(key) !== JSON.stringify(value)) changed.add(key);
  }
  const oldContacts = new Set(before.contacts.map((c) => c.contact_id));
  for (const c of after.contacts)
    if (!oldContacts.has(c.contact_id)) changed.add(`contact:${c.contact_id}`);
  const oldFiles = new Set(before.attachments.map((a) => `${a.field_code}:${a.file_id}`));
  for (const a of after.attachments) {
    if (!oldFiles.has(`${a.field_code}:${a.file_id}`))
      changed.add(`file:${a.field_code}:${a.file_id}`);
  }
  return changed;
}
