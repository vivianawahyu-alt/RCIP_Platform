"""Hierarchy induk-anak dari relasi IMPLEMENTS terkonfirmasi (anak = sumber, induk = target)."""
import threading
import uuid

from app.corpus.models import Relationship
from app.corpus.review import _lock_hierarchy
from tests.conftest import P, login
from tests.test_amendment_preview import _publish
from tests.test_relationship_validation import C, _error, _id, _propose


def _docs(client, n):
    a = login(client, "analyst")
    return a, [_publish(client, a, f"Pasal 1\nPeraturan {i} {uuid.uuid4().hex}.") for i in range(n)]


def _confirm(client, rid):
    r = client.post(f"{C}/relationships/{rid}/confirm", headers=login(client, "manager"))
    assert r.status_code == 200, r.text


def _link(client, a, child, parent, confirm=True):
    """child = (document_id, pasal) melaksanakan parent."""
    rid = _id(_propose(client, a, child[0], parent[0], child[1], "IMPLEMENTS"))
    if confirm:
        _confirm(client, rid)
    return rid


def _tree(client, doc, headers=None, **params):
    r = client.get(f"{C}/documents/{doc[0]}/hierarchy", headers=headers or login(client, "analyst"), params=params)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _depths(rows):
    return {x["id"]: x["depth"] for x in rows}


def test_multiple_parents_levels_and_direction(client):
    a, (law, law2, rule, circular) = _docs(client, 4)
    _link(client, a, rule, law)
    _link(client, a, rule, law2)
    _link(client, a, circular, rule)

    mid = _tree(client, rule)
    assert _depths(mid["ancestors"]) == {law[0]: 1, law2[0]: 1}
    assert _depths(mid["descendants"]) == {circular[0]: 1}
    assert {(e["parent_document_id"], e["child_document_id"]) for e in mid["edges"]} == {
        (law[0], rule[0]), (law2[0], rule[0]), (rule[0], circular[0])}
    assert _depths(_tree(client, circular)["ancestors"]) == {rule[0]: 1, law[0]: 2, law2[0]: 2}
    assert _depths(_tree(client, law)["descendants"]) == {rule[0]: 1, circular[0]: 2}

    shallow = _tree(client, circular, max_depth=1)
    assert _depths(shallow["ancestors"]) == {rule[0]: 1} and shallow["truncated"] is True
    assert _tree(client, circular)["truncated"] is False


def test_same_parent_with_two_citations_is_one_edge(client):
    a = login(client, "analyst")
    parent = _publish(client, a, f"Pasal 1\nInduk {uuid.uuid4().hex}.")
    child, cite1 = _publish(client, a, f"Pasal 1\nAnak {uuid.uuid4().hex}.\n\nPasal 2\nPasal kedua.")
    cite2 = client.get(f"{P}/corpus/documents/{child}", headers=a).json()["data"]["versions"][0]["id"]
    cite2 = client.get(f"{P}/corpus/versions/{cite2}/provisions", headers=a).json()["data"][1]["provision_version_id"]
    _link(client, a, (child, cite1), parent)
    _link(client, a, (child, cite2), parent)
    tree = _tree(client, (child, cite1))
    assert _depths(tree["ancestors"]) == {parent[0]: 1}
    (edge,) = tree["edges"]
    assert {r["citing_provision_version_id"] for r in edge["relationships"]} == {cite1, cite2}
    _error(_propose(client, a, child, parent[0], cite1, "IMPLEMENTS"), "DUPLICATE_RELATION")


def test_only_confirmed_implements_appears(client, db):
    a, (child, p1, p2, p3) = _docs(client, 4)
    _link(client, a, child, p1, confirm=False)
    _confirm(client, _id(_propose(client, a, child[0], p2[0], child[1], "REFERS_TO")))
    rid = _link(client, a, child, p3)
    assert _depths(_tree(client, child)["ancestors"]) == {p3[0]: 1}
    db.get(Relationship, uuid.UUID(rid)).state = "RETRACTED"
    db.commit()
    assert _tree(client, child)["ancestors"] == []


