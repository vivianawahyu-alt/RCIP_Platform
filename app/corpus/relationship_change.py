"""G7.2 tahap 2: lifecycle retraction/correction atas Relationship yang sudah CONFIRMED.

Lapisan service tanpa endpoint. Setiap fungsi publik memeriksa RBAC, mengunci pasangan dokumen, lalu meng-commit
satu transaksi; bila gagal (AppError/galat DB) transaksinya langsung di-rollback.

Dampak ke Document.status dihitung `status_consequence` (tahap 4) dan ditulis dalam transaksi yang sama; dampak yang
tidak dapat dibuktikan diblokir dengan 409 STATUS_OUTCOME_UNPROVEN.
"""
import functools
import hashlib
import json
import uuid
from types import SimpleNamespace
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.compliance.common import get_or_404, require_text, sid
from app.corpus import status_consequence
from app.corpus.models import Document, Relationship, RelationshipChangeRequest
from app.corpus.review import (COMPARE_TYPES, REL_CREATE, REL_LEGAL, REL_TYPES, REL_UPDATE, STATUS_APPROVE,
                               _affected, _check_citation_from_source, _check_cycle, _lock_hierarchy,
                               _check_duplicate, _cross_document_changeset, _lock_pair,
                               _validate_relationship_citation, _validate_relationship_target_status)
from app.platform.governance import audit, enforce_maker_checker, record_approval
from app.platform.models import AppUser
from app.shared.errors import AppError
from app.shared.vocabularies import ControlPoint

RETRACTION, CORRECTION = "RETRACTION", "CORRECTION"
OPEN_STATES = {"PROPOSED", "REVISION_REQUESTED"}
CORRECTABLE = ("relation_type", "citing_provision_version_id", "note", "affected_provisions")
OBJECT_TYPE = "relationship_change_request"
ACTIVE_STATES = ("PROPOSED", "REVISION_REQUESTED", "CONFIRMED")


def _transaction(fn):
    """Gagal = rollback segera, agar kunci pasangan dokumen tidak tertahan menunggu session ditutup."""
    @functools.wraps(fn)
    def wrapper(db: Session, *args, **kwargs):
        try:
            return fn(db, *args, **kwargs)
        except Exception:
            db.rollback()
            raise

    return wrapper


# ---------- payload ----------
def _uuid_text(value) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise AppError(422, "CITATION_INVALID", "ID ketentuan harus berupa UUID yang valid")


def _normalize(request_type: str, values: Optional[dict]) -> Optional[dict]:
    """Normalisasi bentuk saja (tanpa membaca DB), agar hash idempotency stabil walau data sudah berubah."""
    if request_type == RETRACTION:
        if values is not None:
            raise AppError(422, "BAD_PROPOSED_VALUES", "RETRACTION tidak menerima nilai koreksi")
        return None
    if not isinstance(values, dict) or not values:
        raise AppError(422, "BAD_PROPOSED_VALUES", "CORRECTION wajib memuat minimal satu nilai koreksi")
    unknown = sorted(set(values) - set(CORRECTABLE))
    if unknown:
        raise AppError(422, "FIELD_NOT_CORRECTABLE", f"Field tidak dapat dikoreksi: {', '.join(unknown)}")
    out = dict(values)
    if "relation_type" in out and (not isinstance(out["relation_type"], str) or out["relation_type"] not in REL_TYPES):
        raise AppError(422, "BAD_RELATION_TYPE", "relation_type tidak dikenal")
    if "citing_provision_version_id" in out:
        out["citing_provision_version_id"] = _uuid_text(out["citing_provision_version_id"])
    if "note" in out and out["note"] is not None and not isinstance(out["note"], str):
        raise AppError(422, "BAD_PROPOSED_VALUES", "note harus berupa teks")
    if "affected_provisions" in out:
        if not isinstance(out["affected_provisions"], list):
            raise AppError(422, "BAD_PROPOSED_VALUES", "affected_provisions harus berupa daftar")
        out["affected_provisions"] = list(dict.fromkeys(_uuid_text(x) for x in out["affected_provisions"]))
    return out


