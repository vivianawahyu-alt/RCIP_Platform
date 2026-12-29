"""022: simpan penyunting terakhir proposal relasi untuk maker-checker.

Revision ID: 022_relationship_maker_checker
Revises: 021_document_identity
"""
from alembic import op

revision = "022_relationship_maker_checker"
down_revision = "021_document_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE corpus.relationship "
        "ADD COLUMN IF NOT EXISTS last_edited_by uuid "
        "REFERENCES platform.app_user(id)"
    )
    # Pulihkan maker lama dari event proposal bila kolom proposed_by belum terisi.
    op.execute("""
        UPDATE corpus.relationship AS r
        SET proposed_by = (
            SELECT ae.actor_id
            FROM platform.audit_event AS ae
            WHERE ae.object_type = 'relationship'
              AND ae.object_id = r.id
              AND ae.action = 'RELATIONSHIP_PROPOSED'
              AND ae.actor_id IS NOT NULL
            ORDER BY ae.occurred_at ASC, ae.id ASC
            LIMIT 1
        )
        WHERE r.proposed_by IS NULL
    """)
    # Pulihkan editor terakhir dari audit historis bila pernah ada PATCH/resubmit;
    # proposal yang belum pernah diedit memakai maker awal sebagai fallback.
    op.execute("""
        UPDATE corpus.relationship AS r
        SET last_edited_by = COALESCE(
            (
                SELECT ae.actor_id
                FROM platform.audit_event AS ae
                WHERE ae.object_type = 'relationship'
                  AND ae.object_id = r.id
                  AND ae.action IN ('RELATIONSHIP_UPDATED', 'RELATIONSHIP_RESUBMITTED')
                  AND ae.actor_id IS NOT NULL
                ORDER BY ae.occurred_at DESC, ae.id DESC
                LIMIT 1
            ),
            r.proposed_by
        )
        WHERE r.last_edited_by IS NULL
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE corpus.relationship DROP COLUMN IF EXISTS last_edited_by"
    )
