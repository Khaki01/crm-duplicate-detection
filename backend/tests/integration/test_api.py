"""HTTP API end to end, through the real ASGI app."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.main import create_app


@pytest.fixture(scope="module")
async def client(settings: Settings, engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            yield http


async def wait_for(client: AsyncClient, run_id: int) -> dict[str, Any]:
    for _ in range(200):
        run: dict[str, Any] = (await client.get(f"/api/runs/{run_id}")).json()
        if run["status"] == "COMPLETED":
            return run
        await asyncio.sleep(0.05)
    raise AssertionError("run did not finish")


async def test_health(client: AsyncClient) -> None:
    assert (await client.get("/api/health")).json() == {"status": "ok"}


async def test_scenarios_come_from_mock(client: AsyncClient) -> None:
    scenarios = (await client.get("/api/scenarios")).json()
    assert len(scenarios) == 18
    assert scenarios[17]["request_id"] == "req-01"


async def test_run_all_and_inspect(client: AsyncClient) -> None:
    response = await client.post("/api/runs", json={"mode": "ALL"})
    assert response.status_code == 202
    run = await wait_for(client, response.json()["id"])
    assert run["summary"]["processed"] == 18

    item = next(i for i in run["items"] if i["request_id"] == "req-16")
    detail = (await client.get(f"/api/runs/{run['id']}/items/{item['id']}")).json()
    assert detail["body"]["request_id"] == "req-16"
    assert detail["decision"]["primary_selection"]["primary_deal_id"] == 1001
    assert set(detail["decision"]["before"]) == {"1001", "1030"}

    history = (await client.get("/api/runs")).json()
    assert history["items"][0]["id"] == run["id"]
    assert history["items"][0]["summary"]["merged"] == 9


async def test_review_flow_over_http(client: AsyncClient) -> None:
    created = await client.post("/api/runs", json={"mode": "SCENARIO", "scenario_index": 12})
    run = await wait_for(client, created.json()["id"])
    ws = run["workspace_id"]
    [case] = (await client.get(f"/api/workspaces/{ws}/review-cases?status=OPEN")).json()
    detail = (await client.get(f"/api/workspaces/{ws}/review-cases/{case['id']}")).json()

    stale = {k: v - 1 for k, v in detail["current_versions"].items()}
    response = await client.post(
        f"/api/workspaces/{ws}/review-cases/{case['id']}/merge",
        json={"primary_deal_id": 1013, "expected_versions": stale},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stale_data"

    response = await client.post(
        f"/api/workspaces/{ws}/review-cases/{case['id']}/merge",
        json={
            "primary_deal_id": 1013,
            "expected_versions": detail["current_versions"],
            "choices": {"custom_fields.student_name": 1013},
            "resolved_by": "reviewer",
        },
    )
    assert response.status_code == 200, response.text
    deal = (await client.get(f"/api/workspaces/{ws}/deals/1013")).json()
    assert deal["merges"][0]["mode"] == "MANUAL"

    item = run["items"][0]
    detail = (await client.get(f"/api/runs/{run['id']}/items/{item['id']}")).json()
    assert detail["outcome"] == "NEEDS_REVIEW"  # the system's original decision ...
    assert detail["review_cases"][0]["status"] == "MERGED"  # ... and the rep's action


async def test_manual_application_uses_the_same_logic(client: AsyncClient) -> None:
    created = (await client.post("/api/runs", json={"mode": "CUSTOM", "requests": [
        {"request_id": "x-1", "title": "Online application", "category_id": 1,
         "stage_id": "NEW", "created_at": "2026-03-10T12:00:00Z",
         "contacts": [{"contact": {"emails": [{"value_type": "HOME",
                                               "value": "Mark.Smith@Example.org"}]},
                       "is_primary": True}],
         "custom_fields": {"student_name": "Smith John"}},
    ]})).json()  # fmt: skip
    run = await wait_for(client, created["id"])
    assert run["items"][0]["outcome"] == "MERGED"
    assert run["items"][0]["primary_deal_id"] == 1001

    response = await client.post(
        f"/api/workspaces/{run['workspace_id']}/applications",
        json={"request_id": "x-1", "title": "changed", "category_id": 1, "stage_id": "NEW",
              "created_at": "2026-03-10T12:00:00Z",
              "contacts": [{"contact": {"id": 101}, "is_primary": True}], "custom_fields": {}},
    )  # fmt: skip
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "idempotency_conflict"


async def test_errors_are_structured(client: AsyncClient) -> None:
    response = await client.post("/api/runs", json={"mode": "SCENARIO", "scenario_index": 99})
    assert response.status_code == 422
    assert response.json()["error"]["message"] == "scenario_index is out of range"
    assert (await client.get("/api/runs/999999")).status_code == 404
