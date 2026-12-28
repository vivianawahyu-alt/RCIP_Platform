"""Step 1.3: saran usulan relasi dari kandidat, tanpa jalur tulis baru."""
import random
import uuid
from datetime import date

from sqlalchemy import func, select

from app.corpus import services
from app.corpus.models import Document, DocumentVersion, Relationship
from tests.conftest import P, login


def _number():
    return f"{random.randint(100000, 9999999)}/POJK.03/2026"


def _doc(db, number, body="Bank wajib melapor.", title="UJI USULAN RELASI", instrument="POJK", publish=True,
         status="IN_FORCE"):
    source_id = db.scalar(select(Document.source_id).limit(1))
    d = Document(source_id=source_id, canonical_number=number, instrument_type=instrument, issuer="OJK",
                 title_id=title, status=status)
    db.add(d)
    db.flush()
    text = f"Pasal 1\n{body}\nPasal 2\nPeraturan ini mulai berlaku pada tanggal diundangkan. {uuid.uuid4().hex}\n"
    dv, _ = services.ingest_version(db, d, "uji.txt", text.encode(), date(2026, 1, 1), "https://www.ojk.go.id/uji",
                                    f"uji/{uuid.uuid4().hex}.txt")
    if publish:
        services.publish_version(db, dv)
        d.status = status
    db.commit()
    return d


def _revoking(db, target_number, prefix="", **kw):
    body = (f"Pada saat Peraturan ini mulai berlaku, {prefix}POJK Nomor {target_number} "
            "dicabut dan dinyatakan tidak berlaku.")
    return _doc(db, _number(), body, **kw)


def _get(client, doc, role="analyst"):
    return client.get(f"{P}/corpus/documents/{doc.id}/relationship-candidates", headers=login(client, role))


def _one(client, doc):
    r = _get(client, doc)
    assert r.status_code == 200, r.text
    (item,) = r.json()["data"]
    return item


def _post(client, body, role="analyst"):
    return client.post(f"{P}/corpus/relationships", json=body, headers=login(client, role))


def _count(db):
    return db.scalar(select(func.count()).select_from(Relationship))


def test_revokes_suggestion_is_read_only_then_follows_workflow(client, db):
    target = _doc(db, _number())
    source = _revoking(db, target.canonical_number)
    before = _count(db)
    item = _one(client, source)
    assert (item["relation_type"], item["match_status"], item["evidence_source"]) == ("REVOKES", "MATCHED", "PROVISION")
    assert item["targets"][0]["id"] == str(target.id) and item["location"] == "Pasal 1"
    assert target.canonical_number in item["evidence"] and item["proposal"]["citing_provision_version_id"]
    assert _count(db) == before

    forged = uuid.uuid4()
    created = _post(client, {**item["proposal"], "proposed_by": str(forged), "state": "CONFIRMED"})
    assert created.status_code == 200, created.text
    assert created.json()["data"]["state"] == "PROPOSED"
    rel = db.get(Relationship, uuid.UUID(created.json()["data"]["id"]))
    assert rel.proposed_by and rel.proposed_by != forged  # pengusul dari token, bukan dari body
    db.refresh(target)
    assert target.status == "IN_FORCE"

    again = _one(client, source)
    assert again["blocked_reason"] == "DUPLICATE_RELATION" and again["proposal"] is None
    assert _post(client, item["proposal"]).status_code == 409

    ok = client.post(f"{P}/corpus/relationships/{rel.id}/confirm", headers=login(client, "manager"))
    assert ok.status_code == 200, ok.text
    db.refresh(target)
    assert target.status == "REVOKED"


def test_amends_from_title(client, db):
    target = _doc(db, _number())
    source = _doc(db, _number(), title=f"PERUBAHAN ATAS PERATURAN OTORITAS JASA KEUANGAN NOMOR {target.canonical_number}")
    item = _one(client, source)
    assert (item["relation_type"], item["match_status"], item["evidence_source"]) == ("AMENDS", "MATCHED", "TITLE")
    assert item["evidence"] in source.title_id
    assert item["proposal"]["citing_provision_version_id"] is None  # Analis memilih pasal penetap


def test_partial_revocation_needs_scope_before_confirm(client, db):
    target = _doc(db, _number())
    source = _revoking(db, target.canonical_number, prefix="Pasal 1 ")
    item = _one(client, source)
    assert item["relation_type"] == "PARTIALLY_REVOKES" and item["needs_scope"]
    assert item["proposal"]["affected_provision_version_ids"] == []
    rid = _post(client, item["proposal"]).json()["data"]["id"]
    r = client.post(f"{P}/corpus/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert r.status_code == 422 and "SCOPE_REQUIRED" in r.text


def test_instrument_mismatch_not_found_and_ambiguous(client, db):
    other_kind = _doc(db, _number(), instrument="PBI")
    item = _one(client, _revoking(db, other_kind.canonical_number))
    assert item["match_status"] == "INSTRUMENT_MISMATCH" and item["targets"] == [] and item["proposal"] is None

    item = _one(client, _revoking(db, _number()))
    assert item["match_status"] == "NOT_FOUND" and item["proposal"] is None and item["evidence"]

    number = _number()
    _doc(db, number)
    _doc(db, f"POJK {number}")
    item = _one(client, _revoking(db, number))
    assert item["match_status"] == "AMBIGUOUS" and len(item["targets"]) == 2 and item["proposal"] is None


def test_self_reference_and_no_reference(client, db):
    number = _number()
    d = _doc(db, number, f"POJK Nomor {number} dicabut dan dinyatakan tidak berlaku.")
    assert _get(client, d).json()["data"] == []


def test_cycle_and_ended_target_are_blocked(client, db):
    a = _doc(db, _number())
    b = _revoking(db, a.canonical_number)
    assert _post(client, {"source_document_id": str(a.id), "target_document_id": str(b.id),
                          "relation_type": "REVOKES"}).status_code == 200
    item = _one(client, b)
    assert item["blocked_reason"] == "RELATION_CYCLE" and item["proposal"] is None

    ended = _doc(db, _number(), status="REVOKED")
    assert _one(client, _revoking(db, ended.canonical_number))["blocked_reason"] == "INVALID_STATUS_TRANSITION"


def test_draft_source_gets_no_citation_and_bad_citation_is_refused(client, db):
    target = _doc(db, _number())
    item = _one(client, _revoking(db, target.canonical_number, publish=False))
    assert item["proposal"]["citing_provision_version_id"] is None
    r = _post(client, {**item["proposal"], "citing_provision_version_id": str(uuid.uuid4())})
    assert r.status_code == 422 and "CITATION_UNRESOLVED" in r.text


def test_access_control(client, db):
    target = _doc(db, _number())
    source = _revoking(db, target.canonical_number)
    proposal = _one(client, source)["proposal"]
    assert client.get(f"{P}/corpus/documents/{source.id}/relationship-candidates").status_code == 401
    assert _get(client, source, "executive").status_code == 403
    for role in ("manager", "legal", "executive"):
        assert _post(client, proposal, role).status_code == 403