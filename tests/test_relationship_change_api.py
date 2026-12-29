"""G7.2 tahap 3: integration test endpoint retraction/correction (lewat HTTP)."""
import threading
import uuid

import pytest
from sqlalchemy import func, select

from app.corpus.models import Document, Relationship, RelationshipChangeRequest as Req
from app.main import app
from app.platform.models import Approval, AuditEvent
from fastapi.testclient import TestClient
from tests.conftest import P, login
from tests.test_relationship_validation import C, _create_user, _id, _pair, _propose

BASE = f"{C}/relationship-change-requests"


@pytest.fixture()
def h(client):
    return {n: login(client, n) for n in ("analyst", "legal", "manager", "officer", "auditor", "owner",
                                           "executive", "admin")}


def _confirmed(client, h, kind="REFERS_TO"):
    a, src, tgt, cite, tcite = _pair(client)
    rid = _id(_propose(client, a, src, tgt, cite, kind))
    assert client.post(f"{C}/relationships/{rid}/confirm", headers=h["manager"]).status_code == 200
    return {"rid": rid, "src": src, "tgt": tgt, "cite": cite, "tcite": tcite}


def _post(client, headers, rid, key=None, **body):
    payload = {"request_type": "RETRACTION", "reason": "Keliru", **body}
    key_header = {} if key is False else {"Idempotency-Key": str(key or uuid.uuid4())}
    return client.post(f"{C}/relationships/{rid}/change-requests", headers={**headers, **key_header}, json=payload)


