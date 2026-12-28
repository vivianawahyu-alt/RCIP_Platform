"""Ringkasan perubahan berbasis aturan (tanpa AI). Murni: tidak menyentuh database.

items = [{"provision", "action", "old_text", "new_text"}]
action = MODIFIED | ADDED | DELETED | RENUMBERED | UNCHANGED | NEEDS_REVIEW
"""
import difflib

MAX_EDITS = 3


def _short(text: str, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def _edits(old: str, new: str) -> str:
    a, b = (old or "").split(), (new or "").split()
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        before, after = _short(" ".join(a[i1:i2]), 80), _short(" ".join(b[j1:j2]), 80)
        if tag == "replace":
            out.append(f'"{before}" menjadi "{after}"')
        elif tag == "delete":
            out.append(f'"{before}" dihapus')
        elif tag == "insert":
            out.append(f'"{after}" ditambahkan')
    more = f"; dan {len(out) - MAX_EDITS} perubahan lain" if len(out) > MAX_EDITS else ""
    return "; ".join(out[:MAX_EDITS]) + more


def rule_point(item: dict) -> dict:
    label, action = item.get("provision") or "Instruksi", item["action"]
    if action == "MODIFIED":
        text = f"{label} diubah: {_edits(item['old_text'], item['new_text'])}."
    elif action == "ADDED":
        text = f"{label} ditambahkan: {_short(item['new_text'])}"
    elif action == "DELETED":
        text = f"{label} dihapus. Bunyi lama: {_short(item['old_text'])}"
    elif action == "RENUMBERED":
        text = f"{label} hanya berganti nomor; teksnya sama."
    else:
        text = f"{label} belum dapat dibaca otomatis; periksa teks aslinya."
    return {"provision": item.get("provision"), "summary": text}
