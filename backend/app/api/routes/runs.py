from typing import Any

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from app.api.container import ContainerDep, SessionDep
from app.api.schemas import CreatedRun, CreateRunRequest
from app.db.models import Run

router = APIRouter(tags=["runs"])


@router.get("/scenarios")
async def list_scenarios(container: ContainerDep) -> list[dict[str, Any]]:
    """Scenarios from mock.json; only `body` is ever sent to the processing logic."""
    return [s.to_dict() for s in container.scenarios.scenarios]


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def create_run(
    payload: CreateRunRequest, container: ContainerDep, session: SessionDep
) -> CreatedRun:
    """Creates a run on a fresh copy of initial_state and processes it in the background.

    Poll `GET /runs/{id}` for progress.
    """
    run_id = await container.runs.create(
        payload.mode,
        scenario_index=payload.scenario_index,
        requests=payload.requests,
        label=payload.label,
    )
    container.runs.start(run_id)
    run = (await session.scalars(select(Run).where(Run.id == run_id))).one()
    return CreatedRun(id=run.id, workspace_id=run.workspace_id, status=run.status)


@router.get("/runs")
async def list_runs(
    container: ContainerDep,
    session: SessionDep,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return await container.runs.list_runs(session, limit, offset)


@router.get("/runs/{run_id}")
async def get_run(run_id: int, container: ContainerDep, session: SessionDep) -> dict[str, Any]:
    return await container.runs.get_run(session, run_id)


@router.get("/runs/{run_id}/items/{item_id}")
async def get_run_item(
    run_id: int, item_id: int, container: ContainerDep, session: SessionDep
) -> dict[str, Any]:
    """Full decision record: request, matches, primary selection, before/after, merges and
    the follow-up actions taken in manual review."""
    return await container.runs.get_item(session, run_id, item_id)
