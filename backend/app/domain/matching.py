"""Candidate assessment: is an existing deal the same student as the application, and what to do.

Two independent questions are answered separately:

1. Identity - how sure are we that both deals are about the same student?
   Built from links (shared contact, shared payment ID) and the student-name comparison:

       name \\ links    contact only   identifier only   contact + identifier
       EXACT           SAME           SAME              SAME
       SIMILAR         POSSIBLE       POSSIBLE          SAME
       MISSING         POSSIBLE       SAME*             SAME*
       DIFFERENT       DIFFERENT      POSSIBLE          POSSIBLE

   (*) POSSIBLE when the family enrolls several children: one payment may cover all of them.
   A conflicting identity field (two different payment IDs) downgrades SAME to POSSIBLE;
   a conflicting discriminator (two different birthdates) means DIFFERENT.

2. Eligibility - what may be done with that deal given its pipeline and stage semantic.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.domain.model import Catalog, ContactInfo, DealState, IdentityRole, StageSemantic
from app.domain.names import NameComparison, NameMatch, StudentName, compare_names
from app.domain.normalize import normalize_identifier


class Identity(StrEnum):
    SAME = "SAME"
    POSSIBLE = "POSSIBLE"
    DIFFERENT = "DIFFERENT"


class Verdict(StrEnum):
    AUTO_MERGE = "AUTO_MERGE"
    REVIEW = "REVIEW"
    LINK_PREVIOUS = "LINK_PREVIOUS"
    DISTINCT = "DISTINCT"
    IGNORED = "IGNORED"


@dataclass(frozen=True, slots=True)
class Evidence:
    kind: str  # CONTACT | IDENTIFIER
    detail: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "detail": self.detail}


@dataclass(frozen=True, slots=True)
class Assessment:
    deal_id: int
    identity: Identity
    verdict: Verdict
    name: NameComparison
    matched: tuple[Evidence, ...]
    doubts: tuple[str, ...]
    reason: str

    @property
    def has_contact_link(self) -> bool:
        return any(e.kind == "CONTACT" for e in self.matched)

    def with_verdict(self, verdict: Verdict, reason: str) -> Assessment:
        return Assessment(
            self.deal_id, self.identity, verdict, self.name, self.matched, self.doubts, reason
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "deal_id": self.deal_id,
            "identity": self.identity.value,
            "verdict": self.verdict.value,
            "name": self.name.to_dict(),
            "matched": [e.to_dict() for e in self.matched],
            "doubts": list(self.doubts),
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class IncomingContext:
    deal: DealState
    names: list[StudentName]
    # How each incoming contact was resolved, e.g. "matched by phone +1 (202) 555-0102".
    contact_notes: Mapping[int, str] = field(default_factory=dict)


def contact_evidence(
    incoming: DealState,
    candidate: DealState,
    contacts: Mapping[int, ContactInfo],
    notes: Mapping[int, str],
) -> list[Evidence]:
    evidence: list[Evidence] = []
    candidate_ids = set(candidate.contact_ids)
    for contact_id in incoming.contact_ids:
        info = contacts[contact_id]
        if contact_id in candidate_ids:
            how = f" - {notes[contact_id]}" if notes.get(contact_id) else ""
            evidence.append(
                Evidence("CONTACT", f"Contact {contact_id} ({info.display_name}) is on both{how}")
            )
            continue
        for other_id in candidate.contact_ids:
            shared = info.normalized_values & contacts[other_id].normalized_values
            for comm_type, value in sorted(shared):
                evidence.append(
                    Evidence(
                        "CONTACT",
                        f"{comm_type.lower()} {value} belongs to contact {contact_id} and "
                        f"to contact {other_id} ({contacts[other_id].display_name})",
                    )
                )
    return evidence


def identity_field_evidence(
    incoming: DealState, candidate: DealState, catalog: Catalog
) -> tuple[list[Evidence], list[str], list[str]]:
    """Returns (matching identifiers, conflicting identifiers, conflicting discriminators)."""
    matches: list[Evidence] = []
    key_conflicts: list[str] = []
    discriminator_conflicts: list[str] = []
    for definition in catalog.identity_fields:
        a = normalize_identifier(incoming.custom_fields.get(definition.code))
        b = normalize_identifier(candidate.custom_fields.get(definition.code))
        if a is None or b is None:
            continue
        if definition.identity_role is IdentityRole.MATCH_KEY:
            if a == b:
                matches.append(Evidence("IDENTIFIER", f"Same {definition.label}: {a}"))
            else:
                key_conflicts.append(f"Different {definition.label}: {a} vs {b}")
        elif a != b:
            discriminator_conflicts.append(f"Different {definition.label}: {a} vs {b}")
    return matches, key_conflicts, discriminator_conflicts


def _several_children(*deals: DealState) -> bool:
    for deal in deals:
        value = deal.custom_fields.get("children_enrolling")
        if isinstance(value, int) and not isinstance(value, bool) and value > 1:
            return True
    return False


def assess_identity(
    incoming: IncomingContext,
    candidate: DealState,
    candidate_names: list[StudentName],
    contacts: Mapping[int, ContactInfo],
    catalog: Catalog,
) -> tuple[Identity, NameComparison, list[Evidence], list[str]]:
    name = compare_names(incoming.names, candidate_names)
    by_contact = contact_evidence(incoming.deal, candidate, contacts, incoming.contact_notes)
    by_id, key_conflicts, discriminator_conflicts = identity_field_evidence(
        incoming.deal, candidate, catalog
    )
    matched = by_contact + by_id
    doubts: list[str] = [*key_conflicts, *discriminator_conflicts]

    if discriminator_conflicts:
        return Identity.DIFFERENT, name, matched, doubts

    has_contact, has_identifier = bool(by_contact), bool(by_id)
    if name.result is NameMatch.EXACT:
        identity = Identity.SAME
    elif name.result is NameMatch.SIMILAR:
        identity = Identity.SAME if has_contact and has_identifier else Identity.POSSIBLE
        doubts.append(f"Student names are only similar: {name.detail}")
    elif name.result is NameMatch.MISSING:
        doubts.append(f"Cannot compare students: {name.detail}")
        if has_identifier and not _several_children(incoming.deal, candidate):
            identity = Identity.SAME
        else:
            identity = Identity.POSSIBLE
            if _several_children(incoming.deal, candidate):
                doubts.append("The family enrolls several children")
    else:
        identity = Identity.POSSIBLE if has_identifier else Identity.DIFFERENT
        if has_identifier:
            doubts.append(f"Same payment, but different student names: {name.detail}")

    if identity is Identity.SAME and key_conflicts:
        identity = Identity.POSSIBLE
    if identity is not Identity.DIFFERENT and not has_contact and has_identifier:
        doubts.append("No contact in common - linked only by a payment ID")
    return identity, name, matched, doubts


def _summary(matched: list[Evidence]) -> str:
    return "; ".join(e.detail for e in matched) or "no direct link"


def assess_candidate(
    incoming: IncomingContext,
    candidate: DealState,
    candidate_names: list[StudentName],
    contacts: Mapping[int, ContactInfo],
    catalog: Catalog,
) -> Assessment:
    identity, name, matched, doubts = assess_identity(
        incoming, candidate, candidate_names, contacts, catalog
    )
    stage = catalog.stage(candidate.stage_id)
    pipeline = catalog.pipeline(candidate.category_id)
    incoming_pipeline = catalog.pipeline(incoming.deal.category_id)
    incoming_open = catalog.stage(incoming.deal.stage_id).semantic is StageSemantic.OPEN

    def result(verdict: Verdict, reason: str) -> Assessment:
        return Assessment(
            candidate.id, identity, verdict, name, tuple(matched), tuple(doubts), reason
        )

    if candidate.merged_into_id is not None or stage.semantic is StageSemantic.DUPLICATE:
        target = f" into {candidate.merged_into_id}" if candidate.merged_into_id else ""
        return result(Verdict.IGNORED, f"Already processed duplicate{target}")
    if identity is Identity.DIFFERENT:
        return result(
            Verdict.DISTINCT,
            f"Different student ({name.detail}); the shared details only mean the same family",
        )
    if not pipeline.shares_scope_with(incoming_pipeline):
        return result(
            Verdict.IGNORED,
            f"{pipeline.name} is handled independently of {incoming_pipeline.name}",
        )
    if stage.semantic is StageSemantic.LOST:
        return result(
            Verdict.LINK_PREVIOUS,
            "Same student in a lost deal: the new deal continues, the lost one is linked",
        )
    if stage.semantic is StageSemantic.WON:
        return result(Verdict.REVIEW, "Matches a completed (won) sale, which is never reopened")
    if identity is Identity.SAME and not incoming_open:
        return result(Verdict.REVIEW, "The application is not in an open stage")
    if identity is Identity.SAME:
        return result(Verdict.AUTO_MERGE, f"Same student ({name.detail}); {_summary(matched)}")
    return result(Verdict.REVIEW, "; ".join(doubts))


def assess_candidates(
    incoming: IncomingContext,
    candidates: list[DealState],
    names: Mapping[int, list[StudentName]],
    contacts: Mapping[int, ContactInfo],
    catalog: Catalog,
) -> list[Assessment]:
    return [
        assess_candidate(incoming, candidate, names[candidate.id], contacts, catalog)
        for candidate in sorted(candidates, key=lambda d: d.id)
    ]
