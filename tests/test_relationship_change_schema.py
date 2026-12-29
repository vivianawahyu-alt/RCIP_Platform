"""G7.2 tahap 1: constraint database untuk Relationship change request (tanpa service/endpoint)."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.corpus.models import Document, RegulatorySource, Relationship, RelationshipChangeRequest as Req
from app.platform.models import Approval, AppUser

HASH = "a" * 64


@pytest.fixture()
def ctx(db):
    """Dua dokumen dan satu relasi CONFIRMED; semuanya di-rollback oleh fixture db."""
    source_id = db.scalar(select(RegulatorySource.id).limit(1))
    if source_id is None:
        src = RegulatorySource(name=f"Uji {uuid.uuid4().hex}", category="REGULATOR", issuer_name="OJK",
                               base_url="https://www.ojk.go.id")
        db.add(src)
        db.flush()
        source_id = src.id
    docs = [Document(source_id=source_id, canonical_number=f"UJI/{uuid.uuid4().hex}", instrument_type="POJK",
                     issuer="OJK", title_id="Uji G7.2") for _ in range(2)]
    db.add_all(docs)
    db.flush()
    users = {u.username: u.id for u in db.scalars(select(AppUser))}
    rel = Relationship(source_document_id=docs[0].id, target_document_id=docs[1].id,
                       relation_type="AMENDS", state="CONFIRMED")
    db.add(rel)
    db.flush()
    return {"db": db, "rel": rel, "maker": users["analyst"], "checker": users["manager"]}


def _request(ctx, **kw):
    values = dict(relationship_id=ctx["rel"].id, request_type="RETRACTION", reason="Keliru",
                  maker_id=ctx["maker"], last_editor_id=ctx["maker"], idempotency_key=uuid.uuid4(),
                  request_hash=HASH)
    values.update(kw)
    return Req(**values)


def _rejected(db, obj, constraint):
    with pytest.raises(IntegrityError) as err:
        with db.begin_nested():
            db.add(obj)
    assert err.value.orig.diag.constraint_name == constraint


def _approval(ctx, object_id):
    ap = Approval(object_type="relationship_change_request", object_id=object_id, control_point=7,
                  maker_id=ctx["maker"], last_editor_id=ctx["maker"], checker_id=ctx["checker"],
                  outcome="APPROVED", object_state_snapshot={})
    ctx["db"].add(ap)
    ctx["db"].flush()
    return ap


def _result(ctx, corrects, state="CONFIRMED"):
    return Relationship(source_document_id=ctx["rel"].source_document_id,
                        target_document_id=ctx["rel"].target_document_id,
                        relation_type="REFERS_TO", state=state, corrects_relationship_id=corrects)


@pytest.mark.parametrize("kw,constraint", [
    ({"request_type": "DELETE", "proposed_values": {"note": "x"}}, "ck_rcr_type"),
    ({"state": "DONE"}, "ck_rcr_state"),
    ({"reason": "   "}, "ck_rcr_reason"),
    ({"proposed_values": {"note": "x"}}, "ck_rcr_proposed_values"),
    ({"request_type": "CORRECTION"}, "ck_rcr_proposed_values"),
    ({"request_type": "CORRECTION", "proposed_values": {}}, "ck_rcr_proposed_values"),
    ({"request_type": "CORRECTION", "proposed_values": ["note"]}, "ck_rcr_proposed_values"),
    ({"request_type": "CORRECTION", "proposed_values": {"target_document_id": "x"}}, "ck_rcr_proposed_values"),
    ({"request_hash": "bukan-hash"}, "ck_rcr_request_hash"),
    ({"state": "CANCELLED"}, "ck_rcr_cancel"),
    ({"cancel_reason": "x"}, "ck_rcr_cancel"),
    ({"state": "APPROVED"}, "ck_rcr_approval"),
])
def test_invalid_request_rejected(ctx, kw, constraint):
    _rejected(ctx["db"], _request(ctx, **kw), constraint)


def test_one_open_request_per_relationship_and_cancel_releases_it(ctx):
    db = ctx["db"]
    first = _request(ctx)
    db.add(first)
    db.flush()
    _rejected(db, _request(ctx), "uq_rcr_one_open_per_relationship")
    first.state = "REVISION_REQUESTED"
    db.flush()
    _rejected(db, _request(ctx), "uq_rcr_one_open_per_relationship")
    first.state, first.cancel_reason = "CANCELLED", "Tidak jadi"
    db.flush()
    db.add(_request(ctx))
    db.flush()


def test_idempotency_key_unique_per_maker(ctx):
    db, key = ctx["db"], uuid.uuid4()
    db.add(_request(ctx, idempotency_key=key, state="CANCELLED", cancel_reason="x"))
    db.flush()
    _rejected(db, _request(ctx, idempotency_key=key), "uq_rcr_maker_idempotency")
    db.add(_request(ctx, idempotency_key=key, maker_id=ctx["checker"]))  # maker lain boleh
    db.flush()


def test_approved_correction_is_traceable(ctx):
    db = ctx["db"]
    req = _request(ctx, request_type="CORRECTION", proposed_values={"relation_type": "REFERS_TO"})
    db.add(req)
    db.flush()
    ctx["rel"].state = "SUPERSEDED_BY_CORRECTION"
    new = _result(ctx, ctx["rel"].id)
    db.add(new)
    db.flush()
    req.approval_id, req.result_relationship_id, req.state = _approval(ctx, req.id).id, new.id, "APPROVED"
    db.flush()
    _rejected(db, _result(ctx, ctx["rel"].id), "uq_relationship_corrects")


def test_result_must_correct_the_requested_relationship(ctx):
    db = ctx["db"]
    other = _result(ctx, None)  # relasi lain yang bukan hasil koreksi
    db.add(other)
    db.flush()
    req_id = uuid.uuid4()
    bad = _request(ctx, id=req_id, request_type="CORRECTION", proposed_values={"note": "x"}, state="APPROVED",
                   approval_id=_approval(ctx, req_id).id, result_relationship_id=other.id)
    _rejected(db, bad, "fk_rcr_result_corrects_target")


def test_correction_link_requires_decided_state(ctx):
    _rejected(ctx["db"], _result(ctx, ctx["rel"].id, state="PROPOSED"), "ck_relationship_correction_link")


def test_history_cannot_be_deleted(ctx):
    db = ctx["db"]
    db.add(_request(ctx))
    db.flush()
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.delete(ctx["rel"])
