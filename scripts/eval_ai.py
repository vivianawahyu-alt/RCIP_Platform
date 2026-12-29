"""Uji jalur LLM untuk ringkasan (butir 7) dan saran risiko/kontrol (butir 9-10): python -m scripts.eval_ai

Butuh OPENAI_API_KEY. Mengirim teks kasus uji dan pasal dokumen acuan ke OpenAI (berbayar).
Database hanya dibaca; panggilan uji tidak dicatat di ai_call_log.
"""
from pathlib import Path

import yaml
from sqlalchemy import select

from app.ai import gateway
from app.corpus.models import ChangeSet, Document, DocumentVersion
from app.corpus.review import _amendment_items
from app.shared.config import settings
from app.shared.database import SessionLocal

CASES = Path(__file__).parent.parent / "tests/ai"


class _NoLog:
    def add(self, _):
        pass

    def commit(self):
        pass


def _load(name: str) -> list[dict]:
    return yaml.safe_load((CASES / name).read_text(encoding="utf-8"))


def evaluate_suggestions() -> dict:
    cases = _load("suggestion_cases.yaml")
    accepted, matched, notes = 0, 0, []
    for c in cases:
        draft, note = gateway.suggest_risk(_NoLog(), c["text"])
        if draft is None:
            notes.append(f"{c['text']} | {note}")
            continue
        accepted += 1
        if draft["severity"] == c["severity"]:
            matched += 1
        else:
            notes.append(f"{c['text']} | acuan {c['severity']}, AI {draft['severity']}")
    return {"total": len(cases), "accepted": accepted, "matched": matched, "notes": notes}


def evaluate_summaries(db) -> list[dict]:
    results = []
    for case in _load("dokumen_asli.yaml"):
        cs = db.scalar(select(ChangeSet).join(DocumentVersion, DocumentVersion.id == ChangeSet.new_version_id)
                       .join(Document, Document.id == DocumentVersion.document_id)
                       .where(Document.canonical_number == case["nomor"], ChangeSet.is_cross_document.is_(True))
                       .order_by(ChangeSet.created_at.desc()).limit(1))
        if cs is None:
            results.append({"nomor": case["nomor"], "points": None, "note": "belum ada hasil compare di database ini"})
            continue
        points, _, note = gateway.summarize_changes(_NoLog(), _amendment_items(db, cs))
        results.append({"nomor": case["nomor"], "points": points, "note": note})
    return results


def main() -> int:
    if not settings.OPENAI_API_KEY:
        print("OPENAI_API_KEY belum diisi di .env; uji LLM tidak dijalankan.")
        return 1
    print(f"Model: {settings.LLM_MODEL_NAME}")
    r = evaluate_suggestions()
    print(f"Saran risiko: {r['accepted']}/{r['total']} lolos validasi, {r['matched']}/{r['total']} tingkat sesuai acuan")
    for n in r["notes"]:
        print(f"  - {n}")
    with SessionLocal() as db:
        for s in evaluate_summaries(db):
            if s["points"] is None:
                print(f"Ringkasan {s['nomor']}: tidak dihasilkan ({s['note']})")
                continue
            print(f"Ringkasan {s['nomor']}: {len(s['points'])} butir lolos validasi. PERIKSA isinya:")
            for p in s["points"]:
                print(f"  - {p['provision']}: {p['summary']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
