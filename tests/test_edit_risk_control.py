import uuid

from tests.conftest import P, login, make_active_obligation


def test_edit_requires_permission(client):
    a = login(client, "auditor")
    rid = uuid.uuid4()
    assert client.patch(f"{P}/compliance/risks/{rid}", headers=a, json={"title": "x", "severity": "LOW"}).status_code == 403
    assert client.patch(f"{P}/compliance/controls/{rid}", headers=a, json={"title": "x"}).status_code == 403


def test_edit_control_title(client):
    o = login(client, "officer")
    cid = client.post(f"{P}/compliance/controls", headers=o, json={"title": "Kontrol awal"}).json()["data"]["id"]
    assert client.patch(f"{P}/compliance/controls/{cid}", headers=o, json={"title": "  "}).status_code == 422
    r = client.patch(f"{P}/compliance/controls/{cid}", headers=o, json={"title": "Kontrol baru"})
    assert r.status_code == 200, r.text
    assert client.get(f"{P}/compliance/controls/{cid}", headers=o).json()["data"]["title"] == "Kontrol baru"


def test_edit_risk(client):
    o = login(client, "officer")
    ob = make_active_obligation(client)
    made = client.post(f"{P}/compliance/risks", headers=o,
                       json={"obligation_id": ob, "title": "Risiko awal", "severity": "LOW"})
    assert made.status_code == 200, made.text
    rid = made.json()["data"]["id"]
    url = f"{P}/compliance/risks/{rid}"
    assert client.patch(url, headers=o, json={"title": "x", "severity": "SALAH"}).status_code == 422
    assert client.patch(url, headers=o, json={"title": "Judul uji", "severity": "HIGH"}).status_code == 200
    now = next(x for x in client.get(f"{P}/compliance/risks", headers=o).json()["data"] if x["id"] == rid)
    assert now["title"] == "Judul uji" and now["severity"] == "HIGH"