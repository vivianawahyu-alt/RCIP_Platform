"""Autofetch: sumber tepercaya, audit, isolasi kegagalan, dan proses paralel."""
import json
import threading
import time
import uuid

import pytest
from sqlalchemy import func, select

from app.corpus import autofetch, safe_fetch, services
from app.corpus.models import Document, DocumentVersion, RegulatorySource
from app.platform.models import AuditEvent
from app.shared.database import SessionLocal
from tests.conftest import P, login
from tests.test_autofetch import _pdf

ORIGIN = "https://www.ojk.go.id/id/regulasi/uji"
URL = "https://www.ojk.go.id/id/regulasi/uji.pdf"


@pytest.fixture()
def source(db):
    """Pastikan ada sumber ACTIVE untuk OJK (tes ini tidak bergantung pada urutan tes lain)."""
    for s in db.scalars(select(RegulatorySource).where(RegulatorySource.status == "ACTIVE")):
        if autofetch.url_allowed(s, ORIGIN):
            return s
    s = RegulatorySource(name=f"OJK uji {uuid.uuid4().hex}", category="REGULATOR", issuer_name="Otoritas Jasa Keuangan",
                         base_url="https://www.ojk.go.id", url_allow_list=["https://www.ojk.go.id"], status="ACTIVE")
    db.add(s)
    db.commit()
    return s


def _number():
    return f"{uuid.uuid4().int % 900000 + 1000}/POJK.03/2026"


def _events(db, action, url):
    db.rollback()
    rows = db.scalars(select(AuditEvent).where(AuditEvent.action == action))
    return [e for e in rows if (e.after_state or {}).get("download_url") == url]


def test_unregistered_source_is_never_contacted(db, monkeypatch):
    monkeypatch.setattr(autofetch, "_fetch", lambda *a: pytest.fail("tidak boleh mengunduh"))
    url = f"https://jahat.example.com/{uuid.uuid4().hex}.pdf"
    [r] = autofetch.run(db, [{"download_url": url}])
    assert r["status"] == "SKIPPED" and _events(db, "AUTOFETCH_SKIPPED", url)


def test_download_url_outside_source_is_blocked(db, source):
    url = f"https://jahat.example.com/{uuid.uuid4().hex}.pdf"
    [r] = autofetch.run(db, [{"download_url": url + "?token=rahasia", "origin_url": ORIGIN}])
    assert r["status"] == "SKIPPED" and "di luar" in r["reason"]
    [event] = _events(db, "AUTOFETCH_BLOCKED", url)
    assert "rahasia" not in json.dumps(event.after_state)


def test_one_failure_does_not_stop_the_run_and_is_audited(db, source, monkeypatch):
    number, bad = _number(), f"{URL}?x={uuid.uuid4().hex}"

    def fetch(url, allowed):
        if url == bad:
            raise safe_fetch.DownloadFailed("server menjawab HTTP 500")
        if url.endswith("boom"):
            raise RuntimeError(f"gagal di {url}")
        return _pdf(number)

    monkeypatch.setattr(autofetch, "_fetch", fetch)
    res = autofetch.run(db, [None, {"origin_url": ORIGIN}, {"download_url": bad, "origin_url": ORIGIN},
                             {"download_url": URL + "?token=boom", "origin_url": ORIGIN},
                             {"download_url": URL, "origin_url": ORIGIN}])
    assert [r["status"] for r in res] == ["FAILED"] * 4 + ["INGESTED"]
    assert "token=boom" not in res[3]["reason"]
    assert _events(db, "AUTOFETCH_FAILED", URL)
    dv = db.scalar(select(DocumentVersion).join(Document).where(Document.canonical_number == number))
    assert dv.effectivity_metadata["effective_basis"] == "TEKS" and str(dv.effective_date) == "2026-07-02"


@pytest.mark.parametrize("content", ["{rusak", '{"download_url": "x"}'])
def test_broken_watchlist(db, monkeypatch, tmp_path, content):
    watch = tmp_path / "w.json"
    watch.write_text(content)
    monkeypatch.setattr(autofetch, "WATCHLIST", watch)
    [r] = autofetch.run(db)
    assert r["status"] == "FAILED"


@pytest.mark.parametrize("same_file", [True, False])
def test_parallel_runs_do_not_duplicate(db, source, monkeypatch, same_file):
    number = _number()
    first = _pdf(number)
    files = {"a": first, "b": first if same_file else first + b"\n% salinan lain"}
    barrier = threading.Barrier(2, timeout=30)

    def fetch(url, allowed):
        barrier.wait()
        return files[url[-1]]

    original = services.ingest_version

    def slow_ingest(*args, **kwargs):
        time.sleep(0.7)  # perlebar celah antara pemeriksaan dan penyimpanan
        return original(*args, **kwargs)

    monkeypatch.setattr(autofetch, "_fetch", fetch)
    monkeypatch.setattr(services, "ingest_version", slow_ingest)
    results, errors = [], []

    def work(tag):
        session = SessionLocal()
        try:
            results.append(autofetch.process_entry(session, {"download_url": f"{URL}?{tag}", "origin_url": ORIGIN}))
        except Exception as e:  # noqa: BLE001
            errors.append(e)
        finally:
            session.close()

    threads = [threading.Thread(target=work, args=(t,)) for t in "ab"]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors and len(results) == 2, errors
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Document).where(Document.canonical_number == number)) == 1
    versions = db.scalars(select(DocumentVersion.version_number).join(Document)
                          .where(Document.canonical_number == number)).all()
    assert sorted(versions) == ([1] if same_file else [1, 2])


@pytest.mark.parametrize("base", ["https://127.0.0.1", "https://localhost", "http://169.254.169.254/meta",
                                  "https://u:p@situs.example.id", "https://situs.example.id/a/../b"])
def test_invalid_source_cannot_be_registered(client, base):
    r = client.post(f"{P}/corpus/sources", headers=login(client, "analyst"), json={
        "name": f"Uji {uuid.uuid4().hex}", "category": "REGULATOR", "issuer_name": "X", "base_url": base})
    assert r.status_code == 422, r.text


def test_dot_segments_do_not_escape_allow_list():
    s = RegulatorySource(base_url="https://www.ojk.go.id/id/regulasi", url_allow_list=[])
    assert not autofetch.url_allowed(s, "https://www.ojk.go.id/id/regulasi/../admin")
