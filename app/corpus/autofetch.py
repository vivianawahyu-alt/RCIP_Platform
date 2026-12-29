"""Pengambilan & pengolahan dokumen regulasi otomatis (scheduled job).

Alur satu entri daftar pantau (data/autofetch_watchlist.json):
  1. cari sumber ACTIVE yang mengizinkan origin_url (aturan registri sumber FR-RKM-001)
  2. unduh download_url lewat safe_fetch: https, setiap redirect di bawah sumber yang sama, anti-SSRF,
     batas 30 MB, signature PDF dicek
  3. tolak duplikat byte-per-byte (sha256 sama dengan versi yang sudah ada)
  4. ekstraksi teks (lapisan teks PDF; halaman pindaian lewat OCR Tesseract)
  5. identifikasi metadata aturan: nomor, jenis, judul, tanggal ditetapkan/diundangkan, tanggal berlaku
     - pola baku (selalu jalan) + LLM bila OPENAI_API_KEY diisi (hasil LLM dipakai hanya bila lolos validasi)
  6. validasi metadata (wajib ada, nomor & judul tertulis verbatim di teks, pola nomor, urutan tanggal)
  7. simpan: dokumen baru (atau versi baru dokumen yang jenis, nomor, dan tahunnya sama) -> segmentasi pasal -> versi SEGMENTED_DRAFT
  8. klasifikasi label tema/populasi (aturan kata kunci + LLM bila tersedia; nilai wajib dari taksonomi terkendali)
     - deteksi kandidat rujukan (mengubah/mencabut): hanya dilaporkan, tidak membuat Relationship/ubah status
  9. semua hasil berstatus draf/SUGGESTED: Analis tetap memeriksa & menerbitkan (human-in-the-loop)

Dijalankan oleh:  python -m app.corpus.autofetch      (Railway Cron / Celery beat / manual)
"""
import hashlib
import json
import logging
import re
import sys
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.corpus import catalog, safe_fetch, services
from app.corpus.effectivity import DATE as _DATE, extract_effectivity, to_date as _to_date
from app.corpus.models import Document, DocumentVersion, RegulatorySource, TaxonomyLabel
from app.corpus.references import detect_references
from app.corpus.sources import normalise_url, url_allowed
from app.platform.governance import audit
from app.platform.models import AppUser, AuditEvent
from app.platform.permissions import require
from app.shared.config import settings
from app.shared.database import get_db
from app.shared.schemas import ResponseWrapper
from app.shared.storage import put_object

logger = logging.getLogger("rcip.autofetch")
ROOT = Path(__file__).resolve().parents[2]
WATCHLIST = ROOT / "data" / "autofetch_watchlist.json"
MAX_BYTES = 30 * 1024 * 1024

# ------------------------------------------------------------------ metadata: pola baku
_TYPES = [  # (penanda judul di halaman depan, jenis instrumen, penerbit)
    (r"SURAT\s+EDARAN\s+OTORITAS\s+JASA\s+KEUANGAN", "SEOJK", "Otoritas Jasa Keuangan"),
    (r"PERATURAN\s+OTORITAS\s+JASA\s+KEUANGAN", "POJK", "Otoritas Jasa Keuangan"),
    (r"PERATURAN\s+ANGGOTA\s+DEWAN\s+GUBERNUR", "PADG", "Bank Indonesia"),
    (r"PERATURAN\s+BANK\s+INDONESIA", "PBI", "Bank Indonesia"),
    (r"PERATURAN\s+PEMERINTAH\s+PENGGANTI\s+UNDANG", "PERPPU", "Pemerintah Republik Indonesia"),
    (r"PERATURAN\s+PEMERINTAH", "PP", "Pemerintah Republik Indonesia"),
    (r"PERATURAN\s+PRESIDEN", "PERPRES", "Pemerintah Republik Indonesia"),
    (r"UNDANG-UNDANG\s+REPUBLIK\s+INDONESIA", "UU", "Pemerintah Republik Indonesia"),
]


