"""Centralized, transaction-scoped Document status provenance recording."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.corpus.models import Document, DocumentStatusHistory
from app.shared.errors import AppError

CHANGE_SOURCES = frozenset({
    "RELATIONSHIP", "DATE", "MANUAL_OVERRIDE", "WITHDRAWAL", "SYNC", "RESTORE",
})


def record_document_status_change(
    db: Session,
    document: Document,
    *,
    status_after: str,
    change_source: str,
    changed_by=None,
    basis_after: str | None = None,
    justification_after: str | None = None,
    transitional_note_after: str | None = None,
    relationship_id=None,
    document_version_id=None,
    metadata: dict[str, Any] | None = None,
) -> DocumentStatusHistory | None:
    """Append one provenance event and update Document atomically in the caller's transaction.

    The document row is locked before its current snapshot/pointer is read. This function only
    flushes; it never commits or rolls back. A no-op returns None. A new trigger/reference is
    meaningful even when the resulting status string is unchanged.
    """
    if change_source not in CHANGE_SOURCES:
        raise AppError(422, "INVALID_STATUS_CHANGE_SOURCE", f"change_source tidak dikenal: {change_source}")
    if not status_after:
        raise AppError(422, "INVALID_DOCUMENT_STATUS", "status_after wajib diisi")

    # Flush pending caller changes before locking/reloading the canonical row.
    db.flush()
    locked = db.scalar(
        select(Document)
        .where(Document.id == document.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise AppError(404, "DOCUMENT_NOT_FOUND", "Dokumen tidak ditemukan saat mencatat provenance")

    event_metadata = dict(metadata or {})
    after_values = {
        "status": status_after,
        "basis": basis_after,
        "justification": justification_after,
        "transitional_note": transitional_note_after,
    }
    before_values = {
        "status": locked.status,
        "basis": locked.status_basis,
        "justification": locked.status_justification,
        "transitional_note": locked.transitional_note,
    }
    previous_event = locked.status_provenance_id

    meaningful = (
        before_values != after_values
        or change_source != _current_change_source(db, locked)
        or relationship_id != _current_reference(db, previous_event, "relationship_id")
        or document_version_id != _current_reference(db, previous_event, "document_version_id")
        or changed_by != _current_reference(db, previous_event, "changed_by")
        or event_metadata != _current_metadata(db, previous_event)
    )
    if not meaningful:
        return None

    changed_at = datetime.now(timezone.utc)
    event = DocumentStatusHistory(
        document_id=locked.id,
        previous_event_id=previous_event,
        relationship_id=relationship_id,
        document_version_id=document_version_id,
        change_source=change_source,
        status_before=locked.status,
        status_after=status_after,
        basis_before=locked.status_basis,
        basis_after=basis_after,
        justification_before=locked.status_justification,
        justification_after=justification_after,
        transitional_note_before=locked.transitional_note,
        transitional_note_after=transitional_note_after,
        status_changed_by_before=locked.status_changed_by,
        status_changed_at_before=locked.status_changed_at,
        changed_by=changed_by,
        changed_at=changed_at,
        metadata_json=event_metadata,
    )
    db.add(event)
    db.flush()  # obtain event.id before assigning the composite same-document pointer

    locked.status = status_after
    locked.status_basis = basis_after
    locked.status_justification = justification_after
    locked.transitional_note = transitional_note_after
    locked.status_changed_by = changed_by
    locked.status_changed_at = changed_at
    locked.status_provenance_id = event.id
    db.flush()
    return event


def _current_event(db: Session, event_id):
    if event_id is None:
        return None
    return db.get(DocumentStatusHistory, event_id)


def _current_change_source(db: Session, document: Document) -> str | None:
    event = _current_event(db, document.status_provenance_id)
    if event is None or event.document_id != document.id:
        return None
    return event.change_source


def _current_reference(db: Session, event_id, field: str):
    event = _current_event(db, event_id)
    if event is None:
        return None
    return getattr(event, field)


def _current_metadata(db: Session, event_id):
    event = _current_event(db, event_id)
    return dict(event.metadata_json or {}) if event is not None else {}
