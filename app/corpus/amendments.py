"""Membaca instruksi perubahan di dalam "Pasal I" peraturan perubahan (aturan deterministik, tanpa AI).

Prinsip: bila sebuah butir tidak bisa dibaca dengan pasti, hasilnya NEEDS_REVIEW, bukan tebakan.
Modul ini murni (tidak menyentuh database).
"""
import re

from app.corpus.diff_engine import compare_texts

# awal butir: "1. Ketentuan ...", "2. Di antara ...", "3. Pasal 6 dihapus."
# \s+ : pada teks hasil ekstraksi PDF, nomor butir bisa berdiri di baris sendiri
# "Paragraf" dan "Bagian" harus diikuti nomor/urutan, agar rincian definisi biasa tidak dianggap butir
_ITEM = re.compile(r"^[ \t]*\d+\.\s+(?=(?:Ketentuan|Di[ \t]?antara|Pasal|BAB|Judul|Penjelasan|Paragraf\s+\d+"
                   r"|Bagian\s+Ke[a-z]+)\b)", re.M)
# judul pasal yang berdiri sendiri di satu baris
_HEAD = re.compile(r"^[ \t]*Pasal[ \t]+(\d+[A-Z]?)[ \t]*$", re.M)
_DELETE = re.compile(r"^(?:Ketentuan\s+)?Pasal\s+(\d+[A-Z]?)\s+dihapus\s*[.;]?$", re.I)


# hanya penjelasan yang berubah; bunyi pasalnya tetap
_EXPLAIN_ONLY = re.compile(r"^Ketentuan\s+(?:ayat\s+\(\d+[a-z]?\)\s+)?Pasal\s+(\d+[A-Z]?)\s+tetap\s+(?:dan|tetapi|namun)\s+Penjelasan\b", re.I)


# nomor halaman PDF yang berdiri sendiri, mis. "- 5 -"
_PAGE = re.compile(r"^[ \t]*-[ \t]*\d+[ \t]*-[ \t]*(?:\n|$)", re.M)


# tautan situs JDIH yang tercetak di tiap halaman PDF, satu baris sendiri
_WATERMARK = re.compile(r"^[ \t]*(?:https?://)?(?:www\.)?jdih\.[a-z.]+\.go\.id/?[ \t]*(?:\n|$)", re.M | re.I)


# tautan yang sama bisa terselip di tengah kalimat saat baris PDF disambung
_INLINE_LINK = re.compile(r"https?://(?:www\.)?jdih\.[a-z.]+\.go\.id/?[ \t]*", re.I)


def _clean(text: str) -> str:
    return _INLINE_LINK.sub("", _WATERMARK.sub("", _PAGE.sub("", text))).strip()


def _headings(text: str) -> list:
    """Judul pasal dalam satu butir. Judul kedua dst. hanya sah sesudah kalimat selesai: "... dimaksud dalam\\n
    Pasal 141" adalah rujukan yang terpotong baris, dan menganggapnya judul akan memotong pasal sebelumnya."""
    found = list(_HEAD.finditer(text))
    return found[:1] + [h for h in found[1:] if re.search(r"\.[\"”]?$", text[:h.start()].rstrip())]


def _op(action: str, number, new_text, instruction: str) -> dict:
    return {"action": action, "provision": f"Pasal {number}" if number else None,
            "new_text": new_text, "instruction": " ".join(instruction.split())}


# perubahan bersarang: peraturan yang diubah adalah peraturan perubahan juga, mis.
# "Pasal 9 pada angka 9 dalam Pasal 4". Nomor terdalam bukan pasal induk, jadi tidak boleh ditebak.
_NESTED = re.compile(r"\bPasal\s+\d+[A-Z]?\b.*?\bangka\s+\d+[a-z]?\s+dalam\s+Pasal\s+\d+"
                     r"|\bangka\s+\d+[a-z]?\s+dalam\s+Pasal\s+\d+.*?\bdisisipkan\b.*?\bangka\b", re.I)


def _single(text: str) -> list[dict]:
    """Peraturan yang hanya mengubah satu hal ditulis tanpa nomor butir. Selain pola yang pasti → NEEDS_REVIEW."""
    flat = " ".join(text.split())
    if not re.search(r"\b(diubah|disisipkan|dihapus|ditambahkan)\b", flat, re.I):
        return []
    heads = _headings(text)
    lead = " ".join(text[:heads[0].start() if heads else len(text)].split())
    unread = [_op("NEEDS_REVIEW", None, None, lead[:300])]
    if _NESTED.search(lead):
        return unread
    if not heads:
        m = re.search(r"\bKetentuan\s+Pasal\s+(\d+[A-Z]?)\b.*\bdihapus\s*\.?$", flat, re.I)
        return [_op("DELETED", m.group(1), None, flat)] if m else unread
    number = heads[0].group(1)
    body = text[heads[0].end():].strip()
    if len(heads) != 1 or not body or not re.search(r"\b(diubah sebagai berikut|berbunyi)\b", lead, re.I):
        return unread
    if re.search(r"\bdisisipkan\b.*\byakni\s+Pasal\s+" + number + r"\b", lead, re.I):
        return [_op("ADDED", number, body, lead)]
    if re.search(r"\bKetentuan\s+Pasal\s+" + number + r"\b.*\bdiubah\b", lead, re.I):
        return [_op("MODIFIED", number, body, lead)]
    return unread