def _ws(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


class Metadata(BaseModel):
    canonical_number: Optional[str] = None
    instrument_type: Optional[str] = None
    issuer: Optional[str] = None
    title_id: Optional[str] = None
    enacted_date: Optional[date] = None
    promulgated_date: Optional[date] = None
    effective_date: Optional[date] = None
    gazette_ref: Optional[str] = None
    effective_basis: Optional[str] = None  # TEKS (dari Pasal penutup) | NEEDS_REVIEW (ditentukan analis)
    effective_rule: Optional[str] = None
    effective_evidence: Optional[str] = None
    effective_date_proposed: Optional[date] = None  # usulan hitungan "N hari/bulan", bukan tanggal berlaku
    staged: list[str] = []            # kutipan: berlaku bertahap/ditunda/dikecualikan
    transitional: list[str] = []      # kutipan: ketentuan peralihan
    end_date: Optional[date] = None
    end_evidence: Optional[str] = None
    revocation_dates: list[dict] = []  # pencabutan bertanggal: {date, evidence}
    method: str = "RULE"  # RULE | LLM


def rule_metadata(text: str) -> Metadata:
    """Membaca halaman depan peraturan Indonesia: JENIS ... NOMOR ... TENTANG <judul> DENGAN RAHMAT ..."""
    head = _ws(text[:6000])
    meta = Metadata()
    # penanda yang muncul paling awal = judul dokumen itu sendiri (UU penetapan Perppu juga menyebut "PERATURAN
    # PEMERINTAH ..." di judulnya); posisi sama -> urutan _TYPES
    hits = [(m.start(), i) for i, (pat, _, _) in enumerate(_TYPES) if (m := re.search(pat, head, re.I))]
    if hits:
        _, meta.instrument_type, meta.issuer = _TYPES[min(hits)[1]]
    m = re.search(r"NOMOR\s+([0-9A-Z][0-9A-Z ./-]*?)\s+TENTANG\s+(.+?)\s+(?:DENGAN\s+RAHMAT|DEWAN\s+KOMISIONER|Yth\.|Kepada)",
                  head, re.I)
    if m:
        number = m.group(1).strip()
        meta.canonical_number = catalog.normalise_number(
            f"NOMOR {number}" if re.fullmatch(r"\d+\s+TAHUN\s+\d{4}", number, re.I) else number)
        meta.title_id = catalog.normalise_title(m.group(2)).upper()
    flat = _ws(text)
    if (d := re.search(r"Ditetapkan\s+di\s+\w+[\s\-–]+pada\s+tanggal\s+" + _DATE, flat, re.I)):
        meta.enacted_date = _to_date(*d.groups())
    if (d := re.search(r"Diundangkan\s+di\s+\w+[\s\-–]+pada\s+tanggal\s+" + _DATE, flat, re.I)):
        meta.promulgated_date = _to_date(*d.groups())
        # nomor lembaran negara tercantum tepat setelah blok "Diundangkan" (bukan rujukan di bagian Mengingat)
        if (g := re.search(r"LEMBARAN\s+NEGARA\s+REPUBLIK\s+INDONESIA\s+TAHUN\s+\d{4}\s+NOMOR\s+\d+",
                           flat[d.end():d.end() + 600], re.I)):
            meta.gazette_ref = g.group(0).upper()
    return _with_effectivity(meta, text)


def _with_effectivity(meta: Metadata, text: str) -> Metadata:
    return meta.model_copy(update=extract_effectivity(text, meta.enacted_date, meta.promulgated_date))


# ------------------------------------------------------------------ metadata & label: LLM (opsional)
class LlmLabels(BaseModel):
    THEME: list[str] = []
    POPULATION: list[str] = []


class LlmOut(BaseModel):
    canonical_number: Optional[str] = None
    instrument_type: Optional[str] = None
    title_id: Optional[str] = None
    enacted_date: Optional[date] = None
    promulgated_date: Optional[date] = None
    effective_date: Optional[date] = None
    labels: LlmLabels = LlmLabels()


def llm_metadata(text: str, allowed: dict[str, set[str]]) -> Optional[LlmOut]:
    """Satu panggilan LLM untuk metadata + label. None bila tidak ada API key atau keluaran tidak valid."""
    if not settings.OPENAI_API_KEY:
        return None
    from app.ai.gateway import AIUnavailableException, _openai_call
    template = (ROOT / "app" / "ai" / "templates" / "metadata_v1.txt").read_text(encoding="utf-8")
    prompt = (template.replace("{themes}", "; ".join(sorted(allowed["THEME"])))
                      .replace("{populations}", "; ".join(sorted(allowed["POPULATION"])))
                      .replace("{document_text}", text[:8000]))
    try:
        return LlmOut.model_validate_json(_openai_call(prompt))
    except (AIUnavailableException, ValidationError) as e:
        logger.warning("LLM metadata tidak dipakai: %s", str(e)[:200])
        return None


# ------------------------------------------------------------------ validasi
def validate(meta: Metadata, text: str) -> list[str]:
    """Daftar masalah. Kosong = lolos. Masalah 'WAJIB:' menggagalkan entri; lainnya hanya peringatan."""
    issues: list[str] = []
    flat = _ws(text).upper()
    for f in ("canonical_number", "instrument_type", "title_id"):
        if not getattr(meta, f):
            issues.append(f"WAJIB: {f} tidak terbaca")
    if not meta.effective_date:
        issues.append(f"WAJIB: effective_date perlu ditetapkan analis (NEEDS_REVIEW: {meta.effective_rule})")
    if meta.canonical_number and re.sub(r"\s", "", meta.canonical_number.upper()) not in re.sub(r"\s", "", flat):
        if not meta.canonical_number.upper().startswith("NOMOR "):
            issues.append("WAJIB: nomor tidak tertulis verbatim di teks (grounding gagal)")
    if meta.title_id and _ws(meta.title_id).upper()[:60] not in flat:
        issues.append("WAJIB: judul tidak tertulis verbatim di teks (grounding gagal)")
    if meta.canonical_number and catalog.number_anomaly(meta.canonical_number, meta.instrument_type):
        issues.append("PERINGATAN: pola nomor tidak lazim untuk jenis instrumen ini")
    if meta.enacted_date and meta.promulgated_date and meta.promulgated_date < meta.enacted_date:
        issues.append("PERINGATAN: tanggal diundangkan lebih awal dari tanggal ditetapkan")
    for f in ("enacted_date", "promulgated_date"):
        v = getattr(meta, f)
        if v and not (date(1945, 1, 1) <= v <= date.today()):
            issues.append(f"WAJIB: {f} di luar rentang wajar")
    if meta.end_date and meta.effective_date and meta.end_date < meta.effective_date:
        issues.append("PERINGATAN: end_date lebih awal dari effective_date, tidak disimpan; periksa kutipannya")
    if meta.staged:
        issues.append("PERINGATAN: ada ketentuan berlaku bertahap/ditunda/dikecualikan; periksa kutipannya")
    return issues


def merge(rule: Metadata, llm: Optional[LlmOut], text: str) -> Metadata:
    """Nilai LLM menggantikan pola baku hanya bila lolos grounding (tertulis di teks).
    Tanggal: LLM hanya mengisi ditetapkan/diundangkan yang kosong; tanggal berlaku selalu dari aturan."""
    if not llm:
        return rule
    skip = {"labels", "enacted_date", "promulgated_date", "effective_date"}
    cand = rule.model_copy(update={k: v for k, v in llm.model_dump(exclude=skip).items() if v})
    cand.method = "LLM"
    # jenis bagian dari identitas dokumen: pola judul diutamakan, LLM hanya mengisi yang kosong (dibakukan)
    cand.instrument_type = rule.instrument_type or catalog.canonical_type(cand.instrument_type) or None
    cand.canonical_number = catalog.normalise_number(cand.canonical_number) if cand.canonical_number else None
    cand.title_id = catalog.normalise_title(cand.title_id).upper() if cand.title_id else None
    for field, word in (("enacted_date", "Ditetapkan"), ("promulgated_date", "Diundangkan")):
        value = getattr(llm, field)
        if value and not getattr(cand, field) and any(
                _to_date(*m.groups()) == value for m in re.finditer(word + r"[^.;]{0,80}?" + _DATE, _ws(text), re.I)):
            setattr(cand, field, value)
    cand = _with_effectivity(cand, text)
    hard = [i for i in validate(cand, text) if i.startswith("WAJIB") and "effective_date" not in i]
    return rule if hard else cand


# ------------------------------------------------------------------ satu entri
def _references(text: str, meta: Metadata) -> list[dict]:
    """Kandidat hubungan untuk diperiksa Analis. Kegagalan deteksi tidak menggagalkan pengambilan."""
    try:
        return [asdict(c) for c in detect_references(text, meta.canonical_number, meta.instrument_type)]
    except Exception:  # noqa: BLE001
        logger.exception("deteksi rujukan gagal")
        return []


def _fetch(url: str, allowed: Callable[[str], bool]) -> bytes:
    return safe_fetch.download(url, allowed, MAX_BYTES)


def _outcome(db, action: str, result: dict, status: str, reason: str, source_id=None) -> dict:
    """Catat entri yang tidak menghasilkan dokumen. Commit sekaligus melepas advisory lock."""
    audit(db, None, action, "regulatory_source" if source_id else "autofetch", source_id,
          after={"download_url": safe_fetch.redact(result["download_url"]),
                 "origin_url": safe_fetch.redact(result["origin_url"]), "reason": reason})
    db.commit()
    return {**result, "status": status, "reason": reason}


def _duplicate(db, digest: str) -> bool:
    return db.scalar(select(DocumentVersion.id).where(DocumentVersion.sha256 == digest).limit(1)) is not None


def process_entry(db, entry: dict) -> dict:
    url, origin = entry["download_url"], normalise_url(entry.get("origin_url") or entry["download_url"])
    result = {"download_url": url, "origin_url": origin}
    # sumber diperiksa SEBELUM mengunduh: entri dari sumber tak terdaftar tidak pernah dihubungi
    source = next((s for s in db.scalars(select(RegulatorySource).where(RegulatorySource.status == "ACTIVE")
                                         .order_by(RegulatorySource.created_at, RegulatorySource.id))
                   if url_allowed(s, origin)), None)
    if not source:
        return _outcome(db, "AUTOFETCH_SKIPPED", result, "SKIPPED", "tidak ada sumber ACTIVE yang mengizinkan origin_url")
    try:
        data = _fetch(url, lambda hop: url_allowed(source, hop))
    except safe_fetch.BlockedDownload as e:
        return _outcome(db, "AUTOFETCH_BLOCKED", result, "SKIPPED", str(e), source.id)
    except safe_fetch.DownloadFailed as e:
        return _outcome(db, "AUTOFETCH_FAILED", result, "FAILED", str(e), source.id)
    if len(data) > MAX_BYTES:
        return _outcome(db, "AUTOFETCH_BLOCKED", result, "SKIPPED", "berkas lebih dari 30 MB", source.id)
    if b"%PDF-" not in data[:1024]:
        return _outcome(db, "AUTOFETCH_SKIPPED", result, "SKIPPED", "bukan berkas PDF", source.id)
    digest = hashlib.sha256(data).hexdigest()
    if _duplicate(db, digest):  # pemeriksaan awal agar tidak membuang waktu OCR
        return _outcome(db, "AUTOFETCH_SKIPPED", result, "SKIPPED", "berkas sudah ada (sha256 sama)", source.id)

    text = services.extract_text("dokumen.pdf", data).text
    from app.corpus.review import RULE_DIMENSIONS, allowed_values, suggest_labels
    allowed = {d: allowed_values(db, d) for d in RULE_DIMENSIONS}
    llm = llm_metadata(text, allowed)
    meta = merge(rule_metadata(text), llm, text)
    issues = validate(meta, text)
    references = _references(text, meta)
    if any(i.startswith("WAJIB") for i in issues):
        audit(db, None, "AUTOFETCH_REJECTED", "regulatory_source", source.id,
              after={"origin_url": origin, "issues": issues, "metadata": meta.model_dump(mode="json"),
                     "references": references})
        db.commit()
        return {**result, "status": "NEEDS_MANUAL", "issues": issues, "metadata": meta.model_dump(mode="json"),
                "references": references}

    # Mulai di sini proses paralel (API, worker, scheduler) bergiliran sampai commit/rollback, sehingga
    # pemeriksaan duplikat, pencocokan identitas, dan nomor versi tidak saling mendahului.
    services.lock_ingestion(db)
    if _duplicate(db, digest):
        return _outcome(db, "AUTOFETCH_SKIPPED", result, "SKIPPED", "berkas sudah ada (sha256 sama)", source.id)

    year = catalog.extract_year(meta.canonical_number) or (meta.enacted_date.year if meta.enacted_date else None)
    doc, ambiguous = catalog.match_identity(db, meta.canonical_number, meta.instrument_type, meta.issuer, year)
    if ambiguous:
        issues.append("WAJIB: identitas dokumen ambigu, tidak dicocokkan otomatis; analis perlu memeriksa: "
                      + "; ".join(f"{d.instrument_type} {d.canonical_number} ({d.issuer})" for d in ambiguous))
        audit(db, None, "AUTOFETCH_REJECTED", "regulatory_source", source.id,
              after={"origin_url": origin, "issues": issues, "metadata": meta.model_dump(mode="json"),
                     "references": references, "candidate_document_ids": [str(d.id) for d in ambiguous]})
        db.commit()
        return {**result, "status": "NEEDS_MANUAL", "issues": issues, "metadata": meta.model_dump(mode="json"),
                "references": references}
    created = doc is None
    if created:
        doc = Document(source_id=source.id, canonical_number=meta.canonical_number,
                       instrument_type=meta.instrument_type, issuer=meta.issuer or source.issuer_name,
                       title_id=meta.title_id, year=year,
                       enacted_date=meta.enacted_date, promulgated_date=meta.promulgated_date,
                       gazette_ref=meta.gazette_ref)
        db.add(doc)
        db.flush()
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in doc.canonical_number)
    key = f"{safe}/{uuid4().hex}.pdf"
    now = datetime.now(timezone.utc)
    dv, n = services.ingest_version(
        db, doc, "dokumen.pdf", data, meta.effective_date,
        origin, key, retrieved_at=now
    )
    dv.file_name = Path(url.split("?")[0]).name or "dokumen.pdf"
    dv.mime_type, dv.size_bytes = "application/pdf", len(data)
    # Persist metadata effectivity hasil ekstraksi.
    dv.end_date = meta.end_date if not meta.end_date or meta.end_date >= meta.effective_date else None
    dv.effectivity_metadata = {
        "effective_basis": meta.effective_basis,
        "effective_rule": meta.effective_rule,
        "effective_evidence": meta.effective_evidence,
        "effective_date_proposed": (
            meta.effective_date_proposed.isoformat()
            if meta.effective_date_proposed else None
        ),
        "staged": meta.staged,
        "transitional": meta.transitional,
        "end_evidence": meta.end_evidence,
        "revocation_dates": meta.revocation_dates,
    }
    if not put_object(key, data, content_type="application/pdf"):
        db.rollback()
        return _outcome(db, "AUTOFETCH_FAILED", result, "FAILED", "penyimpanan berkas gagal", source.id)

    labels = len(suggest_labels(db, doc)) if created else 0
    if llm:  # label LLM: hanya nilai dari taksonomi terkendali, status SUGGESTED (wajib dikonfirmasi)
        for dim in RULE_DIMENSIONS:
            for value in getattr(llm.labels, dim):
                exists = db.scalar(select(TaxonomyLabel.id).where(TaxonomyLabel.document_id == doc.id,
                                                                  TaxonomyLabel.dimension == dim,
                                                                  TaxonomyLabel.value == value))
                if value in allowed[dim] and not exists:
                    db.add(TaxonomyLabel(document_id=doc.id, dimension=dim, value=value, state="SUGGESTED",
                                         source="AI", reason=f"Klasifikasi LLM ({settings.LLM_MODEL_NAME})"))
                    labels += 1
    report = {"metadata": meta.model_dump(mode="json"), "issues": issues, "provisions": n,
              "method": dv.extraction_method, "ocr_pages": dv.ocr_pages, "labels_suggested": labels, "sha256": digest,
              "references": references}
    audit(db, None, "AUTOFETCH_INGESTED", "document_version", dv.id, after={"origin_url": origin, **report})
    db.commit()
    return {**result, "status": "INGESTED", "document": doc.canonical_number, "new_document": created,
            "version": dv.version_number, **report}


