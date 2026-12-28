"""Evaluasi saran tingkat risiko: python -m scripts.eval_suggest"""
from pathlib import Path

import yaml

from app.compliance.suggest import suggest


def evaluate() -> dict:
    cases = yaml.safe_load((Path(__file__).parent.parent / "tests/ai/suggestion_cases.yaml").read_text(encoding="utf-8"))
    wrong = [(c["text"], c["severity"], got) for c in cases
             if (got := suggest(c["text"])["severity"]) != c["severity"]]
    return {"total": len(cases), "accuracy": round(1 - len(wrong) / len(cases), 3), "wrong": wrong}


if __name__ == "__main__":
    r = evaluate()
    print(f'Akurasi {r["accuracy"]:.0%} dari {r["total"]} kasus')
    for text, expected, got in r["wrong"]:
        print(f"- {text} | acuan {expected}, saran {got}")
