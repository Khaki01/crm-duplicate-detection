from datetime import timedelta

from app.domain.primary import select_primary
from tests.factories import CATALOG, T0, deal


def test_enrollment_outranks_sales() -> None:
    result = select_primary(
        [deal(1004, category=1), deal(1005, category=3, stage="PAYMENT_PENDING")], None, CATALOG
    )
    assert result.primary_id == 1005
    assert "pipeline priority" in result.reason


def test_same_created_at_is_decided_by_funnel_progress() -> None:
    result = select_primary(
        [deal(1015, stage="CONTACTED"), deal(1014, stage="IN_PROGRESS")], None, CATALOG
    )
    assert result.primary_id == 1014
    assert "further along the funnel" in result.reason


def test_existing_deal_wins_over_incoming_application() -> None:
    result = select_primary([deal(2000, stage="PAYMENT_PENDING"), deal(1001, stage="NEW")],
                            2000, CATALOG)  # fmt: skip
    assert result.primary_id == 1001


def test_full_tie_is_broken_by_lowest_id_regardless_of_input_order() -> None:
    members = [deal(1020), deal(1010)]
    assert select_primary(members, None, CATALOG).primary_id == 1010
    assert select_primary(list(reversed(members)), None, CATALOG).primary_id == 1010


def test_older_deal_wins_on_equal_stage() -> None:
    older = deal(1020, created_at=T0 - timedelta(days=1))
    assert select_primary([deal(1010), older], None, CATALOG).primary_id == 1020


def test_no_primary_when_only_ineligible_pipelines() -> None:
    result = select_primary([deal(1008, category=4), deal(1009, category=5)], None, CATALOG)
    assert result.primary_id is None
