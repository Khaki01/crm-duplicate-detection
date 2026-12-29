# Design

## Architecture

```text
HTTP (FastAPI routes)      thin: validation of the HTTP envelope, transaction boundary
  └─ services/             orchestration and persistence: applications, reviews, runs, repository
       └─ domain/          pure rules, no I/O: normalization, names, matching, primary, merge
PostgreSQL                 source of truth, constraints, advisory locks
```

Every business rule lives in `backend/app/domain` and is unit-tested without a database.
Mock scenarios, pasted requests and `POST /applications` all call the same
`ApplicationProcessor.process`.

**Workspaces.** Each run imports `initial_state` into its own workspace (all CRM tables are
keyed by `workspace_id`), so a run always starts from a fresh copy with the original IDs,
new IDs are deterministic (`1016`, `1017`, …) and earlier runs remain inspectable and
reviewable after later runs. A production CRM is a single workspace.

## Data model changes

| Limitation of the initial model | Change |
| --- | --- |
| Phones/emails stored only as typed; `+1 (202) 555-0102` ≠ `+12025550102` | `contact_communications.value_normalized` (E.164 / lower-case), indexed `(workspace, type, value)`; unique per contact |
| Payment IDs buried in JSONB, not indexable | `deal_match_keys` – identity fields extracted from `custom_fields`, indexed |
| Single-file fields (`signed_agreement`) can hold one file – a merge loses the other | `deal_attachments` ledger: every file ever linked, with `source_deal_id`; the field keeps the *current* file |
| No trace of merges | `deals.merged_into_id`, `deal_merges` (report + snapshots of both deals before the merge) |
| Merge semantics hard-coded per field, 350+ changing fields | `custom_field_definitions` registry: `kind` (SCALAR/LIST/FILE/FILE_LIST) and `identity_role` (MATCH_KEY/DISCRIMINATOR). Unregistered fields are merged by value shape |
| Pipeline/stage rules tied to literal IDs and codes | `pipelines` (`region`, `can_be_primary`, `primary_rank`, `is_duplicate_archive`) and `deal_stages` (`semantic` OPEN/WON/LOST/DUPLICATE, funnel `sort`) |
| "Exactly one primary contact" was a comment | Partial unique index `deal_contacts (workspace, deal) WHERE is_primary` + schema `minContains/maxContains: 1` |
| No idempotency | `processed_requests (workspace, request_id)` with payload hash and the stored decision |
| No manual review, no "these are different" memory | `review_cases` (system evidence, deal versions, resolution) and `deal_links` (`PREVIOUS_DEAL`, `DISTINCT`) |
| Concurrent edits silently overwrite | `deals.version`, `contacts.version` – optimistic locking |
| Money without currency | `CHECK (opportunity IS NULL OR currency_id IS NOT NULL)` |

## JSON Schema revisions (`/schemas`)

- Draft 2020-12 (`minContains/maxContains`, `unevaluatedProperties`).
- `category_id`/`stage_id`: validated against reference tables instead of enums.
- A deal's contact is **either** `{"id": …}` **or** details without an ID – an application can
  never overwrite a contact that other deals share.
- A contact must carry something identifying (name, phone, email or IM).
- `im.value_type` is the channel (`WHATSAPP`, `TELEGRAM`, …) – WORK/HOME meant nothing for messengers.
- Amount requires a currency; `assigned_by_id`, `source_id`, `currency_id` may be `null`.
- New optional `student_birthdate` (different birthdates prove different children).
- Read-only `version`, `merged_into_id`, `attachments`, `value_normalized`.
- All supplied data validates unchanged (tested).

## Duplicate detection

1. **Contact resolution.** `{"id"}` → that contact. Details → reuse the contact with the same
   normalized phone/email/IM unless the name contradicts it (then a new contact: same family,
   different person). Reuse only adds data; several matching contacts → no guessing, new contact.
2. **Candidates** = deals sharing a contact (directly or via a shared phone/email) or an
   identity key (payment ID). Index lookups only; names are never used to search
   (common names would produce noise).
3. **Student names** are read from `student_legal_name`, first+last, `student_name`, and
   title/comments after an explicit marker (`Student: Ray Sam`). Compared as EXACT
   (order/case/diacritics-insensitive), SIMILAR (typo ≤ 1–2 edits, or one name contained in
   the other), DIFFERENT or MISSING. Legal names decide when both deals have one.
