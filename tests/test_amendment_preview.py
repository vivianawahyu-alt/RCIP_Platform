import uuid
from datetime import date

from tests.conftest import ORIGIN, RETRIEVED, P, login


def _publish(client, h, content):
    number = f"{uuid.uuid4().int % 9_000_000 + 1_000_000}/POJK.03/2026"
    doc = client.post(f"{P}/corpus/documents", headers=h,
                      json={"canonical_number": number, "title_id": f"Uji {number}"}).json()["data"]["id"]
    r = client.post(f"{P}/corpus/documents/{doc}/versions", headers=h, files={"file": ("u.txt", content.encode())},
                    data={"effective_date": str(date.today()), "origin_url": ORIGIN, "retrieved_at": RETRIEVED})
    assert r.status_code == 200, r.text
    vid = r.json()["data"]["version_id"]
    assert client.post(f"{P}/corpus/versions/{vid}/publish", headers=h).status_code == 200
    provisions = client.get(f"{P}/corpus/versions/{vid}/provisions", headers=h).json()["data"]
    return doc, provisions[0]["provision_version_id"]


def test_confirmed_amends_gives_per_pasal_preview(client):
    a, m = login(client, "analyst"), login(client, "manager")
    tag = uuid.uuid4().hex
    parent, _ = _publish(client, a, f"Pasal 1\nBank wajib melapor paling lambat 10 hari kerja {tag}.\n\n"
                                    f"Pasal 2\nLaporan dibuat tertulis {tag}.")
    child, cite = _publish(client, a, f"Pasal I\nBeberapa ketentuan diubah sebagai berikut:\n"
                                      f"1. Ketentuan Pasal 1 diubah sehingga berbunyi sebagai berikut:\nPasal 1\n"
                                      f"Bank wajib melapor paling lambat 5 hari kerja {tag}.\n"
                                      f"2. Pasal 2 dihapus.\n\nPasal II\nPeraturan ini mulai berlaku {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "AMENDS",
        "citing_provision_version_id": cite})
    assert rel.status_code == 200, rel.text
    done = client.post(f"{P}/corpus/relationships/{rel.json()['data']['id']}/confirm", headers=m)
    assert done.status_code == 200, done.text
    cs = done.json()["data"]["change_set_id"]

    items = client.get(f"{P}/corpus/changesets/{cs}/amendment-preview", headers=a).json()["data"]
    assert [(i["action"], i["provision"]) for i in items] == [("MODIFIED", "Pasal 1"), ("DELETED", "Pasal 2")]
    assert "<del>10</del> <ins>5</ins>" in items[0]["diff_html"]
    rest = client.get(f"{P}/corpus/changesets/{cs}/untouched", headers=a).json()["data"]
    assert rest == {"provisions": [], "complete": True}


def test_compare_is_created_when_parent_is_published_later(client):
    a, m = login(client, "analyst"), login(client, "manager")
    tag = uuid.uuid4().hex
    number = f"{uuid.uuid4().int % 9_000_000 + 1_000_000}/POJK.03/2026"
    parent = client.post(f"{P}/corpus/documents", headers=a,
                         json={"canonical_number": number, "title_id": f"Induk {tag}"}).json()["data"]["id"]
    child, cite = _publish(client, a, f"Pasal I\n1. Pasal 1 dihapus. {tag}\n\nPasal II\nPeraturan ini berlaku {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "AMENDS",
        "citing_provision_version_id": cite}).json()["data"]["id"]
    done = client.post(f"{P}/corpus/relationships/{rel}/confirm", headers=m)
    assert done.status_code == 200 and not done.json()["data"].get("change_set_id"), done.text

    vid = client.post(f"{P}/corpus/documents/{parent}/versions", headers=a,
                      files={"file": ("p.txt", f"Pasal 1\nBank wajib melapor {tag}.".encode())},
                      data={"effective_date": str(date.today()), "origin_url": ORIGIN,
                            "retrieved_at": RETRIEVED}).json()["data"]["version_id"]
    assert client.post(f"{P}/corpus/versions/{vid}/publish", headers=a).status_code == 200
    sets = client.get(f"{P}/corpus/changesets", headers=a).json()["data"]
    assert any(c["status"] == "CROSS_DOCUMENT" and c["amended_document"] == number for c in sets)
