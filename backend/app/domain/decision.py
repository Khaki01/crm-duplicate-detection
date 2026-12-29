"""Turns per-candidate assessments into one decision for the application."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from app.domain.matching import Assessment, Verdict
from app.domain.model import Catalog, DealState
from app.domain.primary import PrimarySelection, rank_key, select_primary


class Outcome(StrEnum):
    CREATED = "CREATED"
    MERGED = "MERGED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    DUPLICATE_DELIVERY = "DUPLICATE_DELIVERY"
    ERROR = "ERROR"


@dataclass(frozen=True, slots=True)
class ReviewRequest:
    anchor_id: int
    candidate_id: int
    reason: str


@dataclass(frozen=True, slots=True)
class DecisionPlan:
    outcome: Outcome
    reason: str
    assessments: tuple[Assessment, ...]
    selection: PrimarySelection | None
    primary_id: int
    secondary_ids: tuple[int, ...]
    reviews: tuple[ReviewRequest, ...]
    previous_links: tuple[int, ...]


def _ids(values: list[int]) -> str:
    return ", ".join(str(v) for v in values)


def decide(
    incoming: DealState,
    assessments: list[Assessment],
    deals: Mapping[int, DealState],
    catalog: Catalog,
    distinct_pairs: set[frozenset[int]],
) -> DecisionPlan:
    by_id = {a.deal_id: a for a in assessments}
    auto = [a for a in assessments if a.verdict is Verdict.AUTO_MERGE]

    # A rep confirmed these matches are different students: the application can belong to
    # only one of them, and guessing which is exactly what automation must not do.
    ambiguous = {
        deal_id
        for a in auto
        for b in auto
        if a.deal_id < b.deal_id and frozenset((a.deal_id, b.deal_id)) in distinct_pairs
        for deal_id in (a.deal_id, b.deal_id)
    }
    for deal_id in sorted(ambiguous):
        peers = _ids(sorted(ambiguous - {deal_id}))
        by_id[deal_id] = by_id[deal_id].with_verdict(
            Verdict.REVIEW,
            f"Also matches deal {peers}, which a rep marked as a different student",
        )
    auto = [a for a in auto if a.deal_id not in ambiguous]
    selection: PrimarySelection | None = None
    primary_id = incoming.id
    secondary_ids: list[int] = []

    if auto:
        members = [incoming, *(deals[a.deal_id] for a in auto)]
        selection = select_primary(members, incoming.id, catalog)
        if selection.primary_id is None:
            for a in auto:
                by_id[a.deal_id] = a.with_verdict(
                    Verdict.REVIEW, f"Same student, but no deal can be primary: {selection.reason}"
                )
        else:
            primary_id = selection.primary_id
            primary_pipeline = catalog.pipeline(deals[primary_id].category_id)
            others = sorted(
                (m for m in members if m.id != primary_id),
                key=lambda m: rank_key(m, incoming.id, catalog),
            )
            for member in others:
                if member.id == incoming.id:
                    secondary_ids.append(member.id)
                elif not catalog.pipeline(member.category_id).shares_scope_with(primary_pipeline):
                    by_id[member.id] = by_id[member.id].with_verdict(
                        Verdict.IGNORED,
                        f"{catalog.pipeline(member.category_id).name} is handled independently "
                        f"of {primary_pipeline.name}",
                    )
                else:
                    secondary_ids.append(member.id)
            if not secondary_ids:
                primary_id = incoming.id

    merged = bool(secondary_ids)
    anchor = primary_id if merged else incoming.id
    reviews: list[ReviewRequest] = []
    for a in list(by_id.values()):
        if a.verdict is not Verdict.REVIEW or a.deal_id == anchor:
            continue
        if frozenset((anchor, a.deal_id)) in distinct_pairs:
            by_id[a.deal_id] = a.with_verdict(
                Verdict.DISTINCT, f"A rep already marked it as distinct from deal {anchor}"
            )
            continue
        reviews.append(ReviewRequest(anchor, a.deal_id, a.reason))

    final = tuple(by_id[a.deal_id] for a in assessments)
    previous = tuple(a.deal_id for a in final if a.verdict is Verdict.LINK_PREVIOUS)
    outcome = Outcome.MERGED if merged else Outcome.NEEDS_REVIEW if reviews else Outcome.CREATED
    reason = _reason(outcome, incoming.id, primary_id, secondary_ids, final, reviews, previous)
    if not merged:
        selection = None
    return DecisionPlan(
        outcome=outcome,
        reason=reason,
        assessments=final,
        selection=selection,
        primary_id=primary_id,
        secondary_ids=tuple(secondary_ids),
        reviews=tuple(reviews),
        previous_links=previous,
    )


def _reason(
    outcome: Outcome,
    incoming_id: int,
    primary_id: int,
    secondary_ids: list[int],
    assessments: tuple[Assessment, ...],
    reviews: list[ReviewRequest],
    previous: tuple[int, ...],
) -> str:
    by_id = {a.deal_id: a for a in assessments}
    parts: list[str] = []
    if outcome is Outcome.MERGED:
        if primary_id == incoming_id:
            absorbed = _ids(secondary_ids)
            parts.append(f"Deal {absorbed} merged into the new deal {incoming_id}")
            parts.append(by_id[secondary_ids[0]].reason)
        else:
            parts.append(f"Merged into deal {primary_id}: {by_id[primary_id].reason}")
            existing = [s for s in secondary_ids if s != incoming_id]
            if existing:
                parts.append(f"also merged existing duplicate {_ids(existing)}")
        if reviews:
            pending = _ids([r.candidate_id for r in reviews])
            parts.append(f"possible duplicate {pending} needs manual review")
        if previous:
            parts.append(f"linked to lost deal {_ids(list(previous))} for history")
    elif outcome is Outcome.NEEDS_REVIEW:
        candidates = _ids([r.candidate_id for r in reviews])
        parts.append(f"Possible duplicate of deal {candidates}: {reviews[0].reason}")
    else:
        explained = (Verdict.DISTINCT, Verdict.IGNORED, Verdict.LINK_PREVIOUS)
        notable = [a for a in assessments if a.verdict in explained]
        if not assessments:
            parts.append("No matching deals")
        elif not notable:
            parts.append("No deal qualifies as a duplicate")
        for a in notable:
            parts.append(f"Deal {a.deal_id}: {a.reason}")
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]
