import uuid

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, Computed, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID

from app.shared.database import Base

S = {"schema": "corpus"}


class RegulatorySource(Base):
    __tablename__ = "regulatory_source"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False, unique=True)
    category = Column(String, nullable=False)
    issuer_name = Column(String, nullable=False)
    base_url = Column(String, nullable=False)
    permitted_use_statement = Column(String)
    status = Column(String, nullable=False, default="DRAFT")  # DRAFT | PENDING_USE_REVIEW | ACTIVE | SUSPENDED | RETIRED
    # tata kelola sumber (migrasi 006, FR-RKM-001)
    url_allow_list = Column(JSONB, nullable=False, default=list)  # awalan URL asal yang sah untuk sumber ini
    citation_requirement_text = Column(String)
    created_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    submitted_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    approved_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    approved_at = Column(DateTime(timezone=True))
    return_reason = Column(String)


class Document(Base):
    __tablename__ = "document"
    __table_args__ = (
        ForeignKeyConstraint(
            ["status_provenance_id", "id"],
            ["corpus.document_status_history.id", "corpus.document_status_history.document_id"],
            name="fk_document_status_provenance_same_document",
        ),
        S,
    )
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(UUID(as_uuid=True), ForeignKey("corpus.regulatory_source.id", ondelete="RESTRICT"), nullable=False)
    canonical_number = Column(String, nullable=False)  # unik per jenis instrumen (migrasi 021)
    instrument_type = Column(String, nullable=False)
    issuer = Column(String, nullable=False)
    title_id = Column(String, nullable=False)
    status = Column(String, nullable=False, default="DRAFT")
        # FR-RKM-010: dasar perubahan status (RELATIONSHIP | DATE | MANUAL_OVERRIDE) beserta justifikasinya (migrasi 015)
    status_basis = Column(String)
    status_justification = Column(Text)
    transitional_note = Column(Text)  # wajib untuk SUPERSEDED_WITH_TRANSITION
    status_changed_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    status_changed_at = Column(DateTime(timezone=True))
    # Event provenance yang saat ini menjadi dasar status dokumen; NULL untuk data legacy.
    status_provenance_id = Column(UUID(as_uuid=True), nullable=True)
    # waktu dokumen didaftarkan; dipakai untuk mengurutkan daftar korpus (terbaru di atas)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
        # metadata katalog (migrasi 008) — semua boleh kosong
    year = Column(Integer)                  # tahun peraturan; diisi otomatis dari nomor bila kosong
    enacted_date = Column(Date)             # tanggal penetapan
    promulgated_date = Column(Date)         # tanggal pengundangan
    gazette_ref = Column(String)            # rujukan lembaran/berita negara


class DocumentVersion(Base):
    __tablename__ = "document_version"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document.id", ondelete="RESTRICT"), nullable=False)
    version_number = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    origin_url = Column(String, nullable=False)
    canonical_text_ref = Column(String, nullable=False)
    effective_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=True)
    effectivity_metadata = Column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    state = Column(String, nullable=False, default="PARSING")
    is_partial = Column(Boolean, nullable=False, default=False)
    extraction_method = Column(String, nullable=False, default="TEXT_LAYER")  # TEXT_LAYER | OCR | PLAIN_TEXT
    ocr_pages = Column(JSONB, nullable=False, default=list)
    # provenans berkas (migrasi 006, FR-RKM-002)
    file_name = Column(String)
    mime_type = Column(String)
    size_bytes = Column(BigInteger)
    uploaded_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    # BR-RKM-002-1: tanggal pengambilan berkas dari sumbernya (wajib; migrasi 014)
    retrieved_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class VersionWithdrawal(Base):
    """Permintaan tarik versi terbit: Analis mengajukan, Manajer Kepatuhan memutuskan (FRD PUBLISHED → WITHDRAWN)."""
    __tablename__ = "version_withdrawal"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_version_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document_version.id", ondelete="RESTRICT"), nullable=False)
    reason = Column(Text, nullable=False)
    state = Column(String, nullable=False, default="PENDING")  # PENDING | APPROVED | REJECTED
    requested_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"), nullable=False)
    requested_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    decided_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    decided_at = Column(DateTime(timezone=True))
    decision_reason = Column(Text)
    impact = Column(JSONB, nullable=False, default=dict)  # objek hilir yang ditandai saat penarikan disetujui


