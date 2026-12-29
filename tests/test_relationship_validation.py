"""Validasi relasi konsisten di usul, ubah, ajukan ulang, dan konfirmasi (temuan G2-G4)."""
import threading
import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.corpus.models import Document, Relationship
from app.platform.models import AppUser, Approval, AuditEvent
from app.main import app
from tests.conftest import P, login
from tests.test_amendment_preview import _publish

C = f"{P}/corpus"


def _pair(client):
    a = login(client, "analyst")
    tag = uuid.uuid4().hex
    src, cite = _publish(client, a, f"Pasal 1\nPeraturan sumber {tag}.\n\nPasal 2\nKetentuan lain {tag}.")
    tgt, tcite = _publish(client, a, f"Pasal 1\nPeraturan target {tag}.")
    return a, src, tgt, cite, tcite


def _propose(client, a, src, tgt, cite, kind="REFERS_TO"):
    return client.post(f"{C}/relationships", headers=a, json={
        "source_document_id": src, "target_document_id": tgt, "relation_type": kind,
        "citing_provision_version_id": cite})


def _id(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def _error(response, code):
    assert response.status_code == 409 and response.json()["error_code"] == code, response.text


def _revision(client, rid):
    r = client.post(f"{C}/relationships/{rid}/request-revision", headers=login(client, "legal"), json={"note": "perbaiki"})
    assert r.status_code == 200, r.text


def _set_status(db, doc_id, status):
    db.get(Document, uuid.UUID(doc_id)).status = status
    db.commit()


def test_patch_cannot_create_duplicate(client):
    a, src, tgt, cite, _ = _pair(client)
    _id(_propose(client, a, src, tgt, cite, "REFERS_TO"))
    other = _id(_propose(client, a, src, tgt, cite, "IMPLEMENTS"))
    _error(client.patch(f"{C}/relationships/{other}", headers=a, json={"relation_type": "REFERS_TO"}), "DUPLICATE_RELATION")


def test_resubmit_cannot_create_duplicate(client):
    a, src, tgt, cite, _ = _pair(client)
    first = _id(_propose(client, a, src, tgt, cite))
    _revision(client, first)
    other = _id(_propose(client, a, src, tgt, cite, "IMPLEMENTS"))
    _revision(client, other)
    _error(client.post(f"{C}/relationships/{other}/resubmit", headers=a, json={"relation_type": "REFERS_TO"}),
           "DUPLICATE_RELATION")


def test_type_change_checks_target_status(client, db):
    a, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, a, src, tgt, cite))
    _set_status(db, tgt, "REVOKED")
    _error(client.patch(f"{C}/relationships/{rid}", headers=a, json={"relation_type": "AMENDS"}),
           "INVALID_STATUS_TRANSITION")
    _revision(client, rid)
    _error(client.post(f"{C}/relationships/{rid}/resubmit", headers=a, json={"relation_type": "AMENDS"}),
           "INVALID_STATUS_TRANSITION")


def test_note_can_still_be_edited_after_target_revoked(client, db):
    a, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, a, src, tgt, cite, "AMENDS"))
    _set_status(db, tgt, "REVOKED")
    r = client.patch(f"{C}/relationships/{rid}", headers=a, json={"note": "catatan"})
    assert r.status_code == 200, r.text


def _insert(db, src, tgt, cite, kind):
    """Meniru data lama/hasil race: baris dibuat tanpa lewat validasi API."""
    row = Relationship(source_document_id=uuid.UUID(src), target_document_id=uuid.UUID(tgt), relation_type=kind,
                       citing_provision_version_id=uuid.UUID(cite), proposed_by=None)
    db.add(row)
    db.commit()
    return str(row.id)


def test_confirm_rejects_reverse_of_confirmed(client, db):
    a, src, tgt, cite, tcite = _pair(client)
    m = login(client, "manager")
    first = _id(_propose(client, a, src, tgt, cite, "AMENDS"))
    reverse = _insert(db, tgt, src, tcite, "AMENDS")
    r = client.post(f"{C}/relationships/{first}/confirm", headers=m)
    assert r.status_code == 200, r.text  # usulan lawan yang belum sah tidak menghalangi
    _error(client.post(f"{C}/relationships/{reverse}/confirm", headers=m), "RELATION_CYCLE")


