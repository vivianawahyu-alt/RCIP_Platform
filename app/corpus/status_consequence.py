"""G7.2 tahap 4: konsekuensi retraction/correction terhadap status dokumen target.

`evaluate` hanya membaca dan memutuskan; `apply` menulis lewat record_document_status_change.
Prinsip: fail closed. Status hanya diubah bila rantai provenance utuh dan memberi tepat satu jawaban.

Istilah:
- garis relasi : sebuah relasi beserta semua relasi yang dikoreksinya (corrects_relationship_id).
- segmen       : event RELATIONSHIP beruntun sejak event saat ini ke belakang.
- dasar        : event non-RELATIONSHIP tepat sebelum segmen (tanggal, override manual, penarikan, dst.).
"""
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.corpus.models import Document, DocumentStatusHistory, DocumentVersion, Relationship
from app.corpus.status_provenance import record_document_status_change
from app.corpus.sync import _status_from_effective_date
from app.platform.governance import audit

# sama dengan pemetaan pada konfirmasi relasi
EFFECT = {"AMENDS": "AMENDED", "REVOKES": "REVOKED", "PARTIALLY_REVOKES": "PARTIALLY_REVOKED",
          "SUPERSEDES": "SUPERSEDED"}
NEW = "new"  # penanda: provenance menunjuk relasi hasil koreksi (ID-nya belum ada saat evaluasi)


@dataclass
class Plan:
    status: str                      # status dokumen setelah keputusan
    blocker: str | None = None       # terisi = keputusan harus ditolak
    change: dict | None = field(default=None)  # None = tidak ada event provenance baru


def lock_target(db: Session, document_id) -> Document:
    return db.get(Document, document_id, populate_existing=True, with_for_update=True)


def _lineage(db: Session, r: Relationship) -> set:
    ids = set()
    while r is not None and r.id not in ids:
        ids.add(r.id)
        r = db.get(Relationship, r.corrects_relationship_id) if r.corrects_relationship_id else None
    return ids


def _manual(event) -> bool:
    return event is not None and event.basis_after == "MANUAL_OVERRIDE"


def _withdrawn(event) -> bool:
    return event.change_source == "WITHDRAWAL" or (event.metadata_json or {}).get("protected_origin") == "WITHDRAWAL"


def _consistent(document: Document, event) -> bool:
    return (event is not None and event.document_id == document.id and event.status_after == document.status
            and event.basis_after == document.status_basis)


def _segment(db: Session, current):
    """(event segmen dari yang terbaru, event dasar atau None, rantai utuh?)."""
    segment, event, seen = [], current, set()
    while event is not None and event.change_source == "RELATIONSHIP":
        if event.id in seen:
            return segment, None, False
        seen.add(event.id)
        segment.append(event)
        previous = (db.get(DocumentStatusHistory, event.previous_event_id)
                    if event.previous_event_id else None)
        if previous is not None and (previous.status_after, previous.basis_after) != (
                event.status_before, event.basis_before):
            return segment, None, False  # ada perubahan status yang tidak tercatat
        event = previous
    return segment, event, True


def _ref(kind: str, relationship_id, status: str) -> dict:
    return {"status_after": status, "change_source": "RELATIONSHIP", "basis_after": "RELATIONSHIP",
            "relationship_id": relationship_id, "metadata": {"relation_type": kind}}


def _restore(db: Session, document: Document, base, trigger: Relationship) -> Plan:
    """Pulihkan status dasar: keputusan manual dikembalikan utuh, status tanggal dihitung ulang."""
    def fail(why):
        return Plan(document.status, blocker=why)

    if base is None:
        return fail("tidak ada status dasar tercatat sebelum relasi (data lama atau dokumen belum terbit)")
    if _withdrawn(base):
        return fail("status dasar berasal dari penarikan versi (UNKNOWN tidak ditulis otomatis)")
    published = db.scalar(select(DocumentVersion).where(
        DocumentVersion.document_id == document.id, DocumentVersion.state == "PUBLISHED")
        .order_by(DocumentVersion.version_number.desc()).limit(1))
    if published is None:
        return fail("dokumen target tidak memiliki versi terbit")
    change = {"change_source": "RESTORE", "relationship_id": trigger.id,
              "metadata": {"restored_from_event_id": str(base.id)}}
    if _manual(base):
        change.update(status_after=base.status_after, basis_after="MANUAL_OVERRIDE",
                      justification_after=base.justification_after,
                      transitional_note_after=base.transitional_note_after)
    elif base.basis_after == "DATE":
        change.update(status_after=_status_from_effective_date(published.effective_date), basis_after="DATE",
                      document_version_id=published.id)
    else:
        return fail("sumber status dasar tidak dikenal")
    if change["status_after"] == "UNKNOWN":
        return fail("hasil pemulihan UNKNOWN")
    return Plan(change["status_after"], change=change)


