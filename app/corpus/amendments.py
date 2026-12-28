"""Membaca instruksi perubahan di dalam "Pasal I" peraturan perubahan (aturan deterministik, tanpa AI).

Prinsip: bila sebuah butir tidak bisa dibaca dengan pasti, hasilnya NEEDS_REVIEW, bukan tebakan.
Modul ini murni (tidak menyentuh database).
"""
import re

from app.corpus.diff_engine import compare_texts

# awal butir: "1. Ketentuan ...", "2. Di antara ...", "3. Pasal 6 dihapus."
_ITEM = re.compile(r"^[ \t]*\d+\.[ \t]+(?=(?:Ketentuan|Di[ \t]?antara|Pasal|BAB|Judul|Penjelasan)\b)", re.M)
# judul pasal yang berdiri sendiri di satu baris
_HEAD = re.compile(r"^[ \t]*Pasal[ \t]+(\d+[A-Z]?)[ \t]*$", re.M)
_DELETE = re.compile(r"^Pasal\s+(\d+[A-Z]?)\s+dihapus\s*[.;]?$", re.I)


def _op(action: str, number, new_text, instruction: str) -> dict:
    return {"action": action, "provision": f"Pasal {number}" if number else None,
            "new_text": new_text, "instruction": " ".join(instruction.split())}


def parse_amendments(pasal_one: str) -> list[dict]:
    """Daftar operasi: action = MODIFIED | ADDED | DELETED | NEEDS_REVIEW."""
    starts = [m.end() for m in _ITEM.finditer(pasal_one)]
    marks = [m.start() for m in _ITEM.finditer(pasal_one)]
    ops = []
    for i, start in enumerate(starts):
        item = pasal_one[start:marks[i + 1] if i + 1 < len(marks) else len(pasal_one)].strip()
        flat = " ".join(item.split())
        if m := _DELETE.match(flat):
            ops.append(_op("DELETED", m.group(1), None, flat))
            continue
        heads = list(_HEAD.finditer(item))
        if not heads or not re.search(r"\bberbunyi\b", item[:heads[0].start()], re.I):
            ops.append(_op("NEEDS_REVIEW", None, None, flat[:300]))
            continue
        instruction = item[:heads[0].start()]
        for j, h in enumerate(heads):
            body = item[h.end():heads[j + 1].start() if j + 1 < len(heads) else len(item)].strip()
            number = h.group(1)
            inserted = re.search(r"\bdisisipkan\b.*\bPasal\s+" + number + r"\b", " ".join(instruction.split()), re.I)
            if re.fullmatch(r"dihapus\s*\.?", body, re.I):
                ops.append(_op("DELETED", number, None, instruction))
            elif not body:
                ops.append(_op("NEEDS_REVIEW", number, None, instruction))
            else:
                ops.append(_op("ADDED" if inserted else "MODIFIED", number, body, instruction))
    return ops


def preview_changes(base: dict[str, str], ops: list[dict]) -> list[dict]:
    """base = {"Pasal 5": teks} dari peraturan induk. Menambah diff tiap operasi terhadap induk."""
    out = []
    for op in ops:
        label, action = op["provision"], op["action"]
        old = base.get(label)
        item = {**op, "old_text": old, "diff_html": None, "similarity": None}
        # pasal yang diubah/dihapus harus ada di induk; pasal sisipan tidak boleh sudah ada
        if (action in ("MODIFIED", "DELETED") and old is None) or (action == "ADDED" and old is not None):
            item["action"] = "NEEDS_REVIEW"
        elif action == "MODIFIED":
            result = compare_texts(old, op["new_text"])
            item.update(diff_html=result["diff_html"], similarity=result["similarity"])
            if result["change_type"] is None:
                item["action"] = "UNCHANGED"
        out.append(item)
    return out