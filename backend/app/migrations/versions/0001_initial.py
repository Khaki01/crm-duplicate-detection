"""Initial schema: CRM core, duplicate-detection support, review queue and run history.

Revision ID: 0001
Revises:
Create Date: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def _ws_fk(columns: list[str], table: str, ondelete: str | None = None) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id", *columns], [f"{table}.workspace_id", f"{table}.id"], ondelete=ondelete
    )


def upgrade() -> None:
    # Reference data: rules depend on flags and semantics, never on literal IDs or codes.
    op.create_table(
        "pipelines",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("region", sa.String(16)),
        sa.Column("can_be_primary", sa.Boolean, nullable=False),
        sa.Column("primary_rank", sa.Integer, nullable=False),
        sa.Column("is_duplicate_archive", sa.Boolean, nullable=False, server_default="false"),
    )
    op.create_index(
        "uq_pipelines_duplicate_archive",
        "pipelines",
        ["is_duplicate_archive"],
        unique=True,
        postgresql_where=sa.text("is_duplicate_archive"),
    )
    op.create_table(
        "deal_stages",
        sa.Column("code", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("semantic", sa.String(16), nullable=False),
        sa.Column("sort", sa.Integer, nullable=False),
        sa.CheckConstraint(
            "semantic IN ('OPEN', 'WON', 'LOST', 'DUPLICATE')", name="ck_stage_semantic"
        ),
    )
    op.create_index(
        "uq_deal_stages_duplicate",
        "deal_stages",
        ["semantic"],
        unique=True,
        postgresql_where=sa.text("semantic = 'DUPLICATE'"),
    )
    op.create_table(
        "custom_field_definitions",
        sa.Column("code", sa.String(128), primary_key=True),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("identity_role", sa.String(16)),
        sa.CheckConstraint("kind IN ('SCALAR', 'LIST', 'FILE', 'FILE_LIST')", name="ck_cf_kind"),
        sa.CheckConstraint(
            "identity_role IN ('MATCH_KEY', 'DISCRIMINATOR')", name="ck_cf_identity_role"
        ),
    )

    op.create_table(
        "workspaces",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("last_deal_id", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("last_contact_id", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "files",
        sa.Column(
            "workspace_id",
            sa.BigInteger,
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("mime_type", sa.String(255), nullable=False),
        sa.Column("size", sa.BigInteger, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("workspace_id", "storage_key", name="uq_files_storage_key"),
        sa.CheckConstraint("size >= 0", name="ck_files_size"),
    )

    op.create_table(
        "contacts",
        sa.Column(
            "workspace_id",
            sa.BigInteger,
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("first_name", sa.String(255)),
        sa.Column("last_name", sa.String(255)),
        sa.Column("middle_name", sa.String(255)),
        sa.Column("birthdate", sa.Date),
        sa.Column("assigned_by_id", sa.BigInteger),
        sa.Column("source_id", sa.String(64)),
        sa.Column("comments", sa.Text),
        sa.Column("custom_fields", JSONB, nullable=False, server_default="{}"),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )

    # value_normalized makes "+1 (202) 555-0102" and "+12025550102" the same lookup key.
    op.create_table(
        "contact_communications",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("workspace_id", sa.BigInteger, nullable=False),
        sa.Column("contact_id", sa.BigInteger, nullable=False),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("value_type", sa.String(32), nullable=False),
        sa.Column("value", sa.String(255), nullable=False),
        sa.Column("value_normalized", sa.String(255), nullable=False),
        _ws_fk(["contact_id"], "contacts", ondelete="CASCADE"),
        sa.CheckConstraint("type IN ('PHONE', 'EMAIL', 'IM')", name="ck_comm_type"),
        sa.UniqueConstraint(
            "workspace_id", "contact_id", "type", "value_normalized", name="uq_comm_per_contact"
        ),
    )
    op.create_index(
        "ix_comm_lookup", "contact_communications", ["workspace_id", "type", "value_normalized"]
    )

    op.create_table(
        "deals",
        sa.Column(
            "workspace_id",
            sa.BigInteger,
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("category_id", sa.Integer, sa.ForeignKey("pipelines.id"), nullable=False),
        sa.Column("stage_id", sa.String(64), sa.ForeignKey("deal_stages.code"), nullable=False),
        sa.Column("source_description", sa.Text),
        sa.Column("opportunity", sa.Numeric(14, 2)),
        sa.Column("currency_id", sa.String(3)),
        sa.Column("closed", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("assigned_by_id", sa.BigInteger),
        sa.Column("source_id", sa.String(64)),
        sa.Column("comments", sa.Text),
        sa.Column("custom_fields", JSONB, nullable=False, server_default="{}"),
        sa.Column("merged_into_id", sa.BigInteger),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        _ws_fk(["merged_into_id"], "deals"),
        sa.CheckConstraint("opportunity IS NULL OR opportunity >= 0", name="ck_deals_amount"),
        sa.CheckConstraint(
            "opportunity IS NULL OR currency_id IS NOT NULL", name="ck_deals_amount_currency"
        ),
        sa.CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="ck_deals_merge"),
    )
    op.create_index("ix_deals_merged_into", "deals", ["workspace_id", "merged_into_id"])
    op.create_index("ix_deals_stage", "deals", ["workspace_id", "category_id", "stage_id"])

    op.create_table(
        "deal_contacts",
        sa.Column("workspace_id", sa.BigInteger, primary_key=True),
        sa.Column("deal_id", sa.BigInteger, primary_key=True),
        sa.Column("contact_id", sa.BigInteger, primary_key=True),
        sa.Column("is_primary", sa.Boolean, nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        _ws_fk(["deal_id"], "deals", ondelete="CASCADE"),
        _ws_fk(["contact_id"], "contacts"),
    )
    # "Exactly one primary contact per deal" - previously only a comment in the spec.
    op.create_index(
        "uq_deal_contacts_one_primary",
        "deal_contacts",
        ["workspace_id", "deal_id"],
        unique=True,
        postgresql_where=sa.text("is_primary"),
    )
    op.create_index("ix_deal_contacts_contact", "deal_contacts", ["workspace_id", "contact_id"])

    # Attachment ledger: a single-file field holds only the current file; every file that was
    # ever linked to the deal (including the other agreement after a merge) stays here.
    op.create_table(
        "deal_attachments",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("workspace_id", sa.BigInteger, nullable=False),
        sa.Column("deal_id", sa.BigInteger, nullable=False),
        sa.Column("field_code", sa.String(128), nullable=False),
        sa.Column("file_id", sa.BigInteger, nullable=False),
        sa.Column("source_deal_id", sa.BigInteger, nullable=False),
        sa.Column("attached_at", TS, nullable=False, server_default=sa.func.now()),
        _ws_fk(["deal_id"], "deals", ondelete="CASCADE"),
        _ws_fk(["file_id"], "files"),
        sa.UniqueConstraint(
            "workspace_id", "deal_id", "field_code", "file_id", name="uq_deal_attachment"
        ),
    )

    # Indexed identity keys extracted from custom_fields (payment IDs, ...), so candidate lookup
    # stays an index scan as the deals table grows.
    op.create_table(
        "deal_match_keys",
        sa.Column("workspace_id", sa.BigInteger, primary_key=True),
        sa.Column("field_code", sa.String(128), primary_key=True),
        sa.Column("value", sa.String(255), primary_key=True),
        sa.Column("deal_id", sa.BigInteger, primary_key=True),
        _ws_fk(["deal_id"], "deals", ondelete="CASCADE"),
    )

    op.create_table(
        "deal_links",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("workspace_id", sa.BigInteger, nullable=False),
        sa.Column("deal_id", sa.BigInteger, nullable=False),
        sa.Column("related_deal_id", sa.BigInteger, nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("request_id", sa.String(128)),
        sa.Column("review_case_id", sa.BigInteger),
        sa.Column("note", sa.Text),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        _ws_fk(["deal_id"], "deals", ondelete="CASCADE"),
        _ws_fk(["related_deal_id"], "deals", ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('PREVIOUS_DEAL', 'DISTINCT')", name="ck_link_kind"),
        sa.UniqueConstraint(
            "workspace_id", "deal_id", "related_deal_id", "kind", name="uq_deal_link"
        ),
    )
    op.create_index("ix_deal_links_related", "deal_links", ["workspace_id", "related_deal_id"])

    op.create_table(
        "review_cases",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("workspace_id", sa.BigInteger, nullable=False),
        sa.Column("deal_id", sa.BigInteger, nullable=False),
        sa.Column("candidate_deal_id", sa.BigInteger, nullable=False),
        sa.Column("request_id", sa.String(128)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("deal_versions", JSONB, nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", TS),
        sa.Column("resolved_by", sa.String(255)),
        sa.Column("resolution", JSONB),
        _ws_fk(["deal_id"], "deals", ondelete="CASCADE"),
        _ws_fk(["candidate_deal_id"], "deals", ondelete="CASCADE"),
        sa.CheckConstraint(
            "status IN ('OPEN', 'MERGED', 'DISTINCT', 'SUPERSEDED')", name="ck_review_status"
        ),
    )
    op.create_index(
        "uq_review_cases_open_pair",
        "review_cases",
        [
            "workspace_id",
            sa.text("LEAST(deal_id, candidate_deal_id)"),
            sa.text("GREATEST(deal_id, candidate_deal_id)"),
        ],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_index("ix_review_cases_status", "review_cases", ["workspace_id", "status"])

    op.create_table(
        "deal_merges",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("workspace_id", sa.BigInteger, nullable=False),
        sa.Column("primary_deal_id", sa.BigInteger, nullable=False),
        sa.Column("secondary_deal_id", sa.BigInteger, nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("request_id", sa.String(128)),
        sa.Column("review_case_id", sa.BigInteger, sa.ForeignKey("review_cases.id")),
        sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("report", JSONB, nullable=False),
        sa.Column("primary_before", JSONB, nullable=False),
        sa.Column("secondary_before", JSONB, nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        _ws_fk(["primary_deal_id"], "deals", ondelete="CASCADE"),
        _ws_fk(["secondary_deal_id"], "deals", ondelete="CASCADE"),
        sa.CheckConstraint("mode IN ('AUTO', 'MANUAL')", name="ck_merge_mode"),
    )
    op.create_index("ix_deal_merges_primary", "deal_merges", ["workspace_id", "primary_deal_id"])
    op.create_index(
        "ix_deal_merges_secondary", "deal_merges", ["workspace_id", "secondary_deal_id"]
    )

    # Idempotency: one row per delivered request_id; replays return the stored decision.
    op.create_table(
        "processed_requests",
        sa.Column(
            "workspace_id",
            sa.BigInteger,
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("request_id", sa.String(128), primary_key=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("deal_id", sa.BigInteger, nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("decision", JSONB, nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("workspace_id", sa.BigInteger, sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("total", sa.Integer, nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", TS),
        sa.Column("finished_at", TS),
        sa.CheckConstraint("mode IN ('ALL', 'SCENARIO', 'CUSTOM')", name="ck_run_mode"),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'INTERRUPTED')", name="ck_run_status"
        ),
    )
    op.create_index("ix_runs_created", "runs", [sa.text("created_at DESC")])

    op.create_table(
        "run_items",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column(
            "run_id", sa.BigInteger, sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("scenario", sa.Text),
        sa.Column("scenario_index", sa.Integer),
        sa.Column("is_prerequisite", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("request_id", sa.String(128)),
        sa.Column("body", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(32)),
        sa.Column("reason", sa.Text),
        sa.Column("deal_id", sa.BigInteger),
        sa.Column("primary_deal_id", sa.BigInteger),
        sa.Column("affected_deal_ids", ARRAY(sa.BigInteger), nullable=False, server_default="{}"),
        sa.Column("decision", JSONB),
        sa.Column("error", JSONB),
        sa.Column("started_at", TS),
        sa.Column("finished_at", TS),
        sa.Column("duration_ms", sa.Integer),
        sa.UniqueConstraint("run_id", "position", name="uq_run_item_position"),
        sa.CheckConstraint("status IN ('PENDING', 'DONE')", name="ck_run_item_status"),
    )

    _seed_reference_data()


def _seed_reference_data() -> None:
    pipelines = sa.table(
        "pipelines",
        sa.column("id", sa.Integer),
        sa.column("name", sa.String),
        sa.column("region", sa.String),
        sa.column("can_be_primary", sa.Boolean),
        sa.column("primary_rank", sa.Integer),
        sa.column("is_duplicate_archive", sa.Boolean),
    )
    op.bulk_insert(
        pipelines,
        [
            {"id": 1, "name": "Sales US", "region": "US", "can_be_primary": True,
             "primary_rank": 20, "is_duplicate_archive": False},
            {"id": 2, "name": "Sales MENA", "region": "MENA", "can_be_primary": True,
             "primary_rank": 20, "is_duplicate_archive": False},
            {"id": 3, "name": "Enrollment", "region": None, "can_be_primary": True,
             "primary_rank": 10, "is_duplicate_archive": False},
            {"id": 4, "name": "Duplicates", "region": None, "can_be_primary": False,
             "primary_rank": 100, "is_duplicate_archive": True},
            {"id": 5, "name": "Reactivation", "region": None, "can_be_primary": False,
             "primary_rank": 100, "is_duplicate_archive": False},
        ],
    )  # fmt: skip
    stages = sa.table(
        "deal_stages",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("semantic", sa.String),
        sa.column("sort", sa.Integer),
    )
    op.bulk_insert(
        stages,
        [
            {"code": "NEW", "name": "New", "semantic": "OPEN", "sort": 10},
            {"code": "CONTACTED", "name": "Contacted", "semantic": "OPEN", "sort": 20},
            {"code": "IN_PROGRESS", "name": "In progress", "semantic": "OPEN", "sort": 30},
            {"code": "DEMO_SCHEDULED", "name": "Demo scheduled", "semantic": "OPEN", "sort": 40},
            {"code": "PAYMENT_PENDING", "name": "Payment pending", "semantic": "OPEN", "sort": 50},
            {"code": "WON", "name": "Won", "semantic": "WON", "sort": 60},
            {"code": "LOST", "name": "Lost", "semantic": "LOST", "sort": 70},
            {"code": "DUPLICATE", "name": "Duplicate", "semantic": "DUPLICATE", "sort": 80},
        ],
    )
    fields = sa.table(
        "custom_field_definitions",
        sa.column("code", sa.String),
        sa.column("label", sa.String),
        sa.column("kind", sa.String),
        sa.column("identity_role", sa.String),
    )
    registry = [
        # code, label, kind, identity_role
        ("student_name", "Student name", "SCALAR", None),
        ("student_first_name", "Student first name", "SCALAR", None),
        ("student_last_name", "Student last name", "SCALAR", None),
        ("student_legal_name", "Student legal name", "SCALAR", None),
        ("student_birthdate", "Student birthdate", "SCALAR", "DISCRIMINATOR"),
        ("children_enrolling", "Children enrolling", "SCALAR", None),
        ("grade", "Grade", "SCALAR", None),
        ("payment_enrollment_id", "Enrollment payment ID", "SCALAR", "MATCH_KEY"),
        ("payment_tuition_id", "Tuition payment ID", "SCALAR", "MATCH_KEY"),
        ("signed_agreement", "Signed agreement", "FILE", None),
        ("payment_proof", "Proof of payment", "FILE", None),
        ("birth_certificates", "Birth certificates", "FILE_LIST", None),
        ("academic_transcripts", "Academic transcripts", "FILE_LIST", None),
        ("utm_source", "UTM source", "SCALAR", None),
        ("utm_campaign", "UTM campaign", "SCALAR", None),
    ]
    op.bulk_insert(
        fields,
        [
            {"code": code, "label": label, "kind": kind, "identity_role": role}
            for code, label, kind, role in registry
        ],
    )


def downgrade() -> None:
    for table in (
        "run_items",
        "runs",
        "processed_requests",
        "deal_merges",
        "review_cases",
        "deal_links",
        "deal_match_keys",
        "deal_attachments",
        "deal_contacts",
        "deals",
        "contact_communications",
        "contacts",
        "files",
        "workspaces",
        "custom_field_definitions",
        "deal_stages",
        "pipelines",
    ):
        op.drop_table(table)