def test_confirm_rejects_duplicate_of_confirmed(client, db):
    a, src, tgt, cite, _ = _pair(client)
    m = login(client, "manager")
    first = _id(_propose(client, a, src, tgt, cite))
    twin = _insert(db, src, tgt, cite, "REFERS_TO")
    r = client.post(f"{C}/relationships/{first}/confirm", headers=m)
    assert r.status_code == 200, r.text
    _error(client.post(f"{C}/relationships/{twin}/confirm", headers=m), "DUPLICATE_RELATION")


def _together(calls):
    """Jalankan request secara bersamaan; kembalikan kode HTTP-nya."""
    gate, codes = threading.Barrier(len(calls)), [None] * len(calls)

    def run(i, call):
        c = TestClient(app)
        gate.wait()
        codes[i] = call(c).status_code

    threads = [threading.Thread(target=run, args=(i, call)) for i, call in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sorted(codes)


def test_concurrent_identical_proposals(client):
    a = login(client, "analyst")
    for _ in range(5):
        _, src, tgt, cite, _ = _pair(client)
        assert _together([lambda c: _propose(c, a, src, tgt, cite)] * 4) == [200, 409, 409, 409]


def test_concurrent_reverse_proposals(client):
    a = login(client, "analyst")
    for _ in range(5):
        _, src, tgt, cite, tcite = _pair(client)
        assert _together([lambda c: _propose(c, a, src, tgt, cite, "AMENDS"),
                          lambda c: _propose(c, a, tgt, src, tcite, "AMENDS")]) == [200, 409]


# ---------- G5: maker-checker untuk proposal relasi ----------
def _user_id(db, username):
    return db.scalar(select(AppUser.id).where(AppUser.username == username))


def _relationship(db, rid):
    return db.get(Relationship, uuid.UUID(rid))


def _create_user(client, roles):
    """Buat akun unik untuk menguji multi-role SoD tanpa mengubah fixture seed."""
    suffix = uuid.uuid4().hex[:12]
    username = f"g5_{suffix}"
    password = "G5-regression-2026!"
    created = client.post(
        f"{P}/admin/users",
        headers=login(client, "admin"),
        json={
            "username": username,
            "email": f"{username}@example.test",
            "password": password,
            "roles": roles,
            "justification": "Akun sementara untuk regression test G5",
        },
    )
    assert created.status_code == 200, created.text
    authenticated = client.post(f"{P}/auth/login", json={"username": username, "password": password})
    assert authenticated.status_code == 200, authenticated.text
    return {"Authorization": f"Bearer {authenticated.json()['data']['access_token']}"}, username


def test_maker_cannot_confirm_or_reject_relationship(client, db):
    maker_checker, _ = _create_user(client, ["REGULATORY_ANALYST", "COMPLIANCE_MANAGER"])

    for decision in ("confirm", "reject"):
        _, src, tgt, cite, _ = _pair(client)
        rid = _id(_propose(client, maker_checker, src, tgt, cite, "REFERS_TO"))
        response = client.post(
            f"{C}/relationships/{rid}/{decision}",
            headers=maker_checker,
            json={"reason": "uji maker-checker"} if decision == "reject" else None,
        )
        assert response.status_code == 403, response.text
        assert response.json()["error_code"] == "SOD_VIOLATION"
        assert db.scalar(select(Approval.id).where(Approval.object_type == "relationship",
                                                   Approval.object_id == uuid.UUID(rid))) is None


def test_last_editor_cannot_confirm_or_reject_relationship(client, db):
    maker, src, tgt, cite, _ = _pair(client)
    editor_checker, _ = _create_user(client, ["REGULATORY_ANALYST", "COMPLIANCE_MANAGER"])
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))

    edited = client.patch(f"{C}/relationships/{rid}", headers=editor_checker, json={"note": "disunting checker"})
    assert edited.status_code == 200, edited.text

    for decision in ("confirm", "reject"):
        response = client.post(
            f"{C}/relationships/{rid}/{decision}",
            headers=editor_checker,
            json={"reason": "uji editor terakhir"} if decision == "reject" else None,
        )
        assert response.status_code == 403, response.text
        assert response.json()["error_code"] == "SOD_VIOLATION"
        assert db.scalar(select(Approval.id).where(Approval.object_type == "relationship",
                                                   Approval.object_id == uuid.UUID(rid))) is None


