"""Butir 2-3: pemicu compare dari relasi terkonfirmasi."""
import uuid
from datetime import date

import pytest
from sqlalchemy import text

from tests.conftest import ORIGIN, RETRIEVED, P, login

TYPES = ["AMENDS", "REVOKES", "PARTIALLY_REVOKES", "SUPERSEDES"]


def _doc(client):
    a = login(client, "analyst")
    number = f"{uuid.uuid4().int % 9_000_000 + 1_000_000}/POJK.03/2026"
    return client.post(f"{P}/corpus/documents", headers=a,
                       json={"canonical_number": number, "title_id": f"Uji {number}"}).json()["data"]["id"]


def _version(client, doc, publish=True):
    """(id versi, id pasal pertama)"""
    a = login(client, "analyst")
    body = f"Pasal 1\nBank wajib melapor {uuid.uuid4().hex}."
    r = client.post(f"{P}/corpus/documents/{doc}/versions", headers=a, files={"file": ("u.txt", body.encode())},
                    data={"effective_date": str(date.today()), "origin_url": ORIGIN, "retrieved_at": RETRIEVED})
    assert r.status_code == 200, r.text
    vid = r.json()["data"]["version_id"]
    if publish:
        _publish(client, vid)
    pv = client.get(f"{P}/corpus/versions/{vid}/provisions", headers=a).json()["data"][0]["provision_version_id"]
    return vid, pv


def _publish(client, vid):
    r = client.post(f"{P}/corpus/versions/{vid}/publish", headers=login(client, "analyst"))
    assert r.status_code == 200, r.text


