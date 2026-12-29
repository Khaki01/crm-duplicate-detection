"""Redelivery, simultaneous applications and atomicity of merges."""

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Deal, DealMerge, ProcessedRequest
from app.errors import IdempotencyConflict, ValidationFailed
from app.services.applications import ApplicationProcessor
from app.services.repository import CrmRepository
from tests.conftest import Process

Body = Callable[[str], dict[str, Any]]


async def count(
    sessionmaker: async_sessionmaker[AsyncSession], model: Any, workspace: int, **filters: Any
) -> int:
    async with sessionmaker() as session:
        query = select(func.count()).select_from(model).where(model.workspace_id == workspace)
        for column, value in filters.items():
            query = query.where(getattr(model, column) == value)
        return int(await session.scalar(query) or 0)


async def test_redelivery_does_not_repeat_a_merge(
    process: Process, body: Body, sessionmaker: async_sessionmaker[AsyncSession], workspace: int
) -> None:
    first = await process(body("req-03"))
    deals_before = await count(sessionmaker, Deal, workspace)
    again = await process(body("req-03"))

    assert first.outcome == "MERGED"
    assert again.outcome == "DUPLICATE_DELIVERY"
    assert again.primary_deal_id == first.primary_deal_id == 1001
    assert await count(sessionmaker, Deal, workspace) == deals_before
    assert await count(sessionmaker, DealMerge, workspace) == 1


async def test_reused_request_id_with_other_payload_is_rejected(
    process: Process, body: Body
) -> None:
    await process(body("req-01"))
    altered = body("req-01") | {"title": "Something else"}
    with pytest.raises(IdempotencyConflict):
        await process(altered)


async def test_concurrent_redelivery_creates_one_deal(
    process: Process, body: Body, sessionmaker: async_sessionmaker[AsyncSession], workspace: int
) -> None:
    results = await asyncio.gather(*(process(body("req-01")) for _ in range(5)))
    outcomes = sorted(r.outcome.value for r in results)
    assert outcomes == ["CREATED"] + ["DUPLICATE_DELIVERY"] * 4
    assert await count(sessionmaker, ProcessedRequest, workspace) == 1


async def test_simultaneous_applications_for_one_family_are_serialized(
    process: Process, sessionmaker: async_sessionmaker[AsyncSession], workspace: int
) -> None:
    """Without the workspace lock both would see no duplicate and create two deals."""

    def application(request_id: str, phone: str) -> dict[str, Any]:
        return {
            "request_id": request_id,
            "title": "Online application",
            "category_id": 1,
            "stage_id": "NEW",
            "created_at": "2026-03-10T12:00:00Z",
            "contacts": [
                {"contact": {"phones": [{"value_type": "MOBILE", "value": phone}]},
                 "is_primary": True, "sort": 0}
            ],
            "custom_fields": {"student_name": "Nora Quinn"},
        }  # fmt: skip

    first, second = await asyncio.gather(
        process(application("web-1", "+1 202 555 0177")),
        process(application("call-1", "(202) 555-0177")),
    )
    assert sorted([first.outcome.value, second.outcome.value]) == ["CREATED", "MERGED"]
    assert await count(sessionmaker, Deal, workspace, merged_into_id=None) == 15 + 1
    assert (
        first.decision["application"]["contacts"][0]["contact_id"]
        == (second.decision["application"]["contacts"][0]["contact_id"])
    )


async def test_failure_during_document_transfer_leaves_no_partial_merge(
    process: Process,
    body: Body,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = CrmRepository._write_attachments
    calls = 0

    async def failing(self: CrmRepository, state: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:  # 1: the new deal's own documents, 2: transfer into deal 1001
            raise OSError("storage unavailable")
        await original(self, state)

    monkeypatch.setattr(CrmRepository, "_write_attachments", failing)
    deals_before = await count(sessionmaker, Deal, workspace)
    with pytest.raises(OSError, match="storage unavailable"):
        await process(body("req-16"))

    assert await count(sessionmaker, Deal, workspace) == deals_before
    assert await count(sessionmaker, DealMerge, workspace) == 0
    assert await count(sessionmaker, ProcessedRequest, workspace) == 0
    async with sessionmaker() as session:
        deal = await session.get_one(Deal, (workspace, 1001))
    assert (deal.version, deal.custom_fields["signed_agreement"]) == (1, 501)

    monkeypatch.setattr(CrmRepository, "_write_attachments", original)
    retried = await process(body("req-16"))  # same request_id can be retried after a failure
    assert retried.outcome == "MERGED"


async def test_run_records_errors_and_continues(
    run_service: Any, sessionmaker: async_sessionmaker[AsyncSession], body: Body
) -> None:
    broken = body("req-02") | {"request_id": "bad-1", "stage_id": "NOT_A_STAGE"}
    run_id = await run_service.create("CUSTOM", requests=[broken, "not an object",
                                                          body("req-01")])  # fmt: skip
    await run_service.execute(run_id)
    async with sessionmaker() as session:
        run = await run_service.get_run(session, run_id)
    outcomes = [(i["outcome"], i["reason"]) for i in run["items"]]
    assert outcomes[0] == ("ERROR", "The application references unknown records")
    assert outcomes[1][0] == "ERROR"
    assert outcomes[2][0] == "CREATED"
    assert run["summary"]["errors"] == 2


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"request_id": ""}, "request_id"),
        ({"contacts": []}, "schema"),
        ({"opportunity": 10}, "schema"),  # amount without currency
        ({"id": 5}, "System fields"),
    ],
)
async def test_invalid_applications_are_rejected(
    processor: ApplicationProcessor,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
    body: Body,
    change: dict[str, Any],
    message: str,
) -> None:
    async with sessionmaker() as session, session.begin():
        with pytest.raises(ValidationFailed, match=message):
            await processor.process(session, workspace, body("req-01") | change)
