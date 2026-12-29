"""Mapping between JSON payloads and domain objects."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from app.domain.model import (
    Catalog,
    Communication,
    DealContact,
    DealState,
    attachments_from_fields,
    current_file_ids,
)
from app.domain.normalize import EMAIL, IM, PHONE, normalize_communication

COMMUNICATION_KEYS = {"phones": PHONE, "emails": EMAIL, "im": IM}


def utcnow() -> datetime:
    return datetime.now(UTC)


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def payload_hash(body: Any) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def communications_from(contact: dict[str, Any], region: str | None) -> list[Communication]:
    result: list[Communication] = []
    for key, comm_type in COMMUNICATION_KEYS.items():
        for item in contact.get(key) or []:
            normalized = normalize_communication(comm_type, item["value"], region)
            result.append(Communication(comm_type, item["value_type"], item["value"], normalized))
    return result


def deal_from_payload(
    payload: dict[str, Any], deal_id: int, contacts: Iterable[DealContact], catalog: Catalog
) -> DealState:
    created_at = parse_timestamp(payload["created_at"])
    updated = payload.get("updated_at")
    opportunity = payload.get("opportunity")
    custom_fields = dict(payload.get("custom_fields") or {})
    return DealState(
        id=deal_id,
        title=payload["title"],
        category_id=payload["category_id"],
        stage_id=payload["stage_id"],
        created_at=created_at,
        updated_at=parse_timestamp(updated) if updated else created_at,
        source_description=payload.get("source_description"),
        opportunity=Decimal(str(opportunity)) if opportunity is not None else None,
        currency_id=payload.get("currency_id"),
        closed=bool(payload.get("closed", False)),
        assigned_by_id=payload.get("assigned_by_id"),
        source_id=payload.get("source_id"),
        comments=payload.get("comments"),
        custom_fields=custom_fields,
        contacts=tuple(contacts),
        attachments=attachments_from_fields(custom_fields, catalog, deal_id),
    )


def referenced_file_ids(custom_fields: dict[str, Any], catalog: Catalog) -> set[int]:
    return {fid for ids in current_file_ids(custom_fields, catalog).values() for fid in ids}


def json_amount(value: Decimal | None) -> int | float | None:
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def deal_state_to_dict(state: DealState) -> dict[str, Any]:
    """Compact JSON snapshot of a deal, stored with every merge for traceability."""
    return {
        "id": state.id,
        "title": state.title,
        "category_id": state.category_id,
        "stage_id": state.stage_id,
        "closed": state.closed,
        "assigned_by_id": state.assigned_by_id,
        "source_id": state.source_id,
        "source_description": state.source_description,
        "opportunity": json_amount(state.opportunity),
        "currency_id": state.currency_id,
        "comments": state.comments,
        "custom_fields": state.custom_fields,
        "contacts": [
            {"contact_id": c.contact_id, "is_primary": c.is_primary, "sort": c.sort}
            for c in state.contacts
        ],
        "attachments": [
            {"field_code": a.field_code, "file_id": a.file_id, "source_deal_id": a.source_deal_id}
            for a in state.attachments
        ],
        "merged_into_id": state.merged_into_id,
        "version": state.version,
        "created_at": state.created_at.isoformat(),
        "updated_at": state.updated_at.isoformat(),
    }
