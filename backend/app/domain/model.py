from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class StageSemantic(StrEnum):
    OPEN = "OPEN"
    WON = "WON"
    LOST = "LOST"
    DUPLICATE = "DUPLICATE"


class FieldKind(StrEnum):
    SCALAR = "SCALAR"
    LIST = "LIST"
    FILE = "FILE"
    FILE_LIST = "FILE_LIST"


class IdentityRole(StrEnum):
    # Equal values link two deals; different non-empty values block an automatic merge.
    MATCH_KEY = "MATCH_KEY"
    # Different non-empty values prove two different students; equal values prove nothing.
    DISCRIMINATOR = "DISCRIMINATOR"


@dataclass(frozen=True, slots=True)
class Pipeline:
    id: int
    name: str
    region: str | None
    can_be_primary: bool
    primary_rank: int
    is_duplicate_archive: bool = False

    def shares_scope_with(self, other: Pipeline) -> bool:
        """Regional sales pipelines are independent; region-less pipelines apply to every region."""
        return self.region is None or other.region is None or self.region == other.region


@dataclass(frozen=True, slots=True)
class Stage:
    code: str
    name: str
    semantic: StageSemantic
    sort: int


@dataclass(frozen=True, slots=True)
class FieldDefinition:
    code: str
    label: str
    kind: FieldKind
    identity_role: IdentityRole | None = None

    @property
    def is_file(self) -> bool:
        return self.kind in (FieldKind.FILE, FieldKind.FILE_LIST)


@dataclass(frozen=True, slots=True)
class Catalog:
    """Reference data that drives the rules: pipelines, stages and the custom-field registry."""

    pipelines: dict[int, Pipeline]
    stages: dict[str, Stage]
    fields: dict[str, FieldDefinition]

    def pipeline(self, pipeline_id: int) -> Pipeline:
        return self.pipelines[pipeline_id]

    def stage(self, code: str) -> Stage:
        return self.stages[code]

    def field(self, code: str, *samples: Any) -> FieldDefinition:
        known = self.fields.get(code)
        if known is not None:
            return known
        # Unregistered field: infer merge behaviour from the value shape.
        is_list = any(isinstance(sample, list) for sample in samples)
        return FieldDefinition(code, code, FieldKind.LIST if is_list else FieldKind.SCALAR)

    @property
    def file_fields(self) -> list[FieldDefinition]:
        return [definition for definition in self.fields.values() if definition.is_file]

    @property
    def identity_fields(self) -> list[FieldDefinition]:
        return [d for d in self.fields.values() if d.identity_role is not None]

    @property
    def archive_pipeline(self) -> Pipeline:
        return next(p for p in self.pipelines.values() if p.is_duplicate_archive)

    @property
    def duplicate_stage(self) -> Stage:
        return next(s for s in self.stages.values() if s.semantic is StageSemantic.DUPLICATE)


@dataclass(frozen=True, slots=True)
class Communication:
    type: str
    value_type: str
    value: str
    normalized: str


@dataclass(frozen=True, slots=True)
class ContactInfo:
    id: int
    first_name: str | None
    last_name: str | None
    communications: tuple[Communication, ...] = ()

    @property
    def display_name(self) -> str:
        name = " ".join(part for part in (self.first_name, self.last_name) if part)
        return name or f"contact {self.id}"

    @property
    def normalized_values(self) -> set[tuple[str, str]]:
        return {(c.type, c.normalized) for c in self.communications}


@dataclass(frozen=True, slots=True)
class DealContact:
    contact_id: int
    is_primary: bool
    sort: int


@dataclass(frozen=True, slots=True)
class Attachment:
    """A file linked to a deal. source_deal_id records where the link originated (provenance)."""

    field_code: str
    file_id: int
    source_deal_id: int


@dataclass(frozen=True, slots=True)
class DealState:
    """In-memory deal aggregate: the unit the matching and merge rules operate on."""

    id: int
    title: str
    category_id: int
    stage_id: str
    created_at: datetime
    updated_at: datetime
    source_description: str | None = None
    opportunity: Decimal | None = None
    currency_id: str | None = None
    closed: bool = False
    assigned_by_id: int | None = None
    source_id: str | None = None
    comments: str | None = None
    custom_fields: dict[str, Any] = field(default_factory=dict)
    contacts: tuple[DealContact, ...] = ()
    attachments: tuple[Attachment, ...] = ()
    merged_into_id: int | None = None
    version: int = 1

    @property
    def contact_ids(self) -> list[int]:
        return [c.contact_id for c in sorted(self.contacts, key=lambda c: c.sort)]

    @property
    def primary_contact_id(self) -> int | None:
        return next((c.contact_id for c in self.contacts if c.is_primary), None)


def current_file_ids(custom_fields: dict[str, Any], catalog: Catalog) -> dict[str, list[int]]:
    """File IDs currently referenced by each file field."""
    result: dict[str, list[int]] = {}
    for definition in catalog.file_fields:
        value = custom_fields.get(definition.code)
        if isinstance(value, list):
            result[definition.code] = [int(v) for v in value]
        elif isinstance(value, int) and not isinstance(value, bool):
            result[definition.code] = [value]
    return result


def attachments_from_fields(
    custom_fields: dict[str, Any], catalog: Catalog, source_deal_id: int
) -> tuple[Attachment, ...]:
    return tuple(
        Attachment(code, file_id, source_deal_id)
        for code, file_ids in current_file_ids(custom_fields, catalog).items()
        for file_id in file_ids
    )
