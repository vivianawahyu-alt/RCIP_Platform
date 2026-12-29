"""Identitas dokumen: jenis instrumen + nomor ternormalisasi + tahun; ambigu -> tidak dicocokkan otomatis."""
import json
import random
import uuid

import pymupdf
import pytest

from app.corpus import autofetch, catalog, sync
from app.corpus.models import Document, RegulatorySource
from app.shared.database import SessionLocal
from tests.conftest import P, login

GOV = "Pemerintah Republik Indonesia"


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def _num() -> int:
    return random.randint(10_000, 9_000_000)


def _add(db, number, kind, issuer=GOV):
    src = db.query(RegulatorySource).first()
    d = Document(source_id=src.id, canonical_number=number, instrument_type=kind, issuer=issuer, title_id="UJI")
    db.add(d)
    db.flush()
    return d


def test_type_number_and_year_form_identity(db):
    n = _num()
    number = f"NOMOR {n} TAHUN 2026"
    uu = _add(db, number, "UU")
    assert catalog.match_identity(db, number, "PP", GOV, 2026) == (None, [])
    assert catalog.match_identity(db, number, "POJK", None, 2026) == (None, [])
    assert catalog.match_identity(db, number, "UU", GOV, 2026) == (uu, [])
    assert catalog.match_identity(db, f"NOMOR {n} TAHUN 2025", "UU", GOV, 2025) == (None, [])
    pp = _add(db, number, "PP")  # nomor sama, jenis lain: boleh disimpan (migrasi 021)
    assert catalog.match_identity(db, number, "PP", GOV, 2026) == (pp, [])
    assert catalog.match_identity(db, number, "UU", GOV, 2026) == (uu, [])


@pytest.mark.parametrize("form", ["UU Nomor {n} Tahun 2026", "No. {n} tahun 2026", "Nomor 0{n}  Tahun 2026",
                                  "{n} Tahun 2026", "{n}/2026"])
def test_equivalent_number_forms(db, form):
    n = _num()
    d = _add(db, f"NOMOR {n} TAHUN 2026", "Undang-Undang", "Presiden Republik Indonesia")
    assert catalog.match_identity(db, form.format(n=n), "UU", GOV, 2026) == (d, [])


def test_ambiguous_identity_is_not_matched(db):
    n = _num()
    number = f"NOMOR {n} TAHUN 2026"
    d = _add(db, number, "PERATURAN")  # data lama: jenis tidak dikenal
    assert catalog.match_identity(db, number, "UU", GOV, 2026) == (None, [d])
    d.instrument_type, d.issuer = "UU", "Instansi Lain"
    db.flush()
    assert catalog.match_identity(db, number, "UU", GOV, 2026) == (None, [d])  # penerbit bertentangan
    d.issuer = GOV
    _add(db, f"{n}/2026", "UU")  # dua kandidat setara
    doc, candidates = catalog.match_identity(db, number, "UU", GOV, 2026)
    assert doc is None and len(candidates) == 2


def test_type_taken_from_earliest_title_marker():
    text = ("UNDANG-UNDANG REPUBLIK INDONESIA NOMOR 6 TAHUN 2023 TENTANG PENETAPAN PERATURAN PEMERINTAH "
            "PENGGANTI UNDANG-UNDANG NOMOR 2 TAHUN 2022 DENGAN RAHMAT TUHAN")
    assert autofetch.rule_metadata(text).instrument_type == "UU"


def _pdf(title: list[str], number: str) -> bytes:
    doc = pymupdf.open()
    lines = [*title, f"NOMOR {number}", "TENTANG", "UJI IDENTITAS DOKUMEN", "DENGAN RAHMAT TUHAN YANG MAHA ESA",
             "Pasal 1", "Bank wajib menyampaikan laporan bulanan.", "Pasal 2",
             "Peraturan ini mulai berlaku pada tanggal diundangkan.", "Ditetapkan di Jakarta",
             "pada tanggal 1 Juli 2026", "Diundangkan di Jakarta", "pada tanggal 2 Juli 2026", str(uuid.uuid4())]
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((60, 60 + 22 * i), line, fontsize=11)
    return doc.tobytes()


