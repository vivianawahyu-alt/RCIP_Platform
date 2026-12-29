"""G7.2 tahap 4: dampak retraction/correction pada Document.status dan rantai provenance."""
import threading
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.corpus import relationship_change as svc
from app.corpus import status_consequence, sync
from app.corpus.models import Document, DocumentStatusHistory as History, Relationship
from app.corpus.models import RelationshipChangeRequest as Req
from app.platform.models import Approval, AppUser, AuditEvent
from app.shared.database import SessionLocal
from app.shared.errors import AppError
from tests.conftest import ORIGIN, P, RETRIEVED, login
from tests.test_relationship_validation import C, _id


@pytest.fixture()
def users(db):
    return {u.username: u for u in db.scalars(select(AppUser))}


@pytest.fixture()
def h(client):
    return {n: login(client, n) for n in ("analyst", "manager")}


# ---------- penyusun skenario ----------
def _new_version(client, h, doc_id, effective=None):
    """Unggah dan terbitkan versi; kembalikan provision_version pertama."""
    r = client.post(f"{P}/corpus/documents/{doc_id}/versions", headers=h["analyst"],
                    files={"file": ("v.txt", f"Pasal 1\nKetentuan {uuid.uuid4().hex}.".encode())},
                    data={"effective_date": str(effective or date.today()), "origin_url": ORIGIN,
                          "retrieved_at": RETRIEVED})
    assert r.status_code == 200, r.text
    vid = r.json()["data"]["version_id"]
    assert client.post(f"{P}/corpus/versions/{vid}/publish", headers=h["analyst"]).status_code == 200
    provisions = client.get(f"{P}/corpus/versions/{vid}/provisions", headers=h["analyst"]).json()["data"]
    return vid, provisions[0]["provision_version_id"]


def _new_document(client, h):
    number = f"{uuid.uuid4().int % 9_000_000 + 1_000_000}/POJK.04/2026"
    return client.post(f"{P}/corpus/documents", headers=h["analyst"],
                       json={"canonical_number": number, "title_id": f"Uji {number}"}).json()["data"]["id"]


def _target(client, h, effective=None):
    doc = _new_document(client, h)
    vid, pv = _new_version(client, h, doc, effective)
    return {"id": doc, "vid": vid, "pv": pv}


def _relate(client, h, target, kind):
    """Relasi CONFIRMED dari dokumen sumber baru ke target."""
    source = _new_document(client, h)
    _, cite = _new_version(client, h, source)
    body = {"source_document_id": source, "target_document_id": target["id"], "relation_type": kind,
            "citing_provision_version_id": cite}
    if kind == "PARTIALLY_REVOKES":
        body["affected_provision_version_ids"] = [target["pv"]]
    rid = _id(client.post(f"{C}/relationships", headers=h["analyst"], json=body))
    r = client.post(f"{C}/relationships/{rid}/confirm", headers=h["manager"])
    assert r.status_code == 200, r.text
    return uuid.UUID(rid)


def _request(db, users, rid, values=None):
    db.rollback()
    return svc.create_change_request(
        db, users["analyst"], relationship_id=rid, request_type="CORRECTION" if values else "RETRACTION",
        reason="Keliru", idempotency_key=uuid.uuid4(), proposed_values=values)


def _approve(db, users, rid, values=None):
    return svc.approve_change_request(db, users["manager"], _request(db, users, rid, values).id)


def _blocked(db, users, target, rid, values=None):
    """Keputusan ditolak dan tidak ada satu pun perubahan."""
    req_id = _request(db, users, rid, values).id
    before = _state(db, target)
    with pytest.raises(AppError) as err:
        svc.approve_change_request(db, users["manager"], req_id)
    assert (err.value.status, err.value.code) == (409, "STATUS_OUTCOME_UNPROVEN")
    assert _state(db, target) == before
    assert db.get(Relationship, rid, populate_existing=True).state == "CONFIRMED"
    assert db.get(Req, req_id, populate_existing=True).state == "PROPOSED"
    assert db.scalar(select(func.count()).select_from(Approval).where(Approval.object_id == req_id)) == 0
    return err.value


