from app.corpus.amendments import compare_ayat, compare_huruf, split_ayat, split_huruf, untouched_provisions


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


def test_huruf_changes_inside_ayat():
    old = "(1) Bank wajib:\na. melapor;\nb. mencatat; dan\nc. menyimpan."
    new = "(1) Bank wajib:\na. melapor;\nb. mencatat secara daring; dan\nc. dihapus.\nd. mengaudit."
    huruf = compare_ayat(old, new)[0]["huruf"]
    assert [(h["huruf"], h["action"]) for h in huruf] == [
        ("a", "UNCHANGED"), ("b", "MODIFIED"), ("c", "DELETED"), ("d", "ADDED")]


def test_huruf_without_ayat_and_unclear_order():
    out = compare_huruf("Bank wajib:\na. melapor;\nb. mencatat.", "Bank dapat:\na. melapor;\nb. mencatat.")
    assert [(h["huruf"], h["action"]) for h in out] == [("", "MODIFIED"), ("a", "UNCHANGED"), ("b", "UNCHANGED")]
    assert split_huruf("a. satu;\nc. tiga.") is None


def test_untouched_provisions_flags_unclear_instruction():
    base = {"Pasal 10": "x", "Pasal 2": "y", "Pasal 1": "z"}
    ops = [{"action": "MODIFIED", "provision": "Pasal 1"}]
    assert untouched_provisions(base, ops) == {"provisions": ["Pasal 2", "Pasal 10"], "complete": True}
    assert untouched_provisions(base, ops + [{"action": "NEEDS_REVIEW", "provision": None}])["complete"] is False
    assert untouched_provisions(base, []) == {"provisions": [], "complete": False}