def _hash(relationship_id, request_type: str, reason: str, values: Optional[dict]) -> str:
    payload = {"relationship_id": str(relationship_id), "request_type": request_type, "reason": reason,
               "proposed_values": values}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _current_values(r: Relationship) -> dict:
    return {"relation_type": r.relation_type, "citing_provision_version_id": sid(r.citing_provision_version_id),
            "note": r.note, "affected_provisions": list(r.affected_provisions or [])}


def _validate_correction(db: Session, r: Relationship, values: dict, states=ACTIVE_STATES) -> dict:
    """Nilai akhir relasi hasil koreksi, diperiksa dengan aturan G2-G4 (relasi asli dikecualikan)."""
    old = _current_values(r)
    new = {**old, **values}
    if new == old:
        raise AppError(422, "NO_CHANGES", "Koreksi tidak mengubah apa pun dari relasi asli")
    citation_id = _validate_relationship_citation(db, new["citing_provision_version_id"], required=True)
    _check_citation_from_source(db, citation_id, r.source_document_id)
    new["affected_provisions"] = _affected(db, new["affected_provisions"], r.target_document_id)
    kind = new["relation_type"]
    if kind == "PARTIALLY_REVOKES" and not new["affected_provisions"]:
        raise AppError(422, "SCOPE_REQUIRED", "PARTIALLY_REVOKES wajib memuat daftar pasal yang dicabut (FR-RKM-009)")
    if kind != r.relation_type:  # sama dengan penyuntingan relasi: status target dicek bila jenis berubah
        target = db.get(Document, r.target_document_id, populate_existing=True)
        # relasi asli akan digantikan, jadi aturan status target diterapkan pada status TANPA pengaruhnya
        without = status_consequence.evaluate(db, r, None)
        status = target.status if without.blocker else without.status
        _validate_relationship_target_status(SimpleNamespace(status=status), kind)
        _check_cycle(db, r.source_document_id, r.target_document_id, kind, exclude_id=r.id, states=states)
    _check_duplicate(db, r.source_document_id, r.target_document_id, kind, citation_id,
                     exclude_id=r.id, states=states)
    return new


# ---------- penguncian ----------
def _require_confirmed(r: Relationship) -> None:
    if r.state != "CONFIRMED":
        raise AppError(409, "INVALID_STATE",
                       f"Relasi berstatus {r.state}; hanya relasi CONFIRMED yang dapat dicabut/dikoreksi")


def _locked_request(db: Session, request_id, allowed: set[str]) -> tuple[RelationshipChangeRequest, Relationship]:
    """Kunci pasangan dokumen (kunci yang sama dengan usul/konfirmasi relasi), lalu muat ulang keduanya."""
    req = get_or_404(db, RelationshipChangeRequest, request_id)
    r = db.get(Relationship, req.relationship_id)
    _lock_pair(db, r.source_document_id, r.target_document_id)
    # NO KEY UPDATE: event provenance transaksi lain boleh merujuk relasi ini (FK) tanpa deadlock
    r = db.get(Relationship, r.id, populate_existing=True, with_for_update={"key_share": True})
    req = db.get(RelationshipChangeRequest, req.id, populate_existing=True, with_for_update=True)
    if req.state == "REVISION_REQUESTED" and "REVISION_REQUESTED" not in allowed:
        raise AppError(409, "REVISION_PENDING", "Analis sedang melakukan revisi; tunggu sampai diajukan ulang")
    if req.state not in allowed:
        raise AppError(409, "INVALID_STATE", f"Permintaan berstatus {req.state}")
    return req, r


def _require_owner(req: RelationshipChangeRequest, user: AppUser) -> None:
    if str(req.maker_id) != str(user.id):
        raise AppError(403, "OUT_OF_SCOPE", "Permintaan bukan milik Anda")


# ---------- pengajuan ----------
def _replay(db: Session, maker_id, key: uuid.UUID, digest: str) -> Optional[RelationshipChangeRequest]:
    found = db.scalar(select(RelationshipChangeRequest).where(
        RelationshipChangeRequest.maker_id == maker_id, RelationshipChangeRequest.idempotency_key == key))
    if found is not None and found.request_hash != digest:
        raise AppError(409, "IDEMPOTENCY_CONFLICT", "Idempotency key sudah dipakai untuk payload yang berbeda",
                       {"request_id": str(found.id)})
    return found


