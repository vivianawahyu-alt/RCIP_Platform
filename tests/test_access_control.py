"""Priority 9: draf tidak bocor, log copilot sesuai lingkup, dan impor korpus tidak menggandakan SHA-256."""
import hashlib
import random
import uuid

from sqlalchemy import select

from app.corpus import sync
from app.corpus.models import DocumentVersion
from tests.conftest import ORIGIN, P, RETRIEVED, login


def _draft(client, publish=False):
    h = login(client, "analyst")
    number = f"{random.randint(10_000, 9_000_000)}/POJK.03/2026"
    doc = client.post(f"{P}/corpus/documents", headers=h,
                      json={"canonical_number": number, "title_id": "Uji Akses"}).json()["data"]["id"]
    body = f"Uji {uuid.uuid4().hex}\nPasal 1\nBank wajib menyampaikan laporan bulanan."
    vid = client.post(f"{P}/corpus/documents/{doc}/versions", headers=h, files={"file": ("t.txt", body.encode())},
                      data={"effective_date": "2026-01-01", "origin_url": ORIGIN,
                            "retrieved_at": RETRIEVED}).json()["data"]["version_id"]
    if publish:
        assert client.post(f"{P}/corpus/versions/{vid}/publish", headers=h).status_code == 200
    pv = client.get(f"{P}/corpus/versions/{vid}/provisions", headers=h).json()["data"][0]["provision_version_id"]
    return doc, vid, pv, body


def _resolve(client, role, pv):
    r = client.post(f"{P}/citations/resolve", headers=login(client, role), json={"provision_version_ids": [pv]})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_draft_citation_follows_document_version_right(client):
    _, _, pv, _ = _draft(client)
    hidden = _resolve(client, "owner", pv)
    assert hidden["unresolved"] == [pv] and not hidden["resolved"]
    for role in ("analyst", "officer", "manager", "executive", "admin"):
        assert len(_resolve(client, role, pv)["resolved"]) == 1, role


def test_published_citation_readable_by_owner(client):
    _, _, pv, _ = _draft(client, publish=True)
    assert len(_resolve(client, "owner", pv)["resolved"]) == 1


def test_document_detail_hides_draft_versions_from_owner(client):
    doc, vid, _, _ = _draft(client)

    def versions(role):
        return [v["id"] for v in client.get(f"{P}/corpus/documents/{doc}",
                                            headers=login(client, role)).json()["data"]["versions"]]

    assert versions("owner") == []
    assert versions("analyst") == [vid]


def test_copilot_log_not_readable_with_system_scope(client):
    codes = {role: client.get(f"{P}/copilot/interactions", headers=login(client, role)).status_code
             for role in ("admin", "owner", "executive", "auditor", "analyst", "manager")}
    assert codes == {"admin": 403, "owner": 403, "executive": 403, "auditor": 200, "analyst": 200, "manager": 200}


def test_corpus_import_warns_about_file_in_other_document(client, db, tmp_path):
    _, _, _, body = _draft(client)
    other = client.post(f"{P}/corpus/documents", headers=login(client, "analyst"), json={
        "canonical_number": f"{random.randint(10_000, 9_000_000)}/POJK.03/2026", "title_id": "Lain"}).json()["data"]["id"]
    from app.corpus.models import Document
    stats = {"peringatan": [], "versi_baru": 0}
    version = {"sha256": None, "origin_url": ORIGIN, "effective_date": "2026-01-01", "state": "SEGMENTED_DRAFT",
               "provisions": [], "updated_at": "2026-01-01T00:00:00+00:00"}
    sha = hashlib.sha256(body.encode()).hexdigest()
    sync._import_version(db, db.get(Document, uuid.UUID(other)), tmp_path, {**version, "sha256": sha}, {}, stats)
    assert stats["versi_baru"] == 1 and "duplikasi" in stats["peringatan"][0]
    db.rollback()
    assert len(db.scalars(select(DocumentVersion).where(DocumentVersion.sha256 == sha)).all()) == 1