4. **Identity** – are they the same student?

   | name \ link | contact | payment ID | both |
   | --- | --- | --- | --- |
   | EXACT | SAME | SAME | SAME |
   | SIMILAR | POSSIBLE | POSSIBLE | SAME |
   | MISSING | POSSIBLE | SAME* | SAME* |
   | DIFFERENT | DIFFERENT (sibling) | POSSIBLE | POSSIBLE |

   \* POSSIBLE if the family enrolls several children. Different payment IDs downgrade SAME to
   POSSIBLE; different birthdates mean DIFFERENT.
5. **Eligibility** – what may be done with that deal:

   | Candidate | Verdict |
   | --- | --- |
   | DUPLICATE stage / already merged | ignored |
   | DIFFERENT student | distinct (new deal) |
   | other region (Sales US ↔ Sales MENA) | ignored |
   | LOST | new deal continues, linked as `PREVIOUS_DEAL` |
   | WON | review – a completed sale is never reopened automatically |
   | OPEN + SAME | **automatic merge** |
   | OPEN + POSSIBLE | **review** |

6. **Decision.** All auto-merge candidates plus the application form one cluster merged into a
   primary deal. If two of them were marked *distinct* by a rep, nothing is guessed – review.
   Outcome: MERGED, else NEEDS_REVIEW, else CREATED.

**Why fuzzy evidence never auto-merges alone:** a wrong merge hides a child's deal and
disrupts two reps; a review costs one click and is pre-filled with the suggestion.

## Primary deal

Among cluster deals in pipelines that `can_be_primary`, lowest key wins:
pipeline `primary_rank` (Enrollment before Sales) → existing deal before the new application
(keeps the current process and rep) → furthest funnel stage (`stage.sort`) → oldest → lowest
ID. Reactivation/Duplicates can be absorbed but never be primary – so in `req-09` the new
deal absorbs reactivation deal 1009. The decisive factor is reported.

## Merge rules

| Value | Rule |
| --- | --- |
| Pipeline, stage, closed | Primary's – the running process is kept |
| Scalars (rep, source, grade, …) | equal → same; one blank → the other; both differ → primary's (or the reviewer's choice), conflict reported |
| Amount + currency | One value; never mixed across deals |
| Comments | Appended with `[From deal N]` |
| Lists, file lists | Union, primary order first; `[]` never removes anything |
| Single file | Primary's file stays current; the other stays attached as a previous version |
| Contacts | Secondary contacts added as additional contacts; contacts and their other deals untouched |
| Secondary deal | Archived as an immutable record: Duplicates pipeline, `DUPLICATE`, `merged_into_id` |

**Blank** = omitted, `null`, `""`, whitespace, `[]`. **`0` and `false` are values.** For typed
columns omitted and `null` are the same (SQL `NULL`); in `custom_fields` key presence is kept.

`req-16` vs deal 1001: rep 15, IN_PROGRESS and 1500 USD are kept (conflicts reported);
agreement 501 stays current and **502 stays attached** (same name, different file – both
reachable); proof 507 fills the empty field; certificates become 503, 504, 505; **506 is kept**
– the empty transcripts list removes nothing; contact 114 is added, 101 stays primary;
comments are appended.

## Reliability

| Case | Mechanism | Test |
| --- | --- | --- |
| Redelivery | `processed_requests`: same `request_id` + same payload → stored result, no writes; different payload → 409 | `test_redelivery_*`, `test_concurrent_redelivery_*` |
| Simultaneous applications | `pg_advisory_xact_lock(workspace)` serializes the read-decide-write step; the second sees the first's deal | `test_simultaneous_applications_*` |
| Failure while moving documents | One transaction per application; any error rolls back everything; the request can be retried | `test_failure_during_document_transfer_*` |
| Stale review | Client sends the versions it saw; rows locked, versions compared → 409; deals merged elsewhere supersede open cases | `test_stale_versions_*`, `test_case_is_superseded_*` |
| Failing request in a run | Recorded with its reason, the run continues | `test_run_records_errors_and_continues` |

## Trade-offs and next steps

- **Lock granularity.** One advisory lock per workspace is simple and provably race-free; at
  ~20 ms per application it is far from a bottleneck at this volume. Scaling path: lock the
  normalized identity keys instead, with sequence-based IDs.
- **Runs** execute as in-process asyncio tasks; a restart marks unfinished runs INTERRUPTED. A
  production intake would use a queue (Celery/Taskiq) – idempotency already makes retries safe.
- **Names** are compared on tokens without transliteration (Arabic/Cyrillic ↔ Latin) – the
  next step for MENA, together with phone default region per pipeline.
- **Auth** is out of scope; the reviewer name is free text.
