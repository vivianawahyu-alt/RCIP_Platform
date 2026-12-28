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
_DELETE = re.compile(r"^(?:Ketentuan\s+)?Pasal\s+(\d+[A-Z]?)\s+dihapus\s*[.;]?$", re.I)


# nomor halaman PDF yang berdiri sendiri, mis. "- 5 -"
_PAGE = re.compile(r"^[ \t]*-[ \t]*\d+[ \t]*-[ \t]*(?:\n|$)", re.M)


def _clean(text: str) -> str:
    return _PAGE.sub("", text).strip()


def _op(action: str, number, new_text, instruction: str) -> dict:
    return {"action": action, "provision": f"Pasal {number}" if number else None,
            "new_text": new_text, "instruction": " ".join(instruction.split())}


def parse_amendments(pasal_one: str) -> list[dict]:
    """Daftar operasi: action = MODIFIED | ADDED | DELETED | NEEDS_REVIEW."""
    pasal_one = _clean(pasal_one)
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


_AYAT = re.compile(r"^[ \t]*\((\d+)([a-z]?)\)[ \t]+", re.M)


def split_ayat(text: str):
    """{"1": isi, "1a": isi}. None bila pasal tidak berayat atau penomorannya tidak bisa dipastikan."""
    marks, last = [], 0
    for m in _AYAT.finditer(text):
        # "... pada ayat\n(1) dikenai" adalah rujukan yang terpotong baris, bukan awal ayat
        if re.search(r"\b(ayat|dan|atau|sampai dengan)\s*$", text[:m.start()], re.I):
            continue
        number, letter = int(m.group(1)), m.group(2)
        if number != (last if letter else last + 1):
            return None
        marks.append((m.start(), m.end(), f"{number}{letter}"))
        last = number
    if not marks or text[:marks[0][0]].strip():
        return None
    ends = [start for start, _, _ in marks[1:]] + [len(text)]
    parts = {key: text[begin:end].strip() for (_, begin, key), end in zip(marks, ends)}
    return parts if len(parts) == len(marks) else None


def compare_ayat(old: str, new: str) -> list[dict]:
    """Diff per ayat; daftar kosong bila salah satu teks tidak bisa dipecah."""
    before, after = split_ayat(old), split_ayat(new)
    if not before or not after:
        return []
    out = []
    keys = sorted(before.keys() | after.keys(), key=lambda k: (int(k.rstrip("abcdefghijklmnopqrstuvwxyz")), k))
    for key in keys:
        a, b = before.get(key), after.get(key)
        deleted = b is not None and re.fullmatch(r"dihapus\s*\.?", b, re.I)
        diff_html = None
        if a is None:
            action = "ADDED"
        elif b is None or deleted:
            action = "DELETED"
        else:
            result = compare_texts(a, b)
            action = "UNCHANGED" if result["change_type"] is None else "MODIFIED"
            diff_html = result["diff_html"] if action == "MODIFIED" else None
        out.append({"ayat": key, "action": action, "old_text": a, "new_text": None if deleted else b,
                    "diff_html": diff_html})
    return out


def preview_changes(base: dict[str, str], ops: list[dict]) -> list[dict]:
    """base = {"Pasal 5": teks} dari peraturan induk. Menambah diff tiap operasi terhadap induk."""
    out = []
    for op in ops:
        label, action = op["provision"], op["action"]
        old = _clean(base[label]) if label in base else None
        item = {**op, "old_text": old, "diff_html": None, "similarity": None, "ayat": []}
        # pasal yang diubah/dihapus harus ada di induk; pasal sisipan tidak boleh sudah ada
        if (action in ("MODIFIED", "DELETED") and old is None) or (action == "ADDED" and old is not None):
            item["action"] = "NEEDS_REVIEW"
        elif action == "MODIFIED":
            result = compare_texts(old, op["new_text"])
            item.update(diff_html=result["diff_html"], similarity=result["similarity"],
                        ayat=compare_ayat(old, op["new_text"]))
            if result["change_type"] is None:
                item["action"] = "UNCHANGED"
        out.append(item)
    return out