"""Saran kesesuaian bukti terhadap kewajiban (butir 15), berbasis aturan kata kunci, tanpa AI.

Isi bukti dapat memuat data internal, jadi tidak dikirim ke layanan luar. Hasil hanya indikasi:
tidak pernah menyatakan kewajiban terpenuhi dan tidak mengubah status bukti.
"""
import re

from app.compliance.suggest import suggest
from app.corpus.services import extract_text
from app.shared.errors import AppError

_TEXT_EXT = (".txt", ".csv", ".md")
# kata umum yang ada di hampir semua dokumen, sehingga tidak menunjukkan kecocokan
_STOP = set("""yang dengan untuk dari pada atau dalam oleh kepada sebagai tidak wajib harus dapat telah akan
serta setiap paling lambat sedikit bank laporan dokumen catatan hasil daftar bukti sesuai berlaku
ketentuan sebagaimana dimaksud tersebut terhadap secara melakukan memiliki hari kerja""".split())


def read_evidence_text(filename: str, data: bytes) -> str:
    """Teks isi bukti; string kosong bila format tidak didukung atau tidak terbaca."""
    name = filename.lower()
    if name.endswith(_TEXT_EXT):
        return data.decode("utf-8", errors="ignore").strip()
    if name.endswith(".pdf"):
        try:
            return extract_text(filename, data).text.strip()
        except AppError:
            return ""
    return ""


def _stem(word: str) -> str:
    """Pemangkasan imbuhan sederhana: cukup untuk 'menyampaikan' ~ 'disampaikan'."""
    for prefix in ("meny", "meng", "mem", "men", "me", "peny", "peng", "pem", "pen", "di", "ber", "ter"):
        if word.startswith(prefix) and len(word) - len(prefix) >= 4:
            word = word[len(prefix):]
            break
    for suffix in ("kan", "nya", "an"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


def _keywords(text: str) -> dict[str, str]:
    """{akar kata: kata asli} tanpa kata umum."""
    words = re.findall(r"[a-z]{4,}", text.lower())
    return {_stem(w): w for w in words if w not in _STOP}


def check(obligation_text: str, required_evidence: str | None, evidence_text: str) -> dict:
    expected = (required_evidence or "").strip()
    source = "KEWAJIBAN" if expected else "SARAN"
    if not expected:
        expected = suggest(obligation_text)["evidence"]
    result = {"expected_evidence": expected or None, "expected_source": source if expected else None,
              "matched": [], "missing": []}
    if not evidence_text:
        return {**result, "status": "TIDAK_TERBACA"}
    wanted = _keywords(f"{expected} {obligation_text}")
    found = _keywords(evidence_text)
    result["matched"] = sorted(w for s, w in wanted.items() if s in found)
    result["missing"] = sorted(w for s, w in wanted.items() if s not in found)
    ratio = len(result["matched"]) / len(wanted) if wanted else 0
    if not result["matched"]:
        status = "TIDAK_ADA_INDIKASI"
    elif ratio >= 0.5:
        status = "ADA_INDIKASI"
    else:
        status = "INDIKASI_LEMAH"
    return {**result, "status": status}
