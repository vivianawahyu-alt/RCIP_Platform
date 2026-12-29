"""Step 1.2: tanggal dan keberlakuan."""
import json
from datetime import date
from pathlib import Path

import pytest

from app.corpus import autofetch, services
from app.corpus.effectivity import extract_effectivity

ENACTED, PROMULGATED = date(2026, 7, 1), date(2026, 7, 3)
KORPUS = Path(__file__).resolve().parents[1] / "data" / "korpus"


def _run(body, enacted=ENACTED, promulgated=PROMULGATED):
    return extract_effectivity(f"Pasal 9\n{body}\nDitetapkan di Jakarta", enacted, promulgated)


@pytest.mark.parametrize("tail,expected,rule", [
    ("pada tanggal diundangkan.", PROMULGATED, "ON_PROMULGATION"),
    ("sejak tanggal diundangkan.", PROMULGATED, "ON_PROMULGATION"),
    ("pada tanggal ditetapkan.", ENACTED, "ON_ENACTMENT"),
    ("pada tanggal 1 Januari 2027.", date(2027, 1, 1), "EXPLICIT_DATE"),
    ("pada tanggal 1 (satu) Pebruari 2027.", date(2027, 2, 1), "EXPLICIT_DATE"),
    ("pada tanggal\n01-03-2027.", date(2027, 3, 1), "EXPLICIT_DATE"),
])
def test_determinable_date(tail, expected, rule):
    r = _run(f"Peraturan ini mulai berlaku {tail}")
    assert (r["effective_date"], r["effective_basis"], r["effective_rule"]) == (expected, "TEKS", rule)
    assert r["effective_evidence"].startswith("Peraturan ini")


@pytest.mark.parametrize("tail,proposed", [
    ("setelah 30 (tiga puluh) hari terhitung sejak tanggal diundangkan.", date(2026, 8, 2)),
    ("6 (enam) bulan setelah tanggal diundangkan.", date(2027, 1, 3)),
    ("setelah 10 hari kerja sejak tanggal diundangkan.", None),
])
def test_offset_is_only_a_proposal(tail, proposed):
    r = _run(f"Peraturan ini mulai berlaku {tail}")
    assert r["effective_date"] is None and r["effective_basis"] == "NEEDS_REVIEW"
    assert r["effective_date_proposed"] == proposed


@pytest.mark.parametrize("body,rule", [
    ("Peraturan ini mulai berlaku pada tanggal berlakunya kewajiban pelaporan.", "UNRESOLVED"),
    ("Peraturan ini mulai berlaku pada tanggal 31 Februari 2027.", "EXPLICIT_DATE"),
    ("Peraturan ini mulai berlaku pada tanggal 1 bulan depan 2027.", "UNRESOLVED"),
    ("Bank wajib melapor.", "UNDECLARED"),
    ("Pada saat Peraturan ini mulai berlaku, ketentuan lama dicabut.", "UNDECLARED"),
])
def test_unclear_needs_review(body, rule):
    r = _run(body)
    assert (r["effective_date"], r["effective_basis"], r["effective_rule"]) == (None, "NEEDS_REVIEW", rule)


def test_closing_heading_is_not_a_partial_clause():
    body = "BAB VII\nKETENTUAN PENUTUP\nPasal 17\nPeraturan ini mulai berlaku pada tanggal diundangkan."
    assert _run(body)["effective_date"] == PROMULGATED


def test_missing_base_date_is_not_invented():
    assert _run("Peraturan ini mulai berlaku pada tanggal diundangkan.", promulgated=None)["effective_date"] is None


def test_staged_and_deferred():
    r = _run("Peraturan ini mulai berlaku pada tanggal diundangkan, kecuali Pasal 5.\n"
             "Ketentuan Pasal 5 mulai berlaku pada tanggal 1 Januari 2028.")
    assert r["effective_date"] == PROMULGATED and len(r["staged"]) == 2
    assert _run("Peraturan ini mulai berlaku secara bertahap.")["effective_date"] is None


def test_transition_end_and_revocation_dates():
    r = _run("Peraturan pelaksanaan lama dinyatakan tetap berlaku sepanjang tidak bertentangan.\n"
             "POJK Nomor 1/POJK.03/2019 dicabut dan dinyatakan tidak berlaku sejak tanggal 1 Januari 2027.\n"
             "Peraturan ini mulai berlaku pada tanggal diundangkan dan berlaku sampai dengan tanggal "
             "31 Desember 2027.")
    assert r["effective_date"] == PROMULGATED and r["end_date"] == date(2027, 12, 31)
    assert [x["date"] for x in r["revocation_dates"]] == ["2027-01-01"] and len(r["transitional"]) == 1


def _real(folder):
    pdf = next((KORPUS / folder / "berkas").glob("*.pdf"))
    text = services.extract_text(pdf.name, pdf.read_bytes()).text
    return text, autofetch.rule_metadata(text)


def test_real_documents():
    text, m = _real("16_POJK_04_2020-397689")
    assert str(m.effective_date) == "2020-04-21" and m.transitional and m.effective_evidence in text
    text, m = _real("1_POJK_04_2021-8c76f5")
    assert m.effective_date is None and m.effective_rule == "UNRESOLVED"
    assert str(m.promulgated_date) == "2021-01-19"
    text, m = _real("NOMOR_15_TAHUN_2026-d88329")
    assert str(m.enacted_date) == str(m.effective_date) == "2026-09-17" and m.effective_rule == "EXPLICIT_DATE"


def test_llm_cannot_set_dates_without_evidence():
    text, rule = _real("1_POJK_04_2021-8c76f5")
    fake = autofetch.LlmOut(effective_date=date(2021, 1, 19), enacted_date=date(1999, 1, 1))
    merged = autofetch.merge(rule, fake, text)
    assert merged.effective_date is None and merged.enacted_date == rule.enacted_date
    empty = rule.model_copy(update={"promulgated_date": None})
    assert autofetch.merge(empty, autofetch.LlmOut(promulgated_date=date(1999, 1, 1)), text).promulgated_date is None


def test_autofetch_sends_unclear_date_to_analyst(db, monkeypatch):
    pdf = next((KORPUS / "1_POJK_04_2021-8c76f5" / "berkas").glob("*.pdf")).read_bytes() + b"\n% uji"
    monkeypatch.setattr(autofetch, "_fetch", lambda url, allowed: pdf)
    (r,) = autofetch.run(db, [{"download_url": "https://example.test/u.pdf",
                               "origin_url": "https://www.ojk.go.id/id/regulasi/uji"}])
    assert r["status"] == "NEEDS_MANUAL", r
    assert r["metadata"]["effective_basis"] == "NEEDS_REVIEW" and r["references"] == []
    assert json.dumps(r)
