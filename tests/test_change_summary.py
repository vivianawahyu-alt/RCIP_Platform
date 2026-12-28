import json
import uuid

from app.ai import gateway
from app.corpus.summary import rule_point
from app.shared.config import settings
from tests.conftest import P, login
from tests.test_amendment_preview import _publish

ITEM = {"provision": "Pasal 1", "action": "MODIFIED",
        "old_text": "Bank wajib melapor paling lambat 10 hari kerja.",
        "new_text": "Bank wajib melapor paling lambat 5 hari kerja."}


def _change_set(client):
    a, m = login(client, "analyst"), login(client, "manager")
    tag = uuid.uuid4().hex  # berkas identik ditolak sebagai duplikat
    parent, _ = _publish(client, a, "Pasal 1\nBank wajib melapor paling lambat 10 hari kerja.\n\nPasal 2\nLaporan dibuat tertulis.\n\n"
                                 f"Pasal 3\nArsip disimpan {tag}.")
    child, cite = _publish(client, a, "Pasal I\nBeberapa ketentuan diubah sebagai berikut:\n"
                                      "1. Ketentuan Pasal 1 diubah sehingga berbunyi sebagai berikut:\nPasal 1\n"
                                      "Bank wajib melapor paling lambat 5 hari kerja.\n2. Pasal 2 dihapus.\n\n"
                                      f"Pasal II\nPeraturan ini mulai berlaku {tag}.")
    rel = client.post(f"{P}/corpus/relationships", headers=a, json={
        "source_document_id": child, "target_document_id": parent, "relation_type": "AMENDS",
        "citing_provision_version_id": cite}).json()["data"]["id"]
    done = client.post(f"{P}/corpus/relationships/{rel}/confirm", headers=m)
    return a, done.json()["data"]["change_set_id"]


def _fake_llm(monkeypatch, answer):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "uji")
    monkeypatch.setattr(gateway, "_openai_call", lambda prompt: json.dumps(answer))


def _answer(summary="Tenggat lapor dipercepat menjadi 5 hari kerja.", quote="paling lambat 5 hari kerja"):
    return {"points": [{"provision": "Pasal 1", "summary": summary, "quotes": [quote]},
                       {"provision": "Pasal 2", "summary": "Ketentuan laporan tertulis dihapus.",
                        "quotes": ["Laporan dibuat tertulis"]}]}


def _summary(client, h, cs):
    r = client.post(f"{P}/corpus/changesets/{cs}/summary", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_rule_summary_states_old_and_new():
    assert rule_point(ITEM)["summary"] == 'Pasal 1 diubah: "10" menjadi "5".'


def test_summary_without_llm_uses_rules(client, monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    a, cs = _change_set(client)
    data = _summary(client, a, cs)
    assert (data["origin"], data["status"]) == ("RULES", "DRAFT")
    assert [p["provision"] for p in data["points"]] == ["Pasal 1", "Pasal 2"]


def test_summary_uses_grounded_llm_answer(client, monkeypatch):
    a, cs = _change_set(client)
    _fake_llm(monkeypatch, _answer())
    data = _summary(client, a, cs)
    assert data["origin"] == "LLM" and data["points"][0]["quotes"]


def test_summary_rejects_invented_quote_or_number(client, monkeypatch):
    a, cs = _change_set(client)
    for bad in (_answer(quote="didenda satu miliar"), _answer(summary="Tenggat menjadi 3 hari kerja.")):
        _fake_llm(monkeypatch, bad)
        assert _summary(client, a, cs)["origin"] == "RULES"


def test_summary_falls_back_when_llm_is_down(client, monkeypatch):
    a, cs = _change_set(client)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "uji")

    def down(prompt):
        raise gateway.AIUnavailableException("mati")

    monkeypatch.setattr(gateway, "_openai_call", down)
    assert _summary(client, a, cs)["origin"] == "RULES"


def test_summary_draft_is_audited(client, db):
    from sqlalchemy import text

    from tests.test_amendment_preview import test_confirmed_amends_gives_per_pasal_preview as make_changeset
    make_changeset(client)
    a = login(client, "analyst")
    cs = client.get(f"{P}/corpus/changesets", headers=a).json()["data"]
    cs_id = next(c["id"] for c in cs if c["status"] == "CROSS_DOCUMENT")
    assert client.post(f"{P}/corpus/changesets/{cs_id}/summary", headers=a).status_code == 200
    n = db.execute(text("select count(*) from platform.audit_event where action='CHANGE_SUMMARY_DRAFTED' "
                        "and object_id::text=:i"), {"i": cs_id}).scalar()
    assert n >= 1
