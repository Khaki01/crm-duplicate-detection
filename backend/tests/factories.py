"""Builders for pure unit tests (no database)."""

from datetime import UTC, datetime
from typing import Any

from app.domain.model import (
    Catalog,
    Communication,
    ContactInfo,
    DealContact,
    DealState,
    FieldDefinition,
    FieldKind,
    IdentityRole,
    Pipeline,
    Stage,
    StageSemantic,
    attachments_from_fields,
)
from app.domain.normalize import normalize_phone

CATALOG = Catalog(
    pipelines={
        1: Pipeline(1, "Sales US", "US", True, 20),
        2: Pipeline(2, "Sales MENA", "MENA", True, 20),
        3: Pipeline(3, "Enrollment", None, True, 10),
        4: Pipeline(4, "Duplicates", None, False, 100, is_duplicate_archive=True),
        5: Pipeline(5, "Reactivation", None, False, 100),
    },
    stages={
        code: Stage(code, code.title(), semantic, sort)
        for code, semantic, sort in [
            ("NEW", StageSemantic.OPEN, 10),
            ("CONTACTED", StageSemantic.OPEN, 20),
            ("IN_PROGRESS", StageSemantic.OPEN, 30),
            ("DEMO_SCHEDULED", StageSemantic.OPEN, 40),
            ("PAYMENT_PENDING", StageSemantic.OPEN, 50),
            ("WON", StageSemantic.WON, 60),
            ("LOST", StageSemantic.LOST, 70),
            ("DUPLICATE", StageSemantic.DUPLICATE, 80),
        ]
    },
    fields={
        "payment_enrollment_id": FieldDefinition(
            "payment_enrollment_id", "Enrollment payment ID", FieldKind.SCALAR,
            IdentityRole.MATCH_KEY,
        ),
        "student_birthdate": FieldDefinition(
            "student_birthdate", "Student birthdate", FieldKind.SCALAR, IdentityRole.DISCRIMINATOR
        ),
        "grade": FieldDefinition("grade", "Grade", FieldKind.SCALAR),
        "signed_agreement": FieldDefinition("signed_agreement", "Signed agreement", FieldKind.FILE),
        "payment_proof": FieldDefinition("payment_proof", "Proof of payment", FieldKind.FILE),
        "birth_certificates": FieldDefinition(
            "birth_certificates", "Birth certificates", FieldKind.FILE_LIST
        ),
        "academic_transcripts": FieldDefinition(
            "academic_transcripts", "Academic transcripts", FieldKind.FILE_LIST
        ),
    },
)  # fmt: skip

T0 = datetime(2026, 3, 2, 12, tzinfo=UTC)


def deal(
    deal_id: int,
    *,
    category: int = 1,
    stage: str = "IN_PROGRESS",
    contacts: tuple[int, ...] = (101,),
    student: str | None = None,
    created_at: datetime = T0,
    **fields: Any,
) -> DealState:
    custom = dict(fields.pop("custom_fields", {}))
    if student is not None:
        custom["student_name"] = student
    return DealState(
        id=deal_id,
        title=fields.pop("title", "Online application"),
        category_id=category,
        stage_id=stage,
        created_at=created_at,
        updated_at=created_at,
        custom_fields=custom,
        contacts=tuple(DealContact(c, i == 0, i) for i, c in enumerate(contacts)),
        attachments=attachments_from_fields(custom, CATALOG, deal_id),
        **fields,
    )


def contact(contact_id: int, first: str, last: str, *phones: str) -> ContactInfo:
    comms = tuple(Communication("PHONE", "MOBILE", p, normalize_phone(p, "US")) for p in phones)
    return ContactInfo(contact_id, first, last, comms)
