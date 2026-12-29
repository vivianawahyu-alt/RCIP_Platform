"""Metadata effectivity tetap utuh: autofetch -> database, duplikat, sync, audit, API baca, penanda end_date."""
import json
import random
import uuid
from datetime import date, timedelta

import pymupdf
import pytest
from sqlalchemy import select

from app.corpus import autofetch, sync
from app.corpus.effectivity import EXPIRED_LABEL, expiry_fields
from app.corpus.models import DocumentVersion
from app.platform.models import AuditEvent
from app.shared.database import SessionLocal
from tests.conftest import ORIGIN, RETRIEVED, P, login


def _pdf(number: str, clause: str) -> bytes:
    doc = pymupdf.open()
    lines = ["PERATURAN OTORITAS JASA KEUANGAN", "REPUBLIK INDONESIA", f"NOMOR {number}", "TENTANG",
             "UJI MASA BERLAKU BANK UMUM", "DENGAN RAHMAT TUHAN YANG MAHA ESA", "BAB I", "Pasal 1",
             "Bank wajib menyampaikan laporan bulanan.", "Pasal 2", clause, "Ditetapkan di Jakarta",
             "pada tanggal 1 Juli 2025", "Diundangkan di Jakarta", "pada tanggal 2 Juli 2025"]
    page = doc.new_page()
    for i, ln in enumerate(lines):
        page.insert_text((60, 60 + 22 * i), ln, fontsize=10)
    return doc.tobytes()


def _autofetch(monkeypatch, clause: str):
    number = f"{random.randint(1000, 999999)}/POJK.03/2025"
    data = _pdf(number, clause)
    monkeypatch.setattr(autofetch, "_fetch", lambda url, allowed: data)
    entry = {"download_url": "https://example.test/e.pdf", "origin_url": "https://www.ojk.go.id/id/regulasi/uji"}
    s = SessionLocal()
    try:
        (result,) = autofetch.run(s, [entry])
    finally:
        s.close()
    return number, entry, result


def _stored(number: str) -> DocumentVersion:
    from app.corpus.models import Document
    with SessionLocal() as s:  # sesi baru: hanya data yang benar-benar ter-commit
        return s.scalar(select(DocumentVersion).join(Document).where(Document.canonical_number == number))


UNTIL = "Peraturan ini mulai berlaku pada tanggal diundangkan dan berlaku sampai dengan tanggal 31 Desember 2025."


def test_autofetch_persists_effectivity_and_duplicate_keeps_it(client, monkeypatch):
    number, entry, result = _autofetch(monkeypatch, UNTIL)
    assert result["status"] == "INGESTED", result
    dv = _stored(number)
    assert (dv.effective_date, dv.end_date) == (date(2025, 7, 2), date(2025, 12, 31))
    meta = dv.effectivity_metadata
    assert meta["effective_basis"] == "TEKS" and meta["effective_rule"] == "ON_PROMULGATION"
    assert meta["effective_evidence"] and "31 Desember 2025" in meta["end_evidence"]
    assert set(meta) >= {"effective_date_proposed", "staged", "transitional", "revocation_dates"}

    with SessionLocal() as s:
        (again,) = autofetch.run(s, [entry])
    assert again["status"] == "SKIPPED"
    kept = _stored(number)
    assert (kept.id, kept.end_date, kept.effectivity_metadata) == (dv.id, dv.end_date, meta)


def test_autofetch_does_not_store_end_date_before_effective_date(client, monkeypatch):
    number, _, result = _autofetch(
        monkeypatch, "Peraturan ini mulai berlaku pada tanggal diundangkan dan berlaku sampai dengan 1 Juni 2025.")
    assert result["status"] == "INGESTED", result
    assert any("end_date" in i for i in result["issues"])
    dv = _stored(number)
    assert dv.end_date is None and "1 Juni 2025" in dv.effectivity_metadata["end_evidence"]


def test_expiry_marker_is_computed_and_status_unchanged(client, monkeypatch):
    end = date(2026, 12, 31)
    assert expiry_fields(end, today=end)["is_expired"] is False  # hari terakhir masih berlaku
    assert expiry_fields(end, today=date(2027, 1, 1)) == {
        "end_date": "2026-12-31", "is_expired": True, "expiry_label": EXPIRED_LABEL}
    assert expiry_fields(None) == {"end_date": None, "is_expired": False, "expiry_label": None}

    number, _, _ = _autofetch(monkeypatch, UNTIL)
    h = login(client, "analyst")
    dv = _stored(number)
    assert client.post(f"{P}/corpus/versions/{dv.id}/publish", headers=h).status_code == 200

    def check(v):
        assert (v["end_date"], v["is_expired"], v["expiry_label"]) == ("2025-12-31", True, EXPIRED_LABEL)

    listed = next(d for d in client.get(f"{P}/corpus/documents", headers=h).json()["data"]
                  if d["canonical_number"] == number)
    check(listed["versions"][0])
    assert listed["status"] == "IN_FORCE"  # status resmi tidak diubah otomatis
    detail = client.get(f"{P}/corpus/documents/{listed['id']}", headers=h).json()["data"]
    check(detail["versions"][0])
    assert detail["versions"][0]["effectivity_metadata"]["effective_basis"] == "TEKS"
    as_of = client.get(f"{P}/corpus/documents/{listed['id']}/as-of", headers=h,
                       params={"as_of": str(date.today())}).json()["data"]
    check(as_of["version"])
    found = client.get(f"{P}/corpus/catalog", headers=h, params={"q": number}).json()["data"]["items"][0]
    check(found)
    hits = client.get(f"{P}/corpus/search", headers=h, params={"q": "laporan bulanan", "limit": 50}).json()["data"]
    assert hits and all({"end_date", "is_expired", "expiry_label"} <= set(x) for x in hits)