def test_authorized_manager_can_confirm_but_unauthorized_user_cannot(client, db):
    a, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, a, src, tgt, cite, "REFERS_TO"))

    denied = client.post(f"{C}/relationships/{rid}/confirm", headers=login(client, "officer"))
    assert denied.status_code == 403, denied.text
    assert db.scalar(select(Approval.id).where(Approval.object_type == "relationship",
                                               Approval.object_id == uuid.UUID(rid))) is None

    approved = client.post(f"{C}/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["state"] == "CONFIRMED"


def test_resubmit_preserves_original_maker_and_tracks_new_editor(client, db):
    maker, src, tgt, cite, _ = _pair(client)
    resubmitter, resubmitter_name = _create_user(client, ["REGULATORY_ANALYST"])
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))
    original_maker = _relationship(db, rid).proposed_by
    resubmitter_id = _user_id(db, resubmitter_name)

    _revision(client, rid)
    resubmitted = client.post(
        f"{C}/relationships/{rid}/resubmit",
        headers=resubmitter,
        json={"note": "perbaikan setelah reviu hukum"},
    )
    assert resubmitted.status_code == 200, resubmitted.text

    db.expire_all()
    row = _relationship(db, rid)
    assert row.proposed_by == original_maker
    assert row.last_edited_by == resubmitter_id
    assert row.proposed_by != row.last_edited_by
    assert row.state == "PROPOSED"

    approved = client.post(f"{C}/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert approved.status_code == 200, approved.text
    db.expire_all()
    approval = _relationship_approvals(db, rid)[0]
    assert approval.maker_id == original_maker
    assert approval.last_editor_id == resubmitter_id


def test_legal_reviewer_workflow_does_not_replace_content_editor(client, db):
    maker, src, tgt, cite, _ = _pair(client)
    resubmitter, resubmitter_name = _create_user(client, ["REGULATORY_ANALYST"])
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))
    maker_id = _relationship(db, rid).proposed_by
    resubmitter_id = _user_id(db, resubmitter_name)

    legal = login(client, "legal")
    note = client.post(f"{C}/relationships/{rid}/legal-note", headers=legal, json={"note": "catatan hukum"})
    assert note.status_code == 200, note.text
    db.expire_all()
    assert _relationship(db, rid).last_edited_by == maker_id

    _revision(client, rid)
    resubmit = client.post(f"{C}/relationships/{rid}/resubmit", headers=resubmitter, json={"note": "sudah diperbaiki"})
    assert resubmit.status_code == 200, resubmit.text
    db.expire_all()
    row = _relationship(db, rid)
    assert row.proposed_by == maker_id
    assert row.last_edited_by == resubmitter_id

    approved = client.post(f"{C}/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert approved.status_code == 200, approved.text


# ---------- G6: approval record untuk keputusan relationship ----------
def _relationship_approvals(db, rid):
    return db.scalars(select(Approval).where(
        Approval.object_type == "relationship", Approval.object_id == uuid.UUID(rid)
    )).all()


def test_confirm_creates_linked_approval_record_with_actor_and_time(client, db):
    maker, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))
    maker_id = _relationship(db, rid).proposed_by
    manager = login(client, "manager")
    checker_id = _user_id(db, "manager")

    response = client.post(f"{C}/relationships/{rid}/confirm", headers=manager)
    assert response.status_code == 200, response.text
    db.expire_all()
    row = _relationship(db, rid)
    approvals = _relationship_approvals(db, rid)
    assert row.state == "CONFIRMED"
    assert len(approvals) == 1
    approval = approvals[0]
    assert approval.object_type == "relationship"
    assert approval.object_id == uuid.UUID(rid)
    assert approval.control_point == 7
    assert approval.maker_id == maker_id
    assert approval.last_editor_id == maker_id
    assert approval.checker_id == checker_id
    assert approval.outcome == "APPROVED"
    assert approval.reason is None
    assert approval.decided_at is not None
    assert approval.object_state_snapshot["relation_type"] == "REFERS_TO"

    approval_audit = db.scalar(select(AuditEvent).where(
        AuditEvent.action == "APPROVAL_RECORDED", AuditEvent.object_type == "approval",
        AuditEvent.object_id == approval.id))
    relationship_audit = db.scalar(select(AuditEvent).where(
        AuditEvent.action == "RELATIONSHIP_CONFIRMED", AuditEvent.object_id == uuid.UUID(rid)))
    assert approval_audit is not None
    assert str(rid) == approval_audit.after_state["object_id"]
    assert relationship_audit is not None
    assert relationship_audit.after_state["approval_id"] == str(approval.id)


