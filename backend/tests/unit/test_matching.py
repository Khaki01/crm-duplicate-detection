from typing import Any

import pytest

from app.domain.decision import Outcome, decide
from app.domain.matching import Identity, IncomingContext, Verdict, assess_candidate
from app.domain.model import DealState
from app.domain.names import extract_student_names
from tests.factories import CATALOG, contact, deal

CONTACTS = {
    101: contact(101, "Anna", "Smith", "+12025550101"),
    102: contact(102, "Mark", "Smith", "+12025550102"),
    150: contact(150, "", "", "+12025550150"),
}


def ctx(d: DealState) -> IncomingContext:
    return IncomingContext(d, extract_student_names(d.custom_fields, d.title, d.comments))


def assess(incoming: DealState, candidate: DealState) -> Any:
    names = extract_student_names(candidate.custom_fields, candidate.title, candidate.comments)
    return assess_candidate(ctx(incoming), candidate, names, CONTACTS, CATALOG)


PAY = {"payment_enrollment_id": "REG-1"}


@pytest.mark.parametrize(
    ("incoming_name", "existing_name", "shared_contact", "payment", "identity"),
    [
        ("John Smith", "John Smith", True, False, Identity.SAME),
        ("John Smith", "John Smith", False, True, Identity.SAME),
        ("Alex Foxx", "Alex Fox", True, False, Identity.POSSIBLE),
        ("Alex Foxx", "Alex Fox", False, True, Identity.POSSIBLE),
        ("Alex Foxx", "Alex Fox", True, True, Identity.SAME),
        (None, "John Smith", True, False, Identity.POSSIBLE),
        (None, "John Smith", False, True, Identity.SAME),
        ("Emma Smith", "John Smith", True, False, Identity.DIFFERENT),
        ("Emma Smith", "John Smith", False, True, Identity.POSSIBLE),
    ],
)
def test_identity_matrix(
    incoming_name: str | None,
    existing_name: str,
    shared_contact: bool,
    payment: bool,
    identity: Identity,
) -> None:
    fields: dict[str, Any] = {"custom_fields": PAY} if payment else {}
    incoming = deal(2000, stage="NEW", contacts=(101 if shared_contact else 150,),
                    student=incoming_name, **fields)  # fmt: skip
    existing = deal(1001, contacts=(101,), student=existing_name, **fields)
    assert assess(incoming, existing).identity is identity


def test_secondary_contact_phone_links_deals() -> None:
    incoming = deal(2000, stage="NEW", contacts=(102,), student="John Smith")
    existing = deal(1001, contacts=(101, 102), student="John Smith")
    result = assess(incoming, existing)
    assert result.verdict is Verdict.AUTO_MERGE
    assert "Contact 102" in result.matched[0].detail


def test_conflicting_payment_ids_block_auto_merge() -> None:
    incoming = deal(2000, stage="NEW", student="John Smith",
                    custom_fields={"payment_enrollment_id": "REG-1"})  # fmt: skip
    existing = deal(1001, student="John Smith", custom_fields={"payment_enrollment_id": "REG-2"})
    result = assess(incoming, existing)
    assert (result.identity, result.verdict) == (Identity.POSSIBLE, Verdict.REVIEW)


def test_different_birthdates_mean_different_children() -> None:
    incoming = deal(2000, stage="NEW", student="Sam Lee",
                    custom_fields={"student_birthdate": "2015-01-01"})  # fmt: skip
    existing = deal(1001, student="Sam Lee", custom_fields={"student_birthdate": "2017-05-05"})
    assert assess(incoming, existing).verdict is Verdict.DISTINCT


def test_payment_without_name_is_doubtful_when_several_children_enroll() -> None:
    incoming = deal(2000, stage="NEW", contacts=(150,),
                    custom_fields={**PAY, "children_enrolling": 2})  # fmt: skip
    existing = deal(1001, student="John Smith", custom_fields=PAY)
    assert assess(incoming, existing).identity is Identity.POSSIBLE


@pytest.mark.parametrize(
    ("category", "stage", "verdict"),
    [
        (1, "IN_PROGRESS", Verdict.AUTO_MERGE),
        (2, "IN_PROGRESS", Verdict.IGNORED),  # other region
        (3, "PAYMENT_PENDING", Verdict.AUTO_MERGE),  # enrollment spans regions
        (1, "LOST", Verdict.LINK_PREVIOUS),
        (1, "WON", Verdict.REVIEW),  # never reopen a completed sale
        (4, "DUPLICATE", Verdict.IGNORED),  # already processed
        (5, "IN_PROGRESS", Verdict.AUTO_MERGE),  # mergeable, but only as secondary
    ],
)
def test_eligibility_by_pipeline_and_stage(category: int, stage: str, verdict: Verdict) -> None:
    incoming = deal(2000, stage="NEW", student="Zoe Hill")
    existing = deal(1001, category=category, stage=stage, student="Zoe Hill")
    assert assess(incoming, existing).verdict is verdict


def plan_for(
    incoming: DealState, *existing: DealState, distinct: set[frozenset[int]] | None = None
) -> Any:
    assessments = [assess(incoming, e) for e in existing]
    deals = {d.id: d for d in (incoming, *existing)}
    return decide(incoming, assessments, deals, CATALOG, distinct or set())


def test_enrollment_deal_is_primary_and_absorbs_sales_duplicate() -> None:
    incoming = deal(2000, stage="NEW", student="Zoe Hill")
    sales = deal(1004, category=1, student="Zoe Hill")
    enrollment = deal(1005, category=3, stage="PAYMENT_PENDING", student="Zoe Hill")
    plan = plan_for(incoming, sales, enrollment)
    assert plan.outcome is Outcome.MERGED
    assert plan.primary_id == 1005
    assert set(plan.secondary_ids) == {1004, 2000}


def test_new_deal_is_primary_when_only_reactivation_matches() -> None:
    incoming = deal(2000, stage="NEW", student="Tom Hall")
    reactivation = deal(1009, category=5, student="Tom Hall")
    plan = plan_for(incoming, reactivation)
    assert (plan.primary_id, plan.secondary_ids) == (2000, (1009,))


def test_matching_two_deals_a_rep_marked_distinct_is_never_guessed() -> None:
    incoming = deal(2000, stage="NEW", student="Emma West")
    a = deal(1014, student="Emma West")
    b = deal(1015, stage="CONTACTED", student="Emma West")
    plan = plan_for(incoming, a, b, distinct={frozenset((1014, 1015))})
    assert plan.outcome is Outcome.NEEDS_REVIEW
    assert plan.secondary_ids == ()
    assert [r.candidate_id for r in plan.reviews] == [1014, 1015]


def test_pair_marked_distinct_is_not_flagged_again() -> None:
    incoming = deal(2000, stage="NEW", contacts=(101,))
    existing = deal(1001, student="John Smith")
    assert plan_for(incoming, existing).outcome is Outcome.NEEDS_REVIEW
    plan = plan_for(incoming, existing, distinct={frozenset((2000, 1001))})
    assert plan.outcome is Outcome.CREATED


def test_lost_only_match_creates_new_deal_with_link() -> None:
    incoming = deal(2000, stage="NEW", student="Oliver Brown")
    lost = deal(1003, stage="LOST", student="Oliver Brown")
    plan = plan_for(incoming, lost)
    assert plan.outcome is Outcome.CREATED
    assert plan.previous_links == (1003,)