def _relate(client, source, target, kind, cite, affected=(), confirm=True):
    r = client.post(f"{P}/corpus/relationships", headers=login(client, "analyst"), json={
        "source_document_id": source, "target_document_id": target, "relation_type": kind,
        "citing_provision_version_id": cite, "affected_provision_version_ids": list(affected)})
    assert r.status_code == 200, r.text
    rid = r.json()["data"]["id"]
    if not confirm:
        return rid, None
    done = client.post(f"{P}/corpus/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert done.status_code == 200, done.text
    return rid, done.json()["data"]["change_set_id"]


def _cross(db, source, target):
    """ChangeSet lintas dokumen antara dua dokumen: [(id, versi dasar, versi pembanding, pemicu)]"""
    db.expire_all()
    return [tuple(map(str, row)) for row in db.execute(text(
        "SELECT c.id, c.base_version_id, c.new_version_id, c.trigger_type FROM corpus.change_set c "
        "JOIN corpus.document_version b ON b.id = c.base_version_id "
        "JOIN corpus.document_version n ON n.id = c.new_version_id "
        "WHERE c.is_cross_document AND b.document_id = :t AND n.document_id = :s ORDER BY c.created_at"),
        {"s": source, "t": target})]


def _links(db, cs):
    db.expire_all()
    return list(db.execute(text("SELECT after_state->>'relationship_id' FROM platform.audit_event "
                                "WHERE object_id = :i AND action IN ('CHANGESET_CREATED','CHANGESET_LINKED') "
                                "ORDER BY id"), {"i": cs}).scalars())


@pytest.mark.parametrize("kind", TYPES)
def test_confirmation_creates_compare(client, db, kind):
    source, target = _doc(client), _doc(client)
    (base, target_pv), (new, cite) = _version(client, target), _version(client, source)
    affected = [target_pv] if kind == "PARTIALLY_REVOKES" else []
    rid, cs = _relate(client, source, target, kind, cite, affected)
    assert _cross(db, source, target) == [(cs, base, new, f"RELATIONSHIP_{kind}")]
    assert _links(db, cs) == [rid]


# Sumber selalu sudah terbit saat konfirmasi (pasal penetap wajib terbit), dan PARTIALLY_REVOKES butuh target terbit;
# jadi lewat API compare hanya bisa tertunda karena target belum terbit.
@pytest.mark.parametrize("kind", ["AMENDS", "REVOKES", "SUPERSEDES"])
def test_pending_compare_is_created_once_when_target_is_published(client, db, kind):
    source, target = _doc(client), _doc(client)
    v_target, _ = _version(client, target, publish=False)
    v_source, cite = _version(client, source)
    rid, cs = _relate(client, source, target, kind, cite)
    assert cs is None and _cross(db, source, target) == []
    _publish(client, v_target)
    ((cs, base, new, trigger),) = _cross(db, source, target)
    assert (base, new, trigger) == (v_target, v_source, f"RELATIONSHIP_{kind}") and _links(db, cs) == [rid]


def test_new_version_on_either_side_adds_latest_pair_without_duplicates(client, db):
    from app.corpus.review import compare_after_publish

    source, target = _doc(client), _doc(client)
    (v_target, _), (v_source, cite) = _version(client, target), _version(client, source)
    _relate(client, source, target, "AMENDS", cite)
    v_target2, _ = _version(client, target)
    v_source2, _ = _version(client, source)
    pairs = [(b, n) for _, b, n, _ in _cross(db, source, target)]
    assert pairs == [(v_target, v_source), (v_target2, v_source), (v_target2, v_source2)]
    compare_after_publish(db, uuid.UUID(source), None)
    compare_after_publish(db, uuid.UUID(target), None)
    db.commit()
    rows = _cross(db, source, target)
    assert len(rows) == 3 and len(_links(db, rows[-1][0])) == 1


def test_amends_takes_over_the_label_of_an_existing_pair(client, db):
    source, target = _doc(client), _doc(client)
    (_, target_pv), (_, cite) = _version(client, target), _version(client, source)
    _, first = _relate(client, source, target, "PARTIALLY_REVOKES", cite, [target_pv])
    assert _cross(db, source, target)[0][3] == "RELATIONSHIP_PARTIALLY_REVOKES"
    _, second = _relate(client, source, target, "AMENDS", cite)
    assert second == first and _cross(db, source, target)[0][3] == "RELATIONSHIP_AMENDS"


def test_second_relation_on_same_pair_is_linked_not_duplicated(client, db):
    source, target = _doc(client), _doc(client)
    _version(client, target)
    _, cite = _version(client, source)
    first, cs = _relate(client, source, target, "AMENDS", cite)
    second, cs2 = _relate(client, source, target, "SUPERSEDES", cite)
    assert cs2 == cs and len(_cross(db, source, target)) == 1
    assert _links(db, cs) == [first, second]
    assert _cross(db, source, target)[0][3] == "RELATIONSHIP_AMENDS"


@pytest.mark.parametrize("kind", ["REFERS_TO", "IMPLEMENTS"])
def test_reference_relations_do_not_compare(client, db, kind):
    source, target = _doc(client), _doc(client)
    _version(client, target)
    _, cite = _version(client, source)
    _, cs = _relate(client, source, target, kind, cite)
    _version(client, target)
    assert cs is None and _cross(db, source, target) == []


def test_unconfirmed_rejected_and_unscoped_do_not_compare(client, db):
    source, target = _doc(client), _doc(client)
    _version(client, target)
    _, cite = _version(client, source)
    rid, _ = _relate(client, source, target, "PARTIALLY_REVOKES", cite, confirm=False)
    m = login(client, "manager")
    r = client.post(f"{P}/corpus/relationships/{rid}/confirm", headers=m)
    assert r.status_code == 422 and r.json()["error_code"] == "SCOPE_REQUIRED"
    _version(client, target)
    assert _cross(db, source, target) == []
    assert client.post(f"{P}/corpus/relationships/{rid}/reject", headers=m, json={"reason": "x"}).status_code == 200
    _version(client, source)
    assert _cross(db, source, target) == []


def test_non_amendment_compare_is_marked_needs_review(client, db):
    """Parser rincian hanya membaca instruksi perubahan; kosong tidak boleh terbaca "tidak ada perubahan"."""
    source, target = _doc(client), _doc(client)
    _version(client, target)
    _, cite = _version(client, source)
    _, cs = _relate(client, source, target, "REVOKES", cite)
    a = login(client, "analyst")
    r = client.post(f"{P}/corpus/changesets/{cs}/results", headers=a).json()["data"]
    assert r["status"] == "NEEDS_REVIEW" and r["items"] and {i["action"] for i in r["items"]} == {"DELETED"}
    summary = client.post(f"{P}/corpus/changesets/{cs}/summary", headers=a).json()["data"]
    assert summary["status"] == "NEEDS_REVIEW"