class Provision(Base):
    __tablename__ = "provision"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document.id", ondelete="RESTRICT"), nullable=False)
    provision_key = Column(String, nullable=False)
    provision_type = Column(String, nullable=False)
    number_label = Column(String, nullable=False)
    hierarchical_path = Column(String, nullable=False)


class ProvisionVersion(Base):
    __tablename__ = "provision_version"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provision_id = Column(UUID(as_uuid=True), ForeignKey("corpus.provision.id", ondelete="RESTRICT"), nullable=False)
    document_version_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document_version.id", ondelete="RESTRICT"), nullable=False)
    sequence = Column(Integer, nullable=False)
    text = Column(Text, nullable=False)
    segmentation_confidence = Column(Numeric(3, 2), nullable=False, default=0.85)
    corrected_by_human = Column(Boolean, nullable=False, default=False)
    low_confidence_text = Column(Boolean, nullable=False, default=False)  # teks OCR belum dikonfirmasi analis
    text_search = Column(TSVECTOR, Computed("to_tsvector('indonesian', text)", persisted=True))


class ChangeSet(Base):
    __tablename__ = "change_set"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    base_version_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document_version.id", ondelete="RESTRICT"), nullable=False)
    new_version_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document_version.id", ondelete="RESTRICT"), nullable=False)
    # FR-RCI-001: pemicu (MANUAL | NEW_VERSION_PUBLISHED | RELATIONSHIP_<jenis relasi>) dan penanda lintas dokumen
    trigger_type = Column(String, nullable=False, default="MANUAL")
    is_cross_document = Column(Boolean, nullable=False, default=False)
    created_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Change(Base):
    __tablename__ = "change"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    change_set_id = Column(UUID(as_uuid=True), ForeignKey("corpus.change_set.id", ondelete="RESTRICT"), nullable=False)
    provision_id = Column(UUID(as_uuid=True), ForeignKey("corpus.provision.id", ondelete="RESTRICT"), nullable=False)
    base_pv_id = Column(UUID(as_uuid=True), ForeignKey("corpus.provision_version.id", ondelete="RESTRICT"))
    new_pv_id = Column(UUID(as_uuid=True), ForeignKey("corpus.provision_version.id", ondelete="RESTRICT"))
    change_type = Column(String, nullable=False)
    similarity = Column(Numeric(5, 4))
    is_material = Column(Boolean, nullable=False, default=False)
    diff_html = Column(Text)
    review_state = Column(String, nullable=False, default="DETECTED")
    semantic_type = Column(String)
    analyst_material = Column(Boolean)
    review_reason = Column(Text)
    legal_question = Column(Text)
    legal_position_id = Column(UUID(as_uuid=True), ForeignKey("compliance.legal_position.id"))   # posisi hukum
    legal_position_version = Column(Integer)                                                    # versi yang dipakai    
    validated_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    validated_at = Column(DateTime(timezone=True))
    confirmed_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    confirmed_at = Column(DateTime(timezone=True))
    return_reason = Column(Text)
    impact = Column(JSONB, nullable=False, default=dict)


