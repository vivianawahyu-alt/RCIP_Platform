"""Membangkitkan docs/openapi.json dan docs/api.md dari aplikasi FastAPI. `python -m app.api_docs`"""
import copy
import json
from collections import defaultdict
from pathlib import Path

from app.main import app

DOCS = Path(__file__).resolve().parents[1] / "docs"


# ---------- G7.2: FastAPI hanya mendeklarasikan 200/422 generik, jadi respons & error nyata ditambahkan di sini ----------
G72 = "corpus-relationship-change"
_CORRECTION_409 = ("INVALID_STATUS_TRANSITION", "RELATION_CYCLE", "DUPLICATE_RELATION", "VERSION_WITHDRAWN",
                   "VERSION_NOT_PUBLISHED")
_CORRECTION_422 = ("NO_CHANGES", "CITATION_REQUIRED", "CITATION_INVALID", "CITATION_UNRESOLVED",
                   "CITATION_NOT_IN_SOURCE", "AFFECTED_NOT_IN_TARGET", "SCOPE_REQUIRED")
_SHAPE_422 = ("BAD_PROPOSED_VALUES", "FIELD_NOT_CORRECTABLE", "BAD_RELATION_TYPE")
_EDIT = {403: ("OUT_OF_SCOPE",), 409: ("INVALID_STATE", *_CORRECTION_409),
         422: ("REASON_REQUIRED", *_SHAPE_422, *_CORRECTION_422)}
_LEGAL = {409: ("INVALID_STATE", "REVISION_PENDING"), 422: ("REASON_REQUIRED",)}
# kunci = (metode, akhiran path); 401/403 FORBIDDEN/500 berlaku untuk semuanya
_G72_ERRORS = {
    ("post", "change-requests"): {409: ("INVALID_STATE", "OPEN_REQUEST_EXISTS", "IDEMPOTENCY_CONFLICT", *_CORRECTION_409),
                                  422: ("BAD_REQUEST_TYPE", "BAD_IDEMPOTENCY_KEY", "REASON_REQUIRED", *_SHAPE_422,
                                        *_CORRECTION_422)},
    ("get", "relationship-change-requests"): {},
    ("get", "{request_id}"): {},
    ("patch", "{request_id}"): _EDIT,
    ("post", "resubmit"): _EDIT,
    ("post", "cancel"): {403: ("OUT_OF_SCOPE",), 409: ("INVALID_STATE",), 422: ("REASON_REQUIRED",)},
    ("post", "legal-note"): _LEGAL,
    ("post", "request-revision"): _LEGAL,
    ("post", "approve"): {403: ("SOD_VIOLATION",),
                          409: ("INVALID_STATE", "REVISION_PENDING", "STATUS_OUTCOME_UNPROVEN", *_CORRECTION_409),
                          422: _CORRECTION_422},
    ("post", "reject"): {403: ("SOD_VIOLATION",), 409: ("INVALID_STATE", "REVISION_PENDING"), 422: ("REASON_REQUIRED",)},
}


def _obj(props: dict) -> dict:
    return {"type": "object", "required": list(props), "properties": props}


def _enrich_g72(spec: dict) -> dict:
    spec = copy.deepcopy(spec)
    text, uid = {"type": "string"}, {"type": "string", "format": "uuid"}
    stamp = {"type": "string", "format": "date-time"}
    null = lambda s: {"anyOf": [s, {"type": "null"}]}  # noqa: E731
    ref = lambda n: {"$ref": f"#/components/schemas/{n}"}  # noqa: E731
    kinds = {"type": "string", "enum": ["AMENDS", "REVOKES", "PARTIALLY_REVOKES", "SUPERSEDES", "REFERS_TO",
                                        "IMPLEMENTS"]}
    ids = {"type": "array", "items": uid}
    schemas = spec["components"]["schemas"]
    schemas["CorrectionValues"] = {"type": "object", "additionalProperties": False, "minProperties": 1, "properties": {
        "relation_type": kinds, "citing_provision_version_id": uid, "note": null(text), "affected_provisions": ids}}
    schemas["RelationshipChangeRequest"] = _obj({
        "id": uid, "relationship_id": uid, "request_type": {"type": "string", "enum": ["RETRACTION", "CORRECTION"]},
        "state": {"type": "string", "enum": ["PROPOSED", "REVISION_REQUESTED", "APPROVED", "REJECTED", "CANCELLED"]},
        "reason": text, "proposed_values": null(ref("CorrectionValues")),
        "maker_id": uid, "maker": null(text), "last_editor_id": uid, "last_editor": null(text),
        "legal_note": null(text), "legal_reviewer": null(text), "cancel_reason": null(text),
        "approval_id": null(uid), "result_relationship_id": null(uid), "created_at": stamp,
        "decision": null(_obj({"outcome": {"type": "string", "enum": ["APPROVED", "REJECTED"]}, "reason": null(text),
                               "checker_id": uid, "checker": null(text), "decided_at": stamp})),
        "relationship": _obj({
            "id": uid, "state": {"type": "string", "enum": ["CONFIRMED", "RETRACTED", "SUPERSEDED_BY_CORRECTION"]},
            "relation_type": kinds, "source_document_id": uid, "target_document_id": uid,
            "citing_provision_version_id": null(uid), "note": null(text), "affected_provisions": ids,
            "corrects_relationship_id": null(uid)})})
    for name, data in (("RelationshipChangeResponse", ref("RelationshipChangeRequest")),
                       ("RelationshipChangeListResponse", {"type": "array", "items": ref("RelationshipChangeRequest")})):
        schemas[name] = _obj({"success": {"type": "boolean"}, "message": text, "data": data, "timestamp": stamp})
    schemas["ErrorResponse"] = _obj({
        "success": {"type": "boolean", "const": False}, "error_code": text, "message": text, "data": {"type": "null"},
        "type": text, "title": text, "status": {"type": "integer"}, "code": text, "detail": text,
        "instance": text, "correlation_id": null(text), "offending": null({"type": "object"})})
    # nilai yang diperiksa service (bukan Pydantic), ditulis di spesifikasi saja
    schemas["ChangeRequestIn"]["properties"]["request_type"]["enum"] = ["RETRACTION", "CORRECTION"]
    for name in ("ChangeRequestIn", "ChangeRequestEditIn"):
        schemas[name]["properties"]["proposed_values"] = null(ref("CorrectionValues"))

    json_of = lambda n: {"application/json": {"schema": ref(n)}}  # noqa: E731
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            if G72 not in op.get("tags", []):
                continue
            key = (method, path.rsplit("/", 1)[-1])
            errors = {401: ["UNAUTHENTICATED"], 403: ["FORBIDDEN"], 500: ["INTERNAL_ERROR"]}
            if key != ("get", "relationship-change-requests"):
                errors[404] = ["NOT_FOUND"]
            if key[1] not in ("approve", "{request_id}") or method == "patch":
                errors[422] = ["VALIDATION_ERROR"]
            for status, codes in _G72_ERRORS[key].items():
                errors.setdefault(status, []).extend(codes)
            ok = "RelationshipChangeListResponse" if key == ("get", "relationship-change-requests") else "RelationshipChangeResponse"
            op["responses"] = {"200": {"description": "Berhasil", "content": json_of(ok)}} | {
                str(s): {"description": ", ".join(dict.fromkeys(c)), "content": json_of("ErrorResponse")}
                for s, c in sorted(errors.items())}
            for p in op.get("parameters", []):
                if p["name"] == "Idempotency-Key":
                    p["schema"]["format"] = "uuid"
                    p["description"] = "UUID per pengajuan; pakai ulang saat mencoba lagi."
    return spec


