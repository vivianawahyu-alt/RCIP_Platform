"""021: nomor regulasi unik per jenis instrumen (UU, PP, POJK bernomor sama adalah dokumen berbeda).

Revision ID: 021_document_identity
Revises: 020_compare_result
"""
from alembic import op

revision = "021_document_identity"
down_revision = "020_compare_result"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE corpus.document DROP CONSTRAINT IF EXISTS document_canonical_number_key")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_document_number_type "
               "ON corpus.document (canonical_number, upper(btrim(instrument_type)))")


def downgrade() -> None:
    # gagal (tanpa mengubah data) bila sudah ada nomor yang dipakai lebih dari satu jenis
    op.execute("ALTER TABLE corpus.document ADD CONSTRAINT document_canonical_number_key UNIQUE (canonical_number)")
    op.execute("DROP INDEX IF EXISTS corpus.uq_document_number_type")
