"""Deteksi kandidat hubungan antarregulasi (AMENDS / REVOKES / PARTIALLY_REVOKES) dengan aturan deterministik.

Hasilnya HANYA kandidat untuk diperiksa manusia: tidak membuat Relationship dan tidak mengubah status dokumen.
Setiap kandidat membawa kutipan bukti yang merupakan potongan persis dari teks sumber.
Sengaja konservatif: bila ragu, tidak ada kandidat.
"""
import re
from dataclasses import dataclass
from typing import Optional

from app.corpus import catalog


@dataclass(frozen=True)
class RefCandidate:
    relation_type: str
    target_number: str
    target_instrument: Optional[str]
    location: Optional[str]
    evidence: str
    needs_scope: bool = False   # True: pasal yang dicabut harus ditentukan peninjau
    method: str = "RULE"


_NUMBER = re.compile(
    r"\b(?:Nomor|No\.)\s+\d+\s+Tahun\s+\d{4}\b"
    r"|\b\d+(?:\s*/\s*\d+)?\s*/\s*(?:POJK|SEOJK|PBI|PADG|PADK|PDK)(?:\.\d{2})?\s*/\s*\d{4}\b"
    r"|\b(?:POJK|SEOJK|PBI|PADG|PADK|PDK|UU|PP|Perpres)\s+S-\d+/\d{4}\b", re.I)

_INSTRUMENTS = [  # urutan penting: nama yang lebih panjang lebih dulu
    (r"Surat\s+Edaran\s+Otoritas\s+Jasa\s+Keuangan|SEOJK", "SEOJK"),
    (r"Peraturan\s+Otoritas\s+Jasa\s+Keuangan|POJK", "POJK"),
    (r"Peraturan\s+Anggota\s+Dewan\s+Gubernur|PADG", "PADG"),
    (r"Peraturan\s+Anggota\s+Dewan\s+Komisioner|PADK", "PADK"),
    (r"Peraturan\s+Dewan\s+Komisioner|PDK", "PDK"),
    (r"Peraturan\s+Bank\s+Indonesia|PBI", "PBI"),
    (r"Peraturan\s+Pemerintah\s+Pengganti\s+Undang-Undang|PERPPU", "PERPPU"),
    (r"Peraturan\s+Pemerintah|\bPP\b", "PP"),
    (r"Peraturan\s+Presiden|Perpres", "PERPRES"),
    (r"Undang-Undang|\bUU\b", "UU"),
    # jenis di luar daftar RCIP: dicatat agar nomornya tidak dikira UU/PP
    (r"Peraturan\s+Menteri", "PERMEN"),
    (r"Keputusan\s+Presiden", "KEPPRES"),
]

_HEADING = re.compile(r"^[ \t]*(?:Pasal[ \t]+\d+[A-Z]?|BAB[ \t]+[IVXLC]+)[ \t]*\r?$", re.M)
# titik akhir kalimat; bukan "No. 3", penanda daftar "a." / "1."
_SENTENCE_END = re.compile(r"(?<!\bNo)(?<!\bNomor)(?<!\b[a-z])(?<!\b\d)(?<!\b\d\d)\.(?=\s+[A-Z(]|\s*$)")

_REVOKE = re.compile(r"(?:dicabut\s+dan\s+)?dinyatakan\s+(?:dicabut|tidak\s+(?:lagi\s+)?berlaku)", re.I)
_NOT_OURS_BEFORE = re.compile(r"\b(?:telah|sudah|dapat|akan|tidak|belum)\s*$", re.I)
_NOT_OURS_AFTER = re.compile(r"^\s*(?:oleh|dengan|berdasarkan)\b", re.I)
_LEAD = re.compile(r"^.*?\bmulai\s+berlaku\s*[,:]", re.I | re.S)
_NOT_A_REGULATION = re.compile(r"^\W*(?:izin|persetujuan|sanksi|tanda\s+(?:terdaftar|daftar)|pendaftaran|sertifikat)\b",
                               re.I)
# pemisah antar-rujukan; setelah salah satunya, "tentang <judul>" sebelumnya dianggap selesai
_DELIMITER = re.compile(
    r";|:|\)\s*(?:,|dan\b|serta\b)|\bsebagaimana\s+(?:telah\s+)?(?:beberapa\s+kali\s+)?(?:terakhir\s+)?diubah\b"
    r"|,\s*(?:dan\s+|serta\s+)?(?=(?:Peraturan|Surat\s+Edaran|Undang-Undang|POJK|SEOJK|PBI|PADG)\b)", re.I)
_DERIVED = re.compile(r"\b(?:peraturan\s+pelaksanaan|pelaksanaan\s+dari|bertentangan\s+dengan|berdasarkan)\b", re.I)
_PART_BEFORE = re.compile(
    r"\b(?:Pasal|ayat|huruf|angka|BAB|Bagian|Paragraf|Lampiran|Romawi)\s+\(?(?:\d|[IVXL]+\b|[a-z]\b)"
    r"|\bsebagian\b|\bketentuan\s+mengenai\b", re.I)
