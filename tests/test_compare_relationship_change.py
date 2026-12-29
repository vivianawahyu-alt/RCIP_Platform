"""Dampak retraction/correction (G7.2) pada ChangeSet dan CompareResult."""
import uuid

from tests.conftest import P, login
from tests.test_compare_triggers import _cross, _doc, _links, _relate, _version


def _setup(client):
    """Relasi AMENDS terkonfirmasi dengan hasil compare tersimpan."""
    source, target = _doc(client), _doc(client)
    _version(client, target)
    _, cite = _version(client, source)
    rid, cs = _relate(client, source, target, "AMENDS", cite)
    r = client.post(f"{P}/corpus/changesets/{cs}/results", headers=login(client, "analyst"))
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_stale"] is False
    return source, target, cite, rid, cs, r.json()["data"]


def _change(client, rid, kind, values=None):
    body = {"request_type": kind, "reason": "uji dampak compare"}
    if values:
        body["proposed_values"] = values
    r = client.post(f"{P}/corpus/relationships/{rid}/change-requests",
                    headers={**login(client, "analyst"), "Idempotency-Key": str(uuid.uuid4())}, json=body)
    assert r.status_code == 200, r.text
    r = client.post(f"{P}/corpus/relationship-change-requests/{r.json()['data']['id']}/approve",
                    headers=login(client, "manager"))
    assert r.status_code == 200, r.text
    return r.json()["data"]["result_relationship_id"]


def _get(client, path):
    r = client.get(f"{P}/corpus/{path}", headers=login(client, "analyst"))
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _basis(client, cs):
    data = _get(client, f"changesets/{cs}")
    return data["is_stale"], {b["relationship_id"]: b["state"] for b in data["basis"]}


def test_retraction_marks_old_compare_stale_and_keeps_history(client, db):
    source, target, _, rid, cs, saved = _setup(client)
    _change(client, rid, "RETRACTION")

    assert _basis(client, cs) == (True, {rid: "RETRACTED"})
    result = _get(client, f"changesets/{cs}/results")
    assert (result["id"], result["items"], result["is_stale"]) == (saved["id"], saved["items"], True)
    assert _get(client, f"changesets/{cs}/affected")["is_stale"] is True
    assert [c["is_stale"] for c in _get(client, "changesets") if c["id"] == cs] == [True]
    assert _links(db, cs) == [rid]


def test_no_new_compare_when_publishing_after_retraction(client, db):
    source, target, _, rid, cs, _ = _setup(client)
    _change(client, rid, "RETRACTION")
    _version(client, target)
    _version(client, source)
    assert [row[0] for row in _cross(db, source, target)] == [cs]


def test_correction_reuses_pair_and_publication_follows_new_relation_only(client, db):
    source, target, _, rid, cs, saved = _setup(client)
    new = _change(client, rid, "CORRECTION", {"relation_type": "SUPERSEDES"})

    assert [row[0] for row in _cross(db, source, target)] == [cs]
    assert _links(db, cs) == [rid, new]
    assert _basis(client, cs) == (False, {rid: "SUPERSEDED_BY_CORRECTION", new: "CONFIRMED"})
    assert _get(client, f"changesets/{cs}/results")["id"] == saved["id"]

    _version(client, target)
    rows = _cross(db, source, target)
    assert len(rows) == 2 and _links(db, rows[-1][0]) == [new]


def test_correction_to_non_compare_type_marks_stale(client, db):
    source, target, _, rid, cs, _ = _setup(client)
    new = _change(client, rid, "CORRECTION", {"relation_type": "REFERS_TO"})

    assert _basis(client, cs) == (True, {rid: "SUPERSEDED_BY_CORRECTION"})
    assert new not in _links(db, cs)
    _version(client, target)
    assert [row[0] for row in _cross(db, source, target)] == [cs]


def test_correction_after_new_version_leaves_old_pair_stale(client, db):
    source, target, _, rid, old, _ = _setup(client)
    _version(client, target)
    latest = _cross(db, source, target)[-1][0]
    _change(client, rid, "CORRECTION", {"relation_type": "SUPERSEDES"})

    assert len(_cross(db, source, target)) == 2
    assert _basis(client, old)[0] is True and _basis(client, latest)[0] is False


def test_pair_stays_current_while_another_relation_supports_it(client, db):
    source, target, cite, rid, cs, _ = _setup(client)
    other, cs2 = _relate(client, source, target, "SUPERSEDES", cite)
    assert cs2 == cs
    _change(client, rid, "RETRACTION")
    assert _basis(client, cs) == (False, {rid: "RETRACTED", other: "CONFIRMED"})
