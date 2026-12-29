from typing import Any, Literal

from pydantic import BaseModel, Field


class CreateRunRequest(BaseModel):
    mode: Literal["ALL", "SCENARIO", "CUSTOM"]
    scenario_index: int | None = Field(None, ge=0, description="Required for SCENARIO runs")
    requests: list[Any] | None = Field(None, description="Request bodies for CUSTOM runs")
    label: str | None = Field(None, max_length=255)


class CreatedRun(BaseModel):
    id: int
    workspace_id: int
    status: str


class ReviewMergeRequest(BaseModel):
    primary_deal_id: int
    expected_versions: dict[int, int] = Field(
        description="Deal versions shown to the reviewer; stale versions are rejected (409)"
    )
    choices: dict[str, int] = Field(
        default_factory=dict,
        description="Field key -> ID of the deal whose value to keep, for conflicting fields",
    )
    resolved_by: str = Field("reviewer", min_length=1, max_length=255)
    note: str | None = Field(None, max_length=2000)


class ReviewDistinctRequest(BaseModel):
    expected_versions: dict[int, int]
    resolved_by: str = Field("reviewer", min_length=1, max_length=255)
    note: str | None = Field(None, max_length=2000)
