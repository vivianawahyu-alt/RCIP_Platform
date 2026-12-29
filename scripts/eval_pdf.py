"""Uji pembacaan PDF peraturan perubahan tanpa menerbitkannya: python -m scripts.eval_pdf [folder]

Folder bawaan "uji_pdf". Database tidak disentuh. Keluaran "acuan" hanyalah hasil aplikasi:
cocokkan dengan Pasal I di PDF sebelum disalin ke tests/ai/dokumen_asli.yaml.
"""
import sys
from pathlib import Path

from app.corpus.amendments import parse_amendments
from app.corpus.segmenter import segment_text
from app.corpus.services import extract_text


def inspect(text: str) -> dict:
    segments = [s for s in segment_text(text) if s.provision_type != "PENJELASAN"]
    pasal_one = next((s.text for s in segments if s.number_label == "Pasal I"), None)
    ops = parse_amendments(pasal_one) if pasal_one else []
    return {"found": pasal_one is not None, "ops": ops}


def report(name: str, result: dict) -> str:
    if not result["found"]:
        return f"{name}: Pasal I TIDAK ditemukan (bukan peraturan perubahan, atau gagal dibaca)"
    ops = result["ops"]
    unread = [o for o in ops if o["action"] == "NEEDS_REVIEW"]
    lines = [f"{name}: {len(ops) - len(unread)} instruksi terbaca, {len(unread)} perlu diperiksa"]
    if not ops:
        lines.append("  tidak ada butir instruksi yang dikenali")
    lines.append("  acuan (BELUM diverifikasi):")
    lines += [f"    {o['provision']}: {o['action']}" for o in ops if o["action"] != "NEEDS_REVIEW"]
    lines += [f"  PERIKSA: {o['instruction'][:160]}" for o in unread]
    return "\n".join(lines)


def main(folder: str = "uji_pdf") -> int:
    files = sorted(p for p in Path(folder).glob("*") if p.suffix.lower() in (".pdf", ".txt"))
    if not files:
        print(f"Tidak ada PDF di folder {folder}.")
        return 1
    for path in files:
        try:
            print(report(path.name, inspect(extract_text(path.name, path.read_bytes()).text)))
        except Exception as e:  # satu berkas rusak tidak menghentikan yang lain
            print(f"{path.name}: gagal dibaca ({e})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:2]))
