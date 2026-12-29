"""G7.1 Document Status Provenance integration and constraint tests."""
import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.corpus.models import Document, DocumentStatusHistory, DocumentVersion
from app.corpus.status_provenance import record_document_status_change
from app.corpus import sync
from app.corpus.sync import _can_recalculate_document_status, _status_from_effective_date
from app.corpus import services
from tests.conftest import ORIGIN, RETRIEVED, P, login


def _create_document(client, headers):
    number = f"{uuid.uuid4().int % 9_000_000 + 1_000_000}/POJK.03/2026"
    response = client.post(f"{P}/corpus/documents", headers=headers,
                           json={"canonical_number": number, "title_id": f"G7.1 {number}"})
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def _publish(client, headers, document_id, *, effective_date=None):
    effective_date = effective_date or date.today()
    body = f"Dokumen G7.1 {uuid.uuid4().hex}\nPasal 1\nBank wajib melakukan pengujian berkala."
    response = client.post(
        f"{P}/corpus/documents/{document_id}/versions", headers=headers,
        files={"file": ("g71.txt", body.encode())},
        data={"effective_date": str(effective_date), "origin_url": ORIGIN, "retrieved_at": RETRIEVED},
    )
    assert response.status_code == 200, response.text
    version_id = response.json()["data"]["version_id"]
    published = client.post(f"{P}/corpus/versions/{version_id}/publish", headers=headers)
    assert published.status_code == 200, published.text
    return version_id


