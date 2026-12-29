"""The full mock.json run: every decision and the resulting data."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services import deals
from app.services.runs import RunService

EXPECTED = {
    "req-01": ("CREATED", 1016, []),
    "req-02": ("CREATED", 1017, []),
    "req-03": ("MERGED", 1001, [1018]),
    "req-04": ("MERGED", 1002, [1019]),
    "req-05": ("CREATED", 1020, []),
    "req-06": ("MERGED", 1005, [1004, 1021]),
    "req-07": ("CREATED", 1022, []),
    "req-08": ("NEEDS_REVIEW", 1023, []),
    "req-09": ("MERGED", 1024, [1009]),
    "req-10": ("MERGED", 1010, [1025]),
    "req-11": ("MERGED", 1011, [1026]),
    "req-12": ("MERGED", 1012, [1027]),
    "req-13": ("NEEDS_REVIEW", 1028, []),
    "req-14": ("MERGED", 1014, [1015, 1029]),
    "req-15": ("NEEDS_REVIEW", 1030, []),
    "req-16": ("MERGED", 1001, [1031]),
    "req-17": ("CREATED", 1032, []),
}


@pytest.fixture(scope="module")
async def full_run(
    run_service: RunService, sessionmaker: async_sessionmaker[AsyncSession]
) -> dict[str, Any]:
    run_id = await run_service.create("ALL")
    await run_service.execute(run_id)
    async with sessionmaker() as session:
        return await run_service.get_run(session, run_id)


def items(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {i["request_id"]: i for i in run["items"] if i["position"] < 17}


async def deal_view(
    sessionmaker: async_sessionmaker[AsyncSession], run: dict[str, Any], deal_id: int
) -> dict[str, Any]:
    async with sessionmaker() as session:
        return await deals.get_deal(session, run["workspace_id"], deal_id)


def test_summary_counts_repeated_delivery_separately(full_run: dict[str, Any]) -> None:
    assert full_run["status"] == "COMPLETED"
    assert full_run["summary"] == {
        "total": 18, "processed": 18, "created": 5, "merged": 9, "needs_review": 3,
        "duplicate_deliveries": 1, "errors": 0,
    }  # fmt: skip


@pytest.mark.parametrize("request_id", sorted(EXPECTED))
async def test_decision(
    full_run: dict[str, Any],
    sessionmaker: async_sessionmaker[AsyncSession],
    request_id: str,
) -> None:
    outcome, primary, merged_in = EXPECTED[request_id]
    item = items(full_run)[request_id]
    assert (item["outcome"], item["primary_deal_id"]) == (outcome, primary), item["reason"]
    for secondary in merged_in:
        view = await deal_view(sessionmaker, full_run, secondary)
        assert view["deal"]["merged_into_id"] == primary
        assert (view["deal"]["category_id"], view["deal"]["stage_id"]) == (4, "DUPLICATE")


def test_repeated_delivery_changes_nothing(full_run: dict[str, Any]) -> None:
    replay = full_run["items"][17]
    assert replay["outcome"] == "DUPLICATE_DELIVERY"
    assert (replay["deal_id"], replay["affected_deal_ids"]) == (1016, [])
    deal_ids = {i["deal_id"] for i in full_run["items"]}
    assert max(deal_ids) == 1032  # no 1033: the replay allocated nothing


async def test_second_child_keeps_own_deal(
    full_run: dict[str, Any], sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    emma = (await deal_view(sessionmaker, full_run, 1017))["deal"]
    assert emma["merged_into_id"] is None
    assert emma["stage_id"] == "NEW"
    assert [c["contact_id"] for c in emma["contacts"]] == [101]


async def test_req16_merge_result(
    full_run: dict[str, Any], sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    view = await deal_view(sessionmaker, full_run, 1001)
    deal = view["deal"]
    assert deal["stage_id"] == "IN_PROGRESS"
    assert deal["assigned_by_id"] == 15
    assert (deal["opportunity"], deal["currency_id"]) == (1500, "USD")
    assert [(c["contact_id"], c["is_primary"]) for c in deal["contacts"]] == [
        (101, True), (102, False), (114, False)
    ]  # fmt: skip
    cf = deal["custom_fields"]
    assert cf["signed_agreement"] == 501
    assert cf["payment_proof"] == 507
    assert cf["birth_certificates"] == [503, 504, 505]
    assert cf["academic_transcripts"] == [506]
    files = {(a["field_code"], a["file_id"]): a for a in deal["attachments"]}
    assert files[("signed_agreement", 502)]["is_current"] is False
    assert files[("signed_agreement", 502)]["name"] == "contract.pdf"
    assert files[("signed_agreement", 501)]["is_current"] is True
    assert "Registration paid" in deal["comments"]
    assert [m["secondary_deal_id"] for m in view["merges"]] == [1018, 1031]


async def test_contact_links_are_added_without_touching_other_deals(
    full_run: dict[str, Any], sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    # Contact 114 was added to 1001; the archived application keeps its own links.
    archived = (await deal_view(sessionmaker, full_run, 1031))["deal"]
    assert [c["contact_id"] for c in archived["contacts"]] == [102, 101, 114]
    assert archived["custom_fields"]["signed_agreement"] == 502


async def test_reactivation_deal_is_merged_into_new_deal(
    full_run: dict[str, Any], sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    new = (await deal_view(sessionmaker, full_run, 1024))["deal"]
    assert new["category_id"] == 1
    assert new["assigned_by_id"] == 15  # filled from the reactivation deal
    untouched = (await deal_view(sessionmaker, full_run, 1008))["deal"]
    assert untouched["version"] == 1


async def test_lost_deal_stays_lost_and_linked(
    full_run: dict[str, Any], sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    view = await deal_view(sessionmaker, full_run, 1020)
    assert [(link["kind"], link["deal_id"]) for link in view["links"]] == [("PREVIOUS_DEAL", 1003)]
    lost = (await deal_view(sessionmaker, full_run, 1003))["deal"]
    assert (lost["stage_id"], lost["version"]) == ("LOST", 1)


async def test_other_region_is_not_touched(
    full_run: dict[str, Any], sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    mena = (await deal_view(sessionmaker, full_run, 1006))["deal"]
    assert mena["version"] == 1


async def test_contact_formats_resolve_to_existing_contacts(
    full_run: dict[str, Any],
    run_service: RunService,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    by_id = items(full_run)
    async with sessionmaker() as session:
        for request_id, contact_id in (("req-03", 102), ("req-04", 103), ("req-10", 109)):
            item = await run_service.get_item(session, full_run["id"], by_id[request_id]["id"])
            [resolved] = item["decision"]["application"]["contacts"]
            assert (resolved["resolution"], resolved["contact_id"]) == ("MATCHED", contact_id)


async def test_review_cases_are_opened_once_per_pair(
    full_run: dict[str, Any],
    run_service: RunService,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    by_id = items(full_run)
    async with sessionmaker() as session:
        req15 = await run_service.get_item(session, full_run["id"], by_id["req-15"]["id"])
        req16 = await run_service.get_item(session, full_run["id"], by_id["req-16"]["id"])
    pairs = [(c["deal_id"], c["candidate_deal_id"]) for c in req15["review_cases"]]
    assert pairs == [(1030, 1001), (1030, 1017)]
    # req-16 also matches 1030 (no name), but that pair is already waiting for a reviewer.
    assert req16["decision"]["review_cases"] == []
    assert "already awaiting review" in req16["decision"]["notes"][0]


async def test_single_replay_scenario_runs_its_original_first(
    run_service: RunService, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    run_id = await run_service.create("SCENARIO", scenario_index=17)
    await run_service.execute(run_id)
    async with sessionmaker() as session:
        run = await run_service.get_run(session, run_id)
    assert [(i["is_prerequisite"], i["outcome"]) for i in run["items"]] == [
        (True, "CREATED"), (False, "DUPLICATE_DELIVERY")
    ]  # fmt: skip


async def test_runs_are_isolated(
    full_run: dict[str, Any],
    run_service: RunService,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    run_id = await run_service.create("SCENARIO", scenario_index=15)
    await run_service.execute(run_id)
    async with sessionmaker() as session:
        single = await run_service.get_run(session, run_id)
        first = await run_service.get_item(session, full_run["id"], items(full_run)["req-16"]["id"])
    assert single["items"][0]["outcome"] == "MERGED"
    assert single["items"][0]["deal_id"] == 1016  # fresh copy of initial_state
    # The earlier run still shows how it handled both agreements.
    merge = first["decision"]["merges"][0]
    agreement = next(f for f in merge["fields"] if f["key"] == "custom_fields.signed_agreement")
    assert (agreement["primary"], agreement["secondary"], agreement["result"]) == (501, 502, 501)
