"""Persistence for the CRM aggregate. All queries are scoped to one workspace."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime
from typing import Any, Literal

from sqlalchemy import delete, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Contact,
    ContactCommunication,
    CustomFieldDefinitionRow,
    Deal,
    DealAttachment,
    DealContactRow,
    DealLink,
    DealMatchKey,
    DealMerge,
    File,
    PipelineRow,
    ProcessedRequest,
    ReviewCase,
    StageRow,
    Workspace,
)
from app.domain.model import (
    Attachment,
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
    current_file_ids,
)
from app.domain.names import extract_student_names
from app.domain.normalize import normalize_identifier
from app.errors import StaleData
from app.services.payloads import json_amount, parse_timestamp, utcnow

# Namespace for pg_advisory_xact_lock(namespace, workspace_id).
_WORKSPACE_LOCK_NAMESPACE = 7301

IdCounter = Literal["deal", "contact"]


async def load_catalog(session: AsyncSession) -> Catalog:
    pipelines = (await session.scalars(select(PipelineRow))).all()
    stages = (await session.scalars(select(StageRow))).all()
    fields = (await session.scalars(select(CustomFieldDefinitionRow))).all()
    return Catalog(
        pipelines={
            p.id: Pipeline(
                p.id, p.name, p.region, p.can_be_primary, p.primary_rank, p.is_duplicate_archive
            )
            for p in pipelines
        },
        stages={s.code: Stage(s.code, s.name, StageSemantic(s.semantic), s.sort) for s in stages},
        fields={
            f.code: FieldDefinition(
                f.code,
                f.label,
                FieldKind(f.kind),
                IdentityRole(f.identity_role) if f.identity_role else None,
            )
            for f in fields
        },
    )


class CrmRepository:
    def __init__(self, session: AsyncSession, workspace_id: int, catalog: Catalog) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.catalog = catalog

    # -- concurrency ---------------------------------------------------------------------

    async def lock(self) -> None:
        """Serialize all writes within the workspace until the transaction ends.

        Duplicate detection is a read-then-write decision: two simultaneous applications for
        the same family would otherwise both see "no duplicate" and both create a deal.
        """
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, CAST(:workspace AS integer))"),
            {"namespace": _WORKSPACE_LOCK_NAMESPACE, "workspace": self.workspace_id},
        )

    async def next_id(self, counter: IdCounter) -> int:
        column = Workspace.last_deal_id if counter == "deal" else Workspace.last_contact_id
        value = await self.session.scalar(
            update(Workspace)
            .where(Workspace.id == self.workspace_id)
            .values({column: column + 1})
            .returning(column)
        )
        assert value is not None
        return int(value)

    # -- files & contacts ----------------------------------------------------------------

    async def existing_file_ids(self, ids: Iterable[int]) -> set[int]:
        ids = list(ids)
        if not ids:
            return set()
        rows = await self.session.scalars(
            select(File.id).where(File.workspace_id == self.workspace_id, File.id.in_(ids))
        )
        return set(rows)

    async def existing_contact_ids(self, ids: Iterable[int]) -> set[int]:
        ids = list(ids)
        if not ids:
            return set()
        rows = await self.session.scalars(
            select(Contact.id).where(Contact.workspace_id == self.workspace_id, Contact.id.in_(ids))
        )
        return set(rows)

    async def load_contacts(self, ids: Iterable[int]) -> dict[int, ContactInfo]:
        ids = sorted(set(ids))
        if not ids:
            return {}
        contacts = (
            await self.session.scalars(
                select(Contact)
                .where(Contact.workspace_id == self.workspace_id, Contact.id.in_(ids))
                .execution_options(populate_existing=True)
            )
        ).all()
        comms = (
            await self.session.scalars(
                select(ContactCommunication)
                .where(
                    ContactCommunication.workspace_id == self.workspace_id,
                    ContactCommunication.contact_id.in_(ids),
                )
                .order_by(ContactCommunication.id)
            )
        ).all()
        by_contact: dict[int, list[Communication]] = defaultdict(list)
        for c in comms:
            by_contact[c.contact_id].append(
                Communication(c.type, c.value_type, c.value, c.value_normalized)
            )
        return {
            c.id: ContactInfo(c.id, c.first_name, c.last_name, tuple(by_contact[c.id]))
            for c in contacts
        }

    async def find_contacts_by_values(
        self, values: set[tuple[str, str]]
    ) -> dict[int, set[tuple[str, str]]]:
        """Contacts owning any of the normalized (type, value) pairs, with the pairs matched."""
        if not values:
            return {}
        rows = await self.session.execute(
            select(
                ContactCommunication.contact_id,
                ContactCommunication.type,
                ContactCommunication.value_normalized,
            ).where(
                ContactCommunication.workspace_id == self.workspace_id,
                tuple_(ContactCommunication.type, ContactCommunication.value_normalized).in_(
                    sorted(values)
                ),
            )
        )
        found: dict[int, set[tuple[str, str]]] = defaultdict(set)
        for contact_id, comm_type, value in rows:
            found[contact_id].add((comm_type, value))
        return dict(found)

    async def insert_contact(
        self,
        contact_id: int,
        data: dict[str, Any],
        communications: list[Communication],
        created_at: datetime,
    ) -> None:
        birthdate, updated_at = data.get("birthdate"), data.get("updated_at")
        self.session.add(
            Contact(
                workspace_id=self.workspace_id,
                id=contact_id,
                first_name=data.get("first_name"),
                last_name=data.get("last_name"),
                middle_name=data.get("middle_name"),
                birthdate=date.fromisoformat(birthdate) if birthdate else None,
                assigned_by_id=data.get("assigned_by_id"),
                source_id=data.get("source_id"),
                comments=data.get("comments"),
                custom_fields=data.get("custom_fields") or {},
                created_at=created_at,
                updated_at=parse_timestamp(updated_at) if updated_at else created_at,
            )
        )
        await self.session.flush()
        await self.add_communications(contact_id, communications)

    async def add_communications(self, contact_id: int, communications: list[Communication]) -> int:
        """Additive only. Returns how many new values were stored."""
        if not communications:
            return 0
        result = await self.session.execute(
            insert(ContactCommunication)
            .values(
                [
                    {
                        "workspace_id": self.workspace_id,
                        "contact_id": contact_id,
                        "type": c.type,
                        "value_type": c.value_type,
                        "value": c.value,
                        "value_normalized": c.normalized,
                    }
                    for c in communications
                ]
            )
            .on_conflict_do_nothing(constraint="uq_comm_per_contact")
            .returning(ContactCommunication.id)
        )
        return len(result.all())

    async def fill_blank_contact_names(
        self, contact_id: int, first_name: str | None, last_name: str | None
    ) -> list[str]:
        contact = await self.session.get(Contact, (self.workspace_id, contact_id))
        assert contact is not None
        filled: list[str] = []
        if first_name and not contact.first_name:
            contact.first_name = first_name
            filled.append("first name")
        if last_name and not contact.last_name:
            contact.last_name = last_name
            filled.append("last name")
        await self.session.flush()
        return filled

    async def touch_contact(self, contact_id: int) -> None:
        await self.session.execute(
            update(Contact)
            .where(Contact.workspace_id == self.workspace_id, Contact.id == contact_id)
            .values(version=Contact.version + 1, updated_at=func.now())
        )

    # -- deals ---------------------------------------------------------------------------

    async def load_deals(
        self, ids: Iterable[int], *, for_update: bool = False
    ) -> dict[int, DealState]:
        ids = sorted(set(ids))
        if not ids:
            return {}
        query = (
            select(Deal)
            .where(Deal.workspace_id == self.workspace_id, Deal.id.in_(ids))
            .execution_options(populate_existing=True)
        )
        if for_update:
            query = query.order_by(Deal.id).with_for_update()
        deals = (await self.session.scalars(query)).all()
        links = (
            await self.session.scalars(
                select(DealContactRow).where(
                    DealContactRow.workspace_id == self.workspace_id,
                    DealContactRow.deal_id.in_(ids),
                )
            )
        ).all()
        attachments = (
            await self.session.scalars(
                select(DealAttachment)
                .where(
                    DealAttachment.workspace_id == self.workspace_id,
                    DealAttachment.deal_id.in_(ids),
                )
                .order_by(DealAttachment.id)
            )
        ).all()
        contacts: dict[int, list[DealContact]] = defaultdict(list)
        for link in links:
            contacts[link.deal_id].append(DealContact(link.contact_id, link.is_primary, link.sort))
        files: dict[int, list[Attachment]] = defaultdict(list)
        for a in attachments:
            files[a.deal_id].append(Attachment(a.field_code, a.file_id, a.source_deal_id))
        return {
            d.id: DealState(
                id=d.id,
                title=d.title,
                category_id=d.category_id,
                stage_id=d.stage_id,
                created_at=d.created_at,
                updated_at=d.updated_at,
                source_description=d.source_description,
                opportunity=d.opportunity,
                currency_id=d.currency_id,
                closed=d.closed,
                assigned_by_id=d.assigned_by_id,
                source_id=d.source_id,
                comments=d.comments,
                custom_fields=dict(d.custom_fields),
                contacts=tuple(sorted(contacts[d.id], key=lambda c: c.sort)),
                attachments=tuple(files[d.id]),
                merged_into_id=d.merged_into_id,
                version=d.version,
            )
            for d in deals
        }

    @staticmethod
    def _columns(state: DealState) -> dict[str, Any]:
        return {
            "title": state.title,
            "category_id": state.category_id,
            "stage_id": state.stage_id,
            "source_description": state.source_description,
            "opportunity": state.opportunity,
            "currency_id": state.currency_id,
            "closed": state.closed,
            "assigned_by_id": state.assigned_by_id,
            "source_id": state.source_id,
            "comments": state.comments,
            "custom_fields": state.custom_fields,
            "merged_into_id": state.merged_into_id,
        }

    async def insert_deal(self, state: DealState) -> None:
        self.session.add(
            Deal(
                workspace_id=self.workspace_id,
                id=state.id,
                version=state.version,
                created_at=state.created_at,
                updated_at=state.updated_at,
                **self._columns(state),
            )
        )
        await self.session.flush()
        await self._write_children(state)

    async def update_deal(self, state: DealState, *, expected_version: int) -> DealState:
        """Optimistic write: fails if somebody changed the deal since it was read."""
        updated = replace(state, version=expected_version + 1, updated_at=utcnow())
        result = await self.session.execute(
            update(Deal)
            .where(
                Deal.workspace_id == self.workspace_id,
                Deal.id == state.id,
                Deal.version == expected_version,
            )
            .values(version=updated.version, updated_at=updated.updated_at, **self._columns(state))
            .returning(Deal.id)
        )
        if result.scalar_one_or_none() is None:
            raise StaleData(f"Deal {state.id} was changed by another operation")
        await self._write_children(updated)
        return updated

    async def _write_children(self, state: DealState) -> None:
        if state.contacts:
            await self.session.execute(
                insert(DealContactRow)
                .values(
                    [
                        {
                            "workspace_id": self.workspace_id,
                            "deal_id": state.id,
                            "contact_id": c.contact_id,
                            "is_primary": c.is_primary,
                            "sort": c.sort,
                        }
                        for c in state.contacts
                    ]
                )
                .on_conflict_do_nothing(index_elements=["workspace_id", "deal_id", "contact_id"])
            )
        await self._write_attachments(state)
        await self._write_match_keys(state)

    async def _write_attachments(self, state: DealState) -> None:
        if not state.attachments:
            return
        await self.session.execute(
            insert(DealAttachment)
            .values(
                [
                    {
                        "workspace_id": self.workspace_id,
                        "deal_id": state.id,
                        "field_code": a.field_code,
                        "file_id": a.file_id,
                        "source_deal_id": a.source_deal_id,
                    }
                    for a in state.attachments
                ]
            )
            .on_conflict_do_nothing(constraint="uq_deal_attachment")
        )

    async def _write_match_keys(self, state: DealState) -> None:
        await self.session.execute(
            delete(DealMatchKey).where(
                DealMatchKey.workspace_id == self.workspace_id, DealMatchKey.deal_id == state.id
            )
        )
        keys = {
            (d.code, value)
            for d in self.catalog.identity_fields
            if d.identity_role is IdentityRole.MATCH_KEY
            and (value := normalize_identifier(state.custom_fields.get(d.code))) is not None
        }
        if keys:
            await self.session.execute(
                insert(DealMatchKey).values(
                    [
                        {
                            "workspace_id": self.workspace_id,
                            "field_code": code,
                            "value": value,
                            "deal_id": state.id,
                        }
                        for code, value in sorted(keys)
                    ]
                )
            )

    async def candidate_deal_ids(
        self, contact_ids: set[int], identifiers: set[tuple[str, str]], exclude: int
    ) -> set[int]:
        """Deals sharing a contact or an identity key. Deals already merged into another
        deal are represented by that deal (which inherited their contacts)."""
        conditions = []
        if contact_ids:
            conditions.append(
                Deal.id.in_(
                    select(DealContactRow.deal_id).where(
                        DealContactRow.workspace_id == self.workspace_id,
                        DealContactRow.contact_id.in_(sorted(contact_ids)),
                    )
                )
            )
        if identifiers:
            conditions.append(
                Deal.id.in_(
                    select(DealMatchKey.deal_id).where(
                        DealMatchKey.workspace_id == self.workspace_id,
                        tuple_(DealMatchKey.field_code, DealMatchKey.value).in_(
                            sorted(identifiers)
                        ),
                    )
                )
            )
        if not conditions:
            return set()
        rows = await self.session.scalars(
            select(Deal.id).where(
                Deal.workspace_id == self.workspace_id,
                Deal.id != exclude,
                Deal.merged_into_id.is_(None),
                or_(*conditions),
            )
        )
        return set(rows)

    async def distinct_pairs(self, deal_ids: set[int]) -> set[frozenset[int]]:
        if not deal_ids:
            return set()
        rows = await self.session.execute(
            select(DealLink.deal_id, DealLink.related_deal_id).where(
                DealLink.workspace_id == self.workspace_id,
                DealLink.kind == "DISTINCT",
                or_(DealLink.deal_id.in_(deal_ids), DealLink.related_deal_id.in_(deal_ids)),
            )
        )
        return {frozenset((a, b)) for a, b in rows}

    # -- audit records -------------------------------------------------------------------

    async def insert_merge(self, **values: Any) -> int:
        merge = DealMerge(workspace_id=self.workspace_id, **values)
        self.session.add(merge)
        await self.session.flush()
        return merge.id

    async def insert_link(
        self,
        deal_id: int,
        related_deal_id: int,
        kind: str,
        *,
        request_id: str | None = None,
        review_case_id: int | None = None,
        note: str | None = None,
    ) -> None:
        await self.session.execute(
            insert(DealLink)
            .values(
                workspace_id=self.workspace_id,
                deal_id=deal_id,
                related_deal_id=related_deal_id,
                kind=kind,
                request_id=request_id,
                review_case_id=review_case_id,
                note=note,
            )
            .on_conflict_do_nothing(constraint="uq_deal_link")
        )

    async def open_review_case_id(self, a: int, b: int) -> int | None:
        return await self.session.scalar(
            select(ReviewCase.id).where(
                ReviewCase.workspace_id == self.workspace_id,
                ReviewCase.status == "OPEN",
                or_(
                    (ReviewCase.deal_id == a) & (ReviewCase.candidate_deal_id == b),
                    (ReviewCase.deal_id == b) & (ReviewCase.candidate_deal_id == a),
                ),
            )
        )

    async def insert_review_case(self, **values: Any) -> int:
        case = ReviewCase(workspace_id=self.workspace_id, status="OPEN", **values)
        self.session.add(case)
        await self.session.flush()
        return case.id

    async def supersede_open_cases(
        self, deal_id: int, note: str, *, except_case_id: int | None = None
    ) -> None:
        """Open reviews involving a deal that was merged away can no longer be acted on."""
        query = update(ReviewCase).where(
            ReviewCase.workspace_id == self.workspace_id,
            ReviewCase.status == "OPEN",
            or_(ReviewCase.deal_id == deal_id, ReviewCase.candidate_deal_id == deal_id),
        )
        if except_case_id is not None:
            query = query.where(ReviewCase.id != except_case_id)
        await self.session.execute(
            query.values(
                status="SUPERSEDED",
                resolved_at=func.now(),
                resolved_by="system",
                resolution={"action": "SUPERSEDED", "note": note},
            )
        )

    async def processed_request(self, request_id: str) -> ProcessedRequest | None:
        return await self.session.get(ProcessedRequest, (self.workspace_id, request_id))

    async def insert_processed_request(self, **values: Any) -> None:
        self.session.add(ProcessedRequest(workspace_id=self.workspace_id, **values))
        await self.session.flush()

    # -- read models ---------------------------------------------------------------------

    async def render(self, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        """Full, self-describing deal view (fields, contacts with details, files)."""
        states = await self.load_deals(ids)
        contacts = await self.load_contacts(
            {c.contact_id for s in states.values() for c in s.contacts}
        )
        file_ids = {a.file_id for s in states.values() for a in s.attachments}
        files = {
            f.id: f
            for f in (
                await self.session.scalars(
                    select(File).where(
                        File.workspace_id == self.workspace_id, File.id.in_(sorted(file_ids))
                    )
                )
            ).all()
        }
        return {deal_id: self._view(states[deal_id], contacts, files) for deal_id in sorted(states)}

    def _view(
        self, state: DealState, contacts: dict[int, ContactInfo], files: dict[int, File]
    ) -> dict[str, Any]:
        pipeline, stage = (
            self.catalog.pipeline(state.category_id),
            self.catalog.stage(state.stage_id),
        )
        current = current_file_ids(state.custom_fields, self.catalog)
        return {
            "id": state.id,
            "title": state.title,
            "category_id": state.category_id,
            "pipeline": pipeline.name,
            "stage_id": state.stage_id,
            "stage_semantic": stage.semantic.value,
            "closed": state.closed,
            "assigned_by_id": state.assigned_by_id,
            "source_id": state.source_id,
            "source_description": state.source_description,
            "opportunity": json_amount(state.opportunity),
            "currency_id": state.currency_id,
            "comments": state.comments,
            "custom_fields": state.custom_fields,
            "student_names": [
                n.to_dict()
                for n in extract_student_names(state.custom_fields, state.title, state.comments)
            ],
            "merged_into_id": state.merged_into_id,
            "version": state.version,
            "created_at": state.created_at.isoformat(),
            "updated_at": state.updated_at.isoformat(),
            "contacts": [
                {
                    "contact_id": link.contact_id,
                    "is_primary": link.is_primary,
                    "sort": link.sort,
                    "name": contacts[link.contact_id].display_name,
                    "communications": [
                        {
                            "type": c.type,
                            "value_type": c.value_type,
                            "value": c.value,
                            "value_normalized": c.normalized,
                        }
                        for c in contacts[link.contact_id].communications
                    ],
                }
                for link in state.contacts
            ],
            "attachments": [
                {
                    "file_id": a.file_id,
                    "field_code": a.field_code,
                    "is_current": a.file_id in current.get(a.field_code, []),
                    "source_deal_id": a.source_deal_id,
                    "name": files[a.file_id].name,
                    "mime_type": files[a.file_id].mime_type,
                    "size": files[a.file_id].size,
                }
                for a in state.attachments
            ],
        }