def parse_amendments(pasal_one: str) -> list[dict]:
    """Daftar operasi: action = MODIFIED | ADDED | DELETED | NEEDS_REVIEW."""
    pasal_one = _clean(pasal_one)
    starts = [m.end() for m in _ITEM.finditer(pasal_one)]
    marks = [m.start() for m in _ITEM.finditer(pasal_one)]
    if not starts:
        return _single(pasal_one)
    ops = []
    for i, start in enumerate(starts):
        item = pasal_one[start:marks[i + 1] if i + 1 < len(marks) else len(pasal_one)].strip()
        flat = " ".join(item.split())
        first = _HEAD.search(item)
        lead = " ".join(item[:first.start() if first else len(item)].split())
        if _NESTED.search(lead):
            ops.append(_op("NEEDS_REVIEW", None, None, lead[:300]))
            continue
        if m := _DELETE.match(flat):
            ops.append(_op("DELETED", m.group(1), None, flat))
            continue
        if m := _EXPLAIN_ONLY.match(flat):
            ops.append(_op("UNCHANGED", m.group(1), None, flat))
            continue
        heads = _headings(item)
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


_HURUF = re.compile(r"^[ \t]*([a-z])(\d*)\.[ \t]+", re.M)


def split_huruf(text: str):
    """{"": pengantar, "a": isi, "a1": isi}. None bila tidak ada rincian huruf atau urutannya tidak pasti."""
    marks, last = [], "`"  # karakter sebelum "a"
    for m in _HURUF.finditer(text):
        if re.search(r"\bhuruf(\s+[a-z]\d*,?\s+(dan|atau|sampai dengan))?\s*$", text[:m.start()], re.I):
            continue  # rujukan yang terpotong baris, mis. "dalam huruf\na. ..."
        letter, number = m.group(1), m.group(2)
        if letter != (last if number else chr(ord(last) + 1)):
            return None
        marks.append((m.start(), m.end(), f"{letter}{number}"))
        last = letter
    if len(marks) < 2:
        return None
    ends = [start for start, _, _ in marks[1:]] + [len(text)]
    parts = {key: text[begin:end].strip() for (_, begin, key), end in zip(marks, ends)}
    if len(parts) != len(marks):
        return None
    return {"": text[:marks[0][0]].strip(), **parts}


def _part_changes(before: dict, after: dict, name: str) -> list[dict]:
    out = []
    keys = sorted(before.keys() | after.keys(), key=lambda k: (int(re.sub(r"\D", "", k) or 0), k)
                  if name == "ayat" else (k[:1], int(k[1:] or 0)))
    for key in keys:
        a, b = before.get(key), after.get(key)
        deleted = b is not None and re.fullmatch(r"dihapus\s*[.;]?", b, re.I)
        diff_html = None
        if a is None:
            action = "ADDED"
        elif b is None or deleted:
            action = "DELETED"
        else:
            result = compare_texts(a, b)
            action = "UNCHANGED" if result["change_type"] is None else "MODIFIED"
            diff_html = result["diff_html"] if action == "MODIFIED" else None
        out.append({name: key, "action": action, "old_text": a, "new_text": None if deleted else b,
                    "diff_html": diff_html})
    return out


def compare_huruf(old: str, new: str) -> list[dict]:
    """Diff per huruf; daftar kosong bila salah satu teks tidak bisa dipecah. Huruf "" = kalimat pengantar."""
    before, after = split_huruf(old), split_huruf(new)
    if not before or not after:
        return []
    return [x for x in _part_changes(before, after, "huruf") if x["huruf"] or x["action"] != "UNCHANGED"]


def compare_ayat(old: str, new: str) -> list[dict]:
    """Diff per ayat (dan huruf di dalamnya); daftar kosong bila salah satu teks tidak bisa dipecah."""
    before, after = split_ayat(old), split_ayat(new)
    if not before or not after:
        return []
    out = _part_changes(before, after, "ayat")
    for item in out:
        item["huruf"] = compare_huruf(item["old_text"], item["new_text"]) if item["action"] == "MODIFIED" else []
    return out


def untouched_provisions(base: dict[str, str], ops: list[dict]) -> dict:
    """Pasal induk yang tidak disebut instruksi mana pun. complete=False bila ada instruksi yang belum pasti."""
    touched = {op["provision"] for op in ops}
    unclear = not ops or any(op["action"] == "NEEDS_REVIEW" for op in ops)
    labels = [p for p in base if p not in touched] if ops else []
    labels.sort(key=lambda p: [int(x) if x.isdigit() else x for x in re.findall(r"\d+|[A-Z]+", p)])
    return {"provisions": labels, "complete": not unclear}


def preview_changes(base: dict[str, str], ops: list[dict]) -> list[dict]:
    """base = {"Pasal 5": teks} dari peraturan induk. Menambah diff tiap operasi terhadap induk."""
    out = []
    for op in ops:
        label, action = op["provision"], op["action"]
        old = _clean(base[label]) if label in base else None
        item = {**op, "old_text": old, "diff_html": None, "similarity": None, "ayat": [], "huruf": []}
        # pasal yang diubah/dihapus harus ada di induk; pasal sisipan tidak boleh sudah ada
        if (action in ("MODIFIED", "DELETED") and old is None) or (action == "ADDED" and old is not None):
            item["action"] = "NEEDS_REVIEW"
        elif action == "UNCHANGED":
            item["new_text"] = old
        elif action == "MODIFIED":
            result = compare_texts(old, op["new_text"])
            item.update(diff_html=result["diff_html"], similarity=result["similarity"],
                        ayat=compare_ayat(old, op["new_text"]))
            if not item["ayat"]:
                item["huruf"] = compare_huruf(old, op["new_text"])
            if result["change_type"] is None:
                item["action"] = "UNCHANGED"
        out.append(item)
    return out