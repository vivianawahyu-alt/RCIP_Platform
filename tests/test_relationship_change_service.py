"""G7.2 tahap 2: lifecycle service retraction/correction."""
import threading
import uuid

import pytest
from sqlalchemy import func, select

from app.corpus import relationship_change as svc
from app.corpus.models import Document, Relationship, RelationshipChangeRequest as Req
from app.platform.models import Approval, AppUser, AuditEvent
from app.shared.database import SessionLocal
from app.shared.errors import AppError
from tests.conftest import login
from tests.test_relationship_validation import C, _id, _pair, _propose


@pytest.fixture()
def users(db):
    return {u.username: u for u in db.scalars(select(AppUser))}


def _confirmed(client, db, kind="REFERS_TO"):
    a, src, tgt, cite, tcite = _pair(client)
    rid = _id(_propose(client, a, src, tgt, cite, kind))
    r = client.post(f"{C}/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert r.status_code == 200, r.text
    return {"rel": db.get(Relationship, uuid.UUID(rid)), "src": src, "tgt": tgt, "cite": cite, "tcite": tcite}


def _create(db, user, rel, kind="RETRACTION", values=None, key=None, reason="Keliru"):
    return svc.create_change_request(db, user, relationship_id=rel.id, request_type=kind, reason=reason,
                                     idempotency_key=key or uuid.uuid4(), proposed_values=values)


def _fails(code, fn, *args, **kwargs):
    with pytest.raises(AppError) as err:
        fn(*args, **kwargs)
    assert err.value.code == code, err.value
    return err.value


def _as(user, *roles):
    """Salinan lepas-session untuk menguji pengguna multi-role tanpa mengubah akun demo."""
    return AppUser(id=user.id, username=user.username, role=roles[0], roles=list(roles))


def _count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where))


def _fresh(db, model, ident):
    db.rollback()
    return db.get(model, ident, populate_existing=True)


def _doc_status(db, doc_id):
    return _fresh(db, Document, uuid.UUID(doc_id)).status


# ---------- retraction ----------
def test_retraction_keeps_history_and_records_approval(client, db, users):
    c = _confirmed(client, db)
    rel, status = c["rel"], _doc_status(db, c["tgt"])
    req = _create(db, users["analyst"], rel)
    assert req.state == "PROPOSED" and _fresh(db, Relationship, rel.id).state == "CONFIRMED"

    req = svc.approve_change_request(db, users["manager"], req.id)
    assert req.state == "APPROVED" and req.result_relationship_id is None
    assert _fresh(db, Relationship, rel.id).state == "RETRACTED"
    ap = db.get(Approval, req.approval_id)
    assert (ap.object_id, ap.maker_id, ap.checker_id, ap.outcome) == (
        req.id, users["analyst"].id, users["manager"].id, "APPROVED")
    assert ap.object_state_snapshot["relationship"]["state"] == "CONFIRMED"
    assert _count(db, AuditEvent, AuditEvent.object_id == rel.id, AuditEvent.action == "RELATIONSHIP_RETRACTED") == 1
    assert _doc_status(db, c["tgt"]) == status
    # setelah dicabut tidak boleh diajukan lagi
    _fails("INVALID_STATE", _create, db, users["analyst"], rel)


def test_only_confirmed_relationship_and_reason_required(client, db, users):
    a, src, tgt, cite, _ = _pair(client)
    proposed = db.get(Relationship, uuid.UUID(_id(_propose(client, a, src, tgt, cite))))
    _fails("INVALID_STATE", _create, db, users["analyst"], proposed)
    c = _confirmed(client, db)
    _fails(_reason_code(), _create, db, users["analyst"], c["rel"], reason="  ")
    _fails("BAD_PROPOSED_VALUES", _create, db, users["analyst"], c["rel"], values={"note": "x"})


def _reason_code():
    from app.compliance.common import require_text
    with pytest.raises(AppError) as err:
        require_text("  ", "reason")
    return err.value.code


# ---------- correction ----------
def test_correction_creates_linked_relationship(client, db, users):
    c = _confirmed(client, db)
    rel = c["rel"]
    old = (rel.relation_type, rel.note, rel.proposed_by, rel.confirmed_by)
    req = _create(db, users["analyst"], rel, "CORRECTION", {"relation_type": "IMPLEMENTS", "note": "diperbaiki"})
    req = svc.approve_change_request(db, users["manager"], req.id)

    original = _fresh(db, Relationship, rel.id)
    new = db.get(Relationship, req.result_relationship_id)
    assert original.state == "SUPERSEDED_BY_CORRECTION"
    assert (original.relation_type, original.note, original.proposed_by, original.confirmed_by) == old
    assert (new.state, new.corrects_relationship_id, new.relation_type, new.note) == (
        "CONFIRMED", rel.id, "IMPLEMENTS", "diperbaiki")
    assert (new.source_document_id, new.target_document_id, new.citing_provision_version_id) == (
        original.source_document_id, original.target_document_id, original.citing_provision_version_id)
    assert (new.proposed_by, new.last_edited_by, new.confirmed_by) == (
        req.maker_id, req.last_editor_id, users["manager"].id)


