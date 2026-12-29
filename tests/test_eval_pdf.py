from scripts import eval_pdf

TEXT = """Pasal I
Beberapa ketentuan diubah sebagai berikut:
1. Ketentuan Pasal 1 diubah sehingga berbunyi sebagai berikut:
Pasal 1
Bank wajib menyampaikan laporan.
2. Pasal 4 dihapus.

Pasal II
Peraturan ini mulai berlaku pada tanggal diundangkan.
"""


def test_report_and_bad_file(tmp_path, capsys):
    (tmp_path / "a.txt").write_text(TEXT, encoding="utf-8")
    (tmp_path / "rusak.pdf").write_bytes(b"bukan pdf")
    assert eval_pdf.main(str(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "Pasal 1: MODIFIED" in out and "Pasal 4: DELETED" in out
    assert "rusak.pdf: gagal dibaca" in out


def test_empty_folder(tmp_path):
    assert eval_pdf.main(str(tmp_path)) == 1
