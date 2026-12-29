"""Application intake: validate, resolve contacts, detect duplicates, merge or flag.

One entry point - ``ApplicationProcessor.process`` - is used for mock scenarios, pasted
custom requests and the public API alike. It must run inside a transaction owned by the
caller; every write it makes is committed or rolled back together.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.decision import DecisionPlan, Outcome, decide
from app.domain.matching import IncomingContext, assess_candidates
from app.domain.merge import plan_merge
from app.domain.model import Catalog, ContactInfo, DealContact, DealState, IdentityRole
from app.domain.names import extract_student_names
from app.domain.normalize import normalize_identifier, normalize_person_name
from app.errors import IdempotencyConflict, UnknownReference, ValidationFailed
from app.services.contracts import ContractValidator
from app.services.merging import apply_merge
from app.services.payloads import (
    communications_from,
    deal_from_payload,
    parse_timestamp,
    payload_hash,
    referenced_file_ids,
)
from app.services.repository import CrmRepository, load_catalog

MAX_REQUEST_ID_LENGTH = 128


@dataclass(frozen=True, slots=True)
class ResolvedContact:
    contact_id: int
    is_primary: bool
    sort: int
    resolution: str  # REFERENCED | MATCHED | CREATED
    note: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "is_primary": self.is_primary,
            "sort": self.sort,
            "resolution": self.resolution,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    outcome: Outcome
    reason: str
    deal_id: int | None
    primary_deal_id: int | None
    affected_deal_ids: list[int]
    decision: dict[str, Any]


def _names_compatible(data: dict[str, Any], existing: ContactInfo) -> bool:
    for incoming, stored in (
        (data.get("first_name"), existing.first_name),
        (data.get("last_name"), existing.last_name),
    ):
        a, b = normalize_person_name(incoming), normalize_person_name(stored)
        if a and b and a != b:
            return False
    return True


def _identifiers(deal: DealState, catalog: Catalog) -> set[tuple[str, str]]:
    return {
        (d.code, value)
        for d in catalog.identity_fields
        if d.identity_role is IdentityRole.MATCH_KEY
        and (value := normalize_identifier(deal.custom_fields.get(d.code))) is not None
    }


class ApplicationProcessor:
    def __init__(self, validator: ContractValidator, default_phone_region: str | None) -> None:
        self.validator = validator
        self.region = default_phone_region

    async def process(
        self, session: AsyncSession, workspace_id: int, body: Any
    ) -> ProcessingResult:
        if not isinstance(body, dict):
            raise ValidationFailed("The request body must be a JSON object")
        payload = dict(body)
        request_id = payload.pop("request_id", None)
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValidationFailed("request_id is required and must be a non-empty string")
        if len(request_id) > MAX_REQUEST_ID_LENGTH:
            raise ValidationFailed(f"request_id is longer than {MAX_REQUEST_ID_LENGTH} characters")

        catalog = await load_catalog(session)
        repo = CrmRepository(session, workspace_id, catalog)
        await repo.lock()

        digest = payload_hash(body)
        previous = await repo.processed_request(request_id)
        if previous is not None:
            if previous.payload_hash != digest:
                raise IdempotencyConflict(
                    f"request_id '{request_id}' was already used for a different payload",
                    {"processed_at": previous.created_at.isoformat(), "deal_id": previous.deal_id},
                )
            return self._replay(request_id, previous.decision, previous.created_at.isoformat())

        self.validator.validate_deal(payload)
        await self._check_references(repo, payload, catalog)
        created_at = parse_timestamp(payload["created_at"])
        resolved = await self._resolve_contacts(repo, payload["contacts"], created_at)

        deal_id = await repo.next_id("deal")
        links = [DealContact(r.contact_id, r.is_primary, r.sort) for r in resolved]
        incoming = deal_from_payload(payload, deal_id, links, catalog)
        await repo.insert_deal(incoming)

        plan, candidates, context = await self._detect(repo, incoming, resolved, catalog)
        involved = self._involved(plan, deal_id)
        before = await repo.render(involved)
        states = {**candidates, deal_id: incoming}
        merges, review_cases, notes = await self._apply(repo, plan, states, request_id)

        affected = sorted(involved | {deal_id})
        decision = {
            "request_id": request_id,
            "outcome": plan.outcome.value,
            "reason": plan.reason,
            "deal_id": deal_id,
            "primary_deal_id": plan.primary_id,
            "affected_deal_ids": affected,
            "application": {
                "contacts": [r.to_dict() for r in resolved],
                "student_names": [n.to_dict() for n in context.names],
                "identifiers": [
                    {"field": code, "value": value}
                    for code, value in _identifiers(incoming, catalog)
                ],
            },
            "candidates": [a.to_dict() for a in plan.assessments],
            "primary_selection": plan.selection.to_dict() if plan.selection else None,
            "merges": merges,
            "review_cases": review_cases,
            "linked_previous_deals": list(plan.previous_links),
            "notes": notes,
            "before": {str(k): v for k, v in before.items()},
            "after": {str(k): v for k, v in (await repo.render(affected)).items()},
        }
        await repo.insert_processed_request(
            request_id=request_id,
            payload_hash=digest,
            deal_id=deal_id,
            outcome=plan.outcome.value,
            decision=decision,
        )
        return ProcessingResult(
            plan.outcome, plan.reason, deal_id, plan.primary_id, affected, decision
        )

    # -- steps ---------------------------------------------------------------------------

    @staticmethod
    def _replay(request_id: str, original: dict[str, Any], processed_at: str) -> ProcessingResult:
        reason = (
            f"Repeated delivery of {request_id} (first processed {processed_at} as "
            f"{original['outcome']}, deal {original['primary_deal_id']}); nothing was changed"
        )
        decision = {
            "request_id": request_id,
            "outcome": Outcome.DUPLICATE_DELIVERY.value,
            "reason": reason,
            "deal_id": original["deal_id"],
            "primary_deal_id": original["primary_deal_id"],
            "affected_deal_ids": [],
            "original": {
                "outcome": original["outcome"],
                "reason": original["reason"],
                "processed_at": processed_at,
                "affected_deal_ids": original["affected_deal_ids"],
            },
        }
        return ProcessingResult(
            Outcome.DUPLICATE_DELIVERY,
            reason,
            original["deal_id"],
            original["primary_deal_id"],
            [],
            decision,
        )

    async def _check_references(
        self, repo: CrmRepository, payload: dict[str, Any], catalog: Catalog
    ) -> None:
        problems: list[dict[str, Any]] = []
        if payload["category_id"] not in catalog.pipelines:
            problems.append({"path": "/category_id", "message": "unknown pipeline"})
        if payload["stage_id"] not in catalog.stages:
            problems.append({"path": "/stage_id", "message": "unknown stage"})
        contact_ids = [c["contact"]["id"] for c in payload["contacts"] if "id" in c["contact"]]
        missing = set(contact_ids) - await repo.existing_contact_ids(contact_ids)
        problems += [
            {"path": "/contacts", "message": f"unknown contact {i}"} for i in sorted(missing)
        ]
        file_ids = referenced_file_ids(payload["custom_fields"], catalog)
        missing = file_ids - await repo.existing_file_ids(file_ids)
        problems += [
            {"path": "/custom_fields", "message": f"unknown file {i}"} for i in sorted(missing)
        ]
        if problems:
            raise UnknownReference("The application references unknown records", problems)

    async def _resolve_contacts(
        self, repo: CrmRepository, entries: list[dict[str, Any]], created_at: Any
    ) -> list[ResolvedContact]:
        resolved: dict[int, ResolvedContact] = {}
        for index, entry in enumerate(entries):
            data = entry["contact"]
            if "id" in data:
                contact_id, resolution, note = data["id"], "REFERENCED", "Referenced by ID"
            else:
                contact_id, resolution, note = await self._match_or_create(repo, data, created_at)
            sort = entry.get("sort", index)
            if contact_id in resolved:
                first = resolved[contact_id]
                resolved[contact_id] = replace(
                    first,
                    is_primary=first.is_primary or entry["is_primary"],
                    sort=min(first.sort, sort),
                    note=f"{first.note}; listed more than once in the application",
                )
            else:
                resolved[contact_id] = ResolvedContact(
                    contact_id, entry["is_primary"], sort, resolution, note
                )
        return sorted(resolved.values(), key=lambda r: (r.sort, r.contact_id))

    async def _match_or_create(
        self, repo: CrmRepository, data: dict[str, Any], created_at: Any
    ) -> tuple[int, str, str]:
        """Reuse a contact with the same phone/email/IM unless the names contradict it.

        Reuse is additive (new phones/emails and blank names are filled in); nothing that
        other deals rely on is overwritten. A shared value with a different name is a
        different person in the same family - a new contact is created.
        """
        comms = communications_from(data, self.region)
        raw = {(c.type, c.normalized): c.value for c in comms}
        matches = await repo.find_contacts_by_values(set(raw))
        existing = await repo.load_contacts(matches)
        compatible = sorted(cid for cid in matches if _names_compatible(data, existing[cid]))

        def described(contact_id: int) -> str:
            return ", ".join(f"{t.lower()} {raw[(t, v)]}" for t, v in sorted(matches[contact_id]))

        if len(compatible) == 1:
            contact_id = compatible[0]
            added = await repo.add_communications(contact_id, comms)
            filled = await repo.fill_blank_contact_names(
                contact_id, data.get("first_name"), data.get("last_name")
            )
            note = f"Matched existing contact {contact_id} by {described(contact_id)}"
            if added or filled:
                await repo.touch_contact(contact_id)
                extras = [f"{added} new communication(s)"] if added else []
                note += f"; added {', '.join(extras + filled)}"
            return contact_id, "MATCHED", note

        contact_id = await repo.next_id("contact")
        await repo.insert_contact(contact_id, data, comms, created_at)
        if len(compatible) > 1:
            ids = ", ".join(map(str, compatible))
            note = f"New contact: the details match several contacts ({ids}), none was guessed"
        elif matches:
            owners = ", ".join(f"{cid} ({existing[cid].display_name})" for cid in sorted(matches))
            note = f"New contact: shares details with contact {owners}, but the name differs"
        else:
            note = "New contact"
        return contact_id, "CREATED", note

    async def _detect(
        self,
        repo: CrmRepository,
        incoming: DealState,
        resolved: list[ResolvedContact],
        catalog: Catalog,
    ) -> tuple[DecisionPlan, dict[int, DealState], IncomingContext]:
        own = await repo.load_contacts(incoming.contact_ids)
        values = set().union(*(c.normalized_values for c in own.values()))
        sharing = await repo.find_contacts_by_values(values)
        candidate_ids = await repo.candidate_deal_ids(
            set(own) | set(sharing), _identifiers(incoming, catalog), exclude=incoming.id
        )
        candidates = await repo.load_deals(candidate_ids)
        contacts = await repo.load_contacts(
            set(own) | {c for d in candidates.values() for c in d.contact_ids}
        )
        context = IncomingContext(
            incoming,
            extract_student_names(incoming.custom_fields, incoming.title, incoming.comments),
            {r.contact_id: r.note.lower() for r in resolved if r.resolution == "MATCHED"},
        )
        names = {
            d.id: extract_student_names(d.custom_fields, d.title, d.comments)
            for d in candidates.values()
        }
        assessments = assess_candidates(
            context, list(candidates.values()), names, contacts, catalog
        )
        distinct = await repo.distinct_pairs(set(candidates) | {incoming.id})
        plan = decide(
            incoming, assessments, {**candidates, incoming.id: incoming}, catalog, distinct
        )
        return plan, candidates, context

    @staticmethod
    def _involved(plan: DecisionPlan, deal_id: int) -> set[int]:
        ids = {plan.primary_id, *plan.secondary_ids, *plan.previous_links}
        ids |= {r.candidate_id for r in plan.reviews}
        return ids - {deal_id}

    async def _apply(
        self,
        repo: CrmRepository,
        plan: DecisionPlan,
        states: dict[int, DealState],
        request_id: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
        merges: list[dict[str, Any]] = []
        notes: list[str] = []
        primary = states[plan.primary_id]
        for secondary_id in plan.secondary_ids:
            secondary = states[secondary_id]
            merge_plan = plan_merge(primary, secondary, repo.catalog)
            primary, merge_id = await apply_merge(
                repo, primary, secondary, merge_plan, mode="AUTO", actor="system",
                request_id=request_id,
            )  # fmt: skip
            merges.append({"merge_id": merge_id, **merge_plan.report()})
        states[primary.id] = primary

        review_cases: list[dict[str, Any]] = []
        assessments = {a.deal_id: a for a in plan.assessments}
        for review in plan.reviews:
            existing = await repo.open_review_case_id(review.anchor_id, review.candidate_id)
            if existing is not None:
                notes.append(
                    f"Deals {review.anchor_id} and {review.candidate_id} are already awaiting "
                    f"review in case {existing}"
                )
                continue
            versions = {str(i): states[i].version for i in (review.anchor_id, review.candidate_id)}
            case_id = await repo.insert_review_case(
                deal_id=review.anchor_id,
                candidate_deal_id=review.candidate_id,
                request_id=request_id,
                reason=review.reason,
                evidence=assessments[review.candidate_id].to_dict(),
                deal_versions=versions,
            )
            review_cases.append(
                {
                    "id": case_id,
                    "deal_id": review.anchor_id,
                    "candidate_deal_id": review.candidate_id,
                    "reason": review.reason,
                }
            )

        anchor = plan.primary_id
        for lost_id in plan.previous_links:
            await repo.insert_link(
                anchor, lost_id, "PREVIOUS_DEAL", request_id=request_id,
                note="Earlier lost deal of the same student",
            )  # fmt: skip
        return merges, review_cases, notes
