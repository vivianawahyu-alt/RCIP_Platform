"""Add relationship retraction/correction requests (G7.2, stage 1).

Revision ID: 024_relationship_change_request
Revises: 023_document_status_provenance
"""
from alembic import op

revision = "024_relationship_change_request"
down_revision = "023_document_status_provenance"
branch_labels = None
depends_on = None


UPGRADE = (
    "ALTER TABLE corpus.relationship DROP CONSTRAINT relationship_state_check",
    """ALTER TABLE corpus.relationship ADD CONSTRAINT relationship_state_check
        CHECK (state IN ('PROPOSED', 'REVISION_REQUESTED', 'CONFIRMED', 'REJECTED',
                         'RETRACTED', 'SUPERSEDED_BY_CORRECTION'))""",
    """ALTER TABLE corpus.relationship
        ADD COLUMN corrects_relationship_id uuid,
        ADD CONSTRAINT fk_relationship_corrects FOREIGN KEY (corrects_relationship_id)
            REFERENCES corpus.relationship(id) ON DELETE RESTRICT,
        ADD CONSTRAINT ck_relationship_correction_link CHECK (
            corrects_relationship_id IS NULL OR (corrects_relationship_id <> id
            AND state IN ('CONFIRMED', 'RETRACTED', 'SUPERSEDED_BY_CORRECTION'))),
        ADD CONSTRAINT uq_relationship_corrects UNIQUE (corrects_relationship_id),
        ADD CONSTRAINT uq_relationship_id_corrects UNIQUE (id, corrects_relationship_id)""",
    """CREATE TABLE corpus.relationship_change_request (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        relationship_id uuid NOT NULL REFERENCES corpus.relationship(id) ON DELETE RESTRICT,
        request_type text NOT NULL,
        state text NOT NULL DEFAULT 'PROPOSED',
        reason text NOT NULL,
        proposed_values jsonb,
        maker_id uuid NOT NULL REFERENCES platform.app_user(id),
        last_editor_id uuid NOT NULL REFERENCES platform.app_user(id),
        legal_note text,
        legal_reviewer_id uuid REFERENCES platform.app_user(id),
        cancel_reason text,
        idempotency_key uuid NOT NULL,
        request_hash varchar(64) NOT NULL,
        approval_id uuid REFERENCES platform.approval(id) ON DELETE RESTRICT,
        result_relationship_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT ck_rcr_type CHECK (request_type IN ('RETRACTION', 'CORRECTION')),
        CONSTRAINT ck_rcr_state CHECK (
            state IN ('PROPOSED', 'REVISION_REQUESTED', 'APPROVED', 'REJECTED', 'CANCELLED')),
        CONSTRAINT ck_rcr_reason CHECK (btrim(reason) <> ''),
        CONSTRAINT ck_rcr_proposed_values CHECK (
            CASE WHEN request_type = 'RETRACTION' THEN proposed_values IS NULL
                 WHEN jsonb_typeof(proposed_values) = 'object' THEN proposed_values <> '{}'::jsonb
                      AND proposed_values - ARRAY['relation_type', 'citing_provision_version_id', 'note',
                                                  'affected_provisions'] = '{}'::jsonb
                 ELSE false END),
        CONSTRAINT ck_rcr_request_hash CHECK (request_hash ~ '^[0-9a-f]{64}$'),
        CONSTRAINT ck_rcr_cancel CHECK (
            (state = 'CANCELLED') = (cancel_reason IS NOT NULL)
            AND (cancel_reason IS NULL OR btrim(cancel_reason) <> '')),
        CONSTRAINT ck_rcr_approval CHECK ((state IN ('APPROVED', 'REJECTED')) = (approval_id IS NOT NULL)),
        CONSTRAINT ck_rcr_result CHECK (
            (state = 'APPROVED' AND request_type = 'CORRECTION') = (result_relationship_id IS NOT NULL)),
        CONSTRAINT uq_rcr_maker_idempotency UNIQUE (maker_id, idempotency_key),
        CONSTRAINT uq_rcr_approval UNIQUE (approval_id),
        CONSTRAINT uq_rcr_result UNIQUE (result_relationship_id),
        CONSTRAINT fk_rcr_result_corrects_target FOREIGN KEY (result_relationship_id, relationship_id)
            REFERENCES corpus.relationship(id, corrects_relationship_id) ON DELETE RESTRICT)""",
    """CREATE UNIQUE INDEX uq_rcr_one_open_per_relationship
        ON corpus.relationship_change_request (relationship_id)
        WHERE state IN ('PROPOSED', 'REVISION_REQUESTED')""",
    """CREATE INDEX ix_rcr_relationship_created
        ON corpus.relationship_change_request (relationship_id, created_at)""",
)

DOWNGRADE = (
    # Kunci dulu agar tidak ada baris baru di antara pemeriksaan dan penghapusan.
    "LOCK TABLE corpus.relationship, corpus.relationship_change_request IN ACCESS EXCLUSIVE MODE",
    """DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM corpus.relationship_change_request)
           OR EXISTS (SELECT 1 FROM corpus.relationship
                      WHERE state IN ('RETRACTED', 'SUPERSEDED_BY_CORRECTION')
                         OR corrects_relationship_id IS NOT NULL) THEN
            RAISE EXCEPTION 'Downgrade 024 ditolak: sudah ada histori retraction/correction';
        END IF;
    END $$""",
    "DROP TABLE corpus.relationship_change_request",
    # menghapus kolom ikut menghapus FK, CHECK, dan UNIQUE yang memakainya
    """ALTER TABLE corpus.relationship
        DROP CONSTRAINT uq_relationship_id_corrects,
        DROP CONSTRAINT ck_relationship_correction_link,
        DROP COLUMN corrects_relationship_id""",
    "ALTER TABLE corpus.relationship DROP CONSTRAINT relationship_state_check",
    """ALTER TABLE corpus.relationship ADD CONSTRAINT relationship_state_check
        CHECK (state IN ('PROPOSED', 'REVISION_REQUESTED', 'CONFIRMED', 'REJECTED'))""",
)


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
