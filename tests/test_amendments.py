from app.corpus.amendments import parse_amendments, preview_changes

PASAL_I = """Beberapa ketentuan dalam Peraturan diubah sebagai berikut:
1. Ketentuan Pasal 1 diubah sehingga berbunyi sebagai berikut:
Pasal 1
Bank wajib melapor paling lambat 5 hari kerja.
2. Di antara Pasal 1 dan Pasal 2 disisipkan 1 (satu) pasal, yakni Pasal 1A sehingga berbunyi sebagai berikut:
Pasal 1A
Laporan disampaikan secara daring.
3. Pasal 2 dihapus.
4. Ketentuan ayat (2) Pasal 3 diubah.
"""

BASE = {"Pasal 1": "Bank wajib melapor paling lambat 10 hari kerja.", "Pasal 2": "Laporan dibuat tertulis."}


def test_parse_reads_each_instruction():
    ops = parse_amendments(PASAL_I)
    assert [(o["action"], o["provision"]) for o in ops] == [
        ("MODIFIED", "Pasal 1"), ("ADDED", "Pasal 1A"), ("DELETED", "Pasal 2"), ("NEEDS_REVIEW", None)]
    assert ops[0]["new_text"] == "Bank wajib melapor paling lambat 5 hari kerja."


def test_preview_diffs_against_base():
    out = preview_changes(BASE, parse_amendments(PASAL_I))
    assert "<del>10</del> <ins>5</ins>" in out[0]["diff_html"]
    assert out[2]["old_text"] == BASE["Pasal 2"]


def test_missing_base_provision_needs_review():
    out = preview_changes({}, parse_amendments(PASAL_I))
    assert [o["action"] for o in out] == ["NEEDS_REVIEW", "ADDED", "NEEDS_REVIEW", "NEEDS_REVIEW"]


def test_text_without_instructions_returns_nothing():
    assert parse_amendments("Peraturan ini mulai berlaku pada tanggal diundangkan.") == []
