import json

from app.ai import gateway
from app.shared.config import settings
from scripts import eval_ai


def test_tanpa_kunci_tidak_memanggil_llm(monkeypatch, capsys):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(gateway, "_openai_call", lambda _: (_ for _ in ()).throw(AssertionError()))
    assert eval_ai.main() == 1
    assert "belum diisi" in capsys.readouterr().out


def test_menghitung_lolos_dan_sesuai(monkeypatch):
    def fake(prompt):
        quote = next(c["text"] for c in eval_ai._load("suggestion_cases.yaml") if c["text"] in prompt)
        return json.dumps({"risk_title": "R", "severity": "HIGH", "reason": "a", "control_title": "K",
                           "evidence": "B", "quotes": [quote]})

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "uji")
    monkeypatch.setattr(gateway, "_openai_call", fake)
    r = eval_ai.evaluate_suggestions()
    high = sum(c["severity"] == "HIGH" for c in eval_ai._load("suggestion_cases.yaml"))
    assert r["accepted"] == r["total"] and r["matched"] == high
