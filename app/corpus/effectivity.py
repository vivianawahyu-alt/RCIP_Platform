"""Waktu keberlakuan regulasi dari teks (aturan deterministik, tanpa AI).

Prinsip: tanggal hanya diisi bila tertulis atau mengikuti langsung dari tanggal ditetapkan/diundangkan.
Selain itu `effective_basis = NEEDS_REVIEW` dan keputusan ada di Analis. Bukti = potongan persis teks sumber.
"""
import calendar
import re
from datetime import date, timedelta
from typing import Optional

_MONTHS = {m: i + 1 for i, m in enumerate(["januari", "februari", "maret", "april", "mei", "juni", "juli",
                                           "agustus", "september", "oktober", "november", "desember"])}
_MONTHS.update(pebruari=2, nopember=11)  # ejaan lama
# "1 Januari 2023", "1 (satu) Januari 2023", "01-01-2023" (urutan hari-bulan-tahun)
DATE = (r"(?<!\d)(\d{1,2})(?:\s*\([^)]{0,30}\)\s*|\s+|\s*[-/]\s*)([A-Za-z]+|\d{1,2})(?:\s+|\s*[-/]\s*)"
        r"(\d{4})(?!\d)")

_MAIN = re.compile(r"\b(?:Peraturan|Undang-Undang|Surat\s+Edaran|Keputusan)\b[^.;:]{0,90}?\bini\s+mulai\s+berlaku\b"
                   r"(?!\s*,)", re.I)
_SENTENCE_END = re.compile(r"\.(?=\s+[A-Z(\-]|\s*$)|;")
_HEADING = re.compile(r"^[ \t]*(?:Pasal[ \t]+\d+[A-Z]?|BAB[ \t]+[IVXLC]+|[A-Z][A-Z \t]+)[ \t\r]*$", re.M)
_OFFSET = re.compile(r"(\d+)\s*(?:\([^)]{0,40}\)\s*)?(hari\s+kerja|hari|bulan|tahun)\b", re.I)


EXPIRED_LABEL = "Masa berlaku telah berakhir"


def expiry_fields(end_date: Optional[date], today: Optional[date] = None) -> dict:
    """Penanda terhitung untuk pembacaan API; status resmi regulasi tidak diubah."""
    expired = end_date is not None and end_date < (today or date.today())
    return {"end_date": end_date.isoformat() if end_date else None, "is_expired": expired,
            "expiry_label": EXPIRED_LABEL if expired else None}


def to_date(day: str, month: str, year: str) -> Optional[date]:
    try:
        return date(int(year), int(month) if month.isdigit() else _MONTHS[month.lower()], int(day))
    except (KeyError, ValueError):
        return None


def _add(base: date, amount: int, unit: str) -> Optional[date]:
    try:
        if unit == "hari":
            return base + timedelta(days=amount)
        if unit not in ("bulan", "tahun"):  # hari kerja: butuh kalender libur
            return None
        year, month = divmod(base.month - 1 + amount * (12 if unit == "tahun" else 1), 12)
        year, month = base.year + year, month + 1
        return date(year, month, min(base.day, calendar.monthrange(year, month)[1]))
    except (ValueError, OverflowError):
        return None


def _sentence(text: str, start: int, end: int) -> tuple[int, int]:
    """Batas kalimat yang memuat rentang [start, end)."""
    before = [m.end() for m in _SENTENCE_END.finditer(text, max(0, start - 400), start)]
    after = _SENTENCE_END.search(text, end, end + 400)
    return (before[-1] if before else max(0, start - 200)), (after.end() if after else min(len(text), end + 300))


def _clause(tail: str, enacted: Optional[date], promulgated: Optional[date]) -> tuple:
    """(aturan, tanggal pasti, usulan tanggal) dari kata-kata setelah 'mulai berlaku'."""
    tail = " ".join(tail.split())
    if re.search(r"\bsurut\b", tail, re.I):
        return "RETROACTIVE", None, None
    offset = _OFFSET.search(tail)
    if offset and re.search(r"setelah|terhitung|sejak", tail, re.I):
        base = promulgated if re.search(r"diundangkan", tail, re.I) else \
            enacted if re.search(r"ditetapkan", tail, re.I) else None
        # cara menghitung (H+N atau H+N+1) adalah penafsiran hukum: hanya usulan
        unit = " ".join(offset.group(2).lower().split())
        return "AFTER_OFFSET", None, _add(base, int(offset.group(1)), unit) if base else None
    lead = r"^(?:(?:pada|sejak|terhitung(?:\s+(?:sejak|mulai))?)\s+)?(?:saat\s+)?(?:tanggal\s+)?"
    if m := re.match(lead + r"(diundangkan|ditetapkan)\b", tail, re.I):
        promulgation = m.group(1).lower() == "diundangkan"
        value = promulgated if promulgation else enacted
        return ("ON_PROMULGATION" if promulgation else "ON_ENACTMENT"), value, None
    if m := re.match(lead + DATE, tail, re.I):
        return "EXPLICIT_DATE", to_date(*m.groups()), None
    return "UNRESOLVED", None, None  # mis. bergantung pada peristiwa/peraturan lain


