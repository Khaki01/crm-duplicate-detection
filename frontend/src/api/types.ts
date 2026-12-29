export type Outcome = "CREATED" | "MERGED" | "NEEDS_REVIEW" | "DUPLICATE_DELIVERY" | "ERROR";
export type RunStatus = "QUEUED" | "RUNNING" | "COMPLETED" | "INTERRUPTED";
export type RunMode = "ALL" | "SCENARIO" | "CUSTOM";
export type ReviewStatus = "OPEN" | "MERGED" | "DISTINCT" | "SUPERSEDED";

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export type JsonObject = Record<string, Json>;

export interface Scenario {
  index: number;
  name: string;
  request_id: string | null;
  body: JsonObject;
}

export interface RunSummary {
  total: number;
  processed: number;
  created: number;
  merged: number;
  needs_review: number;
  duplicate_deliveries: number;
  errors: number;
}

export interface Run {
  id: number;
  workspace_id: number;
  mode: RunMode;
  label: string;
  status: RunStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  summary: Partial<RunSummary>;
}

export interface RunItem {
  id: number;
  position: number;
  scenario: string | null;
  scenario_index: number | null;
  is_prerequisite: boolean;
  request_id: string | null;
  status: "PENDING" | "DONE";
  outcome: Outcome | null;
  reason: string | null;
  deal_id: number | null;
  primary_deal_id: number | null;
  affected_deal_ids: number[];
  started_at: string | null;
  duration_ms: number | null;
}

export interface RunDetail extends Run {
  items: RunItem[];
}

export interface RunList {
  total: number;
  items: Run[];
}

export interface ApiErrorBody {
  code: string;
  message: string;
  details: unknown;
}

export interface StudentName {
  value: string;
  source: string;
}

export interface Communication {
  type: "PHONE" | "EMAIL" | "IM";
  value_type: string;
  value: string;
  value_normalized: string;
}

export interface DealContactView {
  contact_id: number;
  is_primary: boolean;
  sort: number;
  name: string;
  communications: Communication[];
}

export interface AttachmentView {
  file_id: number;
  field_code: string;
  is_current: boolean;
  source_deal_id: number;
  name: string;
  mime_type: string;
  size: number;
}

export interface DealView {
  id: number;
  title: string;
  category_id: number;
  pipeline: string;
  stage_id: string;
  stage_semantic: string;
  closed: boolean;
  assigned_by_id: number | null;
  source_id: string | null;
  source_description: string | null;
  opportunity: number | null;
  currency_id: string | null;
  comments: string | null;
  custom_fields: JsonObject;
  student_names: StudentName[];
  merged_into_id: number | null;
  version: number;
  created_at: string;
  updated_at: string;
  contacts: DealContactView[];
  attachments: AttachmentView[];
}

export interface Evidence {
  kind: "CONTACT" | "IDENTIFIER";
  detail: string;
}

export interface NameComparison {
  result: "EXACT" | "SIMILAR" | "DIFFERENT" | "MISSING";
  incoming: StudentName | null;
  existing: StudentName | null;
  detail: string;
}

export interface Candidate {
  deal_id: number;
  identity: "SAME" | "POSSIBLE" | "DIFFERENT";
  verdict: "AUTO_MERGE" | "REVIEW" | "LINK_PREVIOUS" | "DISTINCT" | "IGNORED";
  name: NameComparison;
  matched: Evidence[];
  doubts: string[];
  reason: string;
}

export interface RankEntry {
  deal_id: number;
  eligible: boolean;
  pipeline: string;
  stage: string;
  is_incoming: boolean;
  created_at: string;
  position: number | null;
}

export interface PrimarySelection {
  primary_deal_id: number | null;
  ranking: RankEntry[];
  reason: string;
}

export interface FieldOutcome {
  key: string;
  label: string;
  primary: Json;
  secondary: Json;
  result: Json;
  resolution: string;
  conflict: boolean;
  note: string | null;
}

export interface ContactOutcome {
  contact_id: number;
  status: "KEPT" | "ADDED";
  is_primary: boolean;
  sort: number;
  note: string | null;
}

export interface FileOutcome {
  file_id: number;
  field_code: string;
  status: "KEPT" | "ADDED";
  is_current: boolean;
  source_deal_id: number;
}

export interface MergeReport {
  merge_id?: number;
  primary_deal_id: number;
  secondary_deal_id: number;
  fields: FieldOutcome[];
  conflicts: string[];
  contacts: ContactOutcome[];
  files: FileOutcome[];
}

export interface ResolvedContact {
  contact_id: number;
  is_primary: boolean;
  sort: number;
  resolution: "REFERENCED" | "MATCHED" | "CREATED";
  note: string;
}

export interface Decision {
  request_id: string;
  outcome: Outcome;
  reason: string;
  deal_id: number;
  primary_deal_id: number;
  affected_deal_ids: number[];
  application?: {
    contacts: ResolvedContact[];
    student_names: StudentName[];
    identifiers: { field: string; value: string }[];
  };
  candidates?: Candidate[];
  primary_selection?: PrimarySelection | null;
  merges?: MergeReport[];
  review_cases?: { id: number; deal_id: number; candidate_deal_id: number; reason: string }[];
  linked_previous_deals?: number[];
  notes?: string[];
  before?: Record<string, DealView>;
  after?: Record<string, DealView>;
  original?: {
    outcome: Outcome;
    reason: string;
    processed_at: string;
    affected_deal_ids: number[];
  };
}

export interface ReviewCase {
  id: number;
  workspace_id: number;
  deal_id: number;
  candidate_deal_id: number;
  request_id: string | null;
  status: ReviewStatus;
  reason: string;
  evidence: Candidate;
  deal_versions: Record<string, number>;
  created_at: string;
  resolved_at: string | null;
  resolved_by: string | null;
  resolution: {
    action: "MERGE" | "DISTINCT" | "SUPERSEDED";
    note?: string | null;
    primary_deal_id?: number;
    secondary_deal_id?: number;
    choices?: Record<string, number>;
    merge_id?: number;
  } | null;
}

export interface RunItemDetail extends RunItem {
  run_id: number;
  workspace_id: number;
  body: Json;
  decision: Decision | null;
  error: ApiErrorBody | null;
  review_cases: ReviewCase[];
}

export interface ComparisonRow {
  key: string;
  label: string;
  kind: string;
  values: Record<string, Json>;
  differs: boolean;
  needs_choice: boolean;
}

export interface ReviewCaseDetail {
  case: ReviewCase;
  deals: Record<string, DealView>;
  current_versions: Record<string, number>;
  suggested_primary_id: number;
  suggestion_reason: string;
  fields: ComparisonRow[];
  merge_blockers: Record<string, string[]>;
  preview: MergeReport;
}

export interface DealMergeRecord {
  id: number;
  role: "PRIMARY" | "SECONDARY";
  primary_deal_id: number;
  secondary_deal_id: number;
  mode: "AUTO" | "MANUAL";
  actor: string;
  request_id: string | null;
  review_case_id: number | null;
  created_at: string;
  report: MergeReport;
}

export interface DealDetail {
  deal: DealView;
  origin: { request_id: string; outcome: Outcome; processed_at: string } | null;
  merges: DealMergeRecord[];
  links: {
    kind: "PREVIOUS_DEAL" | "DISTINCT";
    deal_id: number;
    note: string | null;
    created_at: string;
  }[];
  review_cases: ReviewCase[];
}

export interface CreateRunPayload {
  mode: RunMode;
  scenario_index?: number;
  requests?: Json[];
  label?: string;
}
