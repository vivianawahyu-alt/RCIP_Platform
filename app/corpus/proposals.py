"""Step 1.3: kandidat relasi (Step 1.1) dicocokkan dengan dokumen korpus, menjadi SARAN usulan.

Baca-saja: tidak membuat Relationship dan tidak mengubah status. Analis mengajukan sendiri lewat
POST /corpus/relationships, sehingga proposed_by selalu manusia. Dihitung saat diminta dari pasal tersimpan
(termasuk koreksi Analis), jadi tidak perlu tabel kandidat.
"""
import re
from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.corpus import catalog
from app.corpus.models import Document, DocumentVersion, Provision, ProvisionVersion
from app.corpus.references import detect_references


def _version(db: Session, document_id):
    """Versi terbit terbaru; bila belum ada, versi terbaru yang tidak ditarik."""
    versions = db.scalars(select(DocumentVersion).where(
        DocumentVersion.document_id == document_id, DocumentVersion.state != "WITHDRAWN")
        .order_by(DocumentVersion.version_number.desc())).all()
    return next((v for v in versions if v.state == "PUBLISHED"), versions[0] if versions else None)


def _squash(value: str) -> str:
    return re.sub(r"\s+", "", value).lower()


def _detect(db: Session, doc: Document, version) -> list[tuple]:
    """[(kandidat, id pasal penetap | None, asal bukti)]"""
    own = (doc.canonical_number, doc.instrument_type)
    rows = []
    if version:
        rows = db.execute(select(ProvisionVersion.id, ProvisionVersion.text, Provision.number_label,
                                 Provision.provision_type)
                          .join(Provision, Provision.id == ProvisionVersion.provision_id)
                          .where(ProvisionVersion.document_version_id == version.id)
                          .order_by(ProvisionVersion.sequence)).all()
    rows = [r for r in rows if r.provision_type != "PENJELASAN"]  # penjelasan bukan ketentuan penetap
    found = []
    for c in detect_references(f"TENTANG {doc.title_id}", *own):
        if c.relation_type == "AMENDS":
            # pasal penetap disarankan hanya bila ada pasal yang menyebut target DAN kata "diubah"
            number = _squash(c.target_number)
            cite = next((r.id for r in rows if number in _squash(r.text) and re.search(r"\bdiubah\b", r.text, re.I)),
                        None)
            c = c.__class__(**{**asdict(c), "evidence": c.evidence.removeprefix("TENTANG ")})
            found.append((c, cite, "TITLE"))
    for r in rows:
        for c in detect_references(r.text, *own):
            if c.relation_type != "AMENDS":
                found.append((c.__class__(**{**asdict(c), "location": r.number_label}), r.id, "PROVISION"))
    return found


def relationship_candidates(db: Session, doc: Document, blocker) -> list[dict]:
    """`blocker(target, relation_type)` -> (kode, id relasi) | None, memakai aturan workflow yang sudah ada."""
    version = _version(db, doc.id)
    detected = _detect(db, doc, version)
    index: dict[str, list[Document]] = {}
    for d in db.scalars(select(Document).where(Document.id != doc.id)):
        index.setdefault(catalog.number_key(d.canonical_number), []).append(d)

    out, seen = [], set()
    for c, cite, origin in detected:
        same_number = index.get(catalog.number_key(c.target_number), [])
        matches = [d for d in same_number
                   if c.target_instrument and d.instrument_type.upper() == c.target_instrument.upper()]
        if not c.target_instrument:
            status, matches = "UNKNOWN_INSTRUMENT", []
        elif len(matches) > 1:
            status = "AMBIGUOUS"
        elif matches:
            status = "MATCHED"
        else:
            status = "INSTRUMENT_MISMATCH" if same_number else "NOT_FOUND"
        key = (c.relation_type, catalog.number_key(c.target_number), c.target_instrument)
        if key in seen:
            continue
        seen.add(key)
        item = {**asdict(c), "evidence_source": origin, "match_status": status,
                "targets": [{"id": str(d.id), "canonical_number": d.canonical_number,
                             "instrument_type": d.instrument_type, "title_id": d.title_id, "status": d.status}
                            for d in matches],
                "blocked_reason": None, "existing_relationship_id": None, "proposal": None}
        if status == "MATCHED":
            block = blocker(matches[0], c.relation_type)
            if block:
                item["blocked_reason"], item["existing_relationship_id"] = block
            else:
                # sitasi hanya sah bila versinya sudah terbit
                published = version is not None and version.state == "PUBLISHED"
                item["proposal"] = {
                    "source_document_id": str(doc.id), "target_document_id": str(matches[0].id),
                    "relation_type": c.relation_type,
                    "citing_provision_version_id": str(cite) if cite and published else None,
                    "affected_provision_version_ids": [],  # PARTIALLY_REVOKES: dipilih Analis
                    "note": f"Kandidat otomatis (aturan), perlu diperiksa. Bukti: {' '.join(c.evidence.split())[:600]}"}
        out.append(item)
    return out
