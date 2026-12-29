"""Priority 8: identitas nomor POJK, unggahan bersamaan, dan PATCH kosong."""
import random
import uuid
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app.corpus import catalog
from app.corpus.models import DocumentVersion
from tests.conftest import ORIGIN, P, RETRIEVED, login


def _number() -> str:
    return f"{random.randint(10_000, 9_000_000)}/POJK.03/2026"


def _create(client, h, number):
    return client.post(f"{P}/corpus/documents", headers=h, json={"canonical_number": number, "title_id": "Uji Final"})


def _upload(client, h, doc_id, body):
    return client.post(f"{P}/corpus/documents/{doc_id}/versions", headers=h,
                       files={"file": ("t.txt", body.encode())},
                       data={"effective_date": "2026-01-01", "origin_url": ORIGIN, "retrieved_at": RETRIEVED})


def test_nomor_prefix_is_same_identity(client):
    h, number = login(client, "analyst"), _number()
    assert catalog.number_key(f"NOMOR {number}") == catalog.number_key(number)
    assert catalog.identity_number(f"POJK No. {number}") == catalog.identity_number(number)
    assert _create(client, h, number).status_code == 200
    for variant in (f"NOMOR {number}", f"No. {number}"):
        r = _create(client, h, variant)
        assert r.status_code == 409 and "DUPLICATE" in r.text, r.text


def test_concurrent_identical_uploads_store_one_version(client, db):
    h = login(client, "analyst")
    docs = [_create(client, h, _number()).json()["data"]["id"] for _ in range(2)]
    body = f"Uji {uuid.uuid4().hex}\nPasal 1\nBank wajib menyampaikan laporan bulanan."
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda d: _upload(client, h, d, body), docs))
    assert codes == [200, 409]
    rows = db.scalars(select(DocumentVersion).where(DocumentVersion.document_id.in_(docs))).all()
    assert len(rows) == 1


def test_concurrent_uploads_get_distinct_version_numbers(client):
    h = login(client, "analyst")
    doc = _create(client, h, _number()).json()["data"]["id"]
    bodies = [f"Uji {uuid.uuid4().hex}\nPasal 1\nBank wajib menyampaikan laporan." for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda b: _upload(client, h, doc, b), bodies))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert sorted(r.json()["data"]["version_number"] for r in results) == [1, 2]


def test_empty_patch_is_noop(client):
    h = login(client, "analyst")
    doc = _create(client, h, _number()).json()["data"]["id"]
    r = client.patch(f"{P}/corpus/documents/{doc}", headers=h, json={})
    assert r.status_code == 200 and r.json()["data"]["changed"] is False, r.text
