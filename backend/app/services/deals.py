"""Deal read model: current state plus everything needed to trace its history."""

from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Deal, DealLink, DealMerge, ProcessedRequest, ReviewCase
from app.errors import NotFound
from app.services.repository import CrmRepository, load_catalog
from app.services.reviews import case_to_dict


async def list_deals(
    session: AsyncSession, workspace_id: int, include_archived: bool
) -> list[dict[str, Any]]:
    query = select(Deal.id).where(Deal.workspace_id == workspace_id)
    if not include_archived:
        query = query.where(Deal.merged_into_id.is_(None))
    ids = list(await session.scalars(query.order_by(Deal.id)))
    repo = CrmRepository(session, workspace_id, await load_catalog(session))
    return list((await repo.render(ids)).values())


async def get_deal(session: AsyncSession, workspace_id: int, deal_id: int) -> dict[str, Any]:
    repo = CrmRepository(session, workspace_id, await load_catalog(session))
    view = (await repo.render([deal_id])).get(deal_id)
    if view is None:
        raise NotFound(f"Deal {deal_id} not found")

    merges = (
        await session.scalars(
            select(DealMerge)
            .where(
                DealMerge.workspace_id == workspace_id,
                or_(DealMerge.primary_deal_id == deal_id, DealMerge.secondary_deal_id == deal_id),
            )
            .order_by(DealMerge.id)
        )
    ).all()
    links = (
        await session.scalars(
            select(DealLink)
            .where(
                DealLink.workspace_id == workspace_id,
                or_(DealLink.deal_id == deal_id, DealLink.related_deal_id == deal_id),
            )
            .order_by(DealLink.id)
        )
    ).all()
    cases = (
        await session.scalars(
            select(ReviewCase)
            .where(
                ReviewCase.workspace_id == workspace_id,
                or_(ReviewCase.deal_id == deal_id, ReviewCase.candidate_deal_id == deal_id),
            )
            .order_by(ReviewCase.id)
        )
    ).all()
    origin = await session.scalar(
        select(ProcessedRequest).where(
            ProcessedRequest.workspace_id == workspace_id, ProcessedRequest.deal_id == deal_id
        )
    )
    return {
        "deal": view,
        "origin": (
            {
                "request_id": origin.request_id,
                "outcome": origin.outcome,
                "processed_at": origin.created_at.isoformat(),
            }
            if origin
            else None
        ),
        "merges": [
            {
                "id": m.id,
                "role": "PRIMARY" if m.primary_deal_id == deal_id else "SECONDARY",
                "primary_deal_id": m.primary_deal_id,
                "secondary_deal_id": m.secondary_deal_id,
                "mode": m.mode,
                "actor": m.actor,
                "request_id": m.request_id,
                "review_case_id": m.review_case_id,
                "created_at": m.created_at.isoformat(),
                "report": m.report,
                "primary_before": m.primary_before,
                "secondary_before": m.secondary_before,
            }
            for m in merges
        ],
        "links": [
            {
                "kind": link.kind,
                "deal_id": link.related_deal_id if link.deal_id == deal_id else link.deal_id,
                "note": link.note,
                "request_id": link.request_id,
                "created_at": link.created_at.isoformat(),
            }
            for link in links
        ],
        "review_cases": [case_to_dict(c) for c in cases],
    }