def test_note_correction_of_status_changing_relationship_keeps_status(client, db, users):
    c = _confirmed(client, db, "AMENDS")
    req = _create(db, users["analyst"], c["rel"], "CORRECTION", {"note": "salah ketik"})
    assert svc.approve_change_request(db, users["manager"], req.id).state == "APPROVED"
    assert _doc_status(db, c["tgt"]) == "AMENDED"
    # provenance dipindahkan ke relasi hasil koreksi, sehingga pencabutannya dapat dibuktikan
    new = db.get(Relationship, req.result_relationship_id)
    again = _create(db, users["analyst"], new)
    assert svc.approve_change_request(db, users["manager"], again.id).state == "APPROVED"
    assert _doc_status(db, c["tgt"]) == "IN_FORCE"


@pytest.mark.parametrize("kind,values", [
    ("AMENDS", None),                              # retraction relasi penentu status
    ("AMENDS", {"relation_type": "REFERS_TO"}),    # koreksi yang menghapus efek status
    ("AMENDS", {"relation_type": "REVOKES"}),      # koreksi yang mengganti efek status
    ("REFERS_TO", {"relation_type": "AMENDS"}),    # koreksi yang menimbulkan efek status
])
def test_unproven_status_outcome_blocks_approval(client, db, users, kind, values):
    c = _confirmed(client, db, kind)
    db.get(Document, uuid.UUID(c["tgt"])).status_provenance_id = None  # data lama: tidak ada bukti asal status
    db.commit()
    status, rels = _doc_status(db, c["tgt"]), _count(db, Relationship)
    req = _create(db, users["analyst"], c["rel"], "CORRECTION" if values else "RETRACTION", values)
    err = _fails("STATUS_OUTCOME_UNPROVEN", svc.approve_change_request, db, users["manager"], req.id)
    assert err.status == 409
    req = _fresh(db, Req, req.id)
    assert req.state == "PROPOSED" and req.approval_id is None
    assert db.get(Relationship, c["rel"].id, populate_existing=True).state == "CONFIRMED"
    assert _count(db, Relationship) == rels and _doc_status(db, c["tgt"]) == status
    assert _count(db, AuditEvent, AuditEvent.object_id == req.id,
                  AuditEvent.action == "RELATIONSHIP_CHANGE_BLOCKED") == 1


def test_retraction_allowed_when_status_was_overridden_manually(client, db, users):
    c = _confirmed(client, db, "AMENDS")
    r = client.post(f"{C}/documents/{c['tgt']}/status", headers=login(client, "analyst"),
                    json={"status": "IN_FORCE", "justification": "Relasi keliru"})
    assert r.status_code == 200, r.text
    req = _create(db, users["analyst"], c["rel"])
    assert svc.approve_change_request(db, users["manager"], req.id).state == "APPROVED"
    assert _doc_status(db, c["tgt"]) == "IN_FORCE"


@pytest.mark.parametrize("values,code", [
    ({"target_document_id": str(uuid.uuid4())}, "FIELD_NOT_CORRECTABLE"),
    ({"relation_type": "BOGUS"}, "BAD_RELATION_TYPE"),
    ({"note": None}, "NO_CHANGES"),
    ({"relation_type": "PARTIALLY_REVOKES"}, "SCOPE_REQUIRED"),
])
def test_invalid_correction_rejected(client, db, users, values, code):
    c = _confirmed(client, db)
    _fails(code, _create, db, users["analyst"], c["rel"], "CORRECTION", values)


def test_correction_applies_citation_duplicate_and_status_rules(client, db, users):
    c = _confirmed(client, db)
    analyst = users["analyst"]
    _fails("CITATION_NOT_IN_SOURCE", _create, db, analyst, c["rel"], "CORRECTION",
           {"citing_provision_version_id": c["tcite"]})
    a = login(client, "analyst")
    other = _id(_propose(client, a, c["src"], c["tgt"], c["cite"], "IMPLEMENTS"))
    _fails("DUPLICATE_RELATION", _create, db, analyst, c["rel"], "CORRECTION", {"relation_type": "IMPLEMENTS"})
    assert client.delete(f"{C}/relationships/{other}", headers=a).status_code == 200
    db.get(Document, uuid.UUID(c["tgt"])).status = "REVOKED"
    db.commit()
    _fails("INVALID_STATUS_TRANSITION", _create, db, analyst, c["rel"], "CORRECTION", {"relation_type": "AMENDS"})


