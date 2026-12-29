import json
import uuid

from app.ai import gateway
from app.shared.config import settings
from tests.conftest import P, approve_applicability, login
from tests.test_amendment_preview import _publish


def test_ai_suggestion_is_grounded_and_falls_back(client, monkeypatch):
    a, o = login(client, "analyst"), login(client, "officer")
    tag = uuid.uuid4().hex
    doc, pv = _publish(client, a, f"Pasal 1\nBank wajib menyampaikan laporan {tag}.")
    vid = next(v for d in client.get(f"{P}/corpus/documents", headers=a).json()["data"] if d["id"] == doc
               for v in d["versions"])["id"]
    approve_applicability(client, vid, [pv])
    ob = client.post(f"{P}/compliance/obligations/manual", headers=o,
                     json={"provision_version_id": pv, "plain_language_summary": "Menyampaikan laporan"}).json()["data"]["id"]
    url = f"{P}/compliance/obligations/{ob}/suggestion"
    answer = {"risk_title": "Laporan tidak disampaikan", "severity": "MEDIUM", "reason": "Ada kewajiban lapor.",
              "control_title": "Kalender pelaporan", "evidence": "Tanda terima", "quotes": ["menyampaikan laporan"]}
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(gateway, "_openai_call", lambda prompt: json.dumps(answer))
    data = client.post(f"{url}/ai", headers=o).json()["data"]
    assert (data["origin"], data["risk_title"]) == ("AI", "Laporan tidak disampaikan")
    r = client.post(f"{url}/decision", headers=o, json={"decision": "REJECT", "reason": "uji", "origin": "AI"})
    assert r.status_code == 200, r.text

    answer["quotes"] = ["denda satu miliar"]  # kutipan karangan ditolak
    assert client.post(f"{url}/ai", headers=o).json()["data"]["origin"] == "RULES"