@_transaction
def create_change_request(db: Session, user: AppUser, *, relationship_id, request_type: str, reason: str,
                          idempotency_key, proposed_values: Optional[dict] = None) -> RelationshipChangeRequest:
    REL_CREATE(user)
    if request_type not in (RETRACTION, CORRECTION):
        raise AppError(422, "BAD_REQUEST_TYPE", "request_type harus RETRACTION atau CORRECTION")
    reason = require_text(reason, "reason")
    try:
        key = uuid.UUID(str(idempotency_key))
    except ValueError:
        raise AppError(422, "BAD_IDEMPOTENCY_KEY", "idempotency_key harus berupa UUID")
    values = _normalize(request_type, proposed_values)
    r = get_or_404(db, Relationship, relationship_id)
    digest = _hash(r.id, request_type, reason, values)
    # Replay diperiksa sebelum status relasi: kiriman ulang tetap sah walau permintaannya sudah diputuskan.
    existing = _replay(db, user.id, key, digest)
    if existing is not None:
        return existing

    _lock_pair(db, r.source_document_id, r.target_document_id)
    r = db.get(Relationship, r.id, populate_existing=True)
    existing = _replay(db, user.id, key, digest)  # bisa tersimpan selagi menunggu kunci
    if existing is not None:
        return existing
    _require_confirmed(r)
    if request_type == CORRECTION:
        _validate_correction(db, r, values)

    req = RelationshipChangeRequest(
        relationship_id=r.id, request_type=request_type, state="PROPOSED", reason=reason, proposed_values=values,
        maker_id=user.id, last_editor_id=user.id, idempotency_key=key, request_hash=digest)
    try:
        with db.begin_nested():
            db.add(req)
    except IntegrityError as err:
        # Constraint database adalah penentu akhir bila dua permintaan berjalan bersamaan.
        constraint = err.orig.diag.constraint_name
        if constraint in ("uq_rcr_maker_idempotency", "uq_rcr_one_open_per_relationship"):
            existing = _replay(db, user.id, key, digest)
            if existing is not None:
                return existing
        if constraint == "uq_rcr_one_open_per_relationship":
            raise AppError(409, "OPEN_REQUEST_EXISTS", "Relasi ini masih memiliki permintaan yang belum selesai")
        raise
    audit(db, user.id, "RELATIONSHIP_CHANGE_PROPOSED", OBJECT_TYPE, req.id,
          after={"relationship_id": str(r.id), "request_type": request_type, "reason": reason,
                 "proposed_values": values})
    db.commit()
    return req


# ---------- penyuntingan Analis ----------
def _apply_edit(db: Session, req: RelationshipChangeRequest, r: Relationship, reason: Optional[str],
                proposed_values: Optional[dict]) -> tuple[str, Optional[dict]]:
    """proposed_values, bila diisi, MENGGANTI seluruh nilai koreksi sebelumnya."""
    new_reason = req.reason if reason is None else require_text(reason, "reason")
    values = req.proposed_values if proposed_values is None else _normalize(req.request_type, proposed_values)
    _require_confirmed(r)
    if req.request_type == CORRECTION:
        _validate_correction(db, r, values)
    return new_reason, values


def _content(req: RelationshipChangeRequest) -> dict:
    return {"state": req.state, "reason": req.reason, "proposed_values": req.proposed_values,
            "last_editor_id": sid(req.last_editor_id)}


@_transaction
def update_change_request(db: Session, user: AppUser, request_id, *, reason: Optional[str] = None,
                          proposed_values: Optional[dict] = None) -> RelationshipChangeRequest:
    REL_UPDATE(user)
    req, r = _locked_request(db, request_id, OPEN_STATES)
    _require_owner(req, user)
    new_reason, values = _apply_edit(db, req, r, reason, proposed_values)
    if (new_reason, values) == (req.reason, req.proposed_values):
        db.commit()
        return req
    before = _content(req)
    req.reason, req.proposed_values, req.last_editor_id = new_reason, values, user.id
    audit(db, user.id, "RELATIONSHIP_CHANGE_UPDATED", OBJECT_TYPE, req.id, before=before, after=_content(req))
    db.commit()
    return req


