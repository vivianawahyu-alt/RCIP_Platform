"""020: snapshot rincian hasil compare (butir 6).

Revision ID: 020_compare_result
Revises: 019_obligation_structure
"""
from alembic import op

revision = "020_compare_result"
down_revision = "019_obligation_structure"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS corpus.compare_result (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            change_set_id uuid NOT NULL REFERENCES corpus.change_set(id) ON DELETE RESTRICT,
            status text NOT NULL CHECK (status IN ('COMPLETE', 'NEEDS_REVIEW')),
            method_version text NOT NULL,
            items jsonb NOT NULL DEFAULT '[]'::jsonb,
            created_by uuid REFERENCES platform.app_user(id),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_compare_result_change_set "
               "ON corpus.compare_result (change_set_id, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS corpus.compare_result")
