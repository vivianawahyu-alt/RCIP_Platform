"""Butir 15: saran kesesuaian bukti (baca saja, keputusan tetap manusia)."""
from app.compliance.evidence_check import check, read_evidence_text

OB = "Wajib menyampaikan laporan insiden kepada OJK"


def test_matching_unrelated_and_unreadable():
    ok = check(OB, "Tanda terima penyampaian laporan insiden", "Tanda terima: laporan insiden disampaikan ke OJK")
    assert ok["status"] == "ADA_INDIKASI" and ok["expected_source"] == "KEWAJIBAN"
    no = check(OB, None, "Resep nasi goreng kampung")
    assert no["status"] == "TIDAK_ADA_INDIKASI" and no["expected_source"] == "SARAN" and no["missing"]
    assert check(OB, None, "")["status"] == "TIDAK_TERBACA"


def test_unsupported_or_broken_files_are_unreadable():
    assert read_evidence_text("foto.png", b"\x89PNG") == ""
    assert read_evidence_text("rusak.pdf", b"bukan pdf") == ""
    assert read_evidence_text("a.csv", b"tanggal,insiden") == "tanggal,insiden"


def test_measurable_requirements():
    ob = "Wajib menyampaikan laporan setiap bulan paling lambat 10 (sepuluh) hari kerja dan menjaga rasio 100%"
    r = check(ob, None, "Laporan bulanan dikirim 10 hari kerja setelah akhir periode, rasio 90 persen")
    got = {i["value"]: i["mentioned"] for i in r["requirements"]}
    assert got == {"10 hari kerja": True, "100%": False, "bulanan": True}
    assert check(OB, None, "laporan insiden")["requirements"] == []
