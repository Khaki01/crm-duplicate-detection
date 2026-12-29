"""Manual review: comparison, merge with chosen values, distinct, stale data."""

from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Deal
from app.errors import InvalidOperation, StaleData
from app.services import deals
from app.services.reviews import ReviewService
from tests.conftest import Process

Body = Callable[[str], dict[str, Any]]


@pytest.fixture
def reviews() -> ReviewService:
    return ReviewService()


async def open_case(
    sessionmaker: async_sessionmaker[AsyncSession], reviews: ReviewService, workspace: int
) -> dict[str, Any]:
    async with sessionmaker() as session:
        [case] = await reviews.list_cases(session, workspace, "OPEN")
        return await reviews.get_case(session, workspace, case["id"])


def versions(case: dict[str, Any]) -> dict[int, int]:
    return {int(k): v for k, v in case["current_versions"].items()}


async def test_confirm_typo_merge_with_chosen_value(
    process: Process,
    body: Body,
    reviews: ReviewService,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
) -> None:
    flagged = await process(body("req-13"))
    assert flagged.outcome == "NEEDS_REVIEW"
    case = await open_case(sessionmaker, reviews, workspace)
    assert case["suggested_primary_id"] == 1013
    name = next(f for f in case["fields"] if f["key"] == "custom_fields.student_name")
    assert name["needs_choice"]

    async with sessionmaker() as session, session.begin():
        resolved = await reviews.merge(
            session, workspace, case["case"]["id"], primary_deal_id=1013,
            expected_versions=versions(case), choices={"custom_fields.student_name": 1013},
            actor="rep@school", note="Typo in surname",
        )  # fmt: skip
    assert resolved["status"] == "MERGED"
    assert resolved["resolution"]["primary_deal_id"] == 1013

    async with sessionmaker() as session:
        primary = await deals.get_deal(session, workspace, 1013)
        secondary = await deals.get_deal(session, workspace, flagged.deal_id or 0)
    assert primary["deal"]["custom_fields"]["student_name"] == "Alex Fox"
    assert primary["merges"][0]["mode"] == "MANUAL"
    assert primary["merges"][0]["actor"] == "rep@school"
    assert secondary["deal"]["merged_into_id"] == 1013
    # The system's original decision stays on record next to the rep's action.
    assert secondary["origin"]["outcome"] == "NEEDS_REVIEW"


async def test_mark_distinct_is_remembered(
    process: Process,
    body: Body,
    reviews: ReviewService,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
) -> None:
    flagged = await process(body("req-08"))
    case = await open_case(sessionmaker, reviews, workspace)
    async with sessionmaker() as session, session.begin():
        resolved = await reviews.mark_distinct(
            session, workspace, case["case"]["id"], expected_versions=versions(case),
            actor="rep", note="Different families",
        )  # fmt: skip
    assert resolved["status"] == "DISTINCT"
    async with sessionmaker() as session:
        view = await deals.get_deal(session, workspace, 1007)
    assert [(link["kind"], link["deal_id"]) for link in view["links"]] == [
        ("DISTINCT", flagged.deal_id)
    ]


async def test_stale_versions_are_rejected(
    process: Process,
    body: Body,
    reviews: ReviewService,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
) -> None:
    """A rep compares 1001 with a nameless application while another request updates 1001."""
    await process(body("req-15"))
    async with sessionmaker() as session:
        cases = await reviews.list_cases(session, workspace, "OPEN")
        case = await reviews.get_case(
            session, workspace, next(c["id"] for c in cases if c["candidate_deal_id"] == 1001)
        )
    seen = versions(case)

    await process(body("req-16"))  # merges into 1001 -> new version

    async with sessionmaker() as session, session.begin():
        with pytest.raises(StaleData) as error:
            await reviews.merge(
                session, workspace, case["case"]["id"], primary_deal_id=1001,
                expected_versions=seen, choices={}, actor="rep", note=None,
            )  # fmt: skip
    assert error.value.details["current_versions"]["1001"] == seen[1001] + 1


async def test_case_is_superseded_when_deal_is_merged_elsewhere(
    process: Process,
    body: Body,
    reviews: ReviewService,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
) -> None:
    await process(body("req-02"))  # Emma Smith: second child of contact 101 -> deal 1016
    await process(body("req-15"))  # nameless -> deal 1017, cases (1017, 1001) and (1017, 1016)
    async with sessionmaker() as session:
        cases = await reviews.list_cases(session, workspace, "OPEN")
    first, other = cases[0], cases[1]
    async with sessionmaker() as session:
        detail = await reviews.get_case(session, workspace, first["id"])
    async with sessionmaker() as session, session.begin():
        await reviews.merge(
            session, workspace, first["id"], primary_deal_id=first["candidate_deal_id"],
            expected_versions=versions(detail), choices={}, actor="rep", note=None,
        )  # fmt: skip

    async with sessionmaker() as session:
        [superseded] = [
            c for c in await reviews.list_cases(session, workspace, None) if c["id"] == other["id"]
        ]
        detail = await reviews.get_case(session, workspace, other["id"])
    assert superseded["status"] == "SUPERSEDED"
    async with sessionmaker() as session, session.begin():
        with pytest.raises(InvalidOperation, match="superseded"):
            await reviews.mark_distinct(
                session, workspace, other["id"], expected_versions=versions(detail),
                actor="rep", note=None,
            )  # fmt: skip


async def test_completed_sale_cannot_be_archived(
    process: Process,
    reviews: ReviewService,
    sessionmaker: async_sessionmaker[AsyncSession],
    workspace: int,
    body: Body,
) -> None:
    async with sessionmaker() as session, session.begin():
        won = await session.get_one(Deal, (workspace, 1013))
        won.stage_id, won.closed = "WON", True
    flagged = await process(body("req-13"))
    case = await open_case(sessionmaker, reviews, workspace)
    assert "completed" in case["case"]["reason"]
    async with sessionmaker() as session, session.begin():
        with pytest.raises(InvalidOperation):
            await reviews.merge(
                session, workspace, case["case"]["id"], primary_deal_id=flagged.deal_id or 0,
                expected_versions=versions(case), choices={}, actor="rep", note=None,
            )  # fmt: skip
