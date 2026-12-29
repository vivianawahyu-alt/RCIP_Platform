"""G7.2 tahap 3: endpoint HTTP untuk retraction/correction Relationship.

Lapisan tipis: validasi bentuk input, dependency RBAC, panggil service `relationship_change`, bentuk respons.
Seluruh aturan bisnis dan transaksi ada di service (yang juga memeriksa RBAC lagi).
"""
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.compliance.common import get_or_404, iso, sid, user_names
from app.corpus import relationship_change as svc
from app.corpus.models import Relationship, RelationshipChangeRequest
from app.corpus.review import REL_CREATE, REL_LEGAL, REL_READ, REL_UPDATE, STATUS_APPROVE
from app.platform.models import Approval, AppUser
from app.shared.database import get_db
from app.shared.schemas import ResponseWrapper

router = APIRouter(prefix="/api/v1/corpus", tags=["corpus-relationship-change"])
BASE = "/relationship-change-requests"


class _Body(BaseModel):
    # field tak dikenal ditolak (422), tidak diam-diam diabaikan
    model_config = ConfigDict(extra="forbid")


class ChangeRequestIn(_Body):
    request_type: str                        # RETRACTION | CORRECTION
    reason: str
    proposed_values: Optional[dict] = None   # CORRECTION: relation_type, citing_provision_version_id, note, affected_provisions


class ChangeRequestEditIn(_Body):
    reason: Optional[str] = None
    proposed_values: Optional[dict] = None   # bila diisi, mengganti SELURUH nilai koreksi


class ChangeNoteIn(_Body):
    note: str


class ChangeReasonIn(_Body):
    reason: str


def _dto(db: Session, req: RelationshipChangeRequest, names: Optional[dict] = None) -> dict:
    names = names if names is not None else user_names(db)
    r = db.get(Relationship, req.relationship_id)
    ap = db.get(Approval, req.approval_id) if req.approval_id else None
    return {
        "id": str(req.id), "relationship_id": str(req.relationship_id), "request_type": req.request_type,
        "state": req.state, "reason": req.reason, "proposed_values": req.proposed_values,
        "maker_id": str(req.maker_id), "maker": names.get(str(req.maker_id)),
        "last_editor_id": str(req.last_editor_id), "last_editor": names.get(str(req.last_editor_id)),
        "legal_note": req.legal_note, "legal_reviewer": names.get(sid(req.legal_reviewer_id)),
        "cancel_reason": req.cancel_reason, "approval_id": sid(req.approval_id),
        "result_relationship_id": sid(req.result_relationship_id), "created_at": iso(req.created_at),
        "decision": None if ap is None else {
            "outcome": ap.outcome, "reason": ap.reason, "checker_id": str(ap.checker_id),
            "checker": names.get(str(ap.checker_id)), "decided_at": iso(ap.decided_at)},
        # relasi asli (nilai saat ini), agar peninjau dapat membandingkan
        "relationship": {
            "id": str(r.id), "state": r.state, "relation_type": r.relation_type,
            "source_document_id": str(r.source_document_id), "target_document_id": str(r.target_document_id),
            "citing_provision_version_id": sid(r.citing_provision_version_id), "note": r.note,
            "affected_provisions": r.affected_provisions or [],
            "corrects_relationship_id": sid(r.corrects_relationship_id)},
    }


def _ok(db: Session, req: RelationshipChangeRequest) -> ResponseWrapper:
    return ResponseWrapper(data=_dto(db, req))


# ---------- baca ----------
@router.get(BASE, response_model=ResponseWrapper[list])
def list_change_requests(
        relationship_id: Optional[uuid.UUID] = None,
        state: Optional[Literal["PROPOSED", "REVISION_REQUESTED", "APPROVED", "REJECTED", "CANCELLED"]] = None,
        db: Session = Depends(get_db), _: AppUser = Depends(REL_READ)):
    """Daftar permintaan retraction/correction, terbaru dulu."""
    stmt = select(RelationshipChangeRequest).order_by(RelationshipChangeRequest.created_at.desc(),
                                                      RelationshipChangeRequest.id)
    if relationship_id:
        stmt = stmt.where(RelationshipChangeRequest.relationship_id == relationship_id)
    if state:
        stmt = stmt.where(RelationshipChangeRequest.state == state)
    names = user_names(db)
    return ResponseWrapper(data=[_dto(db, req, names) for req in db.scalars(stmt)])