def _doc(db, target):
    db.rollback()
    return db.get(Document, uuid.UUID(target["id"]), populate_existing=True)


def _history(db, target):
    """Seluruh isi kolom tiap event, untuk membuktikan riwayat lama tidak berubah."""
    db.rollback()
    rows = db.execute(select(History.__table__).where(History.document_id == uuid.UUID(target["id"]))).all()
    return {row.id: tuple(row) for row in rows}


def _state(db, target):
    d = _doc(db, target)
    return d.status, d.status_basis, d.status_provenance_id, len(_history(db, target))


def _event(db, target):
    doc = _doc(db, target)
    event = db.get(History, doc.status_provenance_id)
    assert (event.status_after, event.basis_after) == (doc.status, doc.status_basis)  # pointer selalu cocok
    return event


def _assert_appended(db, target, before_history, before_pointer):
    """Tepat satu event baru, tersambung ke pointer lama; event lama identik."""
    after = _history(db, target)
    assert {k: after[k] for k in before_history} == before_history
    assert len(after) == len(before_history) + 1
    event = _event(db, target)
    assert event.id not in before_history and event.previous_event_id == before_pointer
    return event


def _apply_and_get_event(db, users, target, rid, values=None):
    history, pointer = _history(db, target), _doc(db, target).status_provenance_id
    req = _approve(db, users, rid, values)
    event = _assert_appended(db, target, history, pointer)
    assert event.metadata_json["change_request_id"] == str(req.id)
    assert event.changed_by == users["manager"].id
    return req, event


def _apply_without_event(db, users, target, rid, values=None):
    before = _state(db, target)
    assert _approve(db, users, rid, values).state == "APPROVED"
    assert _state(db, target) == before


def _override(client, h, target, status, why="Keputusan manual"):
    r = client.post(f"{C}/documents/{target['id']}/status", headers=h["analyst"],
                    json={"status": status, "justification": why})
    assert r.status_code == 200, r.text


# ---------- retraction ----------
@pytest.mark.parametrize("kind", ["AMENDS", "REVOKES", "PARTIALLY_REVOKES", "SUPERSEDES"])
def test_retraction_of_only_basis_restores_date_status(client, db, users, h, kind):
    t = _target(client, h)
    rid = _relate(client, h, t, kind)
    _, event = _apply_and_get_event(db, users, t, rid)
    assert (event.change_source, event.status_after, event.basis_after) == ("RESTORE", "IN_FORCE", "DATE")
    assert event.relationship_id == rid and str(event.document_version_id) == t["vid"]
    assert sync._can_recalculate_document_status(_doc(db, t), event, created_here=False)


def test_non_status_relationship_never_touches_status(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "REFERS_TO")
    _apply_without_event(db, users, t, rid)


def test_retraction_of_non_basis_relationship_keeps_status(client, db, users, h):
    t = _target(client, h)
    partial = _relate(client, h, t, "PARTIALLY_REVOKES")
    _relate(client, h, t, "AMENDS")  # status sekarang berasal dari AMENDS
    _apply_without_event(db, users, t, partial)
    assert _doc(db, t).status == "AMENDED"


def test_retraction_falls_back_to_other_active_relationship(client, db, users, h):
    t = _target(client, h)
    first = _relate(client, h, t, "AMENDS")
    revokes = _relate(client, h, t, "REVOKES")
    _, event = _apply_and_get_event(db, users, t, revokes)
    assert (event.status_after, event.change_source, event.relationship_id) == ("AMENDED", "RELATIONSHIP", first)


def test_same_type_sources_keep_status_and_move_pointer_then_restore(client, db, users, h):
    t = _target(client, h)
    first, second = _relate(client, h, t, "AMENDS"), _relate(client, h, t, "AMENDS")
    _, event = _apply_and_get_event(db, users, t, second)
    assert (event.status_after, event.relationship_id) == ("AMENDED", first)
    _, event = _apply_and_get_event(db, users, t, first)  # sumber terakhir: kembali ke status tanggal
    assert (event.status_after, event.change_source) == ("IN_FORCE", "RESTORE")