def test_transitive_cycle_rejected_on_every_write_path(client):
    a, (x, y, z) = _docs(client, 3)
    _link(client, a, x, y)
    _link(client, a, y, z, confirm=False)  # usulan aktif juga diperhitungkan

    _error(_propose(client, a, y[0], x[0], y[1], "IMPLEMENTS"), "RELATION_CYCLE")  # langsung
    _error(_propose(client, a, z[0], x[0], z[1], "IMPLEMENTS"), "RELATION_CYCLE")  # tiga tingkat

    other = _id(_propose(client, a, z[0], x[0], z[1], "REFERS_TO"))  # jenis lain tetap boleh
    _error(client.patch(f"{C}/relationships/{other}", headers=a, json={"relation_type": "IMPLEMENTS"}),
           "RELATION_CYCLE")
    client.post(f"{C}/relationships/{other}/request-revision", headers=login(client, "legal"),
                json={"note": "perbaiki"})
    _error(client.post(f"{C}/relationships/{other}/resubmit", headers=a, json={"relation_type": "IMPLEMENTS"}),
           "RELATION_CYCLE")


def test_confirm_and_correction_reject_cycle(client, db):
    a, (x, y) = _docs(client, 2)
    _link(client, a, x, y)
    rid = _id(_propose(client, a, y[0], x[0], y[1], "REFERS_TO"))
    _confirm(client, rid)
    r = client.post(f"{C}/relationships/{rid}/change-requests", headers={**a, "Idempotency-Key": str(uuid.uuid4())},
                    json={"request_type": "CORRECTION", "reason": "uji",
                          "proposed_values": {"relation_type": "IMPLEMENTS"}})
    _error(r, "RELATION_CYCLE")

    bad = Relationship(source_document_id=uuid.UUID(y[0]), target_document_id=uuid.UUID(x[0]),
                       relation_type="IMPLEMENTS", citing_provision_version_id=uuid.UUID(y[1]), state="PROPOSED")
    db.add(bad)  # usulan lama yang lolos sebelum pemeriksaan ini ada
    db.commit()
    r = client.post(f"{C}/relationships/{bad.id}/confirm", headers=login(client, "manager"))
    _error(r, "RELATION_CYCLE")

    bad.state = "CONFIRMED"  # data lama yang sudah melingkar: pembacaan tetap berhenti
    db.commit()
    tree = _tree(client, x)
    assert _depths(tree["ancestors"]) == {y[0]: 1} and _depths(tree["descendants"]) == {y[0]: 1}


def test_access_and_invalid_input(client):
    a, (doc,) = _docs(client, 1)
    url = f"{C}/documents/{doc[0]}/hierarchy"
    assert client.get(url).status_code == 401
    for user in ("executive", "admin", "auditor"):  # sama dengan hak baca detail peraturan
        assert client.get(url, headers=login(client, user)).status_code == 200
    for bad in (str(uuid.uuid4()), "bukan-uuid"):
        assert client.get(f"{C}/documents/{bad}/hierarchy", headers=a).status_code == 404
    assert client.get(url, headers=a, params={"max_depth": 0}).status_code == 422
    empty = _tree(client, doc)
    assert (empty["ancestors"], empty["descendants"], empty["edges"]) == ([], [], [])


def test_implements_writes_are_serialised(client, db):
    """Dua penulisan pada pasangan berbeda bisa bersama-sama membentuk siklus, jadi harus antre."""
    a, (x, y) = _docs(client, 2)
    _lock_hierarchy(db)  # tiru penulis lain yang belum commit
    done = []
    worker = threading.Thread(target=lambda: done.append(_propose(client, a, x[0], y[0], x[1], "IMPLEMENTS")))
    worker.start()
    worker.join(timeout=1.5)
    waiting = worker.is_alive()
    db.rollback()
    worker.join(timeout=10)
    assert waiting and done[0].status_code == 200