def test_autofetch_keeps_uu_and_pp_apart_and_stops_when_ambiguous(client, db, monkeypatch):
    number = f"{_num()} TAHUN 2026"

    def fetch(title):
        data = _pdf(title, number)
        monkeypatch.setattr(autofetch, "_fetch", lambda url, allowed: data)
        return autofetch.process_entry(db, {"download_url": "https://example.test/a.pdf",
                                            "origin_url": "https://www.ojk.go.id/id/regulasi/uji"})

    uu = fetch(["UNDANG-UNDANG REPUBLIK INDONESIA"])
    pp = fetch(["PERATURAN PEMERINTAH REPUBLIK INDONESIA"])
    again = fetch(["UNDANG-UNDANG REPUBLIK INDONESIA"])
    assert (uu["status"], uu["new_document"]) == ("INGESTED", True), uu
    assert (pp["status"], pp["new_document"]) == ("INGESTED", True), pp
    assert (again["new_document"], again["version"]) == (False, 2), again

    db.query(Document).filter(Document.canonical_number == f"NOMOR {number}",
                              Document.instrument_type == "UU").one().issuer = "Instansi Lain"
    db.commit()
    stopped = fetch(["UNDANG-UNDANG REPUBLIK INDONESIA"])
    assert stopped["status"] == "NEEDS_MANUAL" and "ambigu" in stopped["issues"][-1]


def test_manual_registration_is_type_aware(client):
    h = login(client, "analyst")
    number = f"NOMOR {_num()} TAHUN 2026"

    def create(kind):
        return client.post(f"{P}/corpus/documents", headers=h, json={
            "canonical_number": number, "instrument_type": kind, "title_id": "Uji", "issuer": GOV})

    assert create("UU").status_code == 200
    pp = create("PP")
    assert pp.status_code == 200, pp.text
    assert create("Undang-Undang").status_code == 409
    changed = client.patch(f"{P}/corpus/documents/{pp.json()['data']['id']}", headers=h, json={"instrument_type": "UU"})
    assert changed.status_code == 409, changed.text


def test_sync_does_not_merge_same_number(client, db, monkeypatch, tmp_path):
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    number = f"NOMOR {_num()} TAHUN 2026"
    uu, pp = _add(db, number, "UU"), _add(db, number, "PP")
    sync.export_document(db, uu)
    sync.export_document(db, pp)
    metas = [json.loads(f.read_text(encoding="utf-8")) for f in tmp_path.glob("*/dokumen.json")]
    assert sorted(m["instrument_type"] for m in metas) == ["PP", "UU"]
    assert catalog.find_twin(db, number, "PP") == pp


def test_sync_marks_only_the_deleted_type(client, db, monkeypatch, tmp_path):
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    h = login(client, "analyst")
    number = f"NOMOR {_num()} TAHUN 2026"
    ids = {k: client.post(f"{P}/corpus/documents", headers=h, json={
        "canonical_number": number, "instrument_type": k, "title_id": "Uji", "issuer": GOV}).json()["data"]["id"]
        for k in ("UU", "PP")}
    for doc_id in ids.values():
        sync.export_document(db, db.get(Document, uuid.UUID(doc_id)))
    assert client.delete(f"{P}/corpus/documents/{ids['PP']}", headers=login(client, "admin")).status_code == 200
    db.rollback()
    sync.export_deleted_documents(db)
    metas = [json.loads(f.read_text(encoding="utf-8")) for f in tmp_path.glob("*/dokumen.json")]
    assert {m["instrument_type"]: bool(m.get("deleted_at")) for m in metas} == {"UU": False, "PP": True}