def extract_effectivity(text: str, enacted: Optional[date], promulgated: Optional[date]) -> dict:
    mains, staged, transitional, revocations = [], [], [], []
    end_date = end_evidence = None

    for m in _MAIN.finditer(text):
        start, end = _sentence(text, m.start(), m.end())
        before = _HEADING.sub("", text[start:m.start()])
        if re.search(r"(?:saat|sejak|sebelum|setelah|sampai|berlakunya)\s*$", before, re.I):
            continue  # "Pada saat Peraturan ini mulai berlaku ..." bukan klausul berlaku
        evidence = text[m.start():end].strip()
        # "Ketentuan Pasal 5 (dalam) Peraturan ini ..."; judul baris "Pasal 9" saja bukan pengecualian
        if re.search(r"(?:\bketentuan\b[^.;]{0,40}\b(?:Pasal|ayat|BAB)\s+\(?[\dIVX]+[^.;]{0,60}"
                     r"|\b(?:Pasal|ayat|huruf|angka|BAB)\s+\(?[\dIVX]+\)?[^.;]{0,60}\b(?:dalam|pada|dari)\s*)$",
                     before, re.I):
            staged.append(evidence)  # hanya sebagian ketentuan
            continue
        mains.append((*_clause(text[m.end():end].rstrip(".; \n"), enacted, promulgated), evidence))
        if re.search(r"\bkecuali\b|\bbertahap\b|\bditunda\b", evidence, re.I):
            staged.append(evidence)

    for m in re.finditer(r"\b(?:Pasal|ayat|BAB)\s+[\dIVX]+[^.;]{0,120}?\bmulai\s+berlaku\s+(?:pada|sejak|setelah)"
                         r"[^.;]{0,160}|\b(?:ditunda|penundaan)\b[^.;]{0,100}?\bberlaku\w*[^.;]{0,100}", text, re.I):
        if not re.search(r"\bsaat\b|\bini\s+mulai\b", m.group(0), re.I):
            staged.append(m.group(0).strip())

    for m in re.finditer(r"tetap\s+berlaku|wajib\s+menyesuaikan|ini\s+mulai\s+berlaku\s+sampai\s+dengan\s*:", text, re.I):
        start, end = _sentence(text, m.start(), m.end())
        transitional.append(text[start:end].strip()[:400])

    if m := re.search(r"\bini\b[^.;]{0,120}?\bberlaku\s+sampai\s+(?:dengan\s+)?(?:tanggal\s+)?" + DATE, text, re.I):
        if not re.search(r"\bsaat\b", m.group(0), re.I):
            end_date, end_evidence = to_date(*m.groups()), m.group(0)

    for m in re.finditer(r"(?:dicabut\s+dan\s+)?dinyatakan\s+(?:dicabut|tidak\s+(?:lagi\s+)?berlaku)\s+"
                         r"(?:(?:terhitung|sejak|mulai|pada)\s+)+(?:tanggal\s+)?" + DATE, text, re.I):
        start, end = _sentence(text, m.start(), m.end())
        if value := to_date(*m.groups()):
            revocations.append({"date": value.isoformat(), "evidence": text[start:end].strip()})

    results = {(rule, value, proposed) for rule, value, proposed, _ in mains}
    if len(results) == 1:
        rule, value, proposed = results.pop()
    else:
        rule, value, proposed = ("CONFLICT" if results else "UNDECLARED"), None, None
    return {"effective_date": value, "effective_basis": "TEKS" if value else "NEEDS_REVIEW",
            "effective_rule": rule, "effective_evidence": mains[0][3] if mains else None,
            "effective_date_proposed": proposed, "staged": list(dict.fromkeys(staged))[:5],
            "transitional": list(dict.fromkeys(transitional))[:5], "end_date": end_date,
            "end_evidence": end_evidence, "revocation_dates": revocations[:10]}