def test_conflicting_relationships_block_without_choosing(client, db, users, h):
    t = _target(client, h)
    _relate(client, h, t, "AMENDS")
    _relate(client, h, t, "PARTIALLY_REVOKES")
    revokes = _relate(client, h, t, "REVOKES")
    err = _blocked(db, users, t, revokes)
    assert "bertentangan" in err.message
    assert db.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.action == "RELATIONSHIP_CHANGE_BLOCKED",
        AuditEvent.after_state["relationship_id"].astext == str(revokes))) == 1


# ---------- correction ----------
def test_note_correction_moves_pointer_to_new_relationship(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    req, event = _apply_and_get_event(db, users, t, rid, {"note": "salah ketik"})
    assert (event.status_before, event.status_after) == ("AMENDED", "AMENDED")
    assert event.relationship_id == req.result_relationship_id
    assert event.metadata_json["replaced_relationship_id"] == str(rid)
    # pencabutan hasil koreksi tetap dapat dibuktikan
    assert _apply_and_get_event(db, users, t, req.result_relationship_id)[1].status_after == "IN_FORCE"


@pytest.mark.parametrize("old,new,expected", [
    ("REVOKES", "AMENDS", "AMENDED"),   # target REVOKED oleh relasi ini sendiri tidak menghalangi
    ("AMENDS", "REVOKES", "REVOKED"),
    ("SUPERSEDES", "REVOKES", "REVOKED"),
])
def test_correction_changes_status_consequence(client, db, users, h, old, new, expected):
    t = _target(client, h)
    rid = _relate(client, h, t, old)
    req, event = _apply_and_get_event(db, users, t, rid, {"relation_type": new})
    assert (event.status_after, event.basis_after, event.change_source) == (expected, "RELATIONSHIP", "RELATIONSHIP")
    assert event.relationship_id == req.result_relationship_id
    original = db.get(Relationship, rid, populate_existing=True)
    result = db.get(Relationship, req.result_relationship_id, populate_existing=True)
    assert (original.state, result.state, result.corrects_relationship_id) == (
        "SUPERSEDED_BY_CORRECTION", "CONFIRMED", rid)


def test_correction_removing_effect_restores_date_status(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    req, event = _apply_and_get_event(db, users, t, rid, {"relation_type": "REFERS_TO"})
    assert (event.status_after, event.change_source, event.relationship_id) == ("IN_FORCE", "RESTORE", rid)
    _apply_without_event(db, users, t, req.result_relationship_id)


def test_correction_adding_effect_applies_it(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "REFERS_TO")
    req, event = _apply_and_get_event(db, users, t, rid, {"relation_type": "AMENDS"})
    assert (event.status_after, event.relationship_id) == ("AMENDED", req.result_relationship_id)


def test_correction_conflicting_with_other_source_is_blocked(client, db, users, h):
    t = _target(client, h)
    refers = _relate(client, h, t, "REFERS_TO")
    _relate(client, h, t, "PARTIALLY_REVOKES")
    _blocked(db, users, t, refers, {"relation_type": "AMENDS"})


def test_correction_of_basis_conflicting_with_remaining_source_is_blocked(client, db, users, h):
    t = _target(client, h)
    _relate(client, h, t, "AMENDS")
    second = _relate(client, h, t, "AMENDS")
    _blocked(db, users, t, second, {"relation_type": "REVOKES"})


# ---------- sumber status lain ----------
def test_manual_override_before_relationship_is_restored(client, db, users, h):
    t = _target(client, h)
    _override(client, h, t, "AMENDED", "Penetapan analis")
    rid = _relate(client, h, t, "PARTIALLY_REVOKES")
    _, event = _apply_and_get_event(db, users, t, rid)
    assert (event.status_after, event.basis_after, event.justification_after) == (
        "AMENDED", "MANUAL_OVERRIDE", "Penetapan analis")


@pytest.mark.parametrize("values", [None, {"relation_type": "REVOKES"}, {"relation_type": "REFERS_TO"}])
def test_manual_override_after_relationship_is_never_overwritten(client, db, users, h, values):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    _override(client, h, t, "IN_FORCE")
    _apply_without_event(db, users, t, rid, values)
    assert (_doc(db, t).status, _doc(db, t).status_basis) == ("IN_FORCE", "MANUAL_OVERRIDE")


def test_restore_recomputes_date_status(client, db, users, h, monkeypatch):
    future = date.today() + timedelta(days=30)
    t, later = _target(client, h, future), _target(client, h, future)
    still_future, due = _relate(client, h, t, "AMENDS"), _relate(client, h, later, "AMENDS")
    assert _apply_and_get_event(db, users, t, still_future)[1].status_after == "NOT_YET_IN_FORCE"

    class Later(date):
        @classmethod
        def today(cls):
            return future

    # tanggal berlaku terlewati selagi status tertutup relasi: jangan memulihkan nilai lama mentah-mentah
    monkeypatch.setattr(sync, "date", Later)
    assert _apply_and_get_event(db, users, later, due)[1].status_after == "IN_FORCE"


def test_publication_after_relationship_is_preserved(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    _new_version(client, h, t["id"])
    _apply_without_event(db, users, t, rid)
    assert (_doc(db, t).status, _doc(db, t).status_basis) == ("IN_FORCE", "DATE")


def test_unordered_older_relationship_blocks_restore(client, db, users, h):
    t = _target(client, h)
    _relate(client, h, t, "AMENDS")
    _new_version(client, h, t["id"])  # dasar tanggal baru; relasi lama masih CONFIRMED
    newer = _relate(client, h, t, "AMENDS")
    _blocked(db, users, t, newer)


def test_withdrawal_status_is_preserved(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    r = client.post(f"{P}/corpus/versions/{t['vid']}/withdraw", headers=h["analyst"], json={"reason": "Ditarik"})
    assert r.status_code == 200, r.text
    wid = r.json()["data"]["withdrawal"]["id"]
    assert client.post(f"{P}/corpus/withdrawals/{wid}/decision", headers=h["manager"],
                       json={"outcome": "APPROVED"}).status_code == 200
    _apply_without_event(db, users, t, rid)
    assert _event(db, t).change_source == "WITHDRAWAL"


def test_withdrawn_baseline_is_not_restored(client, db, users, h):
    t = _target(client, h)
    r = client.post(f"{P}/corpus/versions/{t['vid']}/withdraw", headers=h["analyst"], json={"reason": "Ditarik"})
    wid = r.json()["data"]["withdrawal"]["id"]
    assert client.post(f"{P}/corpus/withdrawals/{wid}/decision", headers=h["manager"],
                       json={"outcome": "APPROVED"}).status_code == 200
    rid = _relate(client, h, t, "AMENDS")
    _blocked(db, users, t, rid)
    assert _doc(db, t).status == "AMENDED"


@pytest.mark.parametrize("damage", ["legacy_null", "untracked_write"])
@pytest.mark.parametrize("values", [None, {"relation_type": "REVOKES"}])
def test_missing_or_inconsistent_provenance_blocks(client, db, users, h, damage, values):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    doc = _doc(db, t)
    if damage == "legacy_null":
        doc.status_provenance_id = None
    else:
        doc.status = "PARTIALLY_REVOKED"  # perubahan di luar helper provenance
    db.commit()
    _blocked(db, users, t, rid, values)


def test_legacy_note_correction_does_not_invent_provenance(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    _doc(db, t).status_provenance_id = None
    db.commit()
    _apply_without_event(db, users, t, rid, {"note": "salah ketik"})


def test_blocked_request_is_approvable_after_manual_status_decision(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    _doc(db, t).status_provenance_id = None
    db.commit()
    req_id = _request(db, users, rid).id
    with pytest.raises(AppError):
        svc.approve_change_request(db, users["manager"], req_id)
    _override(client, h, t, "IN_FORCE", "Rekonsiliasi manual")
    before = _state(db, t)
    assert svc.approve_change_request(db, users["manager"], req_id).state == "APPROVED"
    assert _state(db, t) == before


def test_broken_chain_blocks(client, db, users, h):
    t = _target(client, h)
    _relate(client, h, t, "AMENDS")
    doc = _doc(db, t)
    doc.status = "IN_FORCE"  # ditulis tanpa event, lalu dikonfirmasi relasi lain
    db.commit()
    second = _relate(client, h, t, "AMENDS")
    assert "terputus" in _blocked(db, users, t, second).message


# ---------- atomicity, idempotency, concurrency ----------
@pytest.mark.parametrize("values", [None, {"relation_type": "REVOKES"}])
@pytest.mark.parametrize("fail_point", ["record", "after_record"])
def test_provenance_failure_rolls_back_everything(client, db, users, h, monkeypatch, values, fail_point):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    req_id = _request(db, users, rid, values).id
    relationships = db.scalar(select(func.count()).select_from(Relationship))
    before, history = _state(db, t), _history(db, t)

    def boom(*args, **kwargs):
        raise RuntimeError("gagal")

    name = "record_document_status_change" if fail_point == "record" else "audit"  # audit: sesudah event ditulis
    monkeypatch.setattr(status_consequence, name, boom)
    with pytest.raises(RuntimeError):
        svc.approve_change_request(db, users["manager"], req_id)
    assert _state(db, t) == before and _history(db, t) == history
    assert db.get(Relationship, rid, populate_existing=True).state == "CONFIRMED"
    assert db.get(Req, req_id, populate_existing=True).state == "PROPOSED"
    assert db.scalar(select(func.count()).select_from(Relationship)) == relationships
    assert db.scalar(select(func.count()).select_from(Approval).where(Approval.object_id == req_id)) == 0


def test_repeat_decision_adds_no_event_and_approval_records_prior_status(client, db, users, h):
    t = _target(client, h)
    rid = _relate(client, h, t, "AMENDS")
    pointer = _doc(db, t).status_provenance_id
    req = _approve(db, users, rid)
    snapshot = db.get(Approval, req.approval_id).object_state_snapshot["target_document"]
    assert snapshot == {"status": "AMENDED", "status_basis": "RELATIONSHIP", "status_provenance_id": str(pointer)}
    before = _state(db, t)
    with pytest.raises(AppError) as err:
        svc.approve_change_request(db, users["manager"], req.id)
    assert err.value.code == "INVALID_STATE" and _state(db, t) == before


def test_concurrent_retractions_on_same_target(client, db, users, h):
    """Dua sumber berbeda (kunci pasangan berbeda): kunci dokumen target harus membuat hasilnya konsisten."""
    for _ in range(3):
        t = _target(client, h)
        rids = [_relate(client, h, t, "AMENDS"), _relate(client, h, t, "AMENDS")]
        ids = [_request(db, users, rid).id for rid in rids]
        manager = AppUser(id=users["manager"].id, role="COMPLIANCE_MANAGER", roles=["COMPLIANCE_MANAGER"])
        db.rollback()
        gate, errors = threading.Barrier(2), []

        def run(req_id):
            with SessionLocal() as s:
                gate.wait()
                try:
                    svc.approve_change_request(s, manager, req_id)
                except Exception as e:  # noqa: BLE001
                    errors.append(e)

        threads = [threading.Thread(target=run, args=(i,)) for i in ids]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        assert not errors
        assert (_doc(db, t).status, _event(db, t).change_source) == ("IN_FORCE", "RESTORE")


def test_effect_map_matches_status_changing_types():
    from app.corpus.review import STATUS_CHANGING
    assert set(status_consequence.EFFECT) == STATUS_CHANGING
