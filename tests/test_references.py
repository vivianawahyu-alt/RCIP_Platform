"""Step 1.1: kandidat hubungan antarregulasi (deteksi deterministik + integrasi autofetch)."""
import json
import random
import uuid

import pymupdf
import pytest
from sqlalchemy import func, select

from app.corpus import autofetch
from app.corpus.models import Document, Relationship
from app.corpus.references import detect_references
from tests.conftest import P, login


def _found(text, *args):
    return [(c.relation_type, c.target_number) for c in detect_references(text, *args)]


def _closing(body):
    return f"Pasal 40\nPada saat Peraturan ini mulai berlaku, {body}\nPasal 41\nPeraturan ini berlaku."


def test_title_amendment():
    text = ("PERATURAN OTORITAS JASA KEUANGAN\nNOMOR 5/POJK.03/2026\nTENTANG\nPERUBAHAN KEDUA ATAS PERATURAN "
            "OTORITAS JASA KEUANGAN\nNOMOR 11/POJK.03/2015 TENTANG KEHATI-HATIAN\nDENGAN RAHMAT TUHAN")
    (c,) = detect_references(text, "5/POJK.03/2026")
    assert (c.relation_type, c.target_number, c.target_instrument) == ("AMENDS", "11/POJK.03/2015", "POJK")
    assert c.location == "Judul" and c.evidence in text and not c.needs_scope


def test_amendment_in_preamble_is_not_title():
    text = ("TENTANG\nBANK UMUM\nMengingat: Undang-Undang tentang Perubahan atas Undang-Undang "
            "Nomor 7 Tahun 1992 tentang Perbankan.")
    assert _found(text) == []


def test_single_revocation_ignores_gazette_and_title_numbers():
    text = _closing("Peraturan Pemerintah Nomor 1 Tahun 2000 tentang Pelaksanaan Undang-Undang Nomor 2 Tahun 1999 "
                    "(Lembaran Negara Republik Indonesia Tahun 2000 Nomor 3, Tambahan Lembaran Negara Republik "
                    "Indonesia Nomor 3904), dicabut dan dinyatakan tidak berlaku.")
    (c,) = detect_references(text)
    assert (c.relation_type, c.target_number, c.target_instrument) == ("REVOKES", "NOMOR 1 TAHUN 2000", "PP")
    assert c.location == "Pasal 40" and c.evidence in text


def test_multiple_revocations_in_list():
    text = _closing("maka:\na. Peraturan Bank Indonesia Nomor 14/2/PBI/2012 tentang A;\n"
                    "b. Peraturan Bank Indonesia Nomor 16/1/PBI/2014 tentang B; dan\n"
                    "c. POJK S-09/2016,\ndicabut dan dinyatakan tidak berlaku.")
    assert _found(text) == [("REVOKES", "14/2/PBI/2012"), ("REVOKES", "16/1/PBI/2014"), ("REVOKES", "POJK S-09/2016")]


def test_list_after_trigger():
    text = _closing("dinyatakan tidak berlaku:\n1. POJK Nomor 1/POJK.03/2019;\n2. POJK Nomor 2/POJK.03/2019.")
    assert _found(text) == [("REVOKES", "1/POJK.03/2019"), ("REVOKES", "2/POJK.03/2019")]


def test_partial_revocation_only_marks_partial_item():
    text = _closing("Pasal 5 dan Pasal 6 Peraturan Otoritas Jasa Keuangan Nomor 1/POJK.03/2019 tentang A; dan "
                    "POJK Nomor 2/POJK.03/2019 tentang B, dicabut dan dinyatakan tidak berlaku.")
    got = detect_references(text)
    assert [(c.relation_type, c.needs_scope) for c in got] == [("PARTIALLY_REVOKES", True), ("REVOKES", False)]


@pytest.mark.parametrize("sentence", [
    "Pemegang saham dapat mengubah atau mencabut pilihan suara sebagaimana diatur dalam POJK Nomor 1/POJK.04/2019.",
    "Izin usaha yang diberikan berdasarkan POJK Nomor 1/POJK.04/2019 dicabut dan dinyatakan tidak berlaku.",
    "Peraturan pelaksanaan dari POJK Nomor 1/POJK.04/2019 dinyatakan tidak berlaku.",
    "POJK Nomor 1/POJK.04/2019 telah dicabut dan dinyatakan tidak berlaku.",
    "Semua ketentuan yang bertentangan dengan POJK Nomor 1/POJK.04/2019 dinyatakan tidak berlaku.",
    "Peraturan pelaksanaan dari POJK Nomor 1/POJK.04/2019 dinyatakan masih tetap berlaku.",
])
def test_no_false_positive(sentence):
    assert _found(_closing(sentence)) == []


