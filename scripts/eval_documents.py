"""Evaluasi hasil compare dokumen asli di database: python -m scripts.eval_documents"""
from pathlib import Path

import yaml
from sqlalchemy import select

from app.corpus.models import ChangeSet, Document, DocumentVersion
from app.corpus.review import _amendment_items
from app.shared.database import SessionLocal


def score(expected: dict[str, str], got: dict[str, str]) -> dict:
    missed = sorted(set(expected) - set(got))
    extra = sorted(set(got) - set(expected))
    wrong = sorted(k for k in set(expected) & set(got) if expected[k] != got[k])
    correct = len(expected) - len(missed) - len(wrong)
    return {"correct": correct, "total": len(expected), "missed": missed, "extra": extra, "wrong": wrong}


def evaluate(db) -> list[dict]:
    cases = yaml.safe_load((Path(__file__).parent.parent / "tests/ai/dokumen_asli.yaml").read_text(encoding="utf-8"))
    results = []
    for case in cases:
        cs = db.scalar(select(ChangeSet).join(DocumentVersion, DocumentVersion.id == ChangeSet.new_version_id)
                       .join(Document, Document.id == DocumentVersion.document_id)
                       .where(Document.canonical_number == case["nomor"], ChangeSet.is_cross_document.is_(True))
                       .order_by(ChangeSet.created_at.desc()).limit(1))
        if cs is None:
            results.append({**case, "score": None})
            continue
        got = {i["provision"]: i["action"] for i in _amendment_items(db, cs)}
        results.append({**case, "score": score(case["acuan"], got)})
    return results


if __name__ == "__main__":
    with SessionLocal() as db:
        for r in evaluate(db):
            s = r["score"]
            note = "" if r["diverifikasi"] else " (acuan BELUM diverifikasi)"
            if s is None:
                print(f"{r['nomor']}: belum ada hasil compare di database ini{note}")
                continue
            print(f"{r['nomor']}: {s['correct']}/{s['total']} pasal benar{note}")
            for label, key in (("terlewat", "missed"), ("berlebih", "extra"), ("salah jenis", "wrong")):
                if s[key]:
                    print(f"  {label}: {', '.join(s[key])}")