def _draft(client, h, effective=None):
    tag = uuid.uuid4().hex[:6]
    doc = client.post(f"{P}/corpus/documents", headers=h, json={
        "canonical_number": f"POJK TEST/{tag}/Efektif", "title_id": "Uji efektivitas"}).json()["data"]["id"]
    up = client.post(f"{P}/corpus/documents/{doc}/versions", headers=h,
                     files={"file": ("e.txt", f"Pasal 1\nBank wajib melaporkan {tag} setiap bulan.".encode())},
                     data={"effective_date": str(effective or date.today()), "origin_url": ORIGIN,
                           "retrieved_at": RETRIEVED}).json()["data"]
    return tag, up["version_id"]


def _events(version_id):
    with SessionLocal() as s:
        return s.scalars(select(AuditEvent).where(AuditEvent.object_id == uuid.UUID(version_id),
                                                  AuditEvent.action == "VERSION_EFFECTIVITY_CHANGED")
                         .order_by(AuditEvent.occurred_at)).all()


@pytest.mark.parametrize("payload", [{"effective_evidence": None}, {"end_evidence": "   "}, {"end_date": None}])
def test_patch_without_real_change_is_not_audited(client, payload):
    h = login(client, "analyst")
    _, vid = _draft(client, h)
    r = client.patch(f"{P}/corpus/versions/{vid}", headers=h, json=payload)
    assert r.status_code == 200, r.text
    assert _events(vid) == []


def test_patch_audit_records_before_after_reason(client):
    h = login(client, "analyst")
    _, vid = _draft(client, h)
    end = str(date.today() + timedelta(days=30))
    r = client.patch(f"{P}/corpus/versions/{vid}", headers=h, json={"end_date": end, "reason": "Sesuai Pasal 9"})
    assert r.status_code == 200, r.text
    (e,) = _events(vid)
    assert e.before_state["end_date"] is None and e.after_state["end_date"] == end
    assert e.after_state["reason"] == "Sesuai Pasal 9"


def test_sync_carries_effectivity_and_accepts_old_files(client, tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr(sync, "TEST_DOC_RE", __import__("re").compile(r"^$"))
    monkeypatch.setattr(sync.settings, "CORPUS_SYNC_AUTO", True)
    h = login(client, "analyst")
    tag, vid = _draft(client, h)
    end = date.today() + timedelta(days=30)

    def patch(**body):
        r = client.patch(f"{P}/corpus/versions/{vid}", headers=h, json={**body, "reason": "uji sync"})
        assert r.status_code == 200, r.text

    patch(end_date=str(end), end_evidence="Pasal 9")
    folder = next(tmp_path.iterdir())
    vfile = next((folder / "versi").glob("*.json"))
    exported = json.loads(vfile.read_text(encoding="utf-8"))
    assert exported["end_date"] == str(end) and exported["effectivity_metadata"] == {"end_evidence": "Pasal 9"}

    other = f"ZZZ UJI/{tag}"

    def as_other_laptop():
        meta = json.loads((folder / "dokumen.json").read_text(encoding="utf-8"))
        meta["canonical_number"] = other
        (folder / "dokumen.json").write_text(json.dumps(meta), encoding="utf-8")
        sync.import_all()
        return _stored(other)

    copy = as_other_laptop()
    assert (copy.end_date, copy.effectivity_metadata) == (end, {"end_evidence": "Pasal 9"})

    # berkas versi lama (tanpa kedua kunci) yang lebih baru tidak menghapus metadata lokal
    old = json.loads(vfile.read_text(encoding="utf-8"))
    del old["end_date"], old["effectivity_metadata"]
    old["updated_at"] = "2099-01-01T00:00:00+00:00"
    vfile.write_text(json.dumps(old), encoding="utf-8")
    assert as_other_laptop().end_date == end

    # pengosongan end_date ikut diteruskan
    vfile.unlink()
    vfile.write_text(json.dumps(exported), encoding="utf-8")
    patch(end_date=None)
    cleared = json.loads(vfile.read_text(encoding="utf-8"))
    assert "end_date" in cleared and cleared["end_date"] is None
    cleared["updated_at"] = "2099-01-02T00:00:00+00:00"
    vfile.write_text(json.dumps(cleared), encoding="utf-8")
    assert as_other_laptop().end_date is None
