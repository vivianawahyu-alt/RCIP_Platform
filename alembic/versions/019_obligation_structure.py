"""019: pihak yang diatur, larangan, dan kondisi pada kewajiban (butir 14).

Revision ID: 019_obligation_structure
Revises: 018_taxonomy_rule
"""
from alembic import op

revision = "019_obligation_structure"
down_revision = "018_taxonomy_rule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE compliance.obligation ADD COLUMN IF NOT EXISTS regulated_entity text")
    op.execute("ALTER TABLE compliance.obligation ADD COLUMN IF NOT EXISTS condition text")
    op.execute("ALTER TABLE compliance.obligation ADD COLUMN IF NOT EXISTS "
               "prohibited_actions jsonb NOT NULL DEFAULT '[]'::jsonb")


def downgrade() -> None:
    for column in ("prohibited_actions", "condition", "regulated_entity"):
        op.execute(f"ALTER TABLE compliance.obligation DROP COLUMN IF EXISTS {column}")
