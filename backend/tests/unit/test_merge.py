from decimal import Decimal

from app.domain.merge import Resolution, archive_secondary, merge_list, merge_scalar, plan_merge
from app.domain.model import DealState
from tests.factories import CATALOG, deal


def deal_1001() -> DealState:
    return deal(
        1001, contacts=(101, 102), student="John Smith", assigned_by_id=15, source_id="WEB",
        opportunity=Decimal(1500), currency_id="USD", comments="Call on Friday",
        custom_fields={"grade": "G5", "signed_agreement": 501, "birth_certificates": [503, 504],
                       "academic_transcripts": [506]},
    )  # fmt: skip


def application_req16() -> DealState:
    return deal(
        1031, stage="NEW", contacts=(102, 101, 114), student="John Smith", assigned_by_id=24,
        source_id="ADS", opportunity=Decimal(2000), currency_id="USD",
        comments="Registration paid",
        custom_fields={"grade": "G6", "signed_agreement": 502, "payment_proof": 507,
                       "birth_certificates": [504, 505], "academic_transcripts": []},
    )  # fmt: skip


def test_req16_merge_preserves_everything() -> None:
    plan = plan_merge(deal_1001(), application_req16(), CATALOG)
    merged = plan.result
    fields = {f.key: f for f in plan.fields}

    assert merged.stage_id == "IN_PROGRESS"
    assert merged.assigned_by_id == 15
    assert (merged.opportunity, merged.currency_id) == (Decimal(1500), "USD")
    assert merged.custom_fields["grade"] == "G5"
    assert merged.custom_fields["signed_agreement"] == 501
    assert merged.custom_fields["payment_proof"] == 507
    assert merged.custom_fields["birth_certificates"] == [503, 504, 505]
    assert merged.custom_fields["academic_transcripts"] == [506]
    assert merged.comments == "Call on Friday\n\n[From deal 1031] Registration paid"
    assert {c.key for c in plan.conflicts} == {
        "assigned_by_id", "source_id", "opportunity", "custom_fields.grade",
        "custom_fields.signed_agreement",
    }  # fmt: skip
    assert fields["custom_fields.academic_transcripts"].resolution is Resolution.KEPT

    # Both agreements remain reachable: 501 is current, 502 is attached as a previous version.
    files = {(f.field_code, f.file_id): f for f in plan.files}
    assert files[("signed_agreement", 501)].is_current
    assert not files[("signed_agreement", 502)].is_current
    assert files[("signed_agreement", 502)].source_deal_id == 1031
    assert files[("academic_transcripts", 506)].is_current

    # Primary contact unchanged, new contact appended, nobody removed.
    assert [(c.contact_id, c.is_primary) for c in merged.contacts] == [
        (101, True), (102, False), (114, False)
    ]  # fmt: skip


def test_user_choice_replaces_conflicting_value_and_keeps_other_file() -> None:
    choices = {"custom_fields.signed_agreement": "secondary", "custom_fields.grade": "secondary"}
    plan = plan_merge(deal_1001(), application_req16(), CATALOG, choices)  # type: ignore[arg-type]
    assert plan.result.custom_fields["signed_agreement"] == 502
    assert plan.result.custom_fields["grade"] == "G6"
    current = {(f.field_code, f.file_id): f.is_current for f in plan.files}
    assert current[("signed_agreement", 502)]
    assert not current[("signed_agreement", 501)]


def test_scalar_rules_distinguish_blank_from_zero_and_false() -> None:
    assert merge_scalar(None, 0, None) == (0, Resolution.FILLED)
    assert merge_scalar(0, 1500, None) == (0, Resolution.CONFLICT_KEPT)
    assert merge_scalar("", "text", None) == ("text", Resolution.FILLED)
    assert merge_scalar(False, None, None) == (False, Resolution.KEPT)
    assert merge_scalar(False, True, "secondary") == (True, Resolution.CONFLICT_REPLACED)


def test_list_union_never_removes_items() -> None:
    assert merge_list([1, 2], []) == ([1, 2], Resolution.KEPT)
    assert merge_list([1, 2], [2, 3]) == ([1, 2, 3], Resolution.UNION)
    assert merge_list(None, [7]) == ([7], Resolution.FILLED)


def test_amount_and_currency_are_never_mixed() -> None:
    primary = deal(1, opportunity=None, currency_id=None)
    secondary = deal(2, opportunity=Decimal(100), currency_id="AED")
    merged = plan_merge(primary, secondary, CATALOG).result
    assert (merged.opportunity, merged.currency_id) == (Decimal(100), "AED")


def test_unregistered_custom_fields_are_merged_by_shape() -> None:
    primary = deal(1, custom_fields={"tags": ["a"], "notes_x": None})
    secondary = deal(2, custom_fields={"tags": ["b"], "notes_x": "hello", "new_field": 1})
    merged = plan_merge(primary, secondary, CATALOG).result.custom_fields
    assert merged == {"tags": ["a", "b"], "notes_x": "hello", "new_field": 1}


def test_archived_secondary_points_to_primary() -> None:
    archived = archive_secondary(application_req16(), 1001, CATALOG)
    assert (archived.category_id, archived.stage_id, archived.closed) == (4, "DUPLICATE", True)
    assert archived.merged_into_id == 1001
    assert archived.custom_fields == application_req16().custom_fields
