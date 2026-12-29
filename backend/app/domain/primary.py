"""Deterministic primary-deal selection.

Among deals in pipelines that may be primary, the lowest key wins:

    1. pipeline priority          - an active Enrollment deal outranks a sales deal
    2. existing before incoming   - keep the sales process and rep already working the family
    3. funnel progress            - the stage furthest along (stage.sort, not stage codes)
    4. created_at                 - the older deal holds more history
    5. id                         - final tie-breaker, so the result never depends on row order
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.domain.model import Catalog, DealState

_FACTORS = (
    "pipeline priority",
    "an existing deal keeps its sales process and rep",
    "further along the funnel",
    "older deal",
    "lower ID",
)


@dataclass(frozen=True, slots=True)
class RankEntry:
    deal_id: int
    eligible: bool
    pipeline: str
    stage: str
    is_incoming: bool
    created_at: datetime
    position: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "deal_id": self.deal_id,
            "eligible": self.eligible,
            "pipeline": self.pipeline,
            "stage": self.stage,
            "is_incoming": self.is_incoming,
            "created_at": self.created_at.isoformat(),
            "position": self.position,
        }


@dataclass(frozen=True, slots=True)
class PrimarySelection:
    primary_id: int | None
    ranking: tuple[RankEntry, ...]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "primary_deal_id": self.primary_id,
            "ranking": [entry.to_dict() for entry in self.ranking],
            "reason": self.reason,
        }


def rank_key(
    deal: DealState, incoming_id: int | None, catalog: Catalog
) -> tuple[int, bool, int, datetime, int]:
    return (
        catalog.pipeline(deal.category_id).primary_rank,
        deal.id == incoming_id,
        -catalog.stage(deal.stage_id).sort,
        deal.created_at,
        deal.id,
    )


def _describe(winner: DealState, runner_up: DealState, incoming_id: int | None, c: Catalog) -> str:
    w_key, r_key = rank_key(winner, incoming_id, c), rank_key(runner_up, incoming_id, c)
    index = next(i for i, (a, b) in enumerate(zip(w_key, r_key, strict=True)) if a != b)
    values = {
        0: (c.pipeline(winner.category_id).name, c.pipeline(runner_up.category_id).name),
        1: ("existing deal", "new application"),
        2: (winner.stage_id, runner_up.stage_id),
        3: (winner.created_at.isoformat(), runner_up.created_at.isoformat()),
        4: (str(winner.id), str(runner_up.id)),
    }[index]
    return (
        f"Deal {winner.id} selected over {runner_up.id}: {_FACTORS[index]} "
        f"({values[0]} vs {values[1]})"
    )


def select_primary(
    members: list[DealState], incoming_id: int | None, catalog: Catalog
) -> PrimarySelection:
    eligible = sorted(
        (m for m in members if catalog.pipeline(m.category_id).can_be_primary),
        key=lambda m: rank_key(m, incoming_id, catalog),
    )
    positions = {deal.id: index + 1 for index, deal in enumerate(eligible)}
    ranking = tuple(
        RankEntry(
            deal_id=m.id,
            eligible=m.id in positions,
            pipeline=catalog.pipeline(m.category_id).name,
            stage=m.stage_id,
            is_incoming=m.id == incoming_id,
            created_at=m.created_at,
            position=positions.get(m.id),
        )
        for m in sorted(members, key=lambda m: positions.get(m.id, len(members) + m.id))
    )
    if not eligible:
        names = ", ".join(sorted({catalog.pipeline(m.category_id).name for m in members}))
        return PrimarySelection(None, ranking, f"No deal may be primary (pipelines: {names})")

    winner = eligible[0]
    ineligible = [m for m in members if m.id not in positions]
    if len(eligible) > 1:
        reason = _describe(winner, eligible[1], incoming_id, catalog)
    else:
        reason = f"Deal {winner.id} is the only deal that may be primary"
    if ineligible:
        excluded = ", ".join(f"{m.id} ({catalog.pipeline(m.category_id).name})" for m in ineligible)
        reason += f"; cannot be primary: {excluded}"
    return PrimarySelection(winner.id, ranking, reason)
