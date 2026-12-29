import uuid

from tests.conftest import P, login
from tests.test_amendment_preview import _publish


def test_revocation_lists_every_parent_article(client):
    a, m = login(client, "analyst"), login(client, "manager")
    tag = uuid.uuid4().hex
    parent, _ = _publish(client, a, f"Pasal 1\nBank wajib melapor {tag}.\n\nPasal 2\nLaporan tertulis {tag}.")
    child, cite = _publish(client, a, f"Pasal 1\nPeraturan sebelumnya dicabut dan dinyatakan tidak berlaku {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "REVOKES",
        "citing_provision_version_id": cite}).json()["data"]["id"]
    cs = client.post(f"{P}/corpus/relationships/{rel}/confirm", headers=m).json()["data"]["change_set_id"]

    items = client.get(f"{P}/corpus/changesets/{cs}/amendment-preview", headers=a).json()["data"]
    assert [(i["provision"], i["action"]) for i in items] == [("Pasal 1", "DELETED"), ("Pasal 2", "DELETED")]
