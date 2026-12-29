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


def test_nested_amendment_is_not_guessed():
    text = """1. Ketentuan Pasal 9 pada angka 9 dalam Pasal 4 BAB
II diubah sehingga berbunyi sebagai berikut:
Pasal 9
Isi baru.
2. Di antara angka 17 dan angka 18 dalam Pasal 5 BAB II disisipkan 1 (satu) angka, yakni angka 17a sehingga
berbunyi sebagai berikut:
17a. Di antara Pasal 20 dan Pasal 21 disisipkan 1 (satu) pasal, yakni Pasal 20A sehingga berbunyi sebagai berikut:
Pasal 20A
Isi sisipan.
3. Ketentuan angka 5 dalam Pasal 1 diubah sehingga berbunyi sebagai berikut:
Pasal 1
Definisi baru.
"""
    got = [(o["action"], o["provision"]) for o in parse_amendments(text)]
    assert got == [("NEEDS_REVIEW", None), ("NEEDS_REVIEW", None), ("MODIFIED", "Pasal 1")]


def test_single_amendment_without_item_number():
    text = ("Ketentuan Pasal 40 dalam Peraturan Otoritas Jasa Keuangan Nomor 49 Tahun 2024 diubah sebagai\n"
            "berikut:\n\nPasal 40\nBagi Lembaga Keuangan Mikro:\na. satu;\nb. dua.")
    ops = parse_amendments(text)
    assert [(o["action"], o["provision"]) for o in ops] == [("MODIFIED", "Pasal 40")]
    assert ops[0]["new_text"].startswith("Bagi Lembaga")


def test_unclear_single_instruction_is_flagged_not_ignored():
    ops = parse_amendments("Lampiran diubah sebagaimana tercantum dalam lampiran.")
    assert [o["action"] for o in ops] == ["NEEDS_REVIEW"]


def test_paragraph_items_do_not_leak_into_previous_article():
    text = ("1. Ketentuan Pasal 3 diubah sehingga berbunyi sebagai berikut:\nPasal 3\nBank wajib memantau.\n"
            "2. Paragraf 1 Bagian Kesatu Bab II dihapus.\n3. Bagian Kedua Bab VIII dihapus.")
    ops = parse_amendments(text)
    assert [o["action"] for o in ops] == ["MODIFIED", "NEEDS_REVIEW", "NEEDS_REVIEW"]
    assert ops[0]["new_text"] == "Bank wajib memantau."


def test_wrapped_reference_is_not_a_new_article():
    """Kasus dari POJK 29/2025: rujukan yang jatuh sendirian di satu baris."""
    ops = parse_amendments("1.\nKetentuan Pasal 142 diubah sehingga berbunyi sebagai berikut:\nPasal 142\n"
                           "Kegiatan usaha sebagaimana dimaksud dalam\nPasal 141\ndilaksanakan dengan akad.")
    assert [(o["provision"], o["new_text"].endswith("dengan akad.")) for o in ops] == [("Pasal 142", True)]


def test_two_inserted_articles_are_still_read():
    ops = parse_amendments("1.\nDi antara Pasal 1 dan Pasal 2 disisipkan 2 (dua) pasal, yakni Pasal 1A dan Pasal 1B "
                           "sehingga berbunyi sebagai berikut:\nPasal 1A\nBank wajib melapor.\n\nPasal 1B\nBank wajib mencatat.")
    assert [(o["action"], o["provision"]) for o in ops] == [("ADDED", "Pasal 1A"), ("ADDED", "Pasal 1B")]
