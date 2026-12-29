"""Pengambilan & pengolahan dokumen otomatis: metadata dari teks, validasi/grounding, simpan ke tabel, duplikat."""
import json
import random
from pathlib import Path

import pymupdf

from app.corpus import autofetch, services
from tests.conftest import P, login

KORPUS = Path(__file__).resolve().parents[1] / "data" / "korpus"


def _text(folder: str) -> str:
    pdf = next((KORPUS / folder / "berkas").glob("*.pdf"))
    return services.extract_text(pdf.name, pdf.read_bytes()).text


def test_rule_metadata_on_real_pojk():
    t = _text("16_POJK_04_2020-397689")
    m = autofetch.rule_metadata(t)
    assert (m.canonical_number, m.instrument_type) == ("16/POJK.04/2020", "POJK")
    assert m.title_id.startswith("PELAKSANAAN RAPAT UMUM PEMEGANG SAHAM")
    assert str(m.enacted_date) == "2020-04-20" and str(m.promulgated_date) == "2020-04-21"
    assert str(m.effective_date) == "2020-04-21" and m.effective_basis == "TEKS"
    assert m.gazette_ref.endswith("TAHUN 2020 NOMOR 104")
    assert autofetch.validate(m, t) == []


def test_llm_value_not_in_text_is_rejected():
    t = _text("1_POJK_04_2021-8c76f5")
    rule = autofetch.rule_metadata(t)
    fake = autofetch.LlmOut(canonical_number="99/POJK.01/2099", title_id="JUDUL KARANGAN")
    merged = autofetch.merge(rule, fake, t)
    assert merged.method == "RULE" and merged.canonical_number == "1/POJK.04/2021"


def _pdf(number: str) -> bytes:
    doc = pymupdf.open()
    lines = ["PERATURAN OTORITAS JASA KEUANGAN", "REPUBLIK INDONESIA", f"NOMOR {number}", "TENTANG",
             "UJI PENGAMBILAN OTOMATIS BANK UMUM", "DENGAN RAHMAT TUHAN YANG MAHA ESA", "BAB I", "Pasal 1",
             "Bank wajib menyampaikan laporan bulanan.", "Pasal 2",
             "Peraturan ini mulai berlaku pada tanggal diundangkan.", "Ditetapkan di Jakarta",
             "pada tanggal 1 Juli 2026", "Diundangkan di Jakarta", "pada tanggal 2 Juli 2026"]
    page = doc.new_page()
    for i, ln in enumerate(lines):
        page.insert_text((60, 60 + 22 * i), ln, fontsize=11)
    return doc.tobytes()


def test_autofetch_endpoint_ingests_then_skips_duplicate(client, monkeypatch, tmp_path):
    number = f"{random.randint(100, 999)}/POJK.03/2026"
    data = _pdf(number)
    watch = tmp_path / "watch.json"
    watch.write_text(json.dumps([{"download_url": "https://example.test/uji.pdf",
                                  "origin_url": "https://www.ojk.go.id/id/regulasi/uji"}]))
    monkeypatch.setattr(autofetch, "WATCHLIST", watch)
    monkeypatch.setattr(autofetch, "_fetch", lambda url, allowed: data)
    h = login(client, "analyst")

    r = client.post(f"{P}/corpus/autofetch/run", headers=h)
    assert r.status_code == 200, r.text
    res = r.json()["data"][0]
    assert res["status"] == "INGESTED" and res["document"] == number and res["provisions"] >= 2
    assert res["metadata"]["effective_date"] == "2026-07-02" and res["issues"] == []

    docs = client.get(f"{P}/corpus/documents", headers=h).json()["data"]
    d = next(x for x in docs if x["canonical_number"] == number)
    assert d["versions"][0]["state"] == "SEGMENTED_DRAFT"          # tetap menunggu pemeriksaan analis
    assert d["versions"][0]["origin_url"] == "https://www.ojk.go.id/id/regulasi/uji"

    again = client.post(f"{P}/corpus/autofetch/run", headers=h).json()["data"][0]
    assert again["status"] == "SKIPPED" and "sha256" in again["reason"]
    runs = client.get(f"{P}/corpus/autofetch/runs", headers=h).json()["data"]
    assert any(e["action"] == "AUTOFETCH_INGESTED" for e in runs)


def test_autofetch_forbidden_for_executive(client):
    assert client.post(f"{P}/corpus/autofetch/run", headers=login(client, "executive")).status_code == 403