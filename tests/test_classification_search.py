"""Priority 7: validasi taksonomi, label tanpa duplikat, filter klasifikasi, RBAC, dan sync."""
import uuid

import pytest
from sqlalchemy import select

from app.corpus import sync
from app.corpus.models import TaxonomyLabel
from tests.conftest import ORIGIN, P, RETRIEVED, login

C = f"{P}/corpus"


def _document(client, h, word, publish=False):
    doc = client.post(f"{C}/documents", headers=h, json={
        "canonical_number": f"POJK KLS/{uuid.uuid4().hex[:8]}", "title_id": f"Uji {word}"}).json()["data"]["id"]
    if publish:
        body = f"Dokumen {uuid.uuid4().hex}\nPasal 1\nBank wajib menyampaikan laporan {word}."
        r = client.post(f"{C}/documents/{doc}/versions", headers=h, files={"file": ("t.txt", body.encode())},
                        data={"effective_date": "2026-01-01", "origin_url": ORIGIN, "retrieved_at": RETRIEVED})
        assert client.post(f"{C}/versions/{r.json()['data']['version_id']}/publish", headers=h).status_code == 200
    return doc


def _add(client, h, doc, dimension, value):
    return client.post(f"{C}/documents/{doc}/labels", headers=h, json={"dimension": dimension, "value": value})


def _rule(client, h, value, keyword=None, dimension="THEME"):
    r = client.post(f"{C}/taxonomy/rules", headers=h, json={
        "dimension": dimension, "keyword": keyword or f"kw{uuid.uuid4().hex[:8]}", "value": value,
        "justification": "uji"})
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"]


def _labels(client, h, doc):
    return client.get(f"{C}/documents/{doc}/labels", headers=h).json()["data"]


@pytest.mark.parametrize("dimension,value", [("THEME", "teks bebas"), ("ASAL", "Tata kelola"),
                                             ("POPULATION", "Tata kelola"), ("MATERIALITY", "Ekstrem")])
def test_invalid_labels_are_rejected(client, dimension, value):
    h = login(client, "analyst")
    r = _add(client, h, _document(client, h, "validasi"), dimension, value)
    assert r.status_code == 422 and "LABEL_NOT_IN_TAXONOMY" in r.text


def test_adding_label_never_duplicates(client):
    a, admin = login(client, "analyst"), login(client, "admin")
    doc = _document(client, a, "duplikat")
    first = _add(client, a, doc, "MATERIALITY", "Tinggi").json()["data"]["id"]
    assert _add(client, a, doc, "MATERIALITY", "Tinggi").json()["data"]["id"] == first
    client.post(f"{C}/labels/{first}/remove", headers=admin, json={"reason": "uji"})
    assert _add(client, a, doc, "MATERIALITY", "Tinggi").json()["data"]["id"] == first
    assert [(x["value"], x["state"]) for x in _labels(client, a, doc)] == [("Tinggi", "CONFIRMED")]


def test_rule_value_reuses_existing_spelling(client):
    admin = login(client, "admin")
    rid = _rule(client, admin, "  tata   KELOLA ")
    rules = client.get(f"{C}/taxonomy/overview", headers=admin).json()["data"]["rules"]
    assert next(x for x in rules if x["id"] == rid)["value"] == "Tata kelola"
    r = client.post(f"{C}/taxonomy/rules/{rid}", headers=admin, json={"value": "x" * 101, "justification": "uji"})
    assert r.status_code == 422
    client.post(f"{C}/taxonomy/rules/{rid}", headers=admin, json={"is_active": False, "justification": "bersih"})


def test_suggestion_cannot_be_confirmed_after_value_is_retired(client):
    a, admin = login(client, "analyst"), login(client, "admin")
    word, value = f"kata{uuid.uuid4().hex[:8]}", f"Tema {uuid.uuid4().hex[:8]}"
    rid = _rule(client, admin, value, keyword=word)
    doc = _document(client, a, word)
    label = next(x for x in _labels(client, a, doc) if x["value"] == value)
    client.post(f"{C}/taxonomy/rules/{rid}", headers=admin, json={"is_active": False, "justification": "pensiun"})
    r = client.post(f"{C}/labels/{label['id']}/confirm", headers=a)
    assert r.status_code == 422 and _labels(client, a, doc)[0]["state"] == "SUGGESTED"


