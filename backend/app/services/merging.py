"""Applies a merge plan. Shared by automatic merges and merges confirmed in manual review."""

from typing import Literal

from app.domain.merge import MergePlan, archive_secondary
from app.domain.model import DealState
from app.services.payloads import deal_state_to_dict
from app.services.repository import CrmRepository


async def apply_merge(
    repo: CrmRepository,
    primary: DealState,
    secondary: DealState,
    plan: MergePlan,
    *,
    mode: Literal["AUTO", "MANUAL"],
    actor: str,
    request_id: str | None = None,
    review_case_id: int | None = None,
) -> tuple[DealState, int]:
    """Writes the merged primary, archives the secondary and records the merge.

    Runs inside the caller's transaction: any failure (e.g. while transferring documents)
    rolls back the whole merge, so deals are never left partially merged.
    """
    merged = await repo.update_deal(plan.result, expected_version=primary.version)
    archived = archive_secondary(secondary, primary.id, repo.catalog)
    await repo.update_deal(archived, expected_version=secondary.version)
    merge_id = await repo.insert_merge(
        primary_deal_id=primary.id,
        secondary_deal_id=secondary.id,
        mode=mode,
        request_id=request_id,
        review_case_id=review_case_id,
        actor=actor,
        report=plan.report(),
        primary_before=deal_state_to_dict(primary),
        secondary_before=deal_state_to_dict(secondary),
    )
    await repo.supersede_open_cases(
        secondary.id,
        f"Deal {secondary.id} was merged into deal {primary.id}",
        except_case_id=review_case_id,
    )
    return merged, merge_id
