"""Priority 9: audit memakai correlation id permintaan."""
import uuid

from sqlalchemy import select

from app.platform.models import AuditEvent
from tests.conftest import P


def test_login_audit_uses_request_correlation_id(client, db):
    cid = str(uuid.uuid4())
    r = client.post(f"{P}/auth/login", headers={"X-Correlation-Id": cid},
                    json={"username": f"tidak-ada-{cid[:8]}", "password": "x"})
    assert r.status_code == 401
    assert db.scalar(select(AuditEvent.action).where(AuditEvent.correlation_id == uuid.UUID(cid))) == "LOGIN_FAILURE"