@_transaction
def resubmit_change_request(db: Session, user: AppUser, request_id, *, reason: Optional[str] = None,
                            proposed_values: Optional[dict] = None) -> RelationshipChangeRequest:
    """REVISION_REQUESTED → PROPOSED. idempotency_key dan request_hash (payload awal) tidak berubah."""
    REL_UPDATE(user)
    req, r = _locked_request(db, request_id, {"REVISION_REQUESTED"})
    _require_owner(req, user)
    new_reason, values = _apply_edit(db, req, r, reason, proposed_values)
    before = _content(req)
    req.reason, req.proposed_values, req.last_editor_id, req.state = new_reason, values, user.id, "PROPOSED"
    audit(db, user.id, "RELATIONSHIP_CHANGE_RESUBMITTED", OBJECT_TYPE, req.id, before=before, after=_content(req))
    db.commit()
    return req


@_transaction
def cancel_change_request(db: Session, user: AppUser, request_id, *, reason: str) -> RelationshipChangeRequest:
    REL_UPDATE(user)
    req, _ = _locked_request(db, request_id, OPEN_STATES)
    _require_owner(req, user)
    before = {"state": req.state}
    req.cancel_reason, req.state = require_text(reason, "reason"), "CANCELLED"
    audit(db, user.id, "RELATIONSHIP_CHANGE_CANCELLED", OBJECT_TYPE, req.id, before=before,
          after={"state": req.state, "cancel_reason": req.cancel_reason})
    db.commit()
    return req


# ---------- Peninjau Hukum (tidak mengubah isi permintaan) ----------
@_transaction
def add_legal_note(db: Session, user: AppUser, request_id, *, note: str) -> RelationshipChangeRequest:
    REL_LEGAL(user)
    req, _ = _locked_request(db, request_id, {"PROPOSED"})
    before = {"legal_note": req.legal_note}
    req.legal_note, req.legal_reviewer_id = require_text(note, "note"), user.id
    audit(db, user.id, "RELATIONSHIP_CHANGE_LEGAL_NOTE", OBJECT_TYPE, req.id, before=before,
          after={"legal_note": req.legal_note})
    db.commit()
    return req


@_transaction
def request_revision(db: Session, user: AppUser, request_id, *, note: str) -> RelationshipChangeRequest:
    REL_LEGAL(user)
    req, _ = _locked_request(db, request_id, {"PROPOSED"})
    req.legal_note, req.legal_reviewer_id = require_text(note, "note"), user.id
    req.state = "REVISION_REQUESTED"
    audit(db, user.id, "RELATIONSHIP_CHANGE_REVISION_REQUESTED", OBJECT_TYPE, req.id, before={"state": "PROPOSED"},
          after={"state": req.state, "legal_note": req.legal_note})
    db.commit()
    return req


# ---------- keputusan Manajer ----------
def _record_decision(db: Session, user: AppUser, req: RelationshipChangeRequest, r: Relationship,
                     outcome: str, reason: Optional[str]):
    target = db.get(Document, r.target_document_id)
    approval = record_approval(
        db, object_type=OBJECT_TYPE, object_id=req.id, control_point=ControlPoint.RELATIONSHIP,
        maker_id=req.maker_id, last_editor_id=req.last_editor_id, checker_id=user.id, outcome=outcome,
        reason=reason,
        snapshot={"state": req.state, "request_type": req.request_type, "reason": req.reason,
                  "proposed_values": req.proposed_values, "legal_note": req.legal_note,
                  "legal_reviewer_id": sid(req.legal_reviewer_id),
                  "target_document": {"status": target.status, "status_basis": target.status_basis,
                                      "status_provenance_id": sid(target.status_provenance_id)},
                  "relationship": {"id": str(r.id), "state": r.state,
                                   "source_document_id": str(r.source_document_id),
                                   "target_document_id": str(r.target_document_id), **_current_values(r)}})
    db.flush()
    audit(db, user.id, "APPROVAL_RECORDED", "approval", approval.id,
          after={"object_type": OBJECT_TYPE, "object_id": str(req.id),
                 "control_point": ControlPoint.RELATIONSHIP, "outcome": outcome})
    return approval