def _load_watchlist() -> list:
    if not WATCHLIST.exists():
        return []
    entries = json.loads(WATCHLIST.read_text(encoding="utf-8-sig"))  # -sig: toleran BOM dari editor Windows
    if not isinstance(entries, list):
        raise ValueError("daftar pantau harus berupa array JSON")
    return entries


def run(db, entries: Optional[list[dict]] = None) -> list[dict]:
    """Proses seluruh daftar pantau. Satu entri gagal tidak menghentikan entri lain."""
    out = []
    if entries is None:
        try:
            entries = _load_watchlist()
        except (OSError, ValueError) as ex:
            entries = []
            logger.error("daftar pantau tidak dapat dibaca: %s", type(ex).__name__)
            out.append(_outcome(db, "AUTOFETCH_FAILED", {"download_url": "", "origin_url": ""}, "FAILED",
                                "daftar pantau tidak dapat dibaca"))
    for e in entries:
        url = e.get("download_url") if isinstance(e, dict) else None
        try:
            if not isinstance(url, str) or not isinstance(e.get("origin_url") or "", str):
                raise ValueError("entri daftar pantau wajib memuat download_url berupa teks")
            out.append(process_entry(db, e))
        except Exception as ex:  # noqa: BLE001
            db.rollback()
            # hanya jenis galat yang dicatat di log/audit: pesan dan traceback bisa memuat token pada URL
            logger.error("autofetch gagal untuk %s: %s", safe_fetch.redact(url), type(ex).__name__)
            reason = str(ex).replace(url, safe_fetch.redact(url)) if url and isinstance(url, str) else str(ex)
            audit(db, None, "AUTOFETCH_FAILED", "autofetch", None,
                  after={"download_url": safe_fetch.redact(url or ""), "reason": type(ex).__name__})
            db.commit()
            out.append({"download_url": url, "status": "FAILED", "reason": reason[:300]})
    audit(db, None, "AUTOFETCH_RUN", "autofetch", None,
          after={"failures": [{"url": r.get("download_url"), "reason": r.get("reason")}
                              for r in out if r["status"] == "FAILED"],
                 "at": datetime.now(timezone.utc).isoformat(),
                 "summary": {s: sum(r["status"] == s for r in out) for s in {r["status"] for r in out}}})
    db.commit()
    return out


