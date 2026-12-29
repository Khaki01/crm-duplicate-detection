"""Creates a workspace from an initial CRM state, preserving the original IDs."""

from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import File, Workspace
from app.domain.model import DealContact
from app.errors import UnknownReference, ValidationFailed
from app.services.contracts import ContractValidator
from app.services.payloads import (
    communications_from,
    deal_from_payload,
    parse_timestamp,
    referenced_file_ids,
)
from app.services.repository import CrmRepository, load_catalog


async def create_workspace(
    session: AsyncSession,
    name: str,
    state: dict[str, Any],
    validator: ContractValidator,
    default_phone_region: str | None,
) -> int:
    workspace = Workspace(name=name)
    session.add(workspace)
    await session.flush()
    catalog = await load_catalog(session)
    repo = CrmRepository(session, workspace.id, catalog)

    files = state.get("files", [])
    for f in files:
        session.add(
            File(
                workspace_id=workspace.id,
                id=f["id"],
                name=f["name"],
                storage_key=f["storage_key"],
                mime_type=f["mime_type"],
                size=f["size"],
                created_at=parse_timestamp(f["created_at"]),
            )
        )
    await session.flush()

    contacts = state.get("contacts", [])
    for contact in contacts:
        validator.validate_contact(contact)
        created_at = parse_timestamp(contact["created_at"])
        comms = communications_from(contact, default_phone_region)
        await repo.insert_contact(contact["id"], contact, comms, created_at)

    known_files = {f["id"] for f in files}
    known_contacts = {c["id"] for c in contacts}
    deals = state.get("deals", [])
    for payload in deals:
        validator.validate_deal(payload, allow_system_fields=True)
        if "id" not in payload:
            raise ValidationFailed("Deals in an initial state must have an id")
        missing_files = referenced_file_ids(payload["custom_fields"], catalog) - known_files
        links = [
            DealContact(link["contact"]["id"], link["is_primary"], link.get("sort", index))
            for index, link in enumerate(payload["contacts"])
        ]
        missing_contacts = {link.contact_id for link in links} - known_contacts
        if missing_files or missing_contacts:
            raise UnknownReference(
                f"Deal {payload['id']} references unknown records",
                {"files": sorted(missing_files), "contacts": sorted(missing_contacts)},
            )
        await repo.insert_deal(deal_from_payload(payload, payload["id"], links, catalog))

    # New records continue after the highest imported ID.
    await session.execute(
        update(Workspace)
        .where(Workspace.id == workspace.id)
        .values(
            last_deal_id=max((d["id"] for d in deals), default=0),
            last_contact_id=max(known_contacts, default=0),
        )
    )
    return workspace.id