@router.get(BASE + "/{request_id}", response_model=ResponseWrapper[dict])
def get_change_request(request_id: str, db: Session = Depends(get_db), _: AppUser = Depends(REL_READ)):
    """Rincian satu permintaan beserta keputusan dan relasi aslinya."""
    return _ok(db, get_or_404(db, RelationshipChangeRequest, request_id))


# ---------- Analis Regulasi ----------
@router.post("/relationships/{rid}/change-requests", response_model=ResponseWrapper[dict])
def create_change_request(rid: str, body: ChangeRequestIn,
                          idempotency_key: str = Header(..., alias="Idempotency-Key"),
                          db: Session = Depends(get_db), user: AppUser = Depends(REL_CREATE)):
    """Analis mengajukan retraction/correction; header Idempotency-Key (UUID) wajib."""
    return _ok(db, svc.create_change_request(
        db, user, relationship_id=rid, request_type=body.request_type, reason=body.reason,
        proposed_values=body.proposed_values, idempotency_key=idempotency_key))


@router.patch(BASE + "/{request_id}", response_model=ResponseWrapper[dict])
def update_change_request(request_id: str, body: ChangeRequestEditIn, db: Session = Depends(get_db),
                          user: AppUser = Depends(REL_UPDATE)):
    """Analis pembuat menyunting permintaan yang belum diputuskan."""
    return _ok(db, svc.update_change_request(db, user, request_id, reason=body.reason,
                                             proposed_values=body.proposed_values))


@router.post(BASE + "/{request_id}/resubmit", response_model=ResponseWrapper[dict])
def resubmit_change_request(request_id: str, body: Optional[ChangeRequestEditIn] = None,
                            db: Session = Depends(get_db), user: AppUser = Depends(REL_UPDATE)):
    """Analis pembuat mengajukan ulang setelah revisi diminta."""
    body = body or ChangeRequestEditIn()
    return _ok(db, svc.resubmit_change_request(db, user, request_id, reason=body.reason,
                                               proposed_values=body.proposed_values))


@router.post(BASE + "/{request_id}/cancel", response_model=ResponseWrapper[dict])
def cancel_change_request(request_id: str, body: ChangeReasonIn, db: Session = Depends(get_db),
                          user: AppUser = Depends(REL_UPDATE)):
    """Analis pembuat membatalkan permintaan (alasan wajib)."""
    return _ok(db, svc.cancel_change_request(db, user, request_id, reason=body.reason))


# ---------- Peninjau Hukum ----------
@router.post(BASE + "/{request_id}/legal-note", response_model=ResponseWrapper[dict])
def legal_note_change_request(request_id: str, body: ChangeNoteIn, db: Session = Depends(get_db),
                              user: AppUser = Depends(REL_LEGAL)):
    """Peninjau Hukum memberi catatan hukum tanpa mengubah isi permintaan."""
    return _ok(db, svc.add_legal_note(db, user, request_id, note=body.note))


@router.post(BASE + "/{request_id}/request-revision", response_model=ResponseWrapper[dict])
def request_revision_change_request(request_id: str, body: ChangeNoteIn, db: Session = Depends(get_db),
                                    user: AppUser = Depends(REL_LEGAL)):
    """Peninjau Hukum meminta revisi: PROPOSED → REVISION_REQUESTED."""
    return _ok(db, svc.request_revision(db, user, request_id, note=body.note))


# ---------- Manajer Kepatuhan ----------
@router.post(BASE + "/{request_id}/approve", response_model=ResponseWrapper[dict])
def approve_change_request(request_id: str, db: Session = Depends(get_db),
                           user: AppUser = Depends(STATUS_APPROVE)):
    """Manajer menyetujui; diblokir 409 bila dampak ke status dokumen tidak dapat dibuktikan."""
    return _ok(db, svc.approve_change_request(db, user, request_id))


@router.post(BASE + "/{request_id}/reject", response_model=ResponseWrapper[dict])
def reject_change_request(request_id: str, body: ChangeReasonIn, db: Session = Depends(get_db),
                          user: AppUser = Depends(STATUS_APPROVE)):
    """Manajer menolak (alasan wajib); relasi asli tidak berubah."""
    return _ok(db, svc.reject_change_request(db, user, request_id, reason=body.reason))