class CompareResult(Base):
    """Snapshot rincian hasil compare (butir 6). Hanya ditambah; tidak disunting."""
    __tablename__ = "compare_result"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    change_set_id = Column(UUID(as_uuid=True), ForeignKey("corpus.change_set.id", ondelete="RESTRICT"), nullable=False)
    status = Column(String, nullable=False)          # COMPLETE | NEEDS_REVIEW
    method_version = Column(String, nullable=False)
    items = Column(JSONB, nullable=False, default=list)
    created_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Relationship(Base):
    __tablename__ = "relationship"
    __table_args__ = (
        CheckConstraint(
            "state IN ('PROPOSED', 'REVISION_REQUESTED', 'CONFIRMED', 'REJECTED', "
            "'RETRACTED', 'SUPERSEDED_BY_CORRECTION')",
            name="relationship_state_check",
        ),
        CheckConstraint(
            "corrects_relationship_id IS NULL OR (corrects_relationship_id <> id "
            "AND state IN ('CONFIRMED', 'RETRACTED', 'SUPERSEDED_BY_CORRECTION'))",
            name="ck_relationship_correction_link",
        ),
        UniqueConstraint("corrects_relationship_id", name="uq_relationship_corrects"),
        UniqueConstraint("id", "corrects_relationship_id", name="uq_relationship_id_corrects"),
        S,
    )
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_document_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document.id", ondelete="RESTRICT"), nullable=False)
    target_document_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document.id", ondelete="RESTRICT"), nullable=False)
    relation_type = Column(String, nullable=False)
    citing_provision_version_id = Column(UUID(as_uuid=True), ForeignKey("corpus.provision_version.id", ondelete="RESTRICT"))
    state = Column(String, nullable=False, default="PROPOSED")
    note = Column(Text)
    proposed_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    # Penyunting isi proposal terakhir; tidak berubah hanya karena Legal Reviewer memberi catatan.
    last_edited_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    confirmed_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    legal_note = Column(Text)                                                        # catatan hukum Peninjau Hukum
    legal_reviewer_id = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    reject_reason = Column(Text) 
    rejected_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))                                                    # alasan penolakan Manajer
    # FR-RKM-009 krit. 4: pasal dokumen target yang dicabut (wajib untuk PARTIALLY_REVOKES)
    affected_provisions = Column(JSONB, nullable=False, default=list)
    # G7.2: terisi hanya pada relasi hasil CORRECTION; relasi lama tetap tersimpan sebagai histori.
    corrects_relationship_id = Column(UUID(as_uuid=True), ForeignKey("corpus.relationship.id", ondelete="RESTRICT"))