def evaluate(db: Session, r: Relationship, new_type: str | None) -> Plan:
    """Dampak mengganti relasi r dengan relasi berjenis new_type (None = retraction).

    Pemanggil yang akan menulis harus lebih dulu mengunci dokumen target (lock_target).
    """
    document = db.get(Document, r.target_document_id)
    old_effect, new_effect = EFFECT.get(r.relation_type), EFFECT.get(new_type)
    unchanged = Plan(document.status)
    if old_effect is None and new_effect is None:
        return unchanged

    def fail(why):
        return Plan(document.status, blocker=why)

    current = (db.get(DocumentStatusHistory, document.status_provenance_id)
               if document.status_provenance_id else None)
    lineage = _lineage(db, r)
    is_basis = current is not None and current.change_source == "RELATIONSHIP" \
        and current.relationship_id in lineage
    same_effect = old_effect == new_effect

    if same_effect and not is_basis:
        return unchanged  # konsekuensi tidak berubah (termasuk data lama tanpa provenance)
    if current is None:
        return fail("dokumen target tidak memiliki provenance status (data lama)")
    if not _consistent(document, current):
        return fail("status dokumen tidak cocok dengan event provenance saat ini")
    if same_effect:  # status tetap; pointer dipindahkan ke relasi hasil koreksi
        return Plan(document.status, change=_ref(new_type, NEW, document.status))

    others = [o for o in db.scalars(
        select(Relationship).where(Relationship.target_document_id == document.id,
                                   Relationship.state == "CONFIRMED", Relationship.id != r.id,
                                   Relationship.relation_type.in_(EFFECT))
        .order_by(Relationship.created_at, Relationship.id).execution_options(populate_existing=True))]

    if not is_basis:
        if current.change_source == "RELATIONSHIP":
            if not any(current.relationship_id in _lineage(db, o) for o in others):
                return fail("provenance menunjuk relasi yang tidak lagi aktif")
            if new_effect in (None, document.status):
                return unchanged
            return fail(f"koreksi ({new_effect}) bertentangan dengan status {document.status} dari relasi lain")
        if _manual(current) or _withdrawn(current):
            return unchanged  # keputusan manusia/penarikan tidak ditimpa hitungan otomatis
        if current.basis_after != "DATE":
            return fail("sumber status saat ini tidak dikenal")
        if new_effect is None:
            return unchanged
        # jenis pengubah status yang baru: diterapkan seperti konfirmasi relasi, asal tidak ada yang bertentangan
        if any(EFFECT[o.relation_type] != new_effect for o in others):
            return fail("relasi aktif lain memberi konsekuensi status yang berbeda")
        return Plan(new_effect, change=_ref(new_type, NEW, new_effect))

    segment, base, intact = _segment(db, current)
    if not intact:
        return fail("rantai provenance status terputus")
    # posisi terbaru tiap relasi lain di dalam segmen (0 = paling baru)
    position = {}
    for o in others:
        ids = _lineage(db, o)
        found = next((i for i, e in enumerate(segment) if e.relationship_id in ids), None)
        if found is not None:
            position[o.id] = found
    in_segment = [o for o in others if o.id in position]
    outside = [o for o in others if o.id not in position]
    if _manual(base):
        outside = []  # sudah dikalahkan keputusan manual yang lebih baru

    if new_effect is not None:
        if any(EFFECT[o.relation_type] != new_effect for o in in_segment + outside):
            return fail("relasi aktif lain memberi konsekuensi status yang berbeda")
        return Plan(new_effect, change=_ref(new_type, NEW, new_effect))

    if outside:
        return fail("ada relasi aktif lain yang urutan pengaruhnya terhadap status tidak dapat dibuktikan")
    if in_segment:
        effects = {EFFECT[o.relation_type] for o in in_segment}
        if len(effects) > 1:
            return fail(f"relasi aktif lain saling bertentangan ({', '.join(sorted(effects))})")
        source = min(in_segment, key=lambda o: position[o.id])
        status = effects.pop()
        return Plan(status, change=_ref(source.relation_type, source.id, status))
    return _restore(db, document, base, r)


def apply(db: Session, plan: Plan, document: Document, *, actor_id, request_id, replaced: Relationship,
          result: Relationship | None) -> None:
    """Tulis event provenance sesuai rencana, dalam transaksi pemanggil."""
    if plan.change is None:
        return
    change = dict(plan.change)
    if change["relationship_id"] == NEW:
        change["relationship_id"] = result.id
    change["metadata"] = {**change["metadata"], "change_request_id": str(request_id),
                          "replaced_relationship_id": str(replaced.id)}
    event = record_document_status_change(db, document, changed_by=actor_id, **change)
    if event is not None:
        audit(db, actor_id, "DOCUMENT_STATUS_CHANGED", "document", document.id,
              before={"status": event.status_before, "basis": event.basis_before},
              after={"status": event.status_after, "basis": event.basis_after,
                     "relationship_id": str(event.relationship_id), "provenance_event_id": str(event.id),
                     "change_request_id": str(request_id)})