_PART_AFTER = re.compile(r"\bsepanjang\s+(?:yang\s+)?(?:mengatur|mengenai|berkaitan|terkait)\b|\bkecuali\b", re.I)


def _instrument(number: str, before: str) -> Optional[str]:
    """Jenis instrumen dari nomornya sendiri, atau dari nama jenis terdekat sebelum nomor."""
    if m := re.search(r"(SEOJK|POJK|PADG|PADK|PDK|PBI)", number, re.I):
        return m.group(1).upper()
    if m := re.match(r"(UU|PP|Perpres)\s", number, re.I):
        return m.group(1).upper()
    best, end = None, -1
    for pattern, kind in _INSTRUMENTS:
        for m in re.finditer(pattern, before, re.I):
            if m.end() > end:
                best, end = kind, m.end()
    return best


def _sentences(text: str):
    """(awal, akhir, lokasi) tiap kalimat. Judul 'Pasal N'/'BAB' selalu memutus kalimat."""
    location, pos = None, 0
    for heading in [*_HEADING.finditer(text), None]:
        stop = heading.start() if heading else len(text)
        start = pos
        for end in [m.end() for m in _SENTENCE_END.finditer(text, pos, stop)] + [stop]:
            if end > start:
                yield start, end, location
            start = end
        if heading:
            location, pos = " ".join(heading.group(0).split()), heading.end()


def _amends(text: str):
    """Hanya dari judul di halaman depan: 'TENTANG PERUBAHAN [KEDUA] ATAS <peraturan> NOMOR ...'."""
    first = re.search(r"\bTENTANG\b", text[:6000])
    if not first:
        return
    title = re.compile(r"\s+PERUBAHAN\s+(?:(?:KEDUA|KETIGA|KEEMPAT|KELIMA|KEENAM|KETUJUH)\s+)?ATAS\b",
                       re.I).match(text, first.end())
    if not title:
        return
    stop = re.compile(r"\bDENGAN\s+RAHMAT\b|\bDEWAN\s+KOMISIONER,|\bYth\.|\btentang\b", re.I).search(text, title.end())
    part = text[title.end():stop.start() if stop else title.end() + 400]
    if m := _NUMBER.search(part):
        yield ("AMENDS", m.group(0), _instrument(m.group(0), part[:m.start()]), "Judul",
               text[first.start():title.end() + m.end()], False)


def _revokes(text: str):
    for start, end, location in _sentences(text):
        sentence = text[start:end].strip()
        trigger = _REVOKE.search(sentence)
        if not trigger or _NOT_OURS_BEFORE.search(sentence[:trigger.start()]) \
                or _NOT_OURS_AFTER.match(sentence[trigger.end():]):
            continue
        # bentuk "dinyatakan tidak berlaku: a. ...; b. ..." -> daftar ada setelah frasa pemicu
        if sentence[trigger.end():].lstrip().startswith(":"):
            body = sentence[trigger.end():]
        else:
            body = sentence[:trigger.start()]
        body = _LEAD.sub("", body)
        if _NOT_A_REGULATION.match(body):
            continue
        cuts = [0] + [m.end() for m in _DELIMITER.finditer(body)] + [len(body)]
        for a, b in zip(cuts, cuts[1:]):
            item = body[a:b]
            # nomor setelah "tentang" adalah bagian judul, bukan peraturan yang dicabut
            title = re.search(r"\btentang\b", item, re.I)
            head = item[:title.start()] if title else item
            previous = 0
            for m in _NUMBER.finditer(head):
                before = head[previous:m.start()]
                previous = m.end()
                if _DERIVED.search(head[:m.start()]):
                    continue
                partial = bool(_PART_BEFORE.search(before) or _PART_AFTER.search(item[m.end():]))
                yield ("PARTIALLY_REVOKES" if partial else "REVOKES", m.group(0),
                       _instrument(m.group(0), body[:a + m.start()]), location, sentence, partial)


def detect_references(text: Optional[str], self_number: Optional[str] = None,
                      self_instrument: Optional[str] = None) -> list[RefCandidate]:
    """Kandidat hubungan dari teks sumber. `self_*` mencegah dokumen merujuk dirinya sendiri."""
    if not text:
        return []
    own = catalog.number_key(self_number) if self_number else None
    found: dict[tuple, RefCandidate] = {}
    for relation, raw, instrument, location, evidence, scope in [*_amends(text), *_revokes(text)]:
        number = catalog.normalise_number(re.sub(r"^No\.", "Nomor", raw, flags=re.I))
        key = catalog.number_key(number)
        # "NOMOR 4 TAHUN 2023" dipakai UU maupun PP: sama nomor baru berarti dirinya bila jenisnya tidak berbeda
        same_kind = not (instrument and self_instrument) or instrument == self_instrument.upper()
        if (key == own and same_kind) or evidence not in text:
            continue
        found.setdefault((relation, key, instrument),
                         RefCandidate(relation, number, instrument, location, evidence, scope))
    return list(found.values())