def test_reject_creates_approval_record_with_required_reason(client, db):
    maker, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))
    maker_id = _relationship(db, rid).proposed_by
    manager = login(client, "manager")
    checker_id = _user_id(db, "manager")

    response = client.post(f"{C}/relationships/{rid}/reject", headers=manager,
                           json={"reason": "Dasar hubungan belum memadai"})
    assert response.status_code == 200, response.text
    db.expire_all()
    row = _relationship(db, rid)
    approvals = _relationship_approvals(db, rid)
    assert row.state == "REJECTED"
    assert row.rejected_by == checker_id
    assert len(approvals) == 1
    approval = approvals[0]
    assert approval.maker_id == maker_id
    assert approval.last_editor_id == maker_id
    assert approval.checker_id == checker_id
    assert approval.outcome == "REJECTED"
    assert approval.reason == "Dasar hubungan belum memadai"
    assert approval.decided_at is not None
    assert db.scalar(select(AuditEvent.id).where(
        AuditEvent.action == "RELATIONSHIP_REJECTED", AuditEvent.object_id == uuid.UUID(rid),
        AuditEvent.after_state["approval_id"].astext == str(approval.id))) is not None


@pytest.mark.parametrize("decision,expected_state", [("confirm", "CONFIRMED"), ("reject", "REJECTED")])
def test_repeated_decision_request_does_not_create_duplicate_approval(client, db, decision, expected_state):
    maker, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))
    manager = login(client, "manager")
    payload = {"reason": "uji retry"} if decision == "reject" else None

    first = client.post(f"{C}/relationships/{rid}/{decision}", headers=manager, json=payload)
    second = client.post(f"{C}/relationships/{rid}/{decision}", headers=manager, json=payload)
    assert first.status_code == 200, first.text
    assert second.status_code == 409, second.text
    db.expire_all()
    assert _relationship(db, rid).state == expected_state
    assert len(_relationship_approvals(db, rid)) == 1


@pytest.mark.parametrize("decision", ["confirm", "reject"])
def test_approval_persistence_failure_rolls_back_relationship_decision(client, db, monkeypatch, decision):
    maker, src, tgt, cite, _ = _pair(client)
    rid = _id(_propose(client, maker, src, tgt, cite, "REFERS_TO"))
    manager = login(client, "manager")

    def add_invalid_approval(session, **kwargs):
        approval = Approval(
            object_type="relationship", object_id=kwargs["object_id"],
            control_point=kwargs["control_point"], maker_id=kwargs["maker_id"],
            last_editor_id=kwargs["last_editor_id"], checker_id=uuid.uuid4(),
            outcome=kwargs["outcome"], reason=kwargs["reason"],
            object_state_snapshot=kwargs["snapshot"],
        )
        session.add(approval)
        return approval

    monkeypatch.setattr("app.corpus.review.record_approval", add_invalid_approval)
    payload = {"reason": "uji rollback"} if decision == "reject" else None
    with pytest.raises(IntegrityError):
        client.post(f"{C}/relationships/{rid}/{decision}", headers=manager, json=payload)

    db.expire_all()
    assert _relationship(db, rid).state == "PROPOSED"
    assert _relationship_approvals(db, rid) == []
    assert db.scalar(select(AuditEvent.id).where(
        AuditEvent.action.in_(("RELATIONSHIP_CONFIRMED", "RELATIONSHIP_REJECTED")),
        AuditEvent.object_id == uuid.UUID(rid))) is None