def _first_provision_version(client, headers, version_id):
    response = client.get(f"{P}/corpus/versions/{version_id}/provisions", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"][0]["provision_version_id"]


def test_publish_and_manual_override_form_provenance_chain(client, db):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    version_id = _publish(client, analyst, document_id)

    db.expire_all()
    document = db.get(Document, document_id)
    published_event = db.get(DocumentStatusHistory, document.status_provenance_id)
    assert published_event is not None
    assert published_event.change_source == "DATE"
    assert published_event.status_before == "DRAFT"
    assert published_event.status_after == "IN_FORCE"
    assert published_event.basis_after == "DATE"
    assert published_event.changed_by is not None
    assert published_event.changed_at is not None
    assert published_event.document_version_id == uuid.UUID(version_id)
    assert published_event.previous_event_id is None

    override = client.post(
        f"{P}/corpus/documents/{document_id}/status", headers=analyst,
        json={"status": "SUPERSEDED_WITH_TRANSITION", "justification": "Ada ketentuan pengganti",
              "transitional_note": "Ketentuan lama tetap berlaku selama masa transisi."},
    )
    assert override.status_code == 200, override.text

    db.expire_all()
    document = db.get(Document, document_id)
    override_event = db.get(DocumentStatusHistory, document.status_provenance_id)
    assert override_event.change_source == "MANUAL_OVERRIDE"
    assert override_event.previous_event_id == published_event.id
    assert override_event.status_before == "IN_FORCE"
    assert override_event.status_after == "SUPERSEDED_WITH_TRANSITION"
    assert override_event.basis_before == "DATE"
    assert override_event.basis_after == "MANUAL_OVERRIDE"
    assert override_event.status_changed_by_before is not None
    assert override_event.status_changed_at_before is not None
    assert override_event.changed_by is not None
    assert override_event.justification_after == "Ada ketentuan pengganti"
    assert override_event.transitional_note_after.startswith("Ketentuan lama")


def test_confirmed_relationship_records_linked_status_event(client, db):
    analyst, manager = login(client, "analyst"), login(client, "manager")
    target_id, source_id = _create_document(client, analyst), _create_document(client, analyst)
    _publish(client, analyst, target_id)
    source_version = _publish(client, analyst, source_id)
    source_provision = _first_provision_version(client, analyst, source_version)
    proposal = client.post(
        f"{P}/corpus/relationships", headers=analyst,
        json={"source_document_id": source_id, "target_document_id": target_id,
              "relation_type": "REVOKES", "citing_provision_version_id": source_provision},
    )
    assert proposal.status_code == 200, proposal.text
    relationship_id = proposal.json()["data"]["id"]
    confirmed = client.post(f"{P}/corpus/relationships/{relationship_id}/confirm", headers=manager)
    assert confirmed.status_code == 200, confirmed.text

    db.expire_all()
    target = db.get(Document, target_id)
    event = db.get(DocumentStatusHistory, target.status_provenance_id)
    assert event.change_source == "RELATIONSHIP"
    assert event.relationship_id == uuid.UUID(relationship_id)
    assert event.status_before == "IN_FORCE"
    assert event.status_after == "REVOKED"
    assert event.basis_after == "RELATIONSHIP"
    assert event.previous_event_id is not None


def test_withdrawal_records_provenance_when_all_published_versions_are_withdrawn(client, db):
    analyst, manager = login(client, "analyst"), login(client, "manager")
    document_id = _create_document(client, analyst)
    version_id = _publish(client, analyst, document_id)
    request = client.post(f"{P}/corpus/versions/{version_id}/withdraw", headers=analyst,
                          json={"reason": "Dokumen sumber resmi menarik publikasi ini."})
    assert request.status_code == 200, request.text
    withdrawal_id = request.json()["data"]["withdrawal"]["id"]
    decision = client.post(f"{P}/corpus/withdrawals/{withdrawal_id}/decision", headers=manager,
                           json={"outcome": "APPROVED"})
    assert decision.status_code == 200, decision.text

    db.expire_all()
    document = db.get(Document, document_id)
    event = db.get(DocumentStatusHistory, document.status_provenance_id)
    assert document.status == "UNKNOWN"
    assert event.change_source == "WITHDRAWAL"
    assert event.status_before == "IN_FORCE" and event.status_after == "UNKNOWN"
    assert event.basis_after is None
    assert event.document_version_id == uuid.UUID(version_id)
    assert event.metadata_json["withdrawal_id"] == withdrawal_id


def test_automatic_activation_appends_date_event(client, db, monkeypatch):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    version_id = _publish(
        client,
        analyst,
        document_id,
        effective_date=date.today() + timedelta(days=5),
    )

    db.expire_all()
    document = db.get(Document, document_id)
    first_event_id = document.status_provenance_id

    # Simulasikan tanggal sekarang sudah melewati effective_date.
    actual_today = date.today()

    class FutureDate(date):
        @classmethod
        def today(cls):
            return actual_today + timedelta(days=6)

    monkeypatch.setattr(services, "date", FutureDate)

    activated = services.activate_due_documents(db)
    assert document_id in activated

    db.flush()
    db.expire_all()

    document = db.get(Document, document_id)
    event = db.get(DocumentStatusHistory, document.status_provenance_id)

    assert document.status == "IN_FORCE"
    assert event.change_source == "DATE"
    assert event.previous_event_id == first_event_id
    assert event.document_version_id == uuid.UUID(version_id)
    assert event.metadata_json["trigger"] == "AUTOMATIC_ACTIVATION"


def test_same_status_with_different_cause_creates_event_and_exact_repeat_is_noop(client, db):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    version_id = _publish(client, analyst, document_id)
    db.expire_all()
    document = db.get(Document, document_id)
    first_id = document.status_provenance_id

    event = record_document_status_change(
        db, document, status_after="IN_FORCE", change_source="SYNC", changed_by=None,
        basis_after="DATE", justification_after=None, transitional_note_after=None,
        document_version_id=uuid.UUID(version_id),
        metadata={"sync_reason": "PUBLISHED_VERSION_EFFECTIVITY"},
    )
    assert event is not None
    assert event.status_before == event.status_after == "IN_FORCE"
    assert event.previous_event_id == first_id
    assert document.status_provenance_id == event.id

    duplicate = record_document_status_change(
        db, document, status_after="IN_FORCE", change_source="SYNC", changed_by=None,
        basis_after="DATE", justification_after=None, transitional_note_after=None,
        document_version_id=uuid.UUID(version_id),
        metadata={"sync_reason": "PUBLISHED_VERSION_EFFECTIVITY"},
    )
    assert duplicate is None


def test_automatic_activation_does_not_override_manual_status(client, db):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    _publish(client, analyst, document_id)
    override = client.post(
        f"{P}/corpus/documents/{document_id}/status", headers=analyst,
        json={"status": "NOT_YET_IN_FORCE", "justification": "Penetapan manual menunda pemberlakuan."},
    )
    assert override.status_code == 200, override.text
    activated = services.activate_due_documents(db)
    assert document_id not in activated
    db.expire_all()
    document = db.get(Document, document_id)
    assert document.status == "NOT_YET_IN_FORCE"
    assert document.status_basis == "MANUAL_OVERRIDE"


def test_sync_guard_protects_relationship_manual_withdrawal_and_legacy_null():
    doc = SimpleNamespace(id="doc-1", status_basis="RELATIONSHIP")
    assert not _can_recalculate_document_status(doc, None, created_here=False)

    doc.status_basis = "MANUAL_OVERRIDE"
    assert not _can_recalculate_document_status(doc, None, created_here=False)

    doc.status_basis = None
    withdrawal = SimpleNamespace(document_id="doc-1", change_source="WITHDRAWAL", basis_after=None,
                                 metadata_json={})
    assert not _can_recalculate_document_status(doc, withdrawal, created_here=False)

    legacy_without_event = SimpleNamespace(document_id="doc-1", change_source="DATE", basis_after="DATE",
                                            metadata_json={})
    assert not _can_recalculate_document_status(doc, None, created_here=False)
    assert _can_recalculate_document_status(doc, None, created_here=True)
    assert not _can_recalculate_document_status(doc, legacy_without_event, created_here=False)

    date_event = SimpleNamespace(document_id="doc-1", change_source="DATE", basis_after="DATE", metadata_json={})
    assert not _can_recalculate_document_status(doc, date_event, created_here=False)
    doc.status_basis = "DATE"
    assert _can_recalculate_document_status(doc, date_event, created_here=False)
    withdrawal_sync = SimpleNamespace(document_id="doc-1", change_source="SYNC", basis_after=None,
                                      metadata_json={"protected_origin": "WITHDRAWAL"})
    assert not _can_recalculate_document_status(doc, withdrawal_sync, created_here=False)


def test_sync_does_not_overwrite_manual_override(client, db, monkeypatch, tmp_path):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    _publish(client, analyst, document_id)
    override = client.post(
        f"{P}/corpus/documents/{document_id}/status", headers=analyst,
        json={"status": "SUPERSEDED_WITH_TRANSITION", "justification": "Keputusan manual tetap berlaku.",
              "transitional_note": "Ketentuan lama berlaku selama transisi."},
    )
    assert override.status_code == 200, override.text
    db.expire_all()
    document = db.get(Document, document_id)
    current_pointer = document.status_provenance_id
    metadata = {"id": document_id, "canonical_number": document.canonical_number,
                "instrument_type": document.instrument_type, "labels": []}
    monkeypatch.setattr(sync, "_read", lambda _path: metadata)
    stats = {"peringatan": [], "dokumen_baru": 0, "dokumen_diperbarui": 0,
             "versi_baru": 0, "versi_diperbarui": 0, "versi_dihapus": 0}
    sync._import_document(db, tmp_path / "sync-manual", stats)
    db.expire_all()
    document = db.get(Document, document_id)
    assert document.status == "SUPERSEDED_WITH_TRANSITION"
    assert document.status_provenance_id == current_pointer
    assert any("provenance" in warning for warning in stats["peringatan"])


def test_sync_effectivity_uses_version_effective_date_not_published_flag():
    assert _status_from_effective_date(date.today() + timedelta(days=1)) == "NOT_YET_IN_FORCE"
    assert _status_from_effective_date(date.today() - timedelta(days=1)) == "IN_FORCE"


def test_legacy_document_remains_readable_with_null_provenance(client, db):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    db.expire_all()
    document = db.get(Document, document_id)
    assert document.status_provenance_id is None
    response = client.get(f"{P}/corpus/documents/{document_id}", headers=analyst)
    assert response.status_code == 200, response.text


def test_history_composite_foreign_keys_reject_cross_document_chain(client, db):
    analyst = login(client, "analyst")
    first_id, second_id = _create_document(client, analyst), _create_document(client, analyst)
    first_version = _publish(client, analyst, first_id)
    second_version = _publish(client, analyst, second_id)
    db.expire_all()
    first_doc, second_doc = db.get(Document, first_id), db.get(Document, second_id)
    first_event = db.get(DocumentStatusHistory, first_doc.status_provenance_id)

    invalid = DocumentStatusHistory(
        document_id=second_doc.id, previous_event_id=first_event.id,
        document_version_id=uuid.UUID(second_version), change_source="DATE",
        status_before="IN_FORCE", status_after="IN_FORCE", basis_before="DATE", basis_after="DATE",
        metadata_json={"test": "cross-document-chain"},
    )
    db.add(invalid)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()

    db.expire_all()
    second_doc = db.get(Document, second_id)
    second_doc.status_provenance_id = first_event.id
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_status_history_is_append_only(client, db):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    _publish(client, analyst, document_id)
    db.expire_all()
    document = db.get(Document, document_id)
    event = db.get(DocumentStatusHistory, document.status_provenance_id)
    event.status_after = "UNKNOWN"
    with pytest.raises(DBAPIError):
        db.flush()
    db.rollback()


def test_status_history_and_document_pointer_rollback_together(client, db):
    analyst = login(client, "analyst")
    document_id = _create_document(client, analyst)
    version_id = _publish(client, analyst, document_id)
    db.expire_all()
    document = db.get(Document, document_id)
    original_pointer = document.status_provenance_id

    class AbortNested(Exception):
        pass

    with pytest.raises(AbortNested):
        with db.begin_nested():
            record_document_status_change(
                db, document, status_after="UNKNOWN", change_source="MANUAL_OVERRIDE", changed_by=None,
                basis_after="MANUAL_OVERRIDE", justification_after="rollback test", transitional_note_after=None,
                document_version_id=uuid.UUID(version_id), metadata={"test": "rollback"},
            )
            raise AbortNested()

    db.expire_all()
    document = db.get(Document, document_id)
    assert document.status == "IN_FORCE"
    assert document.status_provenance_id == original_pointer
    assert db.scalar(select(DocumentStatusHistory.id).where(
        DocumentStatusHistory.document_id == document.id,
        DocumentStatusHistory.justification_after == "rollback test")) is None
