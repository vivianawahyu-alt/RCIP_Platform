
"""Persist document version effectivity metadata.

Revision ID: 025_document_version_effectivity
Revises: 024_relationship_change_request
"""
from alembic import op

revision = "025_document_version_effectivity"
down_revision = "024_relationship_change_request"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE corpus.document_version
            ADD COLUMN end_date date,
            ADD COLUMN effectivity_metadata jsonb
                NOT NULL DEFAULT '{}'::jsonb
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE corpus.document_version
            DROP COLUMN effectivity_metadata,
            DROP COLUMN end_date
    """)
