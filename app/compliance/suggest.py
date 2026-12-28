"""Saran risiko & kontrol berbasis aturan kata kunci (tanpa AI). Selalu draf: manusia yang memutuskan.

Berlaku lintas industri. Bila tidak ada petunjuk yang jelas, tingkat = UNKNOWN (tidak ditebak).
"""
import re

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


def suggest(text: str) -> dict:
    flat = " ".join(text.split())
    low = flat.lower()
    severity, reason = "UNKNOWN", "Tidak ada petunjuk tingkat risiko pada teks; tentukan secara manual."
    for level, pattern in _SEVERITY:
        if m := re.search(rf"\b(?:{pattern})", low):
            severity, reason = level, f'Teks memuat "{m.group(0)}".'
            break
    control, evidence = next(((c, e) for p, c, e in _CONTROL if re.search(rf"\b(?:{p})", low)), ("", ""))
    short = flat if len(flat) <= 90 else flat[:90].rsplit(" ", 1)[0] + "…"
    return {"risk_title": f"Tidak terpenuhinya: {short}", "severity": severity, "reason": reason,
            "control_title": control, "evidence": evidence, "origin": "RULES"}
