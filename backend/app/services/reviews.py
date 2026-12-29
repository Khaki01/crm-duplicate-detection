"""Manual review of possible duplicates: compare, choose values, merge or mark distinct.

Stale-data protection: the client sends the deal versions it was shown. The deals are
locked and the versions compared before anything is written; if either deal changed (or
was merged elsewhere) the request is rejected with 409 and the client reloads the case.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ReviewCase
from app.domain.merge import Choice, comparable_fields, plan_merge
from app.domain.model import Catalog, DealState, StageSemantic
from app.domain.primary import select_primary
from app.errors import InvalidOperation, NotFound, StaleData, ValidationFailed
from app.services.merging import apply_merge
from app.services.payloads import utcnow
from app.services.repository import CrmRepository, load_catalog


def case_to_dict(case: ReviewCase) -> dict[str, Any]:
    return {
        "id": case.id,
        "workspace_id": case.workspace_id,
        "deal_id": case.deal_id,
        "candidate_deal_id": case.candidate_deal_id,
        "request_id": case.request_id,
        "status": case.status,
        "reason": case.reason,
        "evidence": case.evidence,
        "deal_versions": case.deal_versions,
        "created_at": case.created_at.isoformat(),
        "resolved_at": case.resolved_at.isoformat() if case.resolved_at else None,
        "resolved_by": case.resolved_by,
        "resolution": case.resolution,
    }


def _merge_blockers(primary: DealState, secondary: DealState, catalog: Catalog) -> list[str]:
    blockers: list[str] = []
    for deal in (primary, secondary):
        if deal.merged_into_id is not None:
            blockers.append(f"Deal {deal.id} was already merged into deal {deal.merged_into_id}")
    if not catalog.pipeline(primary.category_id).can_be_primary:
        name = catalog.pipeline(primary.category_id).name
        blockers.append(f"Deal {primary.id} is in {name}, which cannot be the primary deal")
    if catalog.stage(primary.stage_id).semantic in (StageSemantic.LOST, StageSemantic.DUPLICATE):
        blockers.append(f"Deal {primary.id} is {primary.stage_id} and cannot be continued")
    if catalog.stage(secondary.stage_id).semantic is StageSemantic.WON:
        blockers.append(f"Deal {secondary.id} is a completed sale and cannot be archived")
    return blockers


class ReviewService:
    async def _load_case(
        self, session: AsyncSession, workspace_id: int, case_id: int, *, lock: bool = False
    ) -> ReviewCase:
        query = select(ReviewCase).where(
            ReviewCase.workspace_id == workspace_id, ReviewCase.id == case_id
        )
        if lock:
            query = query.with_for_update()
        case = await session.scalar(query.execution_options(populate_existing=True))
        if case is None:
            raise NotFound(f"Review case {case_id} not found")
        return case

    async def list_cases(
        self, session: AsyncSession, workspace_id: int, status: str | None
    ) -> list[dict[str, Any]]:
        query = select(ReviewCase).where(ReviewCase.workspace_id == workspace_id)
        if status:
            query = query.where(ReviewCase.status == status)
        cases = (await session.scalars(query.order_by(ReviewCase.id))).all()
        return [case_to_dict(c) for c in cases]

    async def get_case(
        self, session: AsyncSession, workspace_id: int, case_id: int
    ) -> dict[str, Any]:
        case = await self._load_case(session, workspace_id, case_id)
        catalog = await load_catalog(session)
        repo = CrmRepository(session, workspace_id, catalog)
        ids = [case.deal_id, case.candidate_deal_id]
        states = await repo.load_deals(ids)
        a, b = states[case.deal_id], states[case.candidate_deal_id]
        selection = select_primary([a, b], case.deal_id, catalog)
        suggested = selection.primary_id or case.candidate_deal_id
        primary, secondary = (a, b) if suggested == a.id else (b, a)
        return {
            "case": case_to_dict(case),
            "deals": {str(k): v for k, v in (await repo.render(ids)).items()},
            "current_versions": {str(s.id): s.version for s in states.values()},
            "suggested_primary_id": suggested,
            "suggestion_reason": selection.reason,
            "fields": comparable_fields(a, b, catalog),
            "merge_blockers": {
                str(a.id): _merge_blockers(a, b, catalog),
                str(b.id): _merge_blockers(b, a, catalog),
            },
            "preview": plan_merge(primary, secondary, catalog).report(),
        }

    async def _prepare(
        self,
        session: AsyncSession,
        workspace_id: int,
        case_id: int,
        expected_versions: dict[int, int],
    ) -> tuple[ReviewCase, CrmRepository, dict[int, DealState]]:
        catalog = await load_catalog(session)
        repo = CrmRepository(session, workspace_id, catalog)
        await repo.lock()
        case = await self._load_case(session, workspace_id, case_id, lock=True)
        if case.status != "OPEN":
            raise InvalidOperation(
                f"Review case {case_id} is already {case.status.lower()}",
                {"resolution": case.resolution},
            )
        states = await repo.load_deals([case.deal_id, case.candidate_deal_id], for_update=True)
        current = {deal_id: state.version for deal_id, state in states.items()}
        if any(expected_versions.get(i) != v for i, v in current.items()):
            raise StaleData(
                "The deals changed since you opened this comparison - reload and review again",
                {"current_versions": {str(k): v for k, v in current.items()}},
            )
        return case, repo, states

    async def merge(
        self,
        session: AsyncSession,
        workspace_id: int,
        case_id: int,
        *,
        primary_deal_id: int,
        expected_versions: dict[int, int],
        choices: dict[str, int],
        actor: str,
        note: str | None,
    ) -> dict[str, Any]:
        case, repo, states = await self._prepare(session, workspace_id, case_id, expected_versions)
        if primary_deal_id not in states:
            raise ValidationFailed(f"Deal {primary_deal_id} is not part of review case {case_id}")
        primary = states[primary_deal_id]
        secondary = next(s for s in states.values() if s.id != primary_deal_id)
        blockers = _merge_blockers(primary, secondary, repo.catalog)
        if blockers:
            raise InvalidOperation("These deals cannot be merged this way", blockers)

        side: dict[int, Literal["primary", "secondary"]] = {
            primary.id: "primary",
            secondary.id: "secondary",
        }
        unknown = {k: v for k, v in choices.items() if v not in side}
        if unknown:
            raise ValidationFailed("Choices must name one of the two deals", unknown)
        resolved: dict[str, Choice] = {key: side[deal_id] for key, deal_id in choices.items()}

        plan = plan_merge(primary, secondary, repo.catalog, resolved)
        _, merge_id = await apply_merge(
            repo, primary, secondary, plan, mode="MANUAL", actor=actor,
            request_id=case.request_id, review_case_id=case.id,
        )  # fmt: skip
        case.status = "MERGED"
        case.resolved_at = utcnow()
        case.resolved_by = actor
        case.resolution = {
            "action": "MERGE",
            "primary_deal_id": primary.id,
            "secondary_deal_id": secondary.id,
            "choices": choices,
            "note": note,
            "merge_id": merge_id,
            "report": plan.report(),
        }
        await session.flush()
        return case_to_dict(case)

    async def mark_distinct(
        self,
        session: AsyncSession,
        workspace_id: int,
        case_id: int,
        *,
        expected_versions: dict[int, int],
        actor: str,
        note: str | None,
    ) -> dict[str, Any]:
        case, repo, _ = await self._prepare(session, workspace_id, case_id, expected_versions)
        await repo.insert_link(
            case.deal_id, case.candidate_deal_id, "DISTINCT", request_id=case.request_id,
            review_case_id=case.id, note=note,
        )  # fmt: skip
        case.status = "DISTINCT"
        case.resolved_at = utcnow()
        case.resolved_by = actor
        case.resolution = {"action": "DISTINCT", "note": note}
        await session.flush()
        return case_to_dict(case)
