"""Butir 11 (keputusan atas saran), 14 (struktur kewajiban), 6 (simpan hasil compare), dan migration 019-020."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

from sqlalchemy import create_engine, inspect, text

from app.shared.database import engine
from tests.conftest import P, approve_applicability, login
from tests.test_amendment_preview import _publish

C = f"{P}/compliance"


def _manual(client, body_extra=None, sentence="Bank wajib menyampaikan laporan"):
    a, o = login(client, "analyst"), login(client, "officer")
    tag = uuid.uuid4().hex
    doc, pv = _publish(client, a, f"Pasal 1\n{sentence} {tag}.")
    vid = next(v for d in client.get(f"{P}/corpus/documents", headers=a).json()["data"] if d["id"] == doc
               for v in d["versions"])["id"]
    approve_applicability(client, vid, [pv])
    r = client.post(f"{C}/obligations/manual", headers=o, json={
        "provision_version_id": pv, "plain_language_summary": f"Menyampaikan laporan {tag}", **(body_extra or {})})
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"]


def _get_ob(client, ob):
    rows = client.get(f"{C}/obligations", headers=login(client, "officer")).json()["data"]
    return next(x for x in rows if x["id"] == ob)


def _approved(client):
    """Kewajiban yang sudah divalidasi dan disetujui, sehingga risiko boleh ditautkan."""
    ob = _manual(client)
    o, m = login(client, "officer"), login(client, "manager")
    owner = client.get(f"{P}/auth/me", headers=login(client, "owner")).json()["data"]["id"]
    assert client.post(f"{C}/obligations/{ob}/validate", headers=o, json={"owner_id": owner}).status_code == 200
    r = client.post(f"{C}/obligations/{ob}/decision", headers=m, json={"outcome": "APPROVED"})
    assert r.status_code == 200, r.text
    return ob


def test_structure_is_saved_and_human_edit_is_audited(client, db):
    ob = _manual(client, {"regulated_entity": " Bank ", "condition": "Saat menerima pengaduan",
                          "prohibited_actions": ["Mengabaikan pengaduan", "  "]})
    row = _get_ob(client, ob)
    assert (row["regulated_entity"], row["condition"], row["prohibited_actions"]) == (
        "Bank", "Saat menerima pengaduan", ["Mengabaikan pengaduan"])

    owner = client.get(f"{P}/auth/me", headers=login(client, "owner")).json()["data"]["id"]
    r = client.post(f"{C}/obligations/{ob}/validate", headers=login(client, "officer"),
                    json={"owner_id": owner, "regulated_entity": "Bank Umum", "prohibited_actions": []})
    assert r.status_code == 200, r.text
    row = _get_ob(client, ob)
    assert row["regulated_entity"] == "Bank Umum" and row["prohibited_actions"] == []
    assert row["condition"] == "Saat menerima pengaduan"  # tidak dikirim = tidak diubah
    before, after = db.execute(text(
        "SELECT before_state, after_state FROM platform.audit_event WHERE object_id = :i "
        "AND action = 'OBLIGATION_VALIDATED'"), {"i": ob}).one()
    assert before["regulated_entity"] == "Bank" and after["regulated_entity"] == "Bank Umum"


def test_old_payload_still_works(client):
    row = _get_ob(client, _manual(client))
    assert row["regulated_entity"] is None and row["condition"] is None and row["prohibited_actions"] == []


def _risk(client, ob, title, severity):
    r = client.post(f"{C}/risks", headers=login(client, "officer"),
                    json={"obligation_id": ob, "title": title, "severity": severity})
    assert r.status_code == 200, r.text
    return r.json()["data"]["id"]


def _decide(client, ob, body, role="officer"):
    return client.post(f"{C}/obligations/{ob}/suggestion/decision", headers=login(client, role), json=body)


def test_accept_modify_reject_are_recorded(client):
    ob = _approved(client)
    o = login(client, "officer")
    s = client.get(f"{C}/obligations/{ob}/suggestion", headers=o).json()["data"]
    risk = _risk(client, ob, s["risk_title"], s["severity"])
    ctl = client.post(f"{C}/controls", headers=o, json={"risk_id": risk, "title": s["control_title"]}).json()["data"]["id"]
    body = {"decision": "ACCEPT", "risk_id": risk, "control_id": ctl}
    assert _decide(client, ob, body).json()["data"]["decision"] == "ACCEPTED"
    assert _decide(client, ob, body).status_code == 409

    changed = _risk(client, ob, "Judul pilihan manusia", "HIGH")
    assert _decide(client, ob, {"decision": "ACCEPT", "risk_id": changed}).status_code == 422  # alasan wajib
    r = _decide(client, ob, {"decision": "ACCEPT", "risk_id": changed, "reason": "Dampaknya lebih besar"})
    assert r.json()["data"]["decision"] == "MODIFIED"
    assert _decide(client, ob, {"decision": "REJECT"}).status_code == 422
    assert _decide(client, ob, {"decision": "REJECT", "reason": "Tidak relevan"}).status_code == 200

    log = client.get(f"{C}/obligations/{ob}/suggestion/decisions", headers=o).json()["data"]
    assert [x["decision"] for x in log] == ["ACCEPTED", "MODIFIED", "REJECTED"]
    assert log[1]["suggestion"]["severity"] == s["severity"] and log[1]["final"]["severity"] == "HIGH"
    assert log[1]["origin"] == "RULES" and log[1]["decided_by_id"] and log[1]["decided_at"]


def test_decision_guards(client):
    ob, other = _approved(client), _approved(client)
    foreign = _risk(client, other, "Risiko lain", "LOW")
    assert _decide(client, ob, {"decision": "ACCEPT", "risk_id": foreign}).status_code == 422
    assert _decide(client, ob, {"decision": "ACCEPT"}).status_code == 422
    for role in ("analyst", "manager", "auditor"):
        assert _decide(client, ob, {"decision": "REJECT", "reason": "x"}, role).status_code == 403


def test_compare_result_is_stored_once_and_traceable(client):
    a, m = login(client, "analyst"), login(client, "manager")
    tag = uuid.uuid4().hex
    parent, _ = _publish(client, a, f"Pasal 1\nBank wajib melapor 10 hari kerja {tag}.\n\nPasal 2\nTertulis {tag}.")
    child, cite = _publish(client, a, "Pasal I\nBeberapa ketentuan diubah sebagai berikut:\n"
                                      "1. Ketentuan Pasal 1 diubah sehingga berbunyi sebagai berikut:\nPasal 1\n"
                                      f"Bank wajib melapor 5 hari kerja {tag}.\n2. Pasal 2 dihapus.\n\n"
                                      f"Pasal II\nPeraturan ini mulai berlaku {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "AMENDS",
        "citing_provision_version_id": cite}).json()["data"]["id"]
    cs = client.post(f"{P}/corpus/relationships/{rel}/confirm", headers=m).json()["data"]["change_set_id"]
    url = f"{P}/corpus/changesets/{cs}/results"
    assert client.get(url, headers=a).status_code == 404
    first = client.post(url, headers=a).json()["data"]
    assert first["status"] == "COMPLETE" and first["base_version_id"] != first["new_version_id"]
    assert [i["provision"] for i in first["items"]] == ["Pasal 1", "Pasal 2"]
    assert all(i["base_provision_version_id"] and i["new_provision_version_id"] for i in first["items"])
    assert first["items"][0]["old_text"] and first["items"][0]["new_text"]
    assert client.post(url, headers=a).json()["data"]["id"] == first["id"]
    assert client.get(url, headers=a).json()["data"] == first
    assert client.post(url, headers=m).status_code == 403


def test_migrations_019_020_downgrade_and_upgrade():
    name = f"rcip_mig_{uuid.uuid4().hex[:8]}"
    admin = create_engine(engine.url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {name}"))
    url = engine.url.set(database=name)
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}

    def alembic(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], check=True, env=env, capture_output=True,
                       cwd=Path(__file__).resolve().parents[1])

    def columns():
        probe = create_engine(url)
        try:
            i = inspect(probe)
            return ({c["name"] for c in i.get_columns("obligation", schema="compliance")},
                    i.has_table("compare_result", schema="corpus"))
        finally:
            probe.dispose()

    new = {"regulated_entity", "prohibited_actions", "condition"}
    try:
        alembic("upgrade", "head")
        assert new <= columns()[0] and columns()[1]
        alembic("downgrade", "018_taxonomy_rule")
        assert not new & columns()[0] and not columns()[1]
        alembic("upgrade", "head")
        assert new <= columns()[0] and columns()[1]
    finally:
        with admin.connect() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        admin.dispose()