@pytest.mark.parametrize("endpoint", ["catalog", "search"])
def test_classification_filters(client, endpoint):
    a, admin = login(client, "analyst"), login(client, "admin")
    word = f"kls{uuid.uuid4().hex[:10]}"
    theme1, theme2, pop = (f"Uji {uuid.uuid4().hex[:8]}" for _ in range(3))
    rules = [_rule(client, admin, theme1), _rule(client, admin, theme2),
             _rule(client, admin, pop, dimension="POPULATION")]
    d1, d2 = (_document(client, a, word, publish=True) for _ in range(2))
    _add(client, a, d1, "THEME", theme1)
    _add(client, a, d1, "POPULATION", pop)
    _add(client, a, d2, "THEME", theme2)

    def found(**params):
        r = client.get(f"{C}/{endpoint}", headers=a, params={"q": word, **params})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        if endpoint == "catalog":
            assert data["total"] == len(data["items"])
            return {x["id"] for x in data["items"]}
        return {x["document_id"] for x in data}

    assert found() == {d1, d2}
    assert found(theme=theme1) == {d1}
    assert found(theme=[theme1, theme2]) == {d1, d2}
    assert found(theme=[theme1, theme2], population=pop) == {d1}
    assert found(theme=theme2, population=pop) == set()
    assert found(theme=pop) == set()                      # nilai tidak menyeberang dimensi
    assert found(theme=theme1, label_state="CONFIRMED") == {d1}
    assert found(theme=theme1, label_state="SUGGESTED") == set()
    assert found(label_state="CONFIRMED") == {d1, d2}
    label = next(x for x in _labels(client, a, d1) if x["value"] == theme1)
    client.post(f"{C}/labels/{label['id']}/remove", headers=admin, json={"reason": "uji"})
    assert found(theme=theme1) == set()
    assert client.get(f"{C}/{endpoint}", headers=a, params={"q": word, "label_state": "REMOVED"}).status_code == 422
    for rid in rules:
        client.post(f"{C}/taxonomy/rules/{rid}", headers=admin, json={"is_active": False, "justification": "bersih"})


def test_taxonomy_rbac(client):
    a, admin = login(client, "analyst"), login(client, "admin")
    doc = _document(client, a, "akses")
    lid = _add(client, a, doc, "MATERIALITY", "Sedang").json()["data"]["id"]
    for who in ("auditor", "manager", "legal", "owner", "executive"):
        h = login(client, who)
        assert _add(client, h, doc, "MATERIALITY", "Rendah").status_code == 403, who
        assert client.post(f"{C}/labels/{lid}/confirm", headers=h).status_code == 403, who
    assert client.post(f"{C}/labels/{lid}/remove", headers=a, json={"reason": "x"}).status_code == 403
    for who in ("owner", "executive"):
        assert client.get(f"{C}/documents/{doc}/labels", headers=login(client, who)).status_code == 403
    rid = _rule(client, admin, "Tata kelola")
    for who in ("analyst", "officer", "manager"):
        r = client.post(f"{C}/taxonomy/rules/{rid}", headers=login(client, who),
                        json={"is_active": False, "justification": "x"})
        assert r.status_code == 403, who
    client.post(f"{C}/taxonomy/rules/{rid}", headers=admin, json={"is_active": False, "justification": "bersih"})


def test_sync_skips_structurally_invalid_labels(client, db, tmp_path, monkeypatch):
    a = login(client, "analyst")
    doc = _document(client, a, "sinkron")
    meta = {"id": doc, "canonical_number": client.get(f"{C}/documents/{doc}", headers=a).json()["data"]["canonical_number"],
            "instrument_type": "POJK", "labels": [
                {"dimension": "MATERIALITY", "value": "Rendah", "state": "CONFIRMED"},
                {"dimension": "MATERIALITY", "value": "Rendah", "state": "CONFIRMED"},
                {"dimension": "ASAL", "value": "x", "state": "SUGGESTED"},
                {"dimension": "MATERIALITY", "value": "Ekstrem", "state": "SUGGESTED"},
                {"dimension": "THEME", "value": "Tata kelola", "state": "ANEH"}]}
    monkeypatch.setattr(sync, "_read", lambda path: meta)
    stats = {"peringatan": [], "dokumen_baru": 0, "dokumen_diperbarui": 0}
    try:
        sync._import_document(db, tmp_path, stats)
    except KeyError:
        pytest.fail("impor label gagal")
    db.flush()
    rows = db.scalars(select(TaxonomyLabel).where(TaxonomyLabel.document_id == doc)).all()
    assert [(x.dimension, x.value) for x in rows] == [("MATERIALITY", "Rendah")]
    assert len(stats["peringatan"]) == 3