def _data(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _err(response, status, code):
    assert (response.status_code, response.json().get("error_code")) == (status, code), response.text


def _act(client, headers, req_id, action, body=None):
    return client.post(f"{BASE}/{req_id}/{action}", headers=headers, json=body)


def _rel(db, rid):
    db.rollback()
    return db.get(Relationship, uuid.UUID(rid), populate_existing=True)


def _snapshot(db, req_id):
    db.rollback()
    req = db.get(Req, uuid.UUID(req_id), populate_existing=True)
    counts = tuple(db.scalar(select(func.count()).select_from(m)) for m in (Req, Relationship, Approval))
    return (req.state, req.reason, req.proposed_values, req.last_editor_id, req.legal_note, *counts)


def test_retraction_flow(client, db, h):
    c = _confirmed(client, h)
    req = _data(_post(client, h["analyst"], c["rid"]))
    assert (req["state"], req["maker"], req["relationship"]["state"]) == ("PROPOSED", "analyst", "CONFIRMED")
    done = _data(_act(client, h["manager"], req["id"], "approve"))
    assert (done["state"], done["relationship"]["state"], done["decision"]["checker"]) == (
        "APPROVED", "RETRACTED", "manager")
    assert _rel(db, c["rid"]).state == "RETRACTED"
    assert _data(client.get(f"{BASE}/{req['id']}", headers=h["auditor"]))["decision"]["outcome"] == "APPROVED"
    listed = _data(client.get(BASE, headers=h["legal"], params={"relationship_id": c["rid"], "state": "APPROVED"}))
    assert [x["id"] for x in listed] == [req["id"]]
    _err(_act(client, h["manager"], req["id"], "approve"), 409, "INVALID_STATE")


def test_correction_revision_flow(client, db, h):
    c = _confirmed(client, h)
    req = _data(_post(client, h["analyst"], c["rid"], request_type="CORRECTION", proposed_values={"note": "v1"}))
    rid = req["id"]
    assert _data(_act(client, h["legal"], rid, "legal-note", {"note": "cek"}))["state"] == "PROPOSED"
    _err(_act(client, h["analyst"], rid, "resubmit"), 409, "INVALID_STATE")
    revised = _data(_act(client, h["legal"], rid, "request-revision", {"note": "perbaiki"}))
    assert (revised["state"], revised["proposed_values"], revised["legal_reviewer"]) == (
        "REVISION_REQUESTED", {"note": "v1"}, "legal")
    _err(_act(client, h["manager"], rid, "approve"), 409, "REVISION_PENDING")
    _err(_act(client, h["manager"], rid, "reject", {"reason": "x"}), 409, "REVISION_PENDING")
    edited = _data(client.patch(f"{BASE}/{rid}", headers=h["analyst"], json={"proposed_values": {"note": "v2"}}))
    assert edited["state"] == "REVISION_REQUESTED"
    assert _data(_act(client, h["analyst"], rid, "resubmit"))["state"] == "PROPOSED"  # tanpa body
    done = _data(_act(client, h["manager"], rid, "approve"))
    assert _rel(db, c["rid"]).state == "SUPERSEDED_BY_CORRECTION"
    new = _rel(db, done["result_relationship_id"])
    assert (new.state, new.note, str(new.corrects_relationship_id)) == ("CONFIRMED", "v2", c["rid"])
    assert (str(new.source_document_id), str(new.target_document_id)) == (c["src"], c["tgt"])


def test_reject_and_cancel(client, db, h):
    c = _confirmed(client, h)
    first = _data(_post(client, h["analyst"], c["rid"]))["id"]
    _err(_act(client, h["manager"], first, "reject", {"reason": "  "}), 422, "REASON_REQUIRED")
    assert _act(client, h["manager"], first, "reject", {}).status_code == 422
    rejected = _data(_act(client, h["manager"], first, "reject", {"reason": "Sudah benar"}))
    assert (rejected["state"], rejected["decision"]["reason"]) == ("REJECTED", "Sudah benar")
    second = _data(_post(client, h["analyst"], c["rid"]))["id"]
    _err(_act(client, h["analyst"], second, "cancel", {"reason": ""}), 422, "REASON_REQUIRED")
    other_analyst, _ = _create_user(client, ["REGULATORY_ANALYST"])
    _err(_act(client, other_analyst, second, "cancel", {"reason": "x"}), 403, "OUT_OF_SCOPE")
    _err(client.patch(f"{BASE}/{second}", headers=other_analyst, json={"reason": "x"}), 403, "OUT_OF_SCOPE")
    _data(_act(client, h["legal"], second, "request-revision", {"note": "n"}))
    _err(_act(client, other_analyst, second, "resubmit"), 403, "OUT_OF_SCOPE")
    assert _data(_act(client, h["analyst"], second, "cancel", {"reason": "Batal"}))["state"] == "CANCELLED"
    _err(_act(client, h["manager"], second, "approve"), 409, "INVALID_STATE")
    assert _rel(db, c["rid"]).state == "CONFIRMED"


# aksi → peran demo yang berwenang
ALLOWED = {
    "list": {"analyst", "legal", "manager", "officer", "auditor"},
    "detail": {"analyst", "legal", "manager", "officer", "auditor"},
    "create": {"analyst"}, "update": {"analyst"}, "resubmit": {"analyst"}, "cancel": {"analyst"},
    "legal-note": {"legal"}, "request-revision": {"legal"}, "approve": {"manager"}, "reject": {"manager"},
}


def _call(client, action, headers, rid, req_id):
    if action == "list":
        return client.get(BASE, headers=headers)
    if action == "detail":
        return client.get(f"{BASE}/{req_id}", headers=headers)
    if action == "create":
        return _post(client, headers, rid)
    if action == "update":
        return client.patch(f"{BASE}/{req_id}", headers=headers, json={"reason": "diubah"})
    body = {"legal-note": {"note": "n"}, "request-revision": {"note": "n"}, "cancel": {"reason": "r"},
            "reject": {"reason": "r"}}.get(action)
    return _act(client, headers, req_id, action, body)


def test_rbac_matrix_per_endpoint(client, db, h):
    c = _confirmed(client, h)
    req_id = _data(_post(client, h["analyst"], c["rid"]))["id"]
    before = _snapshot(db, req_id)
    for action, allowed in ALLOWED.items():
        for role, headers in h.items():
            if role not in allowed:
                response = _call(client, action, headers, c["rid"], req_id)
                assert response.status_code == 403, (action, role, response.text)
                assert response.json()["error_code"] == "FORBIDDEN", (action, role)
        assert _call(client, action, {}, c["rid"], req_id).status_code == 401, action
    assert _snapshot(db, req_id) == before


def test_every_route_is_covered_by_rbac_test():
    routes = [(m, path) for path, ops in app.openapi()["paths"].items() for m in ops
              if "relationship-change-requests" in path or path.endswith("/change-requests")]
    assert len(routes) == len(ALLOWED)


def test_idempotency_key(client, db, h):
    c, d = _confirmed(client, h), _confirmed(client, h)
    key = uuid.uuid4()
    assert _post(client, h["analyst"], c["rid"], key=False).status_code == 422
    _err(_post(client, h["analyst"], c["rid"], key="bukan-uuid"), 422, "BAD_IDEMPOTENCY_KEY")
    first = _data(_post(client, h["analyst"], c["rid"], key=key))
    assert _data(_post(client, h["analyst"], c["rid"], key=key))["id"] == first["id"]
    _err(_post(client, h["analyst"], c["rid"], key=key, reason="lain"), 409, "IDEMPOTENCY_CONFLICT")
    _err(_post(client, h["analyst"], d["rid"], key=key), 409, "IDEMPOTENCY_CONFLICT")
    _err(_post(client, h["analyst"], c["rid"]), 409, "OPEN_REQUEST_EXISTS")
    assert db.scalar(select(func.count()).select_from(Req).where(Req.idempotency_key == key)) == 1


def test_concurrent_same_key_over_http(client, db, h):
    c = _confirmed(client, h)
    key, gate, ids = uuid.uuid4(), threading.Barrier(2), [None, None]

    def run(i):
        gate.wait()
        ids[i] = _post(client, h["analyst"], c["rid"], key=key).json()["data"]["id"]

    threads = [threading.Thread(target=run, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert ids[0] and ids[0] == ids[1]


def test_maker_and_last_editor_cannot_decide(client, db, h):
    c = _confirmed(client, h)
    both, _ = _create_user(client, ["REGULATORY_ANALYST", "COMPLIANCE_MANAGER"])
    req_id = _data(_post(client, both, c["rid"]))["id"]
    before = _snapshot(db, req_id)
    _err(_act(client, both, req_id, "approve"), 403, "SOD_VIOLATION")
    _err(_act(client, both, req_id, "reject", {"reason": "x"}), 403, "SOD_VIOLATION")
    assert _snapshot(db, req_id) == before
    # penyunting terakhir selalu sama dengan maker lewat API; dibedakan langsung di DB untuk menguji pemeriksaan
    editor, name = _create_user(client, ["COMPLIANCE_MANAGER"])
    editor_id = next(u["id"] for u in _data(client.get(f"{P}/users", headers=h["analyst"])) if u["username"] == name)
    db.get(Req, uuid.UUID(req_id)).last_editor_id = uuid.UUID(editor_id)
    db.commit()
    _err(_act(client, editor, req_id, "approve"), 403, "SOD_VIOLATION")
    assert _rel(db, c["rid"]).state == "CONFIRMED"


def test_legal_reviewer_cannot_change_content(client, db, h):
    c = _confirmed(client, h)
    req_id = _data(_post(client, h["analyst"], c["rid"], request_type="CORRECTION",
                         proposed_values={"note": "asli"}))["id"]
    before = _snapshot(db, req_id)
    for action in ("legal-note", "request-revision"):
        response = _act(client, h["legal"], req_id, action, {"note": "n", "proposed_values": {"note": "diubah"}})
        _err(response, 422, "VALIDATION_ERROR")
    assert client.patch(f"{BASE}/{req_id}", headers=h["legal"],
                        json={"proposed_values": {"note": "diubah"}}).status_code == 403
    assert _snapshot(db, req_id) == before


@pytest.mark.parametrize("body,status,code", [
    ({"request_type": "DELETE"}, 422, "BAD_REQUEST_TYPE"),
    ({"reason": " "}, 422, "REASON_REQUIRED"),
    ({"source_document_id": "x"}, 422, "VALIDATION_ERROR"),
    ({"request_type": "CORRECTION"}, 422, "BAD_PROPOSED_VALUES"),
    ({"request_type": "CORRECTION", "proposed_values": {"target_document_id": "x"}}, 422, "FIELD_NOT_CORRECTABLE"),
    ({"request_type": "CORRECTION", "proposed_values": {"relation_type": "PARTIALLY_REVOKES"}}, 422, "SCOPE_REQUIRED"),
])
def test_validation_is_not_bypassed_on_create(client, db, h, body, status, code):
    c = _confirmed(client, h)
    _err(_post(client, h["analyst"], c["rid"], **body), status, code)
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Req).where(Req.relationship_id == uuid.UUID(c["rid"]))) == 0


def test_validation_on_edit_citation_and_not_found(client, db, h):
    c = _confirmed(client, h)
    req_id = _data(_post(client, h["analyst"], c["rid"], request_type="CORRECTION",
                         proposed_values={"note": "asli"}))["id"]
    before = _snapshot(db, req_id)
    _err(client.patch(f"{BASE}/{req_id}", headers=h["analyst"],
                      json={"reason": "baru", "proposed_values": {"citing_provision_version_id": c["tcite"]}}),
         422, "CITATION_NOT_IN_SOURCE")
    assert _snapshot(db, req_id) == before
    missing = str(uuid.uuid4())
    for bad in (missing, "abc"):
        _err(_post(client, h["analyst"], bad), 404, "NOT_FOUND")
        _err(client.get(f"{BASE}/{bad}", headers=h["analyst"]), 404, "NOT_FOUND")
        _err(_act(client, h["manager"], bad, "approve"), 404, "NOT_FOUND")
    assert client.get(BASE, headers=h["analyst"], params={"relationship_id": "abc"}).status_code == 422
    assert client.get(BASE, headers=h["analyst"], params={"state": "DONE"}).status_code == 422


def test_blocked_approval_has_no_partial_change(client, db, h):
    c = _confirmed(client, h, "AMENDS")
    req_id = _data(_post(client, h["analyst"], c["rid"]))["id"]
    db.get(Document, uuid.UUID(c["tgt"])).status_provenance_id = None  # data lama: tidak ada bukti asal status
    db.commit()
    before = _snapshot(db, req_id)
    _err(_act(client, h["manager"], req_id, "approve"), 409, "STATUS_OUTCOME_UNPROVEN")
    assert _snapshot(db, req_id) == before and _rel(db, c["rid"]).state == "CONFIRMED"
    assert db.scalar(select(func.count()).select_from(AuditEvent).where(
        AuditEvent.object_id == uuid.UUID(req_id), AuditEvent.action == "RELATIONSHIP_CHANGE_BLOCKED")) == 1
