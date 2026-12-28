import uuid

from app.compliance.suggest import suggest
from scripts.eval_compare import evaluate as evaluate_compare
from scripts.eval_suggest import evaluate
from tests.conftest import P, approve_applicability, login
from tests.test_amendment_preview import _publish


def test_reporting_obligation():
    s = suggest("Bank wajib menyampaikan laporan bulanan paling lambat 10 hari kerja.")
    assert s["severity"] == "MEDIUM" and "pelaporan" in s["control_title"]


def test_prohibition_is_high():
    assert suggest("Bank dilarang memberikan data pribadi.")["severity"] == "HIGH"


def test_no_signal_stays_unknown():
    s = suggest("Direksi bertemu.")
    assert s["severity"] == "UNKNOWN" and s["control_title"] == ""


def test_endpoint_returns_draft_without_saving(client):
    a, o = login(client, "analyst"), login(client, "officer")
    tag = uuid.uuid4().hex
    doc, pv = _publish(client, a, f"Pasal 1\nBank wajib menyampaikan laporan {tag}.")
    vid = next(v for d in client.get(f"{P}/corpus/documents", headers=a).json()["data"] if d["id"] == doc
               for v in d["versions"])["id"]
    approve_applicability(client, vid, [pv])
    ob = client.post(f"{P}/compliance/obligations/manual", headers=o,
                     json={"provision_version_id": pv, "plain_language_summary": f"Menyampaikan laporan {tag}"}).json()["data"]["id"]
    before = len(client.get(f"{P}/compliance/risks", headers=o).json()["data"])
    r = client.get(f"{P}/compliance/obligations/{ob}/suggestion", headers=o)
    assert r.status_code == 200 and r.json()["data"]["severity"] == "MEDIUM", r.text
    assert len(client.get(f"{P}/compliance/risks", headers=o).json()["data"]) == before


def test_output_is_always_a_draft():
    assert suggest("Direksi bertemu.")["status"] == "UNKNOWN"
    s = suggest("Bank wajib menyimpan arsip.")
    assert s["status"] == "NEEDS_REVIEW" and s["validation"] == "DRAFT"


def test_severity_accuracy_does_not_regress():
    assert evaluate()["accuracy"] >= 0.9


def test_templates_are_complete_and_restricted(client):
    data = client.get(f"{P}/compliance/templates", headers=login(client, "officer")).json()["data"]
    assert data and all(all(t.values()) and t["severity"] in ("LOW", "MEDIUM", "HIGH") for t in data)
    assert client.get(f"{P}/compliance/templates", headers=login(client, "auditor")).status_code == 403


def test_amendment_reading_does_not_regress():
    assert evaluate_compare()["accuracy"] >= 0.9