def main() -> None:
    spec = _enrich_g72(app.openapi())
    DOCS.mkdir(exist_ok=True)
    (DOCS / "openapi.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    groups = defaultdict(list)
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            tag = (op.get("tags") or ["lain"])[0]
            desc = (op.get("description") or op.get("summary") or "").strip().splitlines()[0] if (op.get("description") or op.get("summary")) else ""
            groups[tag].append((path, method.upper(), desc))
    L = ["# Dokumentasi API RCIP v1", "",
         "_Dibangkitkan otomatis (`python -m app.api_docs`) dari kode. Spesifikasi lengkap: [openapi.json](openapi.json); "
         "Swagger interaktif saat aplikasi berjalan: http://localhost:8000/docs._", "",
         "## Konvensi", "",
         "- Base path `/api/v1`; semua endpoint kecuali `/auth/login` dan `/health` memerlukan `Authorization: Bearer <JWT>`.",
         "- Respons sukses: `{success, message, data, timestamp}`.",
         "- Error (RFC 7807 + field lama): `{success:false, error_code, message, type, title, status, code, detail, instance, correlation_id, offending}`.",
         "- Kirim `X-Correlation-Id` (UUID) untuk menelusuri permintaan; server mengembalikannya di header respons dan mencatatnya di audit.",
         "- Otorisasi ditegakkan di server per peran (matriks FRD §4.2); UI hanya cermin.", "",
         "## Kode error penting", "",
         "| Kode | Arti |", "|---|---|",
         "| `SOD_VIOLATION` | Checker sama dengan maker / penyunting terakhir / pemilik tindakan |",
         "| `AI_DRAFT_BLOCKED` | Draf AI belum divalidasi tidak boleh dipetakan/ditautkan |",
         "| `APPLICABILITY_NOT_APPROVED` | Ekstraksi butuh keputusan keberlakuan yang disetujui |",
         "| `LOW_CONFIDENCE_REVIEW_REQUIRED` | Draf berkeyakinan rendah wajib dikonfirmasi telah ditinjau |",
         "| `EVIDENCE_REQUIRED` / `CLOSURE_EVIDENCE_REQUIRED` | Butuh bukti berstatus ACCEPTED |",
         "| `EVIDENCE_IMMUTABLE` / `REPORT_IMMUTABLE` / `VERSION_IMMUTABLE` | Objek terkunci setelah diterima/terbit |",
         "| `DUE_DATE_EXCEEDS_WINDOW` | Tenggat melebihi jendela remediasi severity |",
         "| `SCAN_FAILED` | Berkas unggahan ditolak pemeriksaan keamanan |",
         "| `TOO_MANY_ATTEMPTS` | Pembatasan laju login |",
         "| `VALIDATION_ERROR` | Body/parameter tidak valid; lihat `offending.field` |", ""]
    for tag in sorted(groups):
        L += [f"## {tag}", "", "| Metode | Path | Keterangan |", "|---|---|---|"]
        for path, method, desc in sorted(groups[tag]):
            L.append(f"| {method} | `{path}` | {desc} |")
        L.append("")
    L.append((DOCS / "api_relationship_change.md").read_text(encoding="utf-8"))
    (DOCS / "api.md").write_text("\n".join(L), encoding="utf-8")
    print(f"Ditulis docs/api.md ({sum(len(v) for v in groups.values())} operasi) dan docs/openapi.json")


if __name__ == "__main__":
    main()
