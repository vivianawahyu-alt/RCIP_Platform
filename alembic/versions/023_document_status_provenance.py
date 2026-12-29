"""Add append-only document status provenance history and current-event pointer.

Revision ID: 023_document_status_provenance
Revises: 022_relationship_maker_checker
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "023_document_status_provenance"
down_revision = "022_relationship_maker_checker"
branch_labels = None
depends_on = None


CHANGE_SOURCE_CHECK = (
    "change_source IN ('RELATIONSHIP', 'DATE', 'MANUAL_OVERRIDE', 'WITHDRAWAL', 'SYNC', 'RESTORE')"
)


def upgrade() -> None:
    # History is created first; the Document pointer FK is added only after this table exists.
    op.create_table(
        "document_status_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("previous_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("relationship_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("document_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("change_source", sa.String(), nullable=False),
        sa.Column("status_before", sa.String(), nullable=False),
        sa.Column("status_after", sa.String(), nullable=False),
        sa.Column("basis_before", sa.String(), nullable=True),
        sa.Column("basis_after", sa.String(), nullable=True),
        sa.Column("justification_before", sa.Text(), nullable=True),
        sa.Column("justification_after", sa.Text(), nullable=True),
        sa.Column("transitional_note_before", sa.Text(), nullable=True),
        sa.Column("transitional_note_after", sa.Text(), nullable=True),
        sa.Column("status_changed_by_before", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status_changed_at_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_document_status_history"),
        sa.UniqueConstraint("id", "document_id", name="uq_document_status_history_id_document"),
        sa.ForeignKeyConstraint(["document_id"], ["corpus.document.id"], ondelete="RESTRICT",
                                name="fk_document_status_history_document_id_document"),
        sa.ForeignKeyConstraint(["previous_event_id", "document_id"],
                                ["corpus.document_status_history.id", "corpus.document_status_history.document_id"],
                                name="fk_document_status_history_previous_same_document"),
        sa.ForeignKeyConstraint(["relationship_id"], ["corpus.relationship.id"], ondelete="RESTRICT",
                                name="fk_document_status_history_relationship_id_relationship"),
        sa.ForeignKeyConstraint(["document_version_id"], ["corpus.document_version.id"], ondelete="RESTRICT",
                                name="fk_document_status_history_document_version_id_document_version"),
        sa.ForeignKeyConstraint(["status_changed_by_before"], ["platform.app_user.id"],
                                name="fk_document_status_history_status_changed_by_before_app_user"),
        sa.ForeignKeyConstraint(["changed_by"], ["platform.app_user.id"],
                                name="fk_document_status_history_changed_by_app_user"),
        sa.CheckConstraint(CHANGE_SOURCE_CHECK, name="ck_document_status_history_change_source"),
        sa.CheckConstraint("previous_event_id IS NULL OR previous_event_id <> id",
                           name="ck_document_status_history_not_self_previous"),
        schema="corpus",
    )
    op.create_index("ix_document_status_history_document_changed", "document_status_history",
                    ["document_id", "changed_at"], schema="corpus")
    op.create_index("ix_document_status_history_relationship", "document_status_history",
                    ["relationship_id"], schema="corpus")
    op.create_index("ix_document_status_history_previous", "document_status_history",
                    ["previous_event_id"], schema="corpus")
    op.create_index("ix_document_status_history_version", "document_status_history",
                    ["document_version_id"], schema="corpus")
    op.execute("""
        CREATE TRIGGER trg_document_status_history_append_only
        BEFORE UPDATE OR DELETE ON corpus.document_status_history
        FOR EACH ROW EXECUTE FUNCTION platform.forbid_append_only()
    """)

    op.add_column("document", sa.Column("status_provenance_id", postgresql.UUID(as_uuid=True), nullable=True),
                  schema="corpus")
    op.create_index("ix_document_status_provenance_pointer", "document", ["status_provenance_id"], schema="corpus")
    op.create_foreign_key(
        "fk_document_status_provenance_same_document",
        "document", "document_status_history",
        ["status_provenance_id", "id"], ["id", "document_id"],
        source_schema="corpus", referent_schema="corpus",
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_document_status_history_append_only ON corpus.document_status_history")
    op.drop_constraint("fk_document_status_provenance_same_document", "document", schema="corpus", type_="foreignkey")
    op.drop_index("ix_document_status_provenance_pointer", table_name="document", schema="corpus")
    op.drop_column("document", "status_provenance_id", schema="corpus")
    op.drop_index("ix_document_status_history_version", table_name="document_status_history", schema="corpus")
    op.drop_index("ix_document_status_history_previous", table_name="document_status_history", schema="corpus")
    op.drop_index("ix_document_status_history_relationship", table_name="document_status_history", schema="corpus")
    op.drop_index("ix_document_status_history_document_changed", table_name="document_status_history", schema="corpus")
    op.drop_table("document_status_history", schema="corpus")
