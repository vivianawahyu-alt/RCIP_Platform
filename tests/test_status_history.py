import uuid

from tests.conftest import P, login
from tests.test_amendment_preview import _publish


def test_status_history_records_relationship_and_override(client):
    a, m = login(client, "analyst"), login(client, "manager")
    tag = uuid.uuid4().hex
    parent, _ = _publish(client, a, f"Pasal 1\nBank wajib melapor {tag}.")
    child, cite = _publish(client, a, f"Pasal 1\nPeraturan sebelumnya dicabut {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "REVOKES",
        "citing_provision_version_id": cite}).json()["data"]["id"]
    assert client.post(f"{P}/corpus/relationships/{rel}/confirm", headers=m).status_code == 200
    r = client.post(f"{P}/corpus/documents/{parent}/status", headers=a,
                    json={"status": "UNKNOWN", "justification": "Perlu dicek"})
    assert r.status_code == 200, r.text

    url = f"{P}/corpus/documents/{parent}/status-history"
    rows = client.get(url, headers=a).json()["data"]
    assert rows[0]["change_source"] == "MANUAL_OVERRIDE" and rows[0]["justification"] == "Perlu dicek"
    assert rows[0]["changed_by"] == "analyst"
    linked = next(x for x in rows if x["relationship"])
    assert linked["relationship"]["relation_type"] == "REVOKES" and linked["status_after"] == "REVOKED"
    assert client.get(url, headers=login(client, "owner")).status_code == 403