def test_approval_revalidates_against_current_data(client, db, users):
    c = _confirmed(client, db)
    req = _create(db, users["analyst"], c["rel"], "CORRECTION", {"relation_type": "IMPLEMENTS"})
    db.add(Relationship(source_document_id=c["rel"].source_document_id,
                        target_document_id=c["rel"].target_document_id, relation_type="IMPLEMENTS",
                        citing_provision_version_id=c["rel"].citing_provision_version_id, state="CONFIRMED"))
    db.commit()
    _fails("DUPLICATE_RELATION", svc.approve_change_request, db, users["manager"], req.id)


def test_correction_is_atomic(client, db, users, monkeypatch):
    c = _confirmed(client, db)
    req = _create(db, users["analyst"], c["rel"], "CORRECTION", {"note": "baru"})
    req_id, rels = req.id, _count(db, Relationship)

    def boom(*args, **kwargs):
        raise RuntimeError("gagal setelah relasi baru disimpan")

    # kegagalan pada langkah terakhir: relasi baru dan perubahan state sudah di-flush
    monkeypatch.setattr(svc, "audit", lambda s, actor, action, *a, **k:
                        boom() if action == "RELATIONSHIP_CHANGE_APPROVED" else None)
    with pytest.raises(RuntimeError):
        svc.approve_change_request(db, users["manager"], req_id)
    assert _fresh(db, Relationship, c["rel"].id).state == "CONFIRMED"
    assert db.get(Req, req_id, populate_existing=True).state == "PROPOSED"
    assert _count(db, Relationship) == rels
    assert _count(db, Approval, Approval.object_id == req_id) == 0


# ---------- lifecycle ----------
def test_revision_and_resubmission(client, db, users):
    c = _confirmed(client, db)
    analyst, legal, manager = users["analyst"], users["legal"], users["manager"]
    key = uuid.uuid4()
    req = _create(db, analyst, c["rel"], "CORRECTION", {"note": "v1"}, key=key)
    digest = req.request_hash
    svc.add_legal_note(db, legal, req.id, note="cek lagi")
    assert req.state == "PROPOSED" and req.last_editor_id == analyst.id
    _fails("INVALID_STATE", svc.resubmit_change_request, db, analyst, req.id)

    svc.request_revision(db, legal, req.id, note="perbaiki catatan")
    assert req.state == "REVISION_REQUESTED" and req.last_editor_id == analyst.id
    _fails("REVISION_PENDING", svc.approve_change_request, db, manager, req.id)
    _fails("REVISION_PENDING", svc.reject_change_request, db, manager, req.id, reason="x")
    svc.update_change_request(db, analyst, req.id, proposed_values={"note": "v2"})
    assert req.state == "REVISION_REQUESTED"
    svc.resubmit_change_request(db, analyst, req.id, reason="Sudah diperbaiki")
    assert (req.state, req.proposed_values, req.reason) == ("PROPOSED", {"note": "v2"}, "Sudah diperbaiki")
    assert (req.idempotency_key, req.request_hash) == (key, digest)
    # kiriman ulang payload awal tetap mengembalikan permintaan yang sama
    assert _create(db, analyst, c["rel"], "CORRECTION", {"note": "v1"}, key=key).id == req.id


def test_cancel_authorization_and_terminal_state(client, db, users):
    c = _confirmed(client, db)
    analyst, manager = users["analyst"], users["manager"]
    req = _create(db, analyst, c["rel"])
    _fails("FORBIDDEN", svc.cancel_change_request, db, manager, req.id, reason="x")
    _fails("OUT_OF_SCOPE", svc.cancel_change_request, db, _as(users["officer"], "REGULATORY_ANALYST"), req.id,
           reason="x")
    _fails(_reason_code(), svc.cancel_change_request, db, analyst, req.id, reason=" ")
    svc.cancel_change_request(db, analyst, req.id, reason="Tidak jadi")
    assert (req.state, req.cancel_reason) == ("CANCELLED", "Tidak jadi")
    assert _fresh(db, Relationship, c["rel"].id).state == "CONFIRMED"
    _assert_terminal(db, users, req.id)
    assert _create(db, analyst, c["rel"]).state == "PROPOSED"  # permintaan baru diperbolehkan


