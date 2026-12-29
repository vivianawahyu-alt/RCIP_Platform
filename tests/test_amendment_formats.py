"""Pola penulisan yang dijumpai pada POJK perubahan asli."""
from app.corpus.amendments import parse_amendments, preview_changes


def test_ketentuan_pasal_dihapus():
    ops = parse_amendments("diubah sebagai berikut:\n1. Ketentuan Pasal 4 dihapus.")
    assert [(o["action"], o["provision"]) for o in ops] == [("DELETED", "Pasal 4")]


def test_page_numbers_do_not_count_as_changes():
    ops = parse_amendments("1. Ketentuan Pasal 6 diubah sehingga berbunyi sebagai berikut:\nPasal 6\n"
                           "Bank wajib melakukan\n- 5 -\npemantauan.")
    assert preview_changes({"Pasal 6": "Bank wajib melakukan\npemantauan."}, ops)[0]["action"] == "UNCHANGED"


def test_jdih_watermark_is_not_part_of_the_article():
    ops = parse_amendments("1.\nKetentuan Pasal 6 diubah sehingga berbunyi sebagai berikut:\nPasal 6\n"
                           "Bank wajib memantau.\nhttps://jdih.ojk.go.id/\n")
    assert ops[0]["new_text"] == "Bank wajib memantau."


def test_link_inside_a_sentence_is_removed():
    ops = parse_amendments("1.\nKetentuan Pasal 6 diubah sehingga berbunyi sebagai berikut:\nPasal 6\n"
                           "Dana untuk mendanai https://jdih.ojk.go.id/ aktivitas Bank.")
    assert ops[0]["new_text"] == "Dana untuk mendanai aktivitas Bank."
