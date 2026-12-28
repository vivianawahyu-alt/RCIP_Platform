from app.corpus.amendments import compare_ayat, split_ayat


def test_ayat_changes_are_classified():
    old = "(1) Bank wajib melapor.\n(2) Laporan paling lambat 10 hari.\n(3) Laporan tertulis."
    new = "(1) Bank wajib melapor.\n(2) Laporan paling lambat 5 hari.\n(3) Dihapus.\n(4) Bank menyimpan arsip."
    assert [(a["ayat"], a["action"]) for a in compare_ayat(old, new)] == [
        ("1", "UNCHANGED"), ("2", "MODIFIED"), ("3", "DELETED"), ("4", "ADDED")]


def test_wrapped_reference_is_not_a_new_ayat():
    parts = split_ayat("(1) Bank wajib melapor.\n(2) Pelanggaran atas ayat\n(1) dikenai sanksi.")
    assert list(parts) == ["1", "2"]


def test_unclear_numbering_returns_nothing():
    assert split_ayat("Bank wajib melapor.") is None
    assert split_ayat("(1) Satu.\n(3) Tiga.") is None
