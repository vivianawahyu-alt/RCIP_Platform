"""Saran risiko & kontrol berbasis aturan kata kunci (tanpa AI). Selalu draf: manusia yang memutuskan.

Berlaku lintas industri. Bila tidak ada petunjuk yang jelas, tingkat = UNKNOWN (tidak ditebak).
"""
import re
from typing import Literal

from pydantic import BaseModel


class Suggestion(BaseModel):
    """Kontrak keluaran saran; berlaku juga bila kelak diisi LLM."""
    risk_title: str
    severity: Literal["LOW", "MEDIUM", "HIGH", "UNKNOWN"]
    reason: str
    control_title: str
    evidence: str
    origin: Literal["RULES", "AI"]
    status: Literal["NEEDS_REVIEW", "UNKNOWN"]  # UNKNOWN: tidak ada petunjuk sama sekali
    validation: Literal["DRAFT"] = "DRAFT"  # saran tidak pernah berstatus disetujui

_SEVERITY = [  # urutan penting: petunjuk terkuat diperiksa lebih dulu
    ("HIGH", r"sanksi|denda|pidana|pencabutan izin|dilarang|pencucian uang|terorisme|modal|likuiditas|data pribadi"),
    ("MEDIUM", r"paling lambat|melapor|menyampaikan laporan|memantau|pemantauan"),
    ("LOW", r"menyimpan|menatausahakan|dokumentasi|arsip"),
]
_CONTROL = [
    (r"dilarang", "Pemeriksaan pencegahan sebelum transaksi atau keputusan", "Catatan hasil pemeriksaan dan pengecualian"),
    (r"melapor|laporan|menyampaikan", "Kalender pelaporan dengan reviu sebelum penyampaian", "Laporan dan tanda terima penyampaian"),
    (r"menyimpan|menatausahakan|arsip", "Penyimpanan dokumen sesuai jadwal retensi", "Daftar arsip dan hasil uji pengambilan"),
    (r"memantau|pemantauan|rasio|limit", "Pemantauan berkala terhadap batas dengan eskalasi", "Hasil pemantauan dan catatan eskalasi"),
    (r"kebijakan|prosedur|memiliki|menerapkan", "Kebijakan dan prosedur yang disetujui serta direviu berkala", "Dokumen kebijakan dan persetujuannya"),
]


# template umum lintas industri; hanya mengisi formulir, pengguna tetap menyunting dan menyimpan sendiri
TEMPLATES = [dict(zip(("name", "risk_title", "severity", "control_title", "evidence"), row)) for row in [
    ("Pelaporan", "Laporan terlambat atau tidak disampaikan", "MEDIUM",
     "Kalender pelaporan dengan reviu sebelum penyampaian", "Laporan dan tanda terima penyampaian"),
    ("Larangan", "Tindakan yang dilarang tetap dilakukan", "HIGH",
     "Pemeriksaan pencegahan sebelum transaksi atau keputusan", "Catatan hasil pemeriksaan dan pengecualian"),
    ("Data pribadi", "Data pribadi diakses atau dibagikan tanpa hak", "HIGH",
     "Pembatasan akses dan reviu hak akses berkala", "Daftar hak akses dan hasil reviu"),
    ("Retensi dokumen", "Dokumen wajib hilang atau tidak dapat ditemukan", "LOW",
     "Penyimpanan dokumen sesuai jadwal retensi", "Daftar arsip dan hasil uji pengambilan"),
    ("Kebijakan internal", "Kebijakan wajib belum ada atau tidak diperbarui", "MEDIUM",
     "Kebijakan dan prosedur yang disetujui serta direviu berkala", "Dokumen kebijakan dan persetujuannya"),
    # contoh per industri (draf, perlu ditinjau sebelum dipakai)
    ("Kesehatan: rekam medis", "Rekam medis pasien diakses atau hilang tanpa terkendali", "HIGH",
     "Hak akses rekam medis per peran dengan reviu berkala", "Log akses dan hasil reviu hak akses"),
    ("Kesehatan: alat medis", "Alat medis dipakai tanpa kalibrasi yang berlaku", "HIGH",
     "Jadwal kalibrasi dengan penahanan alat yang lewat jadwal", "Sertifikat kalibrasi dan daftar alat"),
    ("Manufaktur: keselamatan kerja", "Kecelakaan kerja akibat prosedur keselamatan tidak dijalankan", "HIGH",
     "Izin kerja dan inspeksi keselamatan sebelum pekerjaan berisiko", "Formulir izin kerja dan hasil inspeksi"),
    ("Manufaktur: limbah", "Limbah dibuang tanpa pengolahan atau melewati baku mutu", "HIGH",
     "Pemantauan baku mutu dengan eskalasi bila terlampaui", "Hasil uji laboratorium dan catatan pengangkutan"),
]]


def suggest(text: str) -> dict:
    flat = " ".join(text.split())
    # "tidak dilarang" bukan larangan; dibuang sebelum mencari petunjuk
    low = re.sub(r"\btidak (?:di)?larang\w*", "", flat.lower())
    severity, reason = "UNKNOWN", "Tidak ada petunjuk tingkat risiko pada teks; tentukan secara manual."
    for level, pattern in _SEVERITY:
        if m := re.search(rf"\b(?:{pattern})", low):
            severity, reason = level, f'Teks memuat "{m.group(0)}".'
            break
    control, evidence = next(((c, e) for p, c, e in _CONTROL if re.search(rf"\b(?:{p})", low)), ("", ""))
    short = flat if len(flat) <= 90 else flat[:90].rsplit(" ", 1)[0] + "…"
    status = "UNKNOWN" if severity == "UNKNOWN" and not control else "NEEDS_REVIEW"
    return Suggestion(risk_title=f"Tidak terpenuhinya: {short}", severity=severity, reason=reason,
                      control_title=control, evidence=evidence, origin="RULES", status=status).model_dump()