@_transaction
def approve_change_request(db: Session, user: AppUser, request_id) -> RelationshipChangeRequest:
    STATUS_APPROVE(user)
    req, r = _locked_request(db, request_id, {"PROPOSED"})
    enforce_maker_checker(user.id, req.maker_id, req.last_editor_id)
    _require_confirmed(r)
    # urutan kunci sama dengan konfirmasi relasi (hierarchy dulu, lalu baris dokumen) agar tidak deadlock
    if (req.proposed_values or {}).get("relation_type") == "IMPLEMENTS":
        _lock_hierarchy(db)
    target = status_consequence.lock_target(db, r.target_document_id)  # status tidak boleh berubah di tengah jalan
    new = None
    if req.request_type == CORRECTION:  # validasi ulang terhadap data saat ini
        new = _validate_correction(db, r, req.proposed_values, states=("CONFIRMED",))

    plan = status_consequence.evaluate(db, r, new["relation_type"] if new else None)
    if plan.blocker:
        # Belum ada perubahan data, jadi aman meng-commit jejak ketidakpastian saja.
        audit(db, user.id, "RELATIONSHIP_CHANGE_BLOCKED", OBJECT_TYPE, req.id,
              after={"code": "STATUS_OUTCOME_UNPROVEN", "relationship_id": str(r.id),
                     "target_document_id": str(r.target_document_id), "detail": plan.blocker})
        db.commit()
        raise AppError(409, "STATUS_OUTCOME_UNPROVEN", f"Persetujuan diblokir: {plan.blocker}",
                       {"request_id": str(req.id), "relationship_id": str(r.id)})

    approval = _record_decision(db, user, req, r, "APPROVED", None)
    result = None
    if new is None:
        r.state = "RETRACTED"
    else:
        r.state = "SUPERSEDED_BY_CORRECTION"
        result = Relationship(
            source_document_id=r.source_document_id, target_document_id=r.target_document_id,
            state="CONFIRMED", corrects_relationship_id=r.id, proposed_by=req.maker_id,
            last_edited_by=req.last_editor_id, confirmed_by=user.id, legal_note=req.legal_note,
            legal_reviewer_id=req.legal_reviewer_id, **new)
        db.add(result)
    db.flush()
    req.approval_id, req.state = approval.id, "APPROVED"
    req.result_relationship_id = result.id if result else None
    status_consequence.apply(db, plan, target, actor_id=user.id, request_id=req.id, replaced=r, result=result)
    audit(db, user.id, "RELATIONSHIP_RETRACTED" if result is None else "RELATIONSHIP_SUPERSEDED_BY_CORRECTION",
          "relationship", r.id, before={"state": "CONFIRMED"},
          after={"state": r.state, "request_id": str(req.id), "approval_id": str(approval.id),
                 "result_relationship_id": sid(req.result_relationship_id)})
    audit(db, user.id, "RELATIONSHIP_CHANGE_APPROVED", OBJECT_TYPE, req.id, before={"state": "PROPOSED"},
          after={"state": req.state, "approval_id": str(approval.id)})
    if result is not None and result.relation_type in COMPARE_TYPES:
        _cross_document_changeset(db, result, user.id)
    db.commit()
    return req


@_transaction
def reject_change_request(db: Session, user: AppUser, request_id, *, reason: str) -> RelationshipChangeRequest:
    STATUS_APPROVE(user)
    req, r = _locked_request(db, request_id, {"PROPOSED"})
    enforce_maker_checker(user.id, req.maker_id, req.last_editor_id)
    reason = require_text(reason, "reason")
    approval = _record_decision(db, user, req, r, "REJECTED", reason)
    req.approval_id, req.state = approval.id, "REJECTED"
    audit(db, user.id, "RELATIONSHIP_CHANGE_REJECTED", OBJECT_TYPE, req.id, before={"state": "PROPOSED"},
          after={"state": req.state, "reason": reason, "approval_id": str(approval.id)})
    db.commit()
    return req
