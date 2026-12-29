"""Merge planning: combine a secondary deal into a primary one without losing information.

Rules
-----
* Process fields (pipeline, stage, closed) always stay with the primary.
* Scalars: equal -> unchanged; one side blank -> the non-blank value; both differ -> the
  primary's value is kept (or the user's choice) and the other is reported as a conflict.
  It stays accessible on the archived secondary deal and in the merge record.
* Lists (including file lists): union, primary order first. An empty list never removes items.
* Single-file fields: one current file; every other file stays attached as a previous version.
* Comments: appended, never overwritten.
* Amount and currency are one value - they are never mixed across deals.
* Contacts: secondary contacts are added to the primary as additional contacts. Contacts and
  their other deals are never modified, and the archived secondary keeps its own links.

"Blank" means None, "", whitespace or an empty collection. 0 and False are values.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Literal

from app.domain.model import (
    Attachment,
    Catalog,
    DealContact,
    DealState,
    FieldKind,
    current_file_ids,
)
from app.domain.normalize import is_blank

Choice = Literal["primary", "secondary"]
_ABSENT: Any = object()

CORE_SCALARS: dict[str, str] = {
    "title": "Title",
    "assigned_by_id": "Assigned rep",
    "source_id": "Source",
    "source_description": "Source description",
}
AMOUNT_KEY = "opportunity"


class Resolution(StrEnum):
    SAME = "SAME"
    KEPT = "KEPT"
    FILLED = "FILLED"
    CONFLICT_KEPT = "CONFLICT_KEPT"
    CONFLICT_REPLACED = "CONFLICT_REPLACED"
    UNION = "UNION"
    APPENDED = "APPENDED"
    PROCESS = "PROCESS"


@dataclass(frozen=True, slots=True)
class FieldOutcome:
    key: str
    label: str
    primary: Any
    secondary: Any
    result: Any
    resolution: Resolution
    note: str | None = None

    @property
    def is_conflict(self) -> bool:
        return self.resolution in (Resolution.CONFLICT_KEPT, Resolution.CONFLICT_REPLACED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "primary": _jsonable(self.primary),
            "secondary": _jsonable(self.secondary),
            "result": _jsonable(self.result),
            "resolution": self.resolution.value,
            "conflict": self.is_conflict,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class ContactOutcome:
    contact_id: int
    status: Literal["KEPT", "ADDED"]
    is_primary: bool
    sort: int
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "contact_id": self.contact_id,
            "status": self.status,
            "is_primary": self.is_primary,
            "sort": self.sort,
            "note": self.note,
        }


@dataclass(frozen=True, slots=True)
class FileOutcome:
    file_id: int
    field_code: str
    status: Literal["KEPT", "ADDED"]
    is_current: bool
    source_deal_id: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_id": self.file_id,
            "field_code": self.field_code,
            "status": self.status,
            "is_current": self.is_current,
            "source_deal_id": self.source_deal_id,
        }


@dataclass(frozen=True, slots=True)
class MergePlan:
    primary_id: int
    secondary_id: int
    result: DealState
    fields: tuple[FieldOutcome, ...]
    contacts: tuple[ContactOutcome, ...]
    files: tuple[FileOutcome, ...]

    @property
    def conflicts(self) -> list[FieldOutcome]:
        return [f for f in self.fields if f.is_conflict]

    def report(self) -> dict[str, Any]:
        return {
            "primary_deal_id": self.primary_id,
            "secondary_deal_id": self.secondary_id,
            "fields": [f.to_dict() for f in self.fields if f.resolution is not Resolution.SAME],
            "conflicts": [f.key for f in self.conflicts],
            "contacts": [c.to_dict() for c in self.contacts],
            "files": [f.to_dict() for f in self.files],
        }


def _jsonable(value: Any) -> Any:
    if value is _ABSENT:
        return None
    if isinstance(value, tuple):
        return list(value)
    return value


def _equal(a: Any, b: Any) -> bool:
    a_blank, b_blank = a is _ABSENT or is_blank(a), b is _ABSENT or is_blank(b)
    if a_blank or b_blank:
        return a_blank and b_blank
    if isinstance(a, str) and isinstance(b, str):
        return a.strip() == b.strip()
    return bool(a == b)


def _blank(value: Any) -> bool:
    return value is _ABSENT or is_blank(value)


def merge_scalar(primary: Any, secondary: Any, choice: Choice | None) -> tuple[Any, Resolution]:
    if _equal(primary, secondary):
        return primary, Resolution.SAME
    if _blank(secondary):
        return primary, Resolution.KEPT
    if _blank(primary):
        return secondary, Resolution.FILLED
    if choice == "secondary":
        return secondary, Resolution.CONFLICT_REPLACED
    return primary, Resolution.CONFLICT_KEPT


def merge_list(primary: Any, secondary: Any) -> tuple[Any, Resolution]:
    def as_list(value: Any) -> list[Any]:
        if _blank(value):
            return []
        return list(value) if isinstance(value, list) else [value]

    base, extra = as_list(primary), as_list(secondary)
    added = [item for item in extra if item not in base]
    if not added:
        if primary is _ABSENT:
            return secondary, Resolution.SAME
        same = sorted(map(str, base)) == sorted(map(str, extra))
        return primary, Resolution.SAME if same else Resolution.KEPT
    if not base:
        return extra, Resolution.FILLED
    return base + added, Resolution.UNION


def _merge_comments(primary: DealState, secondary: DealState) -> tuple[str | None, Resolution]:
    p, s = primary.comments, secondary.comments
    if _equal(p, s):
        return p, Resolution.SAME
    if _blank(s):
        return p, Resolution.KEPT
    if _blank(p):
        return s, Resolution.FILLED
    assert p is not None
    assert s is not None
    if s.strip() in p:
        return p, Resolution.KEPT
    return f"{p.rstrip()}\n\n[From deal {secondary.id}] {s.strip()}", Resolution.APPENDED


def _amount(deal: DealState) -> Any:
    if deal.opportunity is None:
        return _ABSENT
    return (deal.opportunity, deal.currency_id)


def _display_amount(value: Any) -> Any:
    if value is _ABSENT:
        return None
    amount, currency = value
    return {"amount": float(amount), "currency": currency}


def _custom_field_outcomes(
    primary: DealState,
    secondary: DealState,
    catalog: Catalog,
    choices: dict[str, Choice],
) -> tuple[dict[str, Any], list[FieldOutcome]]:
    result = dict(primary.custom_fields)
    outcomes: list[FieldOutcome] = []
    codes = list(primary.custom_fields) + [
        code for code in secondary.custom_fields if code not in primary.custom_fields
    ]
    for code in codes:
        p = primary.custom_fields.get(code, _ABSENT)
        s = secondary.custom_fields.get(code, _ABSENT)
        definition = catalog.field(code, p, s)
        key = f"custom_fields.{code}"
        note: str | None = None
        if definition.kind in (FieldKind.LIST, FieldKind.FILE_LIST):
            value, resolution = merge_list(p, s)
            if resolution is Resolution.KEPT and isinstance(s, list) and not s:
                note = "An empty list never removes existing items"
        else:
            value, resolution = merge_scalar(p, s, choices.get(key))
            if definition.kind is FieldKind.FILE and resolution in (
                Resolution.CONFLICT_KEPT,
                Resolution.CONFLICT_REPLACED,
            ):
                other = s if value == p else p
                note = f"File {other} stays attached to the deal as a previous version"
            elif resolution is Resolution.CONFLICT_KEPT:
                note = f"Value from deal {secondary.id} kept in the merge history"
        if value is not _ABSENT:
            result[code] = value
        outcomes.append(FieldOutcome(key, definition.label, p, s, value, resolution, note))
    return result, outcomes


def _merge_contacts(
    primary: DealState, secondary: DealState
) -> tuple[tuple[DealContact, ...], list[ContactOutcome]]:
    on_secondary = {c.contact_id: c for c in secondary.contacts}
    outcomes: list[ContactOutcome] = []
    for link in sorted(primary.contacts, key=lambda c: c.sort):
        note = None
        if link.contact_id in on_secondary:
            note = f"Also on deal {secondary.id}"
            if on_secondary[link.contact_id].is_primary and not link.is_primary:
                note += f" as its primary contact; deal {primary.id} keeps its primary contact"
        outcomes.append(ContactOutcome(link.contact_id, "KEPT", link.is_primary, link.sort, note))

    contacts = list(primary.contacts)
    next_sort = max((c.sort for c in primary.contacts), default=-1) + 1
    for link in sorted(secondary.contacts, key=lambda c: c.sort):
        if any(c.contact_id == link.contact_id for c in contacts):
            continue
        contacts.append(DealContact(link.contact_id, False, next_sort))
        note = f"From deal {secondary.id}" + (" (its primary contact)" if link.is_primary else "")
        outcomes.append(ContactOutcome(link.contact_id, "ADDED", False, next_sort, note))
        next_sort += 1
    return tuple(contacts), outcomes


def _merge_attachments(
    primary: DealState, secondary: DealState, custom_fields: dict[str, Any], catalog: Catalog
) -> tuple[tuple[Attachment, ...], list[FileOutcome]]:
    attachments = list(primary.attachments)
    keys = {(a.field_code, a.file_id) for a in attachments}
    added: set[tuple[str, int]] = set()
    for attachment in secondary.attachments:
        key = (attachment.field_code, attachment.file_id)
        if key not in keys:
            attachments.append(attachment)
            keys.add(key)
            added.add(key)
    current = current_file_ids(custom_fields, catalog)
    outcomes = [
        FileOutcome(
            a.file_id,
            a.field_code,
            "ADDED" if (a.field_code, a.file_id) in added else "KEPT",
            a.file_id in current.get(a.field_code, []),
            a.source_deal_id,
        )
        for a in attachments
    ]
    return tuple(attachments), outcomes


def plan_merge(
    primary: DealState,
    secondary: DealState,
    catalog: Catalog,
    choices: dict[str, Choice] | None = None,
) -> MergePlan:
    """Pure: computes the merged primary and a full report. Nothing is written here."""
    choices = choices or {}
    outcomes: list[FieldOutcome] = []

    process_note = "The primary deal keeps its pipeline and stage"
    for key, label in (("category_id", "Pipeline"), ("stage_id", "Stage"), ("closed", "Closed")):
        p, s = getattr(primary, key), getattr(secondary, key)
        if p != s:
            outcomes.append(FieldOutcome(key, label, p, s, p, Resolution.PROCESS, process_note))

    kept_note = f"Value from deal {secondary.id} kept in the merge history"
    updates: dict[str, Any] = {}
    for key, label in CORE_SCALARS.items():
        p, s = getattr(primary, key), getattr(secondary, key)
        value, resolution = merge_scalar(p, s, choices.get(key))
        updates[key] = value
        note: str | None = kept_note if resolution is Resolution.CONFLICT_KEPT else None
        if key == "assigned_by_id" and resolution is Resolution.CONFLICT_KEPT:
            note = "The rep already working the deal keeps it"
        outcomes.append(FieldOutcome(key, label, p, s, value, resolution, note))

    amount, resolution = merge_scalar(_amount(primary), _amount(secondary), choices.get(AMOUNT_KEY))
    if amount is not _ABSENT:
        updates["opportunity"], updates["currency_id"] = amount
    outcomes.append(
        FieldOutcome(
            AMOUNT_KEY,
            "Amount",
            _display_amount(_amount(primary)),
            _display_amount(_amount(secondary)),
            _display_amount(amount),
            resolution,
            kept_note if resolution is Resolution.CONFLICT_KEPT else None,
        )
    )

    comments, resolution = _merge_comments(primary, secondary)
    updates["comments"] = comments
    outcomes.append(
        FieldOutcome(
            "comments", "Comments", primary.comments, secondary.comments, comments, resolution
        )
    )

    custom_fields, custom_outcomes = _custom_field_outcomes(primary, secondary, catalog, choices)
    outcomes.extend(custom_outcomes)
    contacts, contact_outcomes = _merge_contacts(primary, secondary)
    attachments, file_outcomes = _merge_attachments(primary, secondary, custom_fields, catalog)

    merged = replace(
        primary,
        **updates,
        custom_fields=custom_fields,
        contacts=contacts,
        attachments=attachments,
    )
    return MergePlan(
        primary.id,
        secondary.id,
        merged,
        tuple(outcomes),
        tuple(contact_outcomes),
        tuple(file_outcomes),
    )


def comparable_fields(a: DealState, b: DealState, catalog: Catalog) -> list[dict[str, Any]]:
    """Side-by-side rows for manual review.

    A row needs a choice only when both deals hold different non-blank single values; lists
    are always united and comments appended, so they never force a choice.
    """
    rows: list[dict[str, Any]] = []

    def add(key: str, label: str, kind: str, va: Any, vb: Any, single_value: bool) -> None:
        differs = not _equal(va, vb)
        rows.append(
            {
                "key": key,
                "label": label,
                "kind": kind,
                "values": {str(a.id): _jsonable(va), str(b.id): _jsonable(vb)},
                "differs": differs,
                "needs_choice": single_value and differs and not _blank(va) and not _blank(vb),
            }
        )

    for key, label in CORE_SCALARS.items():
        add(key, label, "SCALAR", getattr(a, key), getattr(b, key), True)
    add(
        AMOUNT_KEY,
        "Amount",
        "AMOUNT",
        _display_amount(_amount(a)),
        _display_amount(_amount(b)),
        True,
    )
    add("comments", "Comments", "TEXT", a.comments, b.comments, False)
    codes = list(a.custom_fields) + [c for c in b.custom_fields if c not in a.custom_fields]
    for code in codes:
        va, vb = a.custom_fields.get(code, _ABSENT), b.custom_fields.get(code, _ABSENT)
        definition = catalog.field(code, va, vb)
        single = definition.kind in (FieldKind.SCALAR, FieldKind.FILE)
        add(f"custom_fields.{code}", definition.label, definition.kind.value, va, vb, single)
    return rows


def archive_secondary(secondary: DealState, primary_id: int, catalog: Catalog) -> DealState:
    """The secondary deal is kept as an immutable record in the Duplicates pipeline."""
    return replace(
        secondary,
        category_id=catalog.archive_pipeline.id,
        stage_id=catalog.duplicate_stage.code,
        closed=True,
        merged_into_id=primary_id,
    )
