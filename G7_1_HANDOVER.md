# G7.1 Document Status Provenance — Handover

## Implemented in this snapshot

- Added `corpus.document_status_history` ORM model and nullable `Document.status_provenance_id`.
- Added migration `023_document_status_provenance` with `down_revision = 022_relationship_maker_checker`.
- Added composite same-document foreign keys for `previous_event_id` and the current Document pointer.
- Added source/self-reference checks, indexes, and an append-only trigger reusing `platform.forbid_append_only()`.
- Added `app/corpus/status_provenance.py::record_document_status_change()`; it locks and refreshes the Document row, records before/after snapshots, appends the event, updates the pointer, flushes, and never commits/rolls back.
- Integrated provenance into Relationship confirmation, manual override, withdrawal decision, publish, automatic activation, and corpus sync.
- Publish and activation use the latest published version's `effective_date`. Automatic activation only processes DATE-based status, not a manual override.
- Sync recalculates only when provenance proves a DATE-derived status, protects Relationship/manual/withdrawal states, and fails closed for existing legacy documents with a NULL pointer. New documents created in the same import may receive their initial DATE provenance.
- Added integration/constraint tests in `tests/test_status_provenance.py`.
- Added `docs/document_status_provenance.md` and linked it from `docs/architecture.md`.

## Migration behavior

Migration 023 creates the history table first, then adds the nullable pointer and composite FK. It does not backfill legacy rows, does not alter Relationship lifecycle states, and does not create G7.2 tables/endpoints. The migration was **not executed against any database** in this work session.

## Validation performed in the isolated snapshot

- `python -m compileall -q app/corpus tests/test_status_provenance.py alembic/versions/023_document_status_provenance.py`: PASS.
- `alembic heads`: PASS; one head, `023_document_status_provenance`.
- SQLAlchemy model DDL compilation against PostgreSQL dialect: PASS.
- Alembic migration 023 upgrade and downgrade SQL compilation against PostgreSQL dialect: PASS (offline compilation only; no database connection or migration execution).
- `git apply --check` for the generated patch against a fresh extraction of the supplied ZIP snapshot: PASS.
- pytest integration tests: NOT RUN. This execution environment has no Docker CLI, no `psycopg` driver, and no project `.env` (excluded to avoid copying secrets). Do not interpret compile/DDL checks as passing integration tests.

## Applying to the local repository

The patch was generated relative to the supplied `RCIP_Platform.zip` snapshot at HEAD `f5b0b22be7c5538b230c3881e0be302e8b98c35b`, which already contains the G5/G6 working-tree changes represented in that archive. The actual Windows working tree may have advanced independently. Before applying, inspect the local diff and confirm that the changed files still match the patch base; do not overwrite or discard local work.

From PowerShell:

```powershell
cd D:\Tugas\CP\RCIP_Platform

git status -sb
git rev-parse HEAD

git apply --check D:\path\to\RCIP_G7_1_document_status_provenance.patch
```

Only if the check succeeds and the patch base is confirmed, apply it:

```powershell
git apply D:\path\to\RCIP_G7_1_document_status_provenance.patch
```

Do not run `alembic upgrade head` against the main database. Before pytest, verify the configured database name without printing credentials:

```powershell
docker compose exec api python -c "from app.shared.config import settings; from sqlalchemy.engine import make_url; print(make_url(settings.DATABASE_URL).database)"
```

The test fixture automatically targets `TEST_DATABASE_NAME` (default `rcip_test`) and upgrades that test database. Confirm it is disposable and distinct from the application database before running:

```powershell
docker compose exec api alembic heads
docker compose exec api pytest -q tests/test_status_provenance.py
docker compose exec api pytest -q tests/test_relationship_validation.py tests/test_renumber_status_manual.py tests/test_audit_fixes_corpus.py tests/test_withdrawal_status.py tests/test_proposals.py
docker compose exec api pytest -q
```

## G7.2 boundary

No retraction/correction workflow or restore endpoint is implemented. G7.2 must validate that the current pointer is still authoritative, inspect later status events and active Relationships, respect manual overrides and effectivity, and fail closed when provenance is incomplete. It must not blindly copy `status_before` into `Document.status`.
