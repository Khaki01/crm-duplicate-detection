from typing import Any

from fastapi import APIRouter, Body, Query

from app.api.container import ContainerDep, SessionDep
from app.api.schemas import ReviewDistinctRequest, ReviewMergeRequest
from app.services import deals

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["crm"])


@router.post("/applications")
async def submit_application(
    workspace_id: int,
    container: ContainerDep,
    session: SessionDep,
    body: dict[str, Any] = Body(..., description="Deal fields plus request_id, as in mock.json"),  # noqa: B008
) -> dict[str, Any]:
    """Processes one application synchronously - the same logic the scenario runs use."""
    async with session.begin():
        result = await container.processor.process(session, workspace_id, body)
    return result.decision


@router.get("/deals")
async def list_deals(
    workspace_id: int,
    session: SessionDep,
    include_archived: bool = Query(False, description="Include deals merged into others"),
) -> list[dict[str, Any]]:
    return await deals.list_deals(session, workspace_id, include_archived)


@router.get("/deals/{deal_id}")
async def get_deal(workspace_id: int, deal_id: int, session: SessionDep) -> dict[str, Any]:
    return await deals.get_deal(session, workspace_id, deal_id)


@router.get("/review-cases")
async def list_review_cases(
    workspace_id: int,
    container: ContainerDep,
    session: SessionDep,
    status: str | None = Query(None, pattern="^(OPEN|MERGED|DISTINCT|SUPERSEDED)$"),
) -> list[dict[str, Any]]:
    return await container.reviews.list_cases(session, workspace_id, status)


@router.get("/review-cases/{case_id}")
async def get_review_case(
    workspace_id: int, case_id: int, container: ContainerDep, session: SessionDep
) -> dict[str, Any]:
    """Both deals side by side, the fields that need a choice and a preview of the merge."""
    return await container.reviews.get_case(session, workspace_id, case_id)


@router.post("/review-cases/{case_id}/merge")
async def merge_review_case(
    workspace_id: int,
    case_id: int,
    payload: ReviewMergeRequest,
    container: ContainerDep,
    session: SessionDep,
) -> dict[str, Any]:
    async with session.begin():
        return await container.reviews.merge(
            session,
            workspace_id,
            case_id,
            primary_deal_id=payload.primary_deal_id,
            expected_versions=payload.expected_versions,
            choices=payload.choices,
            actor=payload.resolved_by,
            note=payload.note,
        )


@router.post("/review-cases/{case_id}/distinct")
async def mark_review_case_distinct(
    workspace_id: int,
    case_id: int,
    payload: ReviewDistinctRequest,
    container: ContainerDep,
    session: SessionDep,
) -> dict[str, Any]:
    async with session.begin():
        return await container.reviews.mark_distinct(
            session,
            workspace_id,
            case_id,
            expected_versions=payload.expected_versions,
            actor=payload.resolved_by,
            note=payload.note,
        )
