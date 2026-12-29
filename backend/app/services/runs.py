"""Scenario runs: every run gets a fresh workspace seeded from initial_state.

Requests are processed strictly in order, each in its own transaction, so a failing
request is recorded with its reason and the run continues with the next one.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from sqlalchemy import Integer, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ReviewCase, Run, RunItem
from app.domain.decision import Outcome
from app.errors import CrmError, NotFound, ValidationFailed
from app.services.applications import ApplicationProcessor
from app.services.contracts import ContractValidator
from app.services.importer import create_workspace
from app.services.payloads import utcnow
from app.services.reviews import case_to_dict
from app.services.scenarios import ScenarioCatalog

logger = logging.getLogger(__name__)

MAX_CUSTOM_REQUESTS = 200


@dataclass(frozen=True, slots=True)
class PlannedItem:
    body: Any
    scenario: str | None
    scenario_index: int | None
    is_prerequisite: bool = False


def _summary_columns() -> list[Any]:
    def count(condition: Any) -> Any:
        return func.count().filter(condition).cast(Integer)

    return [
        func.count().cast(Integer).label("total"),
        count(RunItem.status == "DONE").label("processed"),
        count(RunItem.outcome == Outcome.CREATED).label("created"),
        count(RunItem.outcome == Outcome.MERGED).label("merged"),
        count(RunItem.outcome == Outcome.NEEDS_REVIEW).label("needs_review"),
        count(RunItem.outcome == Outcome.DUPLICATE_DELIVERY).label("duplicate_deliveries"),
        count(RunItem.outcome == Outcome.ERROR).label("errors"),
    ]


def run_to_dict(run: Run, summary: dict[str, int]) -> dict[str, Any]:
    duration = None
    if run.started_at and run.finished_at:
        duration = int((run.finished_at - run.started_at).total_seconds() * 1000)
    return {
        "id": run.id,
        "workspace_id": run.workspace_id,
        "mode": run.mode,
        "label": run.label,
        "status": run.status,
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "duration_ms": duration,
        "summary": summary,
    }


def item_to_dict(item: RunItem, *, full: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": item.id,
        "position": item.position,
        "scenario": item.scenario,
        "scenario_index": item.scenario_index,
        "is_prerequisite": item.is_prerequisite,
        "request_id": item.request_id,
        "status": item.status,
        "outcome": item.outcome,
        "reason": item.reason,
        "deal_id": item.deal_id,
        "primary_deal_id": item.primary_deal_id,
        "affected_deal_ids": list(item.affected_deal_ids or []),
        "started_at": item.started_at.isoformat() if item.started_at else None,
        "duration_ms": item.duration_ms,
    }
    if full:
        data |= {"body": item.body, "decision": item.decision, "error": item.error}
    return data


class RunService:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        processor: ApplicationProcessor,
        scenarios: ScenarioCatalog,
        validator: ContractValidator,
        default_phone_region: str | None,
    ) -> None:
        self.sessionmaker = sessionmaker
        self.processor = processor
        self.scenarios = scenarios
        self.validator = validator
        self.region = default_phone_region
        self._tasks: set[asyncio.Task[None]] = set()

    # -- planning ------------------------------------------------------------------------

    def _plan(
        self, mode: str, scenario_index: int | None, requests: list[Any] | None
    ) -> tuple[str, list[PlannedItem]]:
        if mode == "ALL":
            items = [PlannedItem(s.body, s.name, s.index) for s in self.scenarios.scenarios]
            return "All scenarios", items
        if mode == "SCENARIO":
            if scenario_index is None or not 0 <= scenario_index < len(self.scenarios.scenarios):
                raise ValidationFailed("scenario_index is out of range")
            target = self.scenarios.get(scenario_index)
            setup = [
                PlannedItem(s.body, s.name, s.index, is_prerequisite=True)
                for s in self.scenarios.prerequisites(scenario_index)
            ]
            label = f"Scenario {target.request_id or scenario_index + 1}: {target.name}"
            return label, [*setup, PlannedItem(target.body, target.name, target.index)]
        if not requests:
            raise ValidationFailed("Provide at least one request body")
        if len(requests) > MAX_CUSTOM_REQUESTS:
            raise ValidationFailed(f"At most {MAX_CUSTOM_REQUESTS} requests per run")
        items = [
            PlannedItem(body, f"Custom request {n}", None) for n, body in enumerate(requests, 1)
        ]
        return "Custom requests", items

    async def create(
        self,
        mode: str,
        *,
        scenario_index: int | None = None,
        requests: list[Any] | None = None,
        label: str | None = None,
    ) -> int:
        default_label, items = self._plan(mode, scenario_index, requests)
        async with self.sessionmaker() as session, session.begin():
            workspace_id = await create_workspace(
                session, label or default_label, self.scenarios.initial_state, self.validator,
                self.region,
            )  # fmt: skip
            run = Run(
                workspace_id=workspace_id,
                mode=mode,
                label=(label or default_label)[:255],
                status="QUEUED",
                total=len(items),
            )
            session.add(run)
            await session.flush()
            session.add_all(
                RunItem(
                    run_id=run.id,
                    position=position,
                    scenario=item.scenario,
                    scenario_index=item.scenario_index,
                    is_prerequisite=item.is_prerequisite,
                    request_id=(
                        item.body.get("request_id") if isinstance(item.body, dict) else None
                    ),
                    body=item.body,
                    status="PENDING",
                    affected_deal_ids=[],
                )
                for position, item in enumerate(items)
            )
            return run.id

    # -- execution -----------------------------------------------------------------------

    def start(self, run_id: int) -> None:
        task = asyncio.create_task(self.execute(run_id), name=f"run-{run_id}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def execute(self, run_id: int) -> None:
        async with self.sessionmaker() as session, session.begin():
            run = await session.get(Run, run_id)
            if run is None:
                raise NotFound(f"Run {run_id} not found")
            run.status, run.started_at = "RUNNING", utcnow()
            workspace_id = run.workspace_id
            item_ids = list(
                await session.scalars(
                    select(RunItem.id)
                    .where(RunItem.run_id == run_id, RunItem.status == "PENDING")
                    .order_by(RunItem.position)
                )
            )
        for item_id in item_ids:
            await self._execute_item(workspace_id, item_id)
        async with self.sessionmaker() as session, session.begin():
            await session.execute(
                update(Run).where(Run.id == run_id).values(status="COMPLETED", finished_at=utcnow())
            )

    async def _execute_item(self, workspace_id: int, item_id: int) -> None:
        async with self.sessionmaker() as session:
            body = (await session.get_one(RunItem, item_id)).body
        started_at, clock = utcnow(), perf_counter()
        values: dict[str, Any]
        try:
            async with self.sessionmaker() as session, session.begin():
                result = await self.processor.process(session, workspace_id, body)
            values = {
                "outcome": result.outcome.value,
                "reason": result.reason,
                "deal_id": result.deal_id,
                "primary_deal_id": result.primary_deal_id,
                "affected_deal_ids": result.affected_deal_ids,
                "decision": result.decision,
            }
        except CrmError as error:
            values = {
                "outcome": Outcome.ERROR.value,
                "reason": error.message,
                "error": error.to_dict(),
            }
        except Exception as error:  # A broken request must never stop the run.
            logger.exception("Run item %s failed", item_id)
            values = {
                "outcome": Outcome.ERROR.value,
                "reason": f"Unexpected error: {type(error).__name__}",
                "error": {"code": "internal_error", "message": str(error), "details": None},
            }
        async with self.sessionmaker() as session, session.begin():
            await session.execute(
                update(RunItem)
                .where(RunItem.id == item_id)
                .values(
                    status="DONE",
                    started_at=started_at,
                    finished_at=utcnow(),
                    duration_ms=round((perf_counter() - clock) * 1000),
                    **values,
                )
            )

    async def interrupt_unfinished(self) -> int:
        """Runs cut off by a restart are marked as such; their processed items stay intact."""
        async with self.sessionmaker() as session, session.begin():
            result = await session.execute(
                update(Run)
                .where(Run.status.in_(("QUEUED", "RUNNING")))
                .values(status="INTERRUPTED", finished_at=utcnow())
                .returning(Run.id)
            )
            return len(result.all())

    # -- queries -------------------------------------------------------------------------

    @staticmethod
    async def summaries(session: AsyncSession, run_ids: list[int]) -> dict[int, dict[str, int]]:
        if not run_ids:
            return {}
        rows = await session.execute(
            select(RunItem.run_id, *_summary_columns())
            .where(RunItem.run_id.in_(run_ids))
            .group_by(RunItem.run_id)
        )
        return {
            row.run_id: {k: v for k, v in row._asdict().items() if k != "run_id"} for row in rows
        }

    async def list_runs(self, session: AsyncSession, limit: int, offset: int) -> dict[str, Any]:
        total = await session.scalar(select(func.count()).select_from(Run))
        runs = (
            await session.scalars(select(Run).order_by(Run.id.desc()).limit(limit).offset(offset))
        ).all()
        summaries = await self.summaries(session, [r.id for r in runs])
        return {
            "total": total,
            "items": [run_to_dict(r, summaries.get(r.id, {})) for r in runs],
        }

    async def get_run(self, session: AsyncSession, run_id: int) -> dict[str, Any]:
        run = await session.get(Run, run_id, populate_existing=True)
        if run is None:
            raise NotFound(f"Run {run_id} not found")
        summary = (await self.summaries(session, [run_id])).get(run_id, {})
        items = (
            await session.scalars(
                select(RunItem)
                .where(RunItem.run_id == run_id)
                .order_by(RunItem.position)
                .execution_options(populate_existing=True)
            )
        ).all()
        return run_to_dict(run, summary) | {"items": [item_to_dict(i) for i in items]}

    async def get_item(self, session: AsyncSession, run_id: int, item_id: int) -> dict[str, Any]:
        item = await session.get(RunItem, item_id, populate_existing=True)
        run = await session.get(Run, run_id)
        if item is None or run is None or item.run_id != run_id:
            raise NotFound(f"Item {item_id} not found in run {run_id}")
        follow_up: list[dict[str, Any]] = []
        if item.request_id and item.outcome not in (Outcome.ERROR, Outcome.DUPLICATE_DELIVERY):
            cases = await session.scalars(
                select(ReviewCase)
                .where(
                    ReviewCase.workspace_id == run.workspace_id,
                    ReviewCase.request_id == item.request_id,
                )
                .order_by(ReviewCase.id)
            )
            follow_up = [case_to_dict(c) for c in cases]
        return item_to_dict(item, full=True) | {
            "workspace_id": run.workspace_id,
            "run_id": run_id,
            "review_cases": follow_up,
        }
