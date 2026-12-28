import uuid

from tests.conftest import P, approve_applicability, login
from tests.test_amendment_preview import _publish


def test_affected_lists_obligation_on_amended_provision(client):
    a, o, m = login(client, "analyst"), login(client, "officer"), login(client, "manager")
    tag = uuid.uuid4().hex
    parent, pv = _publish(client, a, f"Pasal 1\nBank wajib melapor paling lambat 10 hari kerja {tag}.")
    vid = next(v for d in client.get(f"{P}/corpus/documents", headers=a).json()["data"] if d["id"] == parent
               for v in d["versions"])["id"]
    approve_applicability(client, vid, [pv])
    r = client.post(f"{P}/compliance/obligations/manual", headers=o,
                    json={"provision_version_id": pv, "plain_language_summary": f"Lapor {tag}"})
    assert r.status_code == 200, r.text
    child, cite = _publish(client, a, f"Pasal I\nBeberapa ketentuan diubah sebagai berikut:\n"
                                      f"1. Ketentuan Pasal 1 diubah sehingga berbunyi sebagai berikut:\nPasal 1\n"
                                      f"Bank wajib melapor paling lambat 5 hari kerja {tag}.\n\n"
                                      f"Pasal II\nPeraturan ini mulai berlaku {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "AMENDS",
        "citing_provision_version_id": cite}).json()["data"]["id"]
    cs = client.post(f"{P}/corpus/relationships/{rel}/confirm", headers=m).json()["data"]["change_set_id"]

    data = client.get(f"{P}/corpus/changesets/{cs}/affected", headers=a).json()["data"]
    assert data["provisions_checked"] == ["Pasal 1"] and data["untraced"] == 0
    assert [(x["provision"], x["action"], x["summary"]) for x in data["obligations"]] == [("Pasal 1", "MODIFIED", f"Lapor {tag}")]
