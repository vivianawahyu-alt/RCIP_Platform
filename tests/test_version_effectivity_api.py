
"""Pengujian API metadata effectivity pada DocumentVersion."""

import uuid
from datetime import date, timedelta

import pymupdf

from tests.conftest import ORIGIN, RETRIEVED, P, login


def _create_document(client, headers):
    response = client.post(
        f"{P}/corpus/documents",
        headers=headers,
        json={
            "canonical_number": f"POJK EFFECTIVITY/{uuid.uuid4().hex[:8]}",
            "title_id": "Pengujian Metadata Effectivity",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def _create_draft_version(client, headers):
    document_id = _create_document(client, headers)

    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 100), "Pasal 1", fontsize=12)
    page.insert_text(
        (72, 120),
        "Bank wajib menyampaikan laporan secara berkala.",
        fontsize=10,
    )

    effective_date = date.today()

    response = client.post(
        f"{P}/corpus/documents/{document_id}/versions",
        headers=headers,
        files={"file": ("effectivity.pdf", pdf.tobytes())},
        data={
            "effective_date": str(effective_date),
            "origin_url": ORIGIN,
            "retrieved_at": RETRIEVED,
        },
    )

    assert response.status_code == 200, response.text
    return response.json()["data"]["version_id"], effective_date


def test_update_version_effectivity_metadata(client):
    """Metadata effectivity dapat diperbarui pada versi draft."""
    analyst = login(client, "analyst")
    version_id, effective_date = _create_draft_version(client, analyst)

    end_date = effective_date + timedelta(days=365)

    response = client.patch(
        f"{P}/corpus/versions/{version_id}",
        headers=analyst,
        json={
            "end_date": str(end_date),
            "effective_evidence": "Pasal 10 ayat (1)",
            "end_evidence": "Pasal 20",
            "reason": "Melengkapi metadata masa berlaku berdasarkan dokumen.",
        },
    )

    assert response.status_code == 200, response.text

    data = response.json()["data"]
    assert data["version_id"] == version_id
    assert data["effective_date"] == str(effective_date)
    assert data["end_date"] == str(end_date)

    metadata = data["effectivity_metadata"]
    assert metadata["effective_evidence"] == "Pasal 10 ayat (1)"
    assert metadata["end_evidence"] == "Pasal 20"


def test_update_version_effectivity_requires_reason(client):
    """Perubahan metadata yang benar-benar mengubah data wajib memiliki alasan."""
    analyst = login(client, "analyst")
    version_id, effective_date = _create_draft_version(client, analyst)

    response = client.patch(
        f"{P}/corpus/versions/{version_id}",
        headers=analyst,
        json={
            "effective_evidence": "Pasal 5",
        },
    )

    assert response.status_code == 422, response.text
    assert response.json()["error_code"] == "CHANGE_REASON_REQUIRED"


def test_update_version_effectivity_rejects_invalid_date_range(client):
    """Tanggal akhir tidak boleh lebih awal daripada tanggal mulai."""
    analyst = login(client, "analyst")
    version_id, effective_date = _create_draft_version(client, analyst)

    response = client.patch(
        f"{P}/corpus/versions/{version_id}",
        headers=analyst,
        json={
            "end_date": str(effective_date - timedelta(days=1)),
            "reason": "Pengujian rentang tanggal tidak valid.",
        },
    )

    assert response.status_code == 422, response.text
    assert response.json()["error_code"] == "INVALID_EFFECTIVITY_RANGE"


def test_published_version_effectivity_is_frozen(client):
    """Metadata effectivity versi yang sudah terbit tidak dapat diubah."""
    analyst = login(client, "analyst")
    version_id, effective_date = _create_draft_version(client, analyst)

    publish = client.post(
        f"{P}/corpus/versions/{version_id}/publish",
        headers=analyst,
    )
    assert publish.status_code == 200, publish.text

    response = client.patch(
        f"{P}/corpus/versions/{version_id}",
        headers=analyst,
        json={
            "end_date": str(effective_date + timedelta(days=365)),
            "reason": "Pengujian perubahan setelah publikasi.",
        },
    )

    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "VERSION_FROZEN"