def _assert_terminal(db, users, request_id):
    analyst, legal, manager = users["analyst"], users["legal"], users["manager"]
    for fn, user, kwargs in [
        (svc.update_change_request, analyst, {"reason": "y"}), (svc.resubmit_change_request, analyst, {}),
        (svc.cancel_change_request, analyst, {"reason": "y"}), (svc.add_legal_note, legal, {"note": "y"}),
        (svc.request_revision, legal, {"note": "y"}), (svc.approve_change_request, manager, {}),
        (svc.reject_change_request, manager, {"reason": "y"}),
    ]:
        _fails("INVALID_STATE", fn, db, user, request_id, **kwargs)


def test_reject_records_approval_and_keeps_relationship(client, db, users):
    c = _confirmed(client, db, "AMENDS")
    req = _create(db, users["analyst"], c["rel"])
    _fails(_reason_code(), svc.reject_change_request, db, users["manager"], req.id, reason="")
    svc.reject_change_request(db, users["manager"], req.id, reason="Relasi sudah benar")
    ap = db.get(Approval, req.approval_id)
    assert (req.state, ap.outcome, ap.reason) == ("REJECTED", "REJECTED", "Relasi sudah benar")
    assert _fresh(db, Relationship, c["rel"].id).state == "CONFIRMED"
    _assert_terminal(db, users, req.id)


def test_rbac_and_maker_checker(client, db, users):
    c = _confirmed(client, db)
    analyst, legal, manager = users["analyst"], users["legal"], users["manager"]
    _fails("FORBIDDEN", _create, db, legal, c["rel"])
    _fails("FORBIDDEN", _create, db, manager, c["rel"])
    req = _create(db, analyst, c["rel"])
    _fails("FORBIDDEN", svc.update_change_request, db, legal, req.id, reason="y")
    _fails("FORBIDDEN", svc.request_revision, db, analyst, req.id, note="y")
    _fails("FORBIDDEN", svc.approve_change_request, db, analyst, req.id)
    both = _as(analyst, "REGULATORY_ANALYST", "COMPLIANCE_MANAGER")
    _fails("SOD_VIOLATION", svc.approve_change_request, db, both, req.id)
    _fails("SOD_VIOLATION", svc.reject_change_request, db, both, req.id, reason="y")
    db.rollback()
    # penyunting terakhir berbeda dari maker juga tidak boleh menjadi checker
    db.get(Req, req.id).last_editor_id = manager.id
    db.commit()
    _fails("SOD_VIOLATION", svc.approve_change_request, db, manager, req.id)


# ---------- idempotency & concurrency ----------
def test_idempotency(client, db, users):
    c, d = _confirmed(client, db), _confirmed(client, db)
    analyst, key = users["analyst"], uuid.uuid4()
    first = _create(db, analyst, c["rel"], key=key)
    assert _create(db, analyst, c["rel"], key=key, reason=" Keliru ").id == first.id
    assert _fails("IDEMPOTENCY_CONFLICT", _create, db, analyst, c["rel"], key=key, reason="lain").status == 409
    _fails("IDEMPOTENCY_CONFLICT", _create, db, analyst, d["rel"], key=key)
    _fails("OPEN_REQUEST_EXISTS", _create, db, analyst, c["rel"])
    svc.approve_change_request(db, users["manager"], first.id)
    replay = _create(db, analyst, c["rel"], key=key)
    assert replay.id == first.id and replay.state == "APPROVED"
    assert _count(db, Req, Req.relationship_id == c["rel"].id) == 1


def _together(calls):
    """Jalankan pemanggilan service bersamaan, masing-masing dengan session sendiri."""
    gate, results = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i, call):
        with SessionLocal() as s:
            gate.wait()
            try:
                results[i] = str(call(s).id)
            except AppError as e:
                results[i] = e.code

    threads = [threading.Thread(target=run, args=item) for item in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


def test_concurrent_requests(client, db, users):
    analyst = _as(users["analyst"], "REGULATORY_ANALYST")
    c, d, e = _confirmed(client, db), _confirmed(client, db), _confirmed(client, db)
    key = uuid.uuid4()
    same = _together([lambda s: _create(s, analyst, c["rel"], key=key)] * 2)
    assert same[0] == same[1]

    # key sama pada relasi berbeda (kunci pasangan berbeda): constraint database yang memutuskan
    key = uuid.uuid4()
    crossed = _together([lambda s: _create(s, analyst, d["rel"], key=key),
                         lambda s: _create(s, analyst, e["rel"], key=key)])
    assert crossed.count("IDEMPOTENCY_CONFLICT") == 1
    assert _count(db, Req, Req.idempotency_key == key) == 1

    manager = _as(users["manager"], "COMPLIANCE_MANAGER")
    req_id = uuid.UUID(same[0])
    decided = _together([lambda s: svc.approve_change_request(s, manager, req_id)] * 2)
    assert sorted(decided) == sorted([str(req_id), "INVALID_STATE"])
    assert _count(db, Approval, Approval.object_id == req_id) == 1