@pytest.mark.parametrize("separator", [". ", "\nPasal 9\n"])
def test_reference_does_not_cross_sentence_boundary(separator):
    text = f"Bank mengacu pada POJK Nomor 1/POJK.04/2019{separator}Ketentuan lama dinyatakan tidak berlaku."
    assert _found(text) == []


def test_self_reference_excluded_but_same_number_other_instrument_kept():
    own = _closing("POJK Nomor 1 /POJK.04/2019 dicabut dan dinyatakan tidak berlaku.")
    assert _found(own, "POJK 1/pojk.04/2019", "POJK") == []
    other = _closing("Peraturan Pemerintah Nomor 4 Tahun 2023 dicabut dan dinyatakan tidak berlaku.")
    assert _found(other, "NOMOR 4 TAHUN 2023", "UU") == [("REVOKES", "NOMOR 4 TAHUN 2023")]


def test_number_is_normalised_and_evidence_is_verbatim():
    text = _closing("Undang-Undang  No. 3\ntahun 2004 dicabut dan\ndinyatakan tidak berlaku.")
    (c,) = detect_references(text)
    assert c.target_number == "NOMOR 3 TAHUN 2004" and c.target_instrument == "UU"
    assert c.evidence in text and "dicabut dan\ndinyatakan" in c.evidence


@pytest.mark.parametrize("text", ["", None])
def test_empty_text(text):
    assert detect_references(text) == []


# ------------------------------------------------------------------ integrasi autofetch
TARGET = "77/POJK.03/2001"


def _pdf(number):
    doc = pymupdf.open()
    lines = ["PERATURAN OTORITAS JASA KEUANGAN", "REPUBLIK INDONESIA", f"NOMOR {number}" if number else "",
             "TENTANG", "UJI DETEKSI RUJUKAN BANK", "DENGAN RAHMAT TUHAN YANG MAHA ESA", f"Berkas {uuid.uuid4().hex}",
             "Pasal 1", "Bank wajib menyampaikan laporan.", "Pasal 2",
             "Pada saat Peraturan ini mulai berlaku,", f"POJK Nomor {TARGET} dicabut dan dinyatakan tidak berlaku.",
             "Pasal 3", "Peraturan ini mulai berlaku pada tanggal diundangkan.", "Ditetapkan di Jakarta",
             "pada tanggal 1 Juli 2026", "Diundangkan di Jakarta", "pada tanggal 2 Juli 2026"]
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((60, 60 + 22 * i), line, fontsize=11)
    return doc.tobytes()


def _run(client, monkeypatch, tmp_path, number):
    data = _pdf(number)
    monkeypatch.setattr(autofetch, "_fetch", lambda url, allowed: data)
    watch = tmp_path / "watch.json"
    watch.write_text(json.dumps([{"download_url": "https://example.test/ref.pdf",
                                  "origin_url": "https://www.ojk.go.id/id/regulasi/uji"}]))
    monkeypatch.setattr(autofetch, "WATCHLIST", watch)
    h = login(client, "analyst")
    response = client.post(f"{P}/corpus/autofetch/run", headers=h)
    assert response.status_code == 200, response.text
    runs = client.get(f"{P}/corpus/autofetch/runs", headers=h).json()["data"]
    return response.json()["data"][0], runs


@pytest.mark.parametrize("valid,status,action", [(True, "INGESTED", "AUTOFETCH_INGESTED"),
                                                 (False, "NEEDS_MANUAL", "AUTOFETCH_REJECTED")])
def test_autofetch_reports_candidates_without_legal_effect(client, db, monkeypatch, tmp_path, valid, status, action):
    number = f"{random.randint(1000, 999999)}/POJK.03/2026" if valid else None
    before = db.scalar(select(func.count()).select_from(Relationship))
    target = db.scalar(select(Document).where(Document.canonical_number == TARGET))
    target_status = target.status if target else None

    result, runs = _run(client, monkeypatch, tmp_path, number)

    assert result["status"] == status, result
    assert [(c["relation_type"], c["target_number"]) for c in result["references"]] == [("REVOKES", TARGET)]
    audited = next(e for e in runs if e["action"] == action)
    assert audited["detail"]["references"] == result["references"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Relationship)) == before
    if target:
        assert db.get(Document, target.id).status == target_status


def test_autofetch_survives_detector_error(client, monkeypatch):
    def boom(*_):
        raise RuntimeError("rusak")

    number = f"{random.randint(1000, 999999)}/POJK.03/2026"
    data = _pdf(number)
    monkeypatch.setattr(autofetch, "detect_references", boom)
    monkeypatch.setattr(autofetch, "_fetch", lambda url, allowed: data)
    from app.shared.database import SessionLocal
    session = SessionLocal()
    try:
        (result,) = autofetch.run(session, [{"download_url": "https://example.test/err.pdf",
                                             "origin_url": "https://www.ojk.go.id/id/regulasi/uji"}])
    finally:
        session.close()
    assert result["status"] == "INGESTED" and result["references"] == []