class RelationshipChangeRequest(Base):
    """G7.2: permintaan penarikan atau koreksi atas Relationship yang sudah CONFIRMED."""
    __tablename__ = "relationship_change_request"
    __table_args__ = (
        CheckConstraint("request_type IN ('RETRACTION', 'CORRECTION')", name="ck_rcr_type"),
        CheckConstraint(
            "state IN ('PROPOSED', 'REVISION_REQUESTED', 'APPROVED', 'REJECTED', 'CANCELLED')",
            name="ck_rcr_state",
        ),
        CheckConstraint("btrim(reason) <> ''", name="ck_rcr_reason"),
        # Source/target document tidak bisa dikoreksi: hanya empat key ini yang diterima.
        CheckConstraint(
            "CASE WHEN request_type = 'RETRACTION' THEN proposed_values IS NULL "
            "WHEN jsonb_typeof(proposed_values) = 'object' THEN proposed_values <> '{}'::jsonb "
            "AND proposed_values - ARRAY['relation_type', 'citing_provision_version_id', 'note', "
            "'affected_provisions'] = '{}'::jsonb ELSE false END",
            name="ck_rcr_proposed_values",
        ),
        CheckConstraint("request_hash ~ '^[0-9a-f]{64}$'", name="ck_rcr_request_hash"),
        CheckConstraint(
            "(state = 'CANCELLED') = (cancel_reason IS NOT NULL) "
            "AND (cancel_reason IS NULL OR btrim(cancel_reason) <> '')",
            name="ck_rcr_cancel",
        ),
        CheckConstraint("(state IN ('APPROVED', 'REJECTED')) = (approval_id IS NOT NULL)", name="ck_rcr_approval"),
        CheckConstraint(
            "(state = 'APPROVED' AND request_type = 'CORRECTION') = (result_relationship_id IS NOT NULL)",
            name="ck_rcr_result",
        ),
        UniqueConstraint("maker_id", "idempotency_key", name="uq_rcr_maker_idempotency"),
        UniqueConstraint("approval_id", name="uq_rcr_approval"),
        UniqueConstraint("result_relationship_id", name="uq_rcr_result"),
        # Relasi hasil harus benar-benar mengoreksi relasi yang diminta.
        ForeignKeyConstraint(
            ["result_relationship_id", "relationship_id"],
            ["corpus.relationship.id", "corpus.relationship.corrects_relationship_id"],
            name="fk_rcr_result_corrects_target", ondelete="RESTRICT",
        ),
        Index("uq_rcr_one_open_per_relationship", "relationship_id", unique=True,
              postgresql_where=text("state IN ('PROPOSED', 'REVISION_REQUESTED')")),
        Index("ix_rcr_relationship_created", "relationship_id", "created_at"),
        S,
    )
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    relationship_id = Column(UUID(as_uuid=True), ForeignKey("corpus.relationship.id", ondelete="RESTRICT"), nullable=False)
    request_type = Column(String, nullable=False)
    state = Column(String, nullable=False, default="PROPOSED", server_default="PROPOSED")
    reason = Column(Text, nullable=False)
    proposed_values = Column(JSONB(none_as_null=True))
    maker_id = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"), nullable=False)
    last_editor_id = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"), nullable=False)
    legal_note = Column(Text)
    legal_reviewer_id = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    cancel_reason = Column(Text)
    idempotency_key = Column(UUID(as_uuid=True), nullable=False)
    request_hash = Column(String(64), nullable=False)  # hash payload awal; tidak berubah saat resubmit
    approval_id = Column(UUID(as_uuid=True), ForeignKey("platform.approval.id", ondelete="RESTRICT"))
    result_relationship_id = Column(UUID(as_uuid=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("now()"),
                        default=lambda: datetime.now(timezone.utc))


class DocumentStatusHistory(Base):
    """Append-only provenance event for a Document status transition."""
    __tablename__ = "document_status_history"
    __table_args__ = (
        UniqueConstraint("id", "document_id", name="uq_document_status_history_id_document"),
        ForeignKeyConstraint(
            ["previous_event_id", "document_id"],
            ["corpus.document_status_history.id", "corpus.document_status_history.document_id"],
            name="fk_document_status_history_previous_same_document",
        ),
        CheckConstraint(
            "change_source IN ('RELATIONSHIP', 'DATE', 'MANUAL_OVERRIDE', 'WITHDRAWAL', 'SYNC', 'RESTORE')",
            name="ck_document_status_history_change_source",
        ),
        CheckConstraint(
            "previous_event_id IS NULL OR previous_event_id <> id",
            name="ck_document_status_history_not_self_previous",
        ),
        S,
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document.id", ondelete="RESTRICT"), nullable=False)
    previous_event_id = Column(UUID(as_uuid=True), nullable=True)
    relationship_id = Column(UUID(as_uuid=True), ForeignKey("corpus.relationship.id", ondelete="RESTRICT"))
    document_version_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document_version.id", ondelete="RESTRICT"))
    change_source = Column(String, nullable=False)
    status_before = Column(String, nullable=False)
    status_after = Column(String, nullable=False)
    basis_before = Column(String)
    basis_after = Column(String)
    justification_before = Column(Text)
    justification_after = Column(Text)
    transitional_note_before = Column(Text)
    transitional_note_after = Column(Text)
    status_changed_by_before = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    status_changed_at_before = Column(DateTime(timezone=True))
    changed_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    changed_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), server_default=func.now())
    # "metadata" adalah nama kolom DB; metadata_json menghindari atribut reserved SQLAlchemy.
    metadata_json = Column("metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))


Index("ix_document_status_history_document_changed", DocumentStatusHistory.document_id,
      DocumentStatusHistory.changed_at)
Index("ix_document_status_history_relationship", DocumentStatusHistory.relationship_id)
Index("ix_document_status_history_previous", DocumentStatusHistory.previous_event_id)
Index("ix_document_status_history_version", DocumentStatusHistory.document_version_id)
Index("ix_document_status_provenance_pointer", Document.status_provenance_id)


class TaxonomyLabel(Base):
    __tablename__ = "taxonomy_label"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("corpus.document.id", ondelete="RESTRICT"), nullable=False)
    dimension = Column(String, nullable=False)
    value = Column(String, nullable=False)
    state = Column(String, nullable=False, default="SUGGESTED")
    source = Column(String, nullable=False, default="RULE")
    reason = Column(Text)
    decided_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class TaxonomyRule(Base):
    __tablename__ = "taxonomy_rule"
    __table_args__ = S
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dimension = Column(String, nullable=False)
    keyword = Column(String, nullable=False)
    value = Column(String, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_by = Column(UUID(as_uuid=True), ForeignKey("platform.app_user.id"))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))