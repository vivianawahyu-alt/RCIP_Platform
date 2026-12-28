"""Evaluasi pembacaan instruksi perubahan: python -m scripts.eval_compare"""
from pathlib import Path

import yaml

from app.corpus.amendments import parse_amendments


def evaluate() -> dict:
    cases = yaml.safe_load((Path(__file__).parent.parent / "tests/ai/compare_cases.yaml").read_text(encoding="utf-8"))
    wrong = []
    for c in cases:
        got = [[o["action"], o["provision"]] for o in parse_amendments(c["text"])]
        if got != c["expected"]:
            wrong.append((c["name"], c["expected"], got))
    return {"total": len(cases), "accuracy": round(1 - len(wrong) / len(cases), 3), "wrong": wrong}


if __name__ == "__main__":
    r = evaluate()
    print(f'Akurasi {r["accuracy"]:.0%} dari {r["total"]} kasus')
    for name, expected, got in r["wrong"]:
        print(f"- {name} | acuan {expected}, hasil {got}")