def _run_once() -> list[dict]:
    from app.shared.database import SessionLocal
    db = SessionLocal()
    try:
        return run(db)
    finally:
        db.close()


async def scheduler_loop() -> None:
    """Menjalankan run() setiap hari pada jam AUTOFETCH_HOUR_UTC (aktif bila AUTOFETCH_ENABLED=true)."""
    import asyncio
    from datetime import timedelta
    while True:
        now = datetime.now(timezone.utc)
        nxt = now.replace(hour=settings.AUTOFETCH_HOUR_UTC, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        await asyncio.sleep((nxt - now).total_seconds())
        try:
            res = await asyncio.to_thread(_run_once)
            logger.info("autofetch terjadwal selesai: %s", [r["status"] for r in res])
        except Exception:  # noqa: BLE001
            logger.exception("autofetch terjadwal gagal")


# ------------------------------------------------------------------ endpoint (tombol "Jalankan sekarang" / demo)
router = APIRouter(prefix="/api/v1/corpus/autofetch", tags=["corpus-autofetch"])
RUNNER = require("ingestion", "X")  # Analis Regulasi & Administrator Sistem (sama dengan unggah manual)


@router.post("/run", response_model=ResponseWrapper[list])
def run_now(db: Session = Depends(get_db), user: AppUser = Depends(RUNNER)):
    """Menjalankan job pengambilan otomatis sekarang juga (job yang sama dengan jadwal harian)."""
    audit(db, user.id, "AUTOFETCH_TRIGGERED", "autofetch", None)
    db.commit()
    return ResponseWrapper(data=run(db))


@router.get("/runs", response_model=ResponseWrapper[list])
def recent_runs(db: Session = Depends(get_db), _: AppUser = Depends(RUNNER)):
    """Riwayat 30 kejadian terakhir job (berjalan, dokumen masuk, ditolak validasi)."""
    rows = db.scalars(select(AuditEvent).where(AuditEvent.action.like("AUTOFETCH%"))
                      .order_by(AuditEvent.occurred_at.desc()).limit(30)).all()
    return ResponseWrapper(data=[{"action": e.action, "at": e.occurred_at.isoformat() if e.occurred_at else None,
                                  "object_id": str(e.object_id) if e.object_id else None, "detail": e.after_state}
                                 for e in rows])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    results = _run_once()
    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    sys.exit(1 if any(r["status"] == "FAILED" for r in results) else 0)